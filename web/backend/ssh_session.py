"""
Ponte SSH persistente para o TP-Link NX620v (Dropbear BBA 3.0).
Mantém um shell SSH vivo (evitando o overhead de handshake a cada comando AT),
reconecta automaticamente (reativando SSH via /superadmin se necessário),
e oferece stream dedicado para `ubus listen` e captura `tcpdump` (.pcap).
"""

from __future__ import annotations

import atexit
import logging
import os
import queue
import re
import shlex
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Callable, Deque, Dict, List, Optional, Sequence, Set

from .config import SSH_STRICT_HOST_KEY, WEB_DIR
from .tplink_api import TPLinkGDPRClient

logger = logging.getLogger(__name__)

KNOWN_HOSTS_PATH = WEB_DIR / "data" / "known_hosts"
_ASKPASS_FILES: Set[str] = set()
_ASKPASS_LOCK = threading.Lock()
_KNOWN_HOSTS_LOCK = threading.Lock()

# `/usr/sbin/mobile_cli send_at_cmd` cria 2 sockets Unix em `/var/tmp/mp_clnt_<pid>{,_resp}`
# e nunca os remove ao encerrar. Este helper em BusyBox `ash` puro remove apenas sockets
# cujo PID já morreu (`! -d /proc/$pid`), preservando daemons ativos (`thermal_engine`, `mobiledog`, etc.).
MP_CLNT_CLEANUP_SH = (
    '_rm=""; _n=0; '
    'for _s in /var/tmp/mp_clnt_*; do '
    '[ -e "$_s" ] || break; '
    '_p="${_s#/var/tmp/mp_clnt_}"; _p="${_p%_resp}"; '
    'case "$_p" in ""|*[!0-9]*) continue;; esac; '
    '[ -d "/proc/$_p" ] && continue; '
    '_rm="$_rm $_s"; _n=$((_n+1)); '
    'if [ "$_n" -ge 80 ]; then rm -f $_rm; _rm=""; _n=0; fi; '
    'done; '
    '[ -n "$_rm" ] && rm -f $_rm'
)


def clear_known_host(host: str, port: int = 22) -> bool:
    """Remove entradas pinadas de `host` em `web/data/known_hosts` (útil após reboot/restart do Dropbear)."""
    if not host or not KNOWN_HOSTS_PATH.exists():
        return False
    targets = {host.strip(), f"[{host.strip()}]:{int(port)}"}
    with _KNOWN_HOSTS_LOCK:
        try:
            lines = KNOWN_HOSTS_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
            kept: List[str] = []
            removed = False
            for line in lines:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    kept.append(line)
                    continue
                first_col = stripped.split(None, 1)[0]
                hosts_in_line = {h.strip() for h in first_col.split(",") if h.strip()}
                if hosts_in_line & targets:
                    removed = True
                    continue
                kept.append(line)
            if removed:
                KNOWN_HOSTS_PATH.write_text(("\n".join(kept) + "\n") if kept else "", encoding="utf-8")
            return removed
        except OSError as exc:
            logger.debug("Não foi possível limpar known_hosts para %s: %s", host, exc)
            return False


def _cleanup_all_askpass() -> None:
    with _ASKPASS_LOCK:
        for p in list(_ASKPASS_FILES):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass
        _ASKPASS_FILES.clear()


atexit.register(_cleanup_all_askpass)


class SSHError(RuntimeError):
    pass


def _create_askpass_file(password: str) -> str:
    if os.name == "nt":
        fd, path = tempfile.mkstemp(prefix="nx620v_ap_", suffix=".cmd")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\r\n") as f:
            esc = (
                password.replace("^", "^^")
                .replace("&", "^&")
                .replace("|", "^|")
                .replace("<", "^<")
                .replace(">", "^>")
                .replace("%", "%%")
            )
            f.write("@echo off\nchcp 65001 >nul\necho " + esc + "\n")
    else:
        fd, path = tempfile.mkstemp(prefix="nx620v_ap_", suffix=".sh")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\nprintf '%s\\n' " + shlex.quote(password) + "\n")
        os.chmod(path, 0o700)
    with _ASKPASS_LOCK:
        _ASKPASS_FILES.add(path)
    return path


def _remove_askpass_file(path: Optional[str]) -> None:
    if not path:
        return
    with _ASKPASS_LOCK:
        _ASKPASS_FILES.discard(path)
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _ssh_cmd(host: str, user: str, port: int) -> List[str]:
    if SSH_STRICT_HOST_KEY:
        KNOWN_HOSTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        if not KNOWN_HOSTS_PATH.exists():
            KNOWN_HOSTS_PATH.touch()
        host_key_opts = [
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            f"UserKnownHostsFile={KNOWN_HOSTS_PATH}",
        ]
    else:
        null_dev = "NUL" if os.name == "nt" else "/dev/null"
        host_key_opts = [
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            f"UserKnownHostsFile={null_dev}",
        ]
    return [
        "ssh",
        "-4",
        "-T",
        "-p",
        str(port),
        *host_key_opts,
        "-o",
        "ConnectTimeout=5",
        "-o",
        "ServerAliveInterval=5",
        "-o",
        "ServerAliveCountMax=2",
        "-o",
        "PubkeyAuthentication=no",
        f"{user}@{host}",
    ]


def _drain_stderr(proc: subprocess.Popen, buf: Deque[str]) -> None:
    if proc.stderr is None:
        return
    try:
        for raw in proc.stderr:
            line = raw.decode("utf-8", errors="replace").strip()
            if line:
                buf.append(line)
    except Exception:
        pass


def _is_hostkey_error(err_text: str) -> bool:
    low = (err_text or "").lower()
    return (
        "host key verification failed" in low
        or "remote host identification has changed" in low
    )


def _format_ssh_error(prefix: str, err: str) -> str:
    msg = f"{prefix}: {err}" if err else prefix
    if _is_hostkey_error(err):
        msg += (
            f" (Dica: o Dropbear do NX620v regenera chave SSH efêmera em RAM a cada reboot/reinício. "
            f"Defina NX620V_SSH_STRICT_HOST_KEY=0 no .env ou apague {KNOWN_HOSTS_PATH}.)"
        )
    return msg


def _is_auth_error(err_text: str) -> bool:
    low = (err_text or "").lower()
    return any(
        tok in low
        for tok in (
            "permission denied",
            "authentication failed",
            "host key verification failed",
            "remote host identification has changed",
        )
    )


class PersistentSSHBridge:
    """Mantém um shell SSH aberto para execução sub-100ms de comandos shell e AT."""

    def __init__(
        self,
        host: str = "192.168.1.1",
        user: str = "admin",
        password: str = "",
        port: int = 22,
        api: Optional[TPLinkGDPRClient] = None,
    ):
        self.host = host
        self.user = user
        self.password = password
        self.port = port
        self.api = api
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._stderr_thread: Optional[threading.Thread] = None
        self._stderr_buf: Deque[str] = deque(maxlen=64)
        self._line_queue: "queue.Queue[Optional[str]]" = queue.Queue()
        self._askpass_path: Optional[str] = None
        self.connected = False
        self.last_error = ""
        self._last_force_restart_ts: float = 0.0

    def configure(self, host: str, password: str, user: str = "admin", port: int = 22) -> None:
        with self._lock:
            self.close()
            self.host = host
            self.password = password
            self.user = user
            self.port = port

    def get_credentials(self) -> tuple[str, str, str, int]:
        with self._lock:
            return self.host, self.user, self.password, self.port

    def close(self) -> None:
        with self._lock:
            self.connected = False
            proc = self._proc
            self._proc = None
            if proc is not None:
                try:
                    if proc.stdin:
                        proc.stdin.close()
                except Exception:
                    pass
                try:
                    proc.terminate()
                    proc.wait(timeout=1.5)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=1.0)
                    except Exception:
                        pass
                for stream in (proc.stdout, proc.stderr):
                    if stream:
                        try:
                            stream.close()
                        except Exception:
                            pass
            _remove_askpass_file(self._askpass_path)
            self._askpass_path = None

    def _stdout_reader(self, proc: subprocess.Popen, q: "queue.Queue[Optional[str]]") -> None:
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                q.put(raw.decode("utf-8", errors="replace"))
        except Exception:
            pass
        finally:
            q.put(None)

    def _stderr_summary(self) -> str:
        return " | ".join(list(self._stderr_buf)[-6:]).strip()

    def _spawn(self) -> None:
        self.close()
        self._askpass_path = _create_askpass_file(self.password)
        env = os.environ.copy()
        env["SSH_ASKPASS"] = self._askpass_path
        env["SSH_ASKPASS_REQUIRE"] = "force"
        env["DISPLAY"] = "none"
        self._line_queue = queue.Queue()
        self._stderr_buf = deque(maxlen=64)
        proc = subprocess.Popen(
            _ssh_cmd(self.host, self.user, self.port),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            bufsize=0,
        )
        self._proc = proc
        self._reader_thread = threading.Thread(target=self._stdout_reader, args=(proc, self._line_queue), daemon=True)
        self._stderr_thread = threading.Thread(target=_drain_stderr, args=(proc, self._stderr_buf), daemon=True)
        self._reader_thread.start()
        self._stderr_thread.start()

        # Sincroniza prompt inicial com marcador único e limpa sockets órfãos de mobile_cli
        marker = f"__INIT_{uuid.uuid4().hex[:8]}__"
        assert proc.stdin is not None
        try:
            proc.stdin.write(f"{MP_CLNT_CLEANUP_SH}\necho {marker}\n".encode("utf-8"))
            proc.stdin.flush()
        except Exception as exc:
            err = self._stderr_summary() or str(exc)
            self.close()
            raise SSHError(f"Falha ao iniciar shell SSH: {err}") from exc

        deadline = time.time() + 10.0
        while time.time() < deadline:
            try:
                line = self._line_queue.get(timeout=0.5)
            except queue.Empty:
                if proc.poll() is not None:
                    time.sleep(0.05)
                    err = self._stderr_summary()
                    self.close()
                    raise SSHError(_format_ssh_error("SSH encerrou na conexão", err))
                continue
            if line is None:
                time.sleep(0.05)
                err = self._stderr_summary()
                self.close()
                raise SSHError(_format_ssh_error("SSH fechou", err))
            if marker in line:
                self.connected = True
                self.last_error = ""
                return
        err = self._stderr_summary()
        self.close()
        raise SSHError(f"Timeout aguardando shell SSH{': ' + err if err else ''}")

    def ensure_connected(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self.connected:
                return
            try:
                self._spawn()
            except SSHError as exc:
                self.last_error = str(exc)
                # Não reiniciar Dropbear em loop se a senha ou host key estiver incorreta
                if _is_auth_error(self.last_error):
                    raise SSHError(self.last_error) from exc
                if self.api is not None:
                    try:
                        # Primeiro apenas ativa SSH se estiver desativado (pós-reboot) sem derrubar Dropbear
                        self.api.ensure_ssh_enabled(lifetime=7200, force_restart=False)
                        time.sleep(0.6)
                        try:
                            self._spawn()
                            return
                        except SSHError as exc_mid:
                            if _is_auth_error(str(exc_mid)):
                                self.last_error = str(exc_mid)
                                raise
                            # Fallback: reinicia Dropbear somente se continuar recusando (com cooldown de 60s para evitar escritas repetidas em flash)
                            now_ts = time.time()
                            if (now_ts - self._last_force_restart_ts) < 60.0:
                                self.last_error = str(exc_mid)
                                raise
                            self._last_force_restart_ts = now_ts
                            if SSH_STRICT_HOST_KEY:
                                clear_known_host(self.host, self.port)
                            self.api.ensure_ssh_enabled(lifetime=7200, force_restart=True)
                            time.sleep(0.9)
                            self._spawn()
                            return
                    except Exception as exc2:
                        self.last_error = f"{exc} | auto-enable SSH: {exc2}"
                raise SSHError(self.last_error) from exc

    def run_shell(self, command: str, timeout: float = 20.0, retry: bool = False) -> str:
        """Executa comando na sessão SSH persistente.
        `retry=False` por padrão para nunca reexecutar comandos não-idempotentes após queda/timeout.
        """
        with self._lock:
            self.ensure_connected()
            assert self._proc is not None and self._proc.stdin is not None
            token = uuid.uuid4().hex[:10]
            start_m = f"__S_{token}__"
            end_m = f"__E_{token}__"
            payload = f"echo {start_m}\n{command}\necho {end_m}\n"
            try:
                self._proc.stdin.write(payload.encode("utf-8"))
                self._proc.stdin.flush()
            except Exception as exc:
                self.close()
                # Se falhou antes de enviar o comando, só tenta reconectar se retry=True
                if retry:
                    return self.run_shell(command, timeout=timeout, retry=False)
                raise SSHError(f"Falha ao escrever no SSH: {exc}") from exc

            lines: List[str] = []
            capturing = False
            deadline = time.time() + timeout
            while time.time() < deadline:
                rem = max(0.1, min(0.5, deadline - time.time()))
                try:
                    ln = self._line_queue.get(timeout=rem)
                except queue.Empty:
                    if self._proc.poll() is not None:
                        self.close()
                        if retry and not capturing:
                            return self.run_shell(command, timeout=timeout, retry=False)
                        raise SSHError("Sessão SSH caiu durante execução")
                    continue
                if ln is None:
                    self.close()
                    if retry and not capturing:
                        return self.run_shell(command, timeout=timeout, retry=False)
                    raise SSHError("Stream SSH encerrado")
                if start_m in ln:
                    capturing = True
                    continue
                if end_m in ln:
                    return "".join(lines)
                if capturing:
                    lines.append(ln)

            self.close()
            raise SSHError(f"Timeout ({timeout}s) executando comando SSH")

    @staticmethod
    def clean_at(chunk: str) -> str:
        out = []
        for raw in chunk.replace("\r", "").splitlines():
            s = raw.strip()
            if not s or s == "stop log print." or s == "AT response:":
                continue
            out.append(s)
        return "\n".join(out)

    @staticmethod
    def _validate_at_cmd(cmd: str) -> str:
        clean = (cmd or "").strip()
        if not clean:
            raise ValueError("Comando AT vazio.")
        if any(c in clean for c in ("\r", "\n", "\x00")):
            raise ValueError("Comando AT não pode conter quebras de linha ou byte nulo.")
        return clean

    def at_batch(
        self,
        commands: Sequence[str],
        sleep_after: Optional[Dict[int, float]] = None,
        timeout: float = 25.0,
        retry: bool = False,
    ) -> List[str]:
        parts: List[str] = []
        for idx, raw_cmd in enumerate(commands):
            cmd = self._validate_at_cmd(raw_cmd)
            q = "'" + cmd.replace("'", "'\"'\"'") + "'"
            # Usa mobile_cli send_at_cmd em vez de mipc_wan_cli --at_cmd (mipc_wan_cli abre/fecha ttyCMIPC6 e derruba 5G!)
            parts.append(f'echo "__ATB_{idx}__"; /usr/sbin/mobile_cli send_at_cmd {q}; echo "__ATE_{idx}__"')
            if sleep_after and idx in sleep_after:
                parts.append(f"sleep {float(sleep_after[idx]):.2f}")
        parts.append(MP_CLNT_CLEANUP_SH)
        raw = self.run_shell("\n".join(parts), timeout=timeout, retry=retry)
        results: List[str] = []
        for idx in range(len(commands)):
            m = re.search(rf"__ATB_{idx}__(.*?)__ATE_{idx}__", raw, re.S)
            results.append(self.clean_at(m.group(1)) if m else "")
        return results

    def at(self, command: str, timeout: float = 12.0, retry: bool = False) -> str:
        return self.at_batch([command], timeout=timeout, retry=retry)[0]

    def capture_pcap(
        self,
        interface: str = "ccmni2",
        duration_sec: int = 10,
        bpf_filter: str = "",
        max_packets: int = 5000,
    ) -> bytes:
        """Captura pacotes via tcpdump no roteador por N segundos e retorna bytes .pcap."""
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", interface or ""):
            raise ValueError("Interface inválida")
        duration_sec = max(1, min(60, int(duration_sec)))
        max_packets = max(10, min(50000, int(max_packets)))
        raw_filter = (bpf_filter or "").strip()
        if raw_filter and not re.fullmatch(r"[a-zA-Z0-9 .:()/=<>!_-]{1,200}", raw_filter):
            raise ValueError("Filtro BPF contém caracteres inválidos.")
        quoted_filter = f" {shlex.quote(raw_filter)}" if raw_filter else ""
        host, user, password, port = self.get_credentials()
        askpass = _create_askpass_file(password)
        try:
            env = os.environ.copy()
            env["SSH_ASKPASS"] = askpass
            env["SSH_ASKPASS_REQUIRE"] = "force"
            env["DISPLAY"] = "none"
            tmp_f = f"/tmp/nx_cap_{uuid.uuid4().hex[:6]}.pcap"
            # Passa filtro BPF como argumento único entre aspas simples (shlex.quote) para bloquear redirecionamento/injeção!
            script = (
                f"/usr/sbin/tcpdump -i {shlex.quote(interface)} -c {max_packets} -s 0 -w {tmp_f}{quoted_filter} >/dev/null 2>&1 &\n"
                f"TPID=$!\n"
                f"sleep {duration_sec}\n"
                f"kill -INT $TPID 2>/dev/null; sleep 0.4; kill -9 $TPID 2>/dev/null\n"
                f"echo __PCAP_HEX_START__\n"
                f"hexdump -ve '1/1 \"%.2x\"' {tmp_f} 2>/dev/null\n"
                f"echo __PCAP_HEX_END__\n"
                f"rm -f {tmp_f}\n"
                f"exit\n"
            )
            proc = subprocess.run(
                _ssh_cmd(host, user, port),
                input=script.encode("utf-8"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                timeout=duration_sec + 25,
            )
            out = proc.stdout.decode("latin1", errors="ignore")
            m = re.search(r"__PCAP_HEX_START__\s*([0-9a-fA-F\s]+)\s*__PCAP_HEX_END__", out)
            if not m:
                err_txt = proc.stderr.decode("utf-8", errors="replace").strip()
                raise SSHError(f"Nenhum pacote capturado ou tcpdump falhou.{(' ' + err_txt) if err_txt else ''}")
            return bytes.fromhex(re.sub(r"\s+", "", m.group(1)))
        finally:
            _remove_askpass_file(askpass)


class UbusListenerThread:
    """Mantém um processo SSH dedicado rodando `ubus listen` para eventos push em tempo real."""

    TOPICS = [
        "ril.unsol.nw.signal",
        "ril.unsol.nw.ltethroughput",
        "ril.unsol.nw.nrthroughput",
        "ril.unsol.nw.data",
        "ril.unsol.nw.voice",
        "ril.unsol.nw.nitz",
        "ril.unsol.sms.pdu",
        "ril.unsol.sms.ussd",
    ]

    def __init__(self, bridge: PersistentSSHBridge, on_event: Callable[[str, str], None]):
        self.bridge = bridge
        self.on_event = on_event
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._proc_lock = threading.Lock()
        self.running = False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    PID_FILE = "/tmp/nx620v_ubus_listen.pid"

    def _cleanup_remote_listeners(self) -> None:
        """Encerra apenas instâncias antigas de `ubus listen ril.unsol.nw.signal` da suíte (NUNCA `ubus call`)."""
        if not self.bridge.connected:
            return
        try:
            self.bridge.run_shell(
                'for p in $(pidof ubus 2>/dev/null); do '
                'if tr "\\0" " " < /proc/$p/cmdline 2>/dev/null | grep -q "ubus listen ril.unsol.nw.signal"; then '
                'kill "$p" 2>/dev/null || true; fi; done; '
                f'rm -f {self.PID_FILE} 2>/dev/null || true',
                timeout=6.0,
            )
        except Exception:
            pass

    def stop(self) -> None:
        self._stop.set()
        with self._proc_lock:
            proc = self._proc
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._cleanup_remote_listeners()
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.5)

    def restart(self) -> None:
        """Reinicia apenas o listener da própria suíte (NUNCA usa `killall ubus`)."""
        self.stop()
        self.start()

    def _run(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            # Aguarda a ponte SSH principal estar conectada para não disputar handshake/rate-limit no boot
            if not self.bridge.connected:
                self._stop.wait(2.5)
                continue
            askpass = None
            stderr_buf: Deque[str] = deque(maxlen=32)
            proc: Optional[subprocess.Popen] = None
            try:
                host, user, password, port = self.bridge.get_credentials()
                askpass = _create_askpass_file(password)
                env = os.environ.copy()
                env["SSH_ASKPASS"] = askpass
                env["SSH_ASKPASS_REQUIRE"] = "force"
                env["DISPLAY"] = "none"
                proc = subprocess.Popen(
                    _ssh_cmd(host, user, port),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=env,
                    bufsize=0,
                )
                with self._proc_lock:
                    self._proc = proc
                threading.Thread(target=_drain_stderr, args=(proc, stderr_buf), daemon=True).start()
                assert proc.stdin is not None and proc.stdout is not None
                topics_str = " ".join(self.TOPICS)
                marker = f"__UBUS_READY_{uuid.uuid4().hex[:6]}__"
                # NUNCA usar `killall ubus` (mata chamadas ubus call modem_pdn do firmware e derruba o 5G!).
                # Limpa apenas listeners órfãos da própria suíte verificando /proc/$p/cmdline antes de iniciar novo `exec ubus listen`.
                cleanup_cmd = (
                    'for p in $(pidof ubus 2>/dev/null); do '
                    'if tr "\\0" " " < /proc/$p/cmdline 2>/dev/null | grep -q "ubus listen ril.unsol.nw.signal"; then '
                    'kill "$p" 2>/dev/null || true; fi; done; '
                    f'echo $$ > {self.PID_FILE}; '
                )
                proc.stdin.write(f"{cleanup_cmd}echo {marker}; exec ubus listen {topics_str}\n".encode("utf-8"))
                proc.stdin.flush()

                json_buf = ""
                brace_depth = 0
                for raw in proc.stdout:
                    if self._stop.is_set():
                        break
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    if marker in line:
                        self.running = True
                        backoff = 2.0
                        continue
                    # Acumula JSON de linha única ou multilinha
                    if not json_buf and not line.startswith("{"):
                        continue
                    json_buf = f"{json_buf} {line}".strip() if json_buf else line
                    brace_depth += line.count("{") - line.count("}")
                    if brace_depth <= 0:
                        complete = json_buf
                        json_buf = ""
                        brace_depth = 0
                        m = re.match(r'^\{\s*"([^"]+)"\s*:\s*(.*)\}$', complete, re.S)
                        topic = m.group(1) if m else "ubus"
                        try:
                            self.on_event(topic, complete)
                        except Exception as exc:
                            logger.debug("Erro no callback on_event ubus: %s", exc)
                    elif len(json_buf) > 32768:
                        json_buf = ""
                        brace_depth = 0
            except Exception as exc:
                logger.debug("UbusListenerThread reconectando após erro: %s", exc)
            finally:
                self.running = False
                with self._proc_lock:
                    cur = self._proc
                    self._proc = None
                if cur:
                    try:
                        cur.kill()
                        cur.wait(timeout=1.0)
                    except Exception:
                        pass
                    for stream in (cur.stdin, cur.stdout, cur.stderr):
                        if stream:
                            try:
                                stream.close()
                            except Exception:
                                pass
                _remove_askpass_file(askpass)
            if not self._stop.is_set():
                self._stop.wait(backoff)
                backoff = min(20.0, backoff * 1.6)
