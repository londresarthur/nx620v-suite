"""
Speedtest LAN (PC <-> TP-Link NX620v) sobre Wi-Fi / Ethernet 100% em RAM.

Arquitetura:
  - Envia o daemon estático ARM64 `nx_speedd` (~51 KB, fonte aberto em tools/nx_speedd/nx_speedd.c)
    para `/var/tmp/nx_speedd` na RAM do roteador (com verificação SHA-256 local + cache MD5 remoto).
  - Vincula `nx_speedd` exclusivamente ao IP da LAN do roteador (`bind_ip`, nunca exposto na WAN)
    com auto-encerramento por inatividade e encerramento imediato ao final do teste.
  - Executa Ping LAN (TCP RTT) + Download (NX -> PC) e/ou Upload (PC -> NX) em múltiplos fluxos
    TCP paralelos direto em Python (multiplataforma: Windows, Linux, macOS), correlacionando
    Mbps reais com TX/RX PER, Bytes/MPDU, MCS/RSSI (`stainfo`) e CPU% do roteador.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import os
import re
import socket
import statistics
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SPEEDD_BIN_PATH = Path(__file__).resolve().parent / "bin" / "nx_speedd"
SPEEDD_SHA256 = "6d7fb53fe79cefc7bf17c5d4907d92bbb0c2f3f4f7e67564093105c53dc2b1c1"
REMOTE_SPEEDD_PATH = "/var/tmp/nx_speedd"
REMOTE_SPEEDD_LOG = "/var/tmp/nx_speedd.log"
DEFAULT_SPEEDD_PORT = 5201

_SPEEDTEST_LOCK = threading.Lock()
_UL_PAYLOAD = os.urandom(262144)


def verify_local_speedd() -> bytes:
    """Lê e valida a integridade SHA-256 do binário ARM64 `nx_speedd` empacotado na suíte."""
    if not SPEEDD_BIN_PATH.is_file():
        raise RuntimeError(f"Binário nx_speedd não encontrado em {SPEEDD_BIN_PATH}.")
    data = SPEEDD_BIN_PATH.read_bytes()
    digest = hashlib.sha256(data).hexdigest().lower()
    if digest != SPEEDD_SHA256:
        raise RuntimeError(
            f"SHA-256 inválido para nx_speedd (esperado {SPEEDD_SHA256[:12]}..., obtido {digest[:12]}...)."
        )
    return data


def deploy_speedd(run_shell_fn: Callable[[str, float], str]) -> Dict[str, Any]:
    """Envia `nx_speedd` para `/var/tmp/nx_speedd` (RAM) apenas se o MD5 remoto ainda não bater."""
    data = verify_local_speedd()
    local_md5 = hashlib.md5(data).hexdigest().lower()
    cur_md5 = run_shell_fn(
        f"md5sum {REMOTE_SPEEDD_PATH} 2>/dev/null | awk '{{print $1}}'", 8.0
    ).strip().lower()
    uploaded = False
    if cur_md5 != local_md5:
        run_shell_fn(f"killall nx_speedd 2>/dev/null || true; rm -f {REMOTE_SPEEDD_PATH}", 8.0)
        step = 1024
        batch_lines: List[str] = []
        for i in range(0, len(data), step):
            hx = "".join(f"\\x{b:02x}" for b in data[i : i + step])
            batch_lines.append(f'echo -ne "{hx}" >> {REMOTE_SPEEDD_PATH}')
            if len(batch_lines) >= 6:
                run_shell_fn("; ".join(batch_lines), 15.0)
                batch_lines.clear()
        if batch_lines:
            run_shell_fn("; ".join(batch_lines), 15.0)
        rem_md5 = run_shell_fn(
            f"md5sum {REMOTE_SPEEDD_PATH} 2>/dev/null | awk '{{print $1}}'", 8.0
        ).strip().lower()
        if rem_md5 != local_md5:
            raise RuntimeError(f"Falha na verificação MD5 após upload do nx_speedd (local={local_md5[:10]}, remoto={rem_md5[:10]}).")
        uploaded = True
    run_shell_fn(f"chmod +x {REMOTE_SPEEDD_PATH}", 6.0)
    return {"uploaded": uploaded, "bytes": len(data), "md5": local_md5}


def start_speedd(
    run_shell_fn: Callable[[str, float], str],
    bind_ip: str,
    port: int = DEFAULT_SPEEDD_PORT,
    idle_secs: int = 90,
) -> str:
    """Inicia `/var/tmp/nx_speedd` vinculado exclusivamente ao IP da LAN (`bind_ip`)."""
    safe_ip = (bind_ip or "").strip()
    try:
        socket.inet_aton(safe_ip)
    except OSError as exc:
        raise ValueError(f"IP LAN inválido para bind do nx_speedd: '{bind_ip}'") from exc
    p = max(1024, min(65535, int(port)))
    idle = max(30, min(600, int(idle_secs)))
    out = run_shell_fn(
        f"killall nx_speedd 2>/dev/null || true; (usleep 200000 2>/dev/null || sleep 1); "
        f"({REMOTE_SPEEDD_PATH} {p} {safe_ip} {idle} </dev/null >{REMOTE_SPEEDD_LOG} 2>&1 &); "
        f"(usleep 400000 2>/dev/null || sleep 1); cat {REMOTE_SPEEDD_LOG} 2>/dev/null || true",
        10.0,
    )
    return out.strip()


def stop_speedd(run_shell_fn: Callable[[str, float], str]) -> None:
    """Encerra qualquer instância do `nx_speedd` em execução no roteador."""
    try:
        run_shell_fn("killall nx_speedd 2>/dev/null || true", 6.0)
    except Exception:
        pass


def measure_lan_ping(host: str, port: int = DEFAULT_SPEEDD_PORT, count: int = 5) -> Dict[str, Any]:
    """Mede latência TCP/HTTP LAN contra `GET /ping` do `nx_speedd`."""
    samples: List[float] = []
    for _ in range(max(1, min(10, int(count)))):
        t0 = time.perf_counter()
        s = socket.create_connection((host, port), timeout=4.0)
        try:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.settimeout(4.0)
            s.sendall(b"GET /ping HTTP/1.1\r\nHost: lan\r\nConnection: close\r\n\r\n")
            resp = s.recv(256)
            if b"pong" in resp:
                samples.append(round((time.perf_counter() - t0) * 1000.0, 2))
        finally:
            s.close()
    if not samples:
        raise RuntimeError(f"nx_speedd não respondeu em {host}:{port} (/ping).")
    return {
        "min_ms": round(min(samples), 2),
        "median_ms": round(statistics.median(samples), 2),
        "max_ms": round(max(samples), 2),
        "samples_ms": samples,
    }


def _dl_worker(host: str, port: int, secs: int) -> Tuple[int, str]:
    total = 0
    s: Optional[socket.socket] = None
    try:
        s = socket.create_connection((host, port), timeout=8.0)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
        except OSError:
            pass
        s.settimeout(max(8.0, float(secs) + 5.0))
        s.sendall(f"DL {secs}\n".encode("ascii"))
        buf = bytearray(262144)
        mv = memoryview(buf)
        while True:
            n = s.recv_into(mv)
            if n <= 0:
                break
            total += n
        return total, ""
    except Exception as exc:
        return total, str(exc)
    finally:
        if s is not None:
            try:
                s.close()
            except OSError:
                pass


def _ul_worker(host: str, port: int, secs: int) -> Tuple[int, str]:
    sent = 0
    s: Optional[socket.socket] = None
    try:
        s = socket.create_connection((host, port), timeout=8.0)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024 * 1024)
        except OSError:
            pass
        s.settimeout(max(8.0, float(secs) + 5.0))
        s.sendall(b"UL\n")
        deadline = time.perf_counter() + float(secs)
        while time.perf_counter() < deadline:
            s.sendall(_UL_PAYLOAD)
            sent += len(_UL_PAYLOAD)
        s.shutdown(socket.SHUT_WR)
        resp = s.recv(128).decode("ascii", "ignore").strip()
        m = re.search(r"OK\s+(\d+)", resp)
        return (int(m.group(1)) if m else sent), ""
    except Exception as exc:
        return sent, str(exc)
    finally:
        if s is not None:
            try:
                s.close()
            except OSError:
                pass


def run_tcp_burst(
    host: str,
    port: int,
    direction: str,
    secs: int = 5,
    streams: int = 4,
    on_midpoint: Optional[Callable[[], Any]] = None,
    on_sample: Optional[Callable[[], Any]] = None,
    sample_interval: float = 1.5,
) -> Dict[str, Any]:
    """Executa rajada TCP paralela (`dl` ou `ul`) com amostragem periódica opcional ou callback no ponto médio."""
    d_secs = max(1, min(15, int(secs)))
    n_streams = max(1, min(8, int(streams)))
    worker = _dl_worker if direction == "dl" else _ul_worker

    t0 = time.perf_counter()
    mid_val: Any = None
    samples: List[Any] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=n_streams) as ex:
        futs = [ex.submit(worker, host, port, d_secs) for _ in range(n_streams)]
        if on_sample is not None:
            interval = max(0.6, float(sample_interval))
            deadline = t0 + max(0.8, d_secs - 0.3)
            time.sleep(min(interval, max(0.5, d_secs / 3.0)))
            while time.perf_counter() < deadline:
                if all(f.done() for f in futs):
                    break
                try:
                    s_val = on_sample()
                    if s_val is not None:
                        samples.append(s_val)
                except Exception:
                    pass
                rem = deadline - time.perf_counter()
                if rem <= 0.2:
                    break
                time.sleep(min(interval, rem))
            if samples:
                mid_val = samples[len(samples) // 2]
        elif on_midpoint is not None:
            time.sleep(max(0.5, d_secs / 2.0))
            try:
                mid_val = on_midpoint()
            except Exception:
                mid_val = None
        results = [f.result() for f in futs]

    elapsed = max(0.01, time.perf_counter() - t0)
    total_bytes = sum(r[0] for r in results)
    errs = [r[1] for r in results if r[1]]
    return {
        "direction": direction,
        "streams": n_streams,
        "duration_req_sec": d_secs,
        "elapsed_sec": round(elapsed, 2),
        "bytes": total_bytes,
        "mbps": round(total_bytes * 8.0 / (elapsed * 1_000_000.0), 1),
        "errors": errs[:4],
        "midpoint": mid_val,
        "samples": samples,
    }


def _parse_stat_counters(raw: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for ln in (raw or "").splitlines():
        if "CurrentTemperature" in ln:
            m = re.search(r"=\s*(-?\d+)", ln)
            if m:
                out["temp_c"] = int(m.group(1))
        elif "Tx success" in ln:
            m = re.search(r"=\s*(\d+)", ln)
            if m:
                out["tx_success"] = int(m.group(1))
        elif "Tx fail count" in ln:
            m = re.search(r"=\s*(\d+)(?:.*?PER=([0-9.]+)%)?", ln)
            if m:
                out["tx_fail"] = int(m.group(1))
                if m.group(2) is not None:
                    out["tx_per_pct"] = float(m.group(2))
        elif "Rx success" in ln:
            m = re.search(r"=\s*(\d+)", ln)
            if m:
                out["rx_success"] = int(m.group(1))
        elif "Rx with CRC" in ln:
            m = re.search(r"=\s*(\d+)(?:.*?PER=([0-9.]+)%)?", ln)
            if m:
                out["rx_crc"] = int(m.group(1))
                if m.group(2) is not None:
                    out["rx_per_pct"] = float(m.group(2))
    return out


def _parse_cpu_line(raw: str) -> List[int]:
    for ln in (raw or "").splitlines():
        parts = ln.split()
        if parts and parts[0] == "cpu":
            return [int(x) for x in parts[1:8] if x.isdigit()]
    return []


def _calc_cpu_pct(pre: List[int], post: List[int]) -> Optional[float]:
    if len(pre) < 4 or len(post) < 4:
        return None
    dt = sum(post) - sum(pre)
    di = post[3] - pre[3]
    return round(100.0 * (dt - di) / dt, 1) if dt > 0 else None


def _parse_stainfo_lines(raw: str) -> List[Dict[str, Any]]:
    clients: List[Dict[str, Any]] = []
    pat = re.compile(
        r"([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})\s+\S+\s+(\d+)\s+(\d+)\s+\d+\s+\d+\s+\d+\s+\d+\s+"
        r"(-?\d+/-?\d+(?:/-?\d+)*)\s+(\S+)\s+(\d+M/\d+M)\s*(\S+)\s+(\S+)\s+\S+\s+\d+\s+(\d+/\d+)"
    )
    for ln in (raw or "").splitlines():
        m = pat.search(ln)
        if not m:
            continue
        bw_tx, bw_rx = m.group(6).split("/", 1)
        mcs = m.group(7).split("/", 1)
        rates = m.group(9).split("/", 1)
        clients.append({
            "mac": m.group(1).lower(),
            "rssi_chains": m.group(4),
            "phy_mode": m.group(5),
            "tx_bw": bw_tx,
            "rx_bw": bw_rx,
            "tx_mcs": mcs[0],
            "rx_mcs": mcs[1] if len(mcs) > 1 else "",
            "tx_phy_mbps": int(rates[0]) if rates[0].isdigit() else None,
            "rx_phy_mbps": int(rates[1]) if len(rates) > 1 and rates[1].isdigit() else None,
        })
    return clients


def _sample_stat_and_cpu(run_shell_fn: Callable[[str, float], str], iface: str) -> Tuple[Dict[str, Any], List[int]]:
    raw = run_shell_fn(f"head -n 1 /proc/stat 2>/dev/null; echo __NXST__; /usr/sbin/iwpriv {iface} stat 2>&1", 8.0)
    parts = raw.split("__NXST__", 1)
    cpu = _parse_cpu_line(parts[0])
    st = _parse_stat_counters(parts[1] if len(parts) > 1 else "")
    return st, cpu


def _sample_stainfo(run_shell_fn: Callable[[str, float], str], iface: str) -> str:
    mark = f"NXSPD_{uuid.uuid4().hex[:6]}"
    raw = run_shell_fn(
        f'echo "{mark}" > /dev/kmsg 2>/dev/null || true; '
        f"/usr/sbin/iwpriv {iface} show stainfo >/dev/null 2>&1; sleep 0.20; dmesg | tail -n 140",
        10.0,
    )
    return raw.rsplit(mark, 1)[-1].strip() if mark in raw else raw.strip()


def run_lan_speedtest(
    host: str,
    run_shell_fn: Callable[[str, float], str],
    duration_secs: int = 5,
    streams: int = 4,
    mode: str = "both",
    iface: str = "rai0",
    port: int = DEFAULT_SPEEDD_PORT,
) -> Dict[str, Any]:
    """Executa Speedtest LAN completo (PC <-> NX620v) com métricas RF/CPU correlacionadas."""
    clean_mode = (mode or "both").strip().lower()
    if clean_mode not in ("both", "dl", "ul"):
        raise ValueError("Modo inválido: use 'both', 'dl' ou 'ul'.")
    if iface not in ("rai0", "ra0"):
        raise ValueError("Interface inválida: use 'rai0' (5 GHz) ou 'ra0' (2.4 GHz).")
    secs = max(2, min(15, int(duration_secs or 5)))
    n_streams = max(1, min(8, int(streams or 4)))

    with _SPEEDTEST_LOCK:
        deploy_info = deploy_speedd(run_shell_fn)
        start_log = start_speedd(run_shell_fn, bind_ip=host, port=port, idle_secs=max(60, secs * 4 + 30))
        try:
            ping = measure_lan_ping(host, port=port, count=5)
            dl_block: Optional[Dict[str, Any]] = None
            ul_block: Optional[Dict[str, Any]] = None
            sta_clients: List[Dict[str, Any]] = []

            if clean_mode in ("both", "dl"):
                st_pre, cpu_pre = _sample_stat_and_cpu(run_shell_fn, iface)
                burst = run_tcp_burst(
                    host, port, "dl", secs=secs, streams=n_streams,
                    on_midpoint=lambda: _sample_stainfo(run_shell_fn, iface),
                )
                st_post, cpu_post = _sample_stat_and_cpu(run_shell_fn, iface)
                d_tx_ok = max(0, (st_post.get("tx_success") or 0) - (st_pre.get("tx_success") or 0))
                d_tx_fail = max(0, (st_post.get("tx_fail") or 0) - (st_pre.get("tx_fail") or 0))
                tx_per = round(100.0 * d_tx_fail / (d_tx_ok + d_tx_fail), 2) if (d_tx_ok + d_tx_fail) > 0 else None
                b_per_mpdu = round(burst["bytes"] / d_tx_ok, 1) if (burst["bytes"] > 0 and d_tx_ok > 0) else None
                if isinstance(burst.get("midpoint"), str):
                    sta_clients = _parse_stainfo_lines(burst["midpoint"])
                dl_block = {
                    "mbps": burst["mbps"],
                    "bytes": burst["bytes"],
                    "elapsed_sec": burst["elapsed_sec"],
                    "streams": burst["streams"],
                    "delta_tx_ok": d_tx_ok,
                    "delta_tx_fail": d_tx_fail,
                    "delta_tx_per_pct": tx_per,
                    "bytes_per_mpdu": b_per_mpdu,
                    "cpu_busy_pct": _calc_cpu_pct(cpu_pre, cpu_post),
                    "temp_c": st_post.get("temp_c"),
                    "errors": burst["errors"],
                }

            if clean_mode in ("both", "ul"):
                st_pre, cpu_pre = _sample_stat_and_cpu(run_shell_fn, iface)
                burst = run_tcp_burst(
                    host, port, "ul", secs=secs, streams=n_streams,
                    on_midpoint=(None if sta_clients else (lambda: _sample_stainfo(run_shell_fn, iface))),
                )
                st_post, cpu_post = _sample_stat_and_cpu(run_shell_fn, iface)
                d_rx_ok = max(0, (st_post.get("rx_success") or 0) - (st_pre.get("rx_success") or 0))
                d_rx_crc = max(0, (st_post.get("rx_crc") or 0) - (st_pre.get("rx_crc") or 0))
                rx_per = round(100.0 * d_rx_crc / (d_rx_ok + d_rx_crc), 2) if (d_rx_ok + d_rx_crc) > 0 else None
                if not sta_clients and isinstance(burst.get("midpoint"), str):
                    sta_clients = _parse_stainfo_lines(burst["midpoint"])
                ul_block = {
                    "mbps": burst["mbps"],
                    "bytes": burst["bytes"],
                    "elapsed_sec": burst["elapsed_sec"],
                    "streams": burst["streams"],
                    "delta_rx_ok": d_rx_ok,
                    "delta_rx_crc": d_rx_crc,
                    "delta_rx_per_pct": rx_per,
                    "cpu_busy_pct": _calc_cpu_pct(cpu_pre, cpu_post),
                    "temp_c": st_post.get("temp_c"),
                    "errors": burst["errors"],
                }

            return {
                "host": host,
                "port": port,
                "iface": iface,
                "mode": clean_mode,
                "duration_secs": secs,
                "streams": n_streams,
                "deploy": deploy_info,
                "daemon_log": start_log,
                "ping": ping,
                "download": dl_block,
                "upload": ul_block,
                "sta_clients": sta_clients,
            }
        finally:
            stop_speedd(run_shell_fn)
