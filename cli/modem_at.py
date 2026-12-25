"""
Controlador SSH + AT (via /usr/sbin/mobile_cli send_at_cmd) para o modem Quectel RG500L-EU
(MediaTek T750) dentro do TP-Link NX620v.

Zero dependências externas: usa o cliente OpenSSH do sistema (ssh -4 -T) com
SSH_ASKPASS temporário removido automaticamente ao término de cada execução.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from rf_calc import (
    DEFAULT_EPBSEH_GSM,
    DEFAULT_EPBSEH_LTE,
    DEFAULT_EPBSEH_NR,
    DEFAULT_EPBSEH_UMTS,
    decode_epbseh_response,
    earfcn_to_info,
    encode_epbseh_words,
    nrarfcn_to_bands,
)
from tplink_api import TPLinkGDPRClient

KNOWN_HOSTS_PATH = Path(__file__).with_name("known_hosts")


RAT_CODES: Dict[str, int] = {
    "2g": 0,
    "3g": 1,
    "4g": 3,
    "4g3g": 5,
    "5g": 15,
    "5g4g": 19,
    "4g5g": 19,
    "auto": 22,
}

# RATs reportados em +ERAT (1º campo) e +ECELL (campo 0)
ACTIVE_RAT_NAMES: Dict[int, str] = {
    0: "2G (GSM)",
    1: "2G (GPRS)",
    2: "3G (WCDMA)",
    3: "2G (EDGE)",
    4: "3G (HSDPA)",
    5: "3G (HSUPA)",
    6: "3G (HSPA)",
    7: "4G (LTE)",
    8: "4G (LTE-A)",
    10: "5G NR (5GC)",
    11: "5G (NR)",
    12: "5G (NR)",
    13: "5G NSA (EN-DC)",
    255: "Sem serviço / Buscando",
}

# Preferências de RAT reportadas no 3º campo de AT+ERAT?
ERAT_PREF_NAMES: Dict[int, str] = {
    0: "2G Only",
    1: "3G Only",
    2: "3G+2G",
    3: "4G Only",
    4: "4G+2G",
    5: "4G+3G",
    6: "4G+3G+2G",
    15: "5G Only (NR)",
    16: "5G+2G",
    17: "5G+3G",
    18: "5G+3G+2G",
    19: "5G+4G (NR+LTE)",
    20: "5G+4G+2G",
    21: "5G+4G+3G (Auto 21)",
    22: "5G+4G+3G+2G (Auto)",
}

# Alias de compatibilidade
RAT_NAMES = ACTIVE_RAT_NAMES

E5GOPT_CODES: Dict[str, int] = {
    "off": 1,
    "sa": 3,
    "nsa": 5,
    "both": 7,
}

E5GOPT_NAMES: Dict[int, str] = {
    1: "5G Desativado (1)",
    3: "5G SA Only (3)",
    5: "5G NSA Only (5)",
    7: "5G SA + NSA (7)",
}


@dataclass
class CellEntry:
    is_serving: bool
    rat: int
    rat_name: str
    cell_id: str
    tac: str
    mcc: str
    mnc: str
    pci: Optional[int]
    arfcn: Optional[int]
    band_label: str
    freq_mhz: Optional[float]
    rsrp_dbm: Optional[float]
    rsrq_db: Optional[float]
    sinr_db: Optional[float]


class ModemATError(RuntimeError):
    pass


class RG500LModem:
    """Controlador AT via SSH -> /usr/sbin/mobile_cli send_at_cmd (seguro para 5G SA)."""

    def __init__(
        self,
        host: str = "192.168.1.1",
        ssh_user: str = "admin",
        ssh_password: str = "",
        ssh_port: int = 22,
        api_client: Optional[TPLinkGDPRClient] = None,
        timeout: float = 20.0,
    ):
        self.host = host
        self.ssh_user = ssh_user
        self.ssh_password = ssh_password
        self.ssh_port = ssh_port
        self.api_client = api_client
        self.timeout = timeout

    def run_shell(self, script_lines: Sequence[str], timeout: Optional[float] = None) -> str:
        """Executa linhas shell arbitrárias via SSH usando o mesmo transporte autenticado."""
        prev = self.timeout
        if timeout is not None:
            self.timeout = timeout
        try:
            return self._run_ssh_script(script_lines)
        finally:
            self.timeout = prev

    def _run_ssh_script(self, script_lines: Sequence[str], retry_stage: int = 0) -> str:
        script = "\n".join(script_lines) + "\nexit\n"
        askpass_path = None
        secret_path = None
        try:
            if os.name == "nt":
                # Grava senha em arquivo UTF-8 separado e usa wrapper .cmd chamando Python (evita bugs de charset/escaping no cmd.exe)
                sfd, secret_path = tempfile.mkstemp(prefix="nx620v_sec_", suffix=".txt")
                with os.fdopen(sfd, "w", encoding="utf-8") as sf:
                    sf.write(self.ssh_password)
                fd, askpass_path = tempfile.mkstemp(prefix="nx620v_ap_", suffix=".cmd")
                py_exe = sys.executable.replace('"', '""')
                sec_esc = secret_path.replace('"', '""')
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(
                        "@echo off\r\n"
                        f'"{py_exe}" -c "import sys; sys.stdout.write(open(sys.argv[1], encoding=\'utf-8\').read() + \'\\n\')" "{sec_esc}"\r\n'
                    )
            else:
                fd, askpass_path = tempfile.mkstemp(prefix="nx620v_ap_", suffix=".sh")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write("#!/bin/sh\nprintf '%s\\n' " + shlex.quote(self.ssh_password) + "\n")
                os.chmod(askpass_path, 0o700)

            env = os.environ.copy()
            env["SSH_ASKPASS"] = askpass_path
            env["SSH_ASKPASS_REQUIRE"] = "force"
            env["DISPLAY"] = "none"

            # Dropbear do NX620v gera chave efêmera em RAM a cada reboot/reinício; TOFU estrito é opt-in (=1).
            strict_env = os.environ.get("NX620V_SSH_STRICT_HOST_KEY", "0").strip().lower()
            strict_tofu = strict_env not in ("0", "false", "no", "off")
            if strict_tofu:
                KNOWN_HOSTS_PATH.touch(exist_ok=True)
                host_key_opts = [
                    "-o", "StrictHostKeyChecking=accept-new",
                    "-o", f"UserKnownHostsFile={KNOWN_HOSTS_PATH}",
                ]
            else:
                null_dev = "NUL" if os.name == "nt" else "/dev/null"
                host_key_opts = [
                    "-o", "StrictHostKeyChecking=no",
                    "-o", f"UserKnownHostsFile={null_dev}",
                ]

            cmd = [
                "ssh",
                "-4",
                "-T",
                "-p",
                str(self.ssh_port),
                *host_key_opts,
                "-o",
                "ConnectTimeout=6",
                "-o",
                "PubkeyAuthentication=no",
                f"{self.ssh_user}@{self.host}",
            ]
            proc = subprocess.run(
                cmd,
                input=script.encode("utf-8"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                timeout=self.timeout,
            )
            stdout = proc.stdout.decode("utf-8", errors="replace")
            stderr = proc.stderr.decode("utf-8", errors="replace")
            low_err = stderr.lower()

            # Nunca reinicia Dropbear em erro de autenticação ou host key mismatch
            is_auth_or_hostkey = (
                "permission denied" in low_err
                or "host key verification failed" in low_err
                or "remote host identification has changed" in low_err
            )
            is_conn_err = (
                "refused" in low_err
                or "banner exchange" in low_err
                or "timed out" in low_err
                or "connection reset" in low_err
            )
            if proc.returncode != 0 and not is_auth_or_hostkey and is_conn_err and self.api_client is not None:
                if retry_stage == 0:
                    # 1ª tentativa: apenas habilita SSH sem derrubar Dropbear ativo
                    self.api_client.ensure_ssh_enabled(lifetime=7200, force_restart=False)
                    time.sleep(0.5)
                    return self._run_ssh_script(script_lines, retry_stage=1)
                if retry_stage == 1:
                    # 2ª tentativa: força reinício do Dropbear
                    self.api_client.ensure_ssh_enabled(lifetime=7200, force_restart=True)
                    time.sleep(0.8)
                    return self._run_ssh_script(script_lines, retry_stage=2)

            if proc.returncode != 0 and not stdout.strip():
                err_msg = stderr.strip()
                if "host key verification failed" in low_err or "remote host identification has changed" in low_err:
                    err_msg += (
                        f" (O Dropbear do NX620v regenera chave SSH efêmera a cada reboot/reinício. "
                        f"Defina NX620V_SSH_STRICT_HOST_KEY=0 ou apague {KNOWN_HOSTS_PATH}.)"
                    )
                raise ModemATError(f"Erro SSH (rc={proc.returncode}): {err_msg}")
            return stdout
        finally:
            for p in (askpass_path, secret_path):
                if p and os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass

    @staticmethod
    def _clean_at_output(chunk: str) -> str:
        lines = []
        for raw_line in chunk.replace("\r", "").splitlines():
            s = raw_line.strip()
            if not s or s == "stop log print." or s == "AT response:":
                continue
            lines.append(s)
        return "\n".join(lines)

    def at_batch(self, commands: Sequence[str], sleep_after: Optional[Dict[int, float]] = None) -> List[str]:
        """Executa vários comandos AT numa única sessão SSH e retorna a lista de respostas limpas."""
        script: List[str] = []
        for idx, cmd in enumerate(commands):
            script.append(f'echo "___AT_BEGIN_{idx}___"')
            quoted = "'" + cmd.replace("'", "'\"'\"'") + "'"
            script.append(f"/usr/sbin/mobile_cli send_at_cmd {quoted}")
            script.append(f'echo "___AT_END_{idx}___"')
            if sleep_after and idx in sleep_after:
                script.append(f"sleep {sleep_after[idx]}")

        raw = self._run_ssh_script(script)
        results: List[str] = []
        for idx in range(len(commands)):
            m = re.search(rf"___AT_BEGIN_{idx}___(.*?)___AT_END_{idx}___", raw, re.S)
            results.append(self._clean_at_output(m.group(1)) if m else "")
        return results

    def at(self, command: str) -> str:
        return self.at_batch([command])[0]

    # --- Parsers ---

    @staticmethod
    def parse_ecell(raw: str) -> List[CellEntry]:
        """Faz parse de '+ECELL: <n>,<15 campos por célula>...' do MediaTek T750."""
        m = re.search(r"\+ECELL:\s*(.+)", raw)
        if not m:
            return []
        tokens = [t.strip() for t in m.group(1).split(",")]
        if not tokens or not tokens[0].isdigit():
            return []
        count = int(tokens[0])
        if count == 0:
            return []
        fields = tokens[1:]
        entries: List[CellEntry] = []
        stride = 15

        def _int_or_none(tok: str) -> Optional[int]:
            t = tok.strip()
            if not t:
                return None
            if t.lstrip("-").isdigit():
                return int(t)
            return None

        invalid_cids = {"", "0", "0000000", "00000000", "00FFFFFFF", "FFFFFFF", "FFFFFFFF", "FFFFFFFFF"}
        invalid_tacs = {"", "0", "FFFF", "FFFFFF", "FFFFFFF"}
        first_rat: Optional[int] = None

        for i in range(count):
            chunk = fields[i * stride : (i + 1) * stride]
            if len(chunk) < 15:
                break
            rat = _int_or_none(chunk[0])
            if rat is None:
                rat = -1
            if i == 0:
                first_rat = rat
            cid = chunk[1].strip('"')
            tac = chunk[2].strip('"')
            mcc = chunk[3].strip('"')
            mnc = chunk[4].strip('"')
            pci = _int_or_none(chunk[5])
            if pci is not None and (pci < 0 or pci == 65535):
                pci = None
            arfcn = _int_or_none(chunk[14])
            if arfcn is not None and arfcn < 0:
                arfcn = None

            cid_valid = cid.upper() not in invalid_cids
            tac_valid = tac.upper() not in invalid_tacs
            is_serving = (i == 0) or (
                first_rat is not None and rat != first_rat and cid_valid and tac_valid
            )

            rsrp_dbm: Optional[float] = None
            rsrq_db: Optional[float] = None
            sinr_db: Optional[float] = None
            band_label = "-"
            freq_mhz: Optional[float] = None

            if rat in (7, 8, 13):  # 4G LTE / EN-DC
                v6 = _int_or_none(chunk[6])
                v8 = _int_or_none(chunk[8])
                v9 = _int_or_none(chunk[9])
                v11 = _int_or_none(chunk[11])
                all_zero = (v8 == 0 and v9 == 0 and v11 == 0)

                if v8 is not None and v8 not in (255, 32767) and not all_zero:
                    cand = round(v8 / 4.0, 1)
                    if -145.0 <= cand < 0.0:
                        rsrp_dbm = cand
                if rsrp_dbm is None and v6 is not None and 0 < v6 <= 97:
                    rsrp_dbm = float(-140 + v6)

                if v9 is not None and v9 not in (255, 32767) and not all_zero:
                    cand_q = round(v9 / 4.0, 1)
                    if -40.0 <= cand_q < 0.0:
                        rsrq_db = cand_q

                if v11 is not None and v11 not in (255, 32767) and not all_zero:
                    if -30 <= v11 <= 50:
                        sinr_db = float(v11)

                if arfcn is not None:
                    info = earfcn_to_info(arfcn)
                    if info:
                        band_label = f"B{info[0].band}"
                        freq_mhz = info[1]
            elif rat in (10, 11, 12):  # 5G NR
                v6 = _int_or_none(chunk[6])
                v7 = _int_or_none(chunk[7])
                v11 = _int_or_none(chunk[11])
                if v6 is not None and 1 <= v6 <= 126:
                    rsrp_dbm = float(-156 + v6)
                if v7 is not None and 1 <= v7 <= 126:
                    rsrq_db = round(-43.0 + v7 * 0.5, 1)
                if v11 is not None and 1 <= v11 <= 127:
                    sinr_db = round(-23.0 + v11 * 0.5, 1)
                if arfcn is not None:
                    freq_mhz, bands = nrarfcn_to_bands(arfcn)
                    band_label = "/".join(b.split()[0] for b in bands) if bands else "NR"
            elif rat in (2, 4, 5, 6):  # 3G UMTS
                v6 = _int_or_none(chunk[6])
                if v6 is not None and v6 not in (0, 255, 32767) and -125 <= v6 < 0:
                    rsrp_dbm = float(v6)
                band_label = "3G"
            elif rat in (0, 1, 3):  # 2G GSM
                v6 = _int_or_none(chunk[6])
                if v6 is not None and 0 < v6 <= 63:
                    rsrp_dbm = float(-110 + v6)
                band_label = "2G"

            entries.append(
                CellEntry(
                    is_serving=is_serving,
                    rat=rat,
                    rat_name=ACTIVE_RAT_NAMES.get(rat, f"RAT({rat})"),
                    cell_id=cid,
                    tac=tac,
                    mcc=mcc,
                    mnc=mnc,
                    pci=pci,
                    arfcn=arfcn,
                    band_label=band_label,
                    freq_mhz=freq_mhz,
                    rsrp_dbm=rsrp_dbm,
                    rsrq_db=rsrq_db,
                    sinr_db=sinr_db,
                )
            )
        return entries

    # --- Consultas de estado ---

    def get_status(self) -> Dict[str, object]:
        cmds = [
            "ATI",
            "AT+ERAT?",
            "AT+EMMCHLCK?",
            "AT+EPBSEH?",
            "AT+E5GOPT?",
            "AT+CEREG?",
            "AT+C5GREG?",
            "AT+CSQ",
            "AT+COPS?",
            "AT+ECELL",
            "AT+CGPADDR",
        ]
        res = self.at_batch(cmds)
        epbseh = decode_epbseh_response(res[3]) if "+EPBSEH:" in res[3] else {}
        cells = self.parse_ecell(res[9])

        rat_active = None
        rat_pref = None
        m_rat = re.search(r"\+ERAT:\s*(\d+),(\d+),(\d+)", res[1])
        if m_rat:
            rat_active = int(m_rat.group(1))
            rat_pref = int(m_rat.group(3))

        e5g_val = None
        m_5g = re.search(r"\+E5GOPT:\s*(\d+)", res[4])
        if m_5g:
            e5g_val = int(m_5g.group(1))

        return {
            "ati": res[0],
            "erat_raw": res[1],
            "rat_active": rat_active,
            "rat_active_name": ACTIVE_RAT_NAMES.get(rat_active, f"RAT({rat_active})") if rat_active is not None else "?",
            "rat_pref": rat_pref,
            "rat_pref_name": ERAT_PREF_NAMES.get(rat_pref, str(rat_pref)) if rat_pref is not None else "?",
            "emmchlck": res[2],
            "epbseh_raw": res[3],
            "bands": epbseh,
            "e5gopt": e5g_val,
            "e5gopt_name": E5GOPT_NAMES.get(e5g_val, str(e5g_val)) if e5g_val is not None else "?",
            "cereg": res[5],
            "c5greg": res[6],
            "csq": res[7],
            "cops": res[8],
            "ecell_raw": res[9],
            "cells": cells,
            "cgpaddr": res[10],
        }

    # --- Operações de Lock e Rádio ---

    def cycle_radio(self, wait: float = 1.5) -> List[str]:
        return self.at_batch(["AT+CFUN=4", "AT+CFUN=1"], sleep_after={0: wait})

    def set_rat(self, rat: str | int) -> str:
        code = RAT_CODES[rat.lower()] if isinstance(rat, str) else int(rat)
        return self.at(f"AT+ERAT={code}")

    def set_5g_option(self, opt: str | int) -> str:
        code = E5GOPT_CODES[opt.lower()] if isinstance(opt, str) else int(opt)
        return self.at(f"AT+E5GOPT={code}")

    def lock_earfcn(
        self,
        earfcn: int,
        pci: Optional[int] = None,
        rat: int = 7,
        mode: int = 3,
        rat_mode: Optional[str] = "4g",
        cycle_radio: bool = True,
    ) -> Dict[str, str]:
        """
        Trava canal via AT+EMMCHLCK.
        - rat=7 (4G LTE), rat=2 (3G WCDMA), rat=0 (2G GSM)
        - pci=None -> trava SOMENTE no EARFCN sem travar PCI (,,)
        - mode=3 -> idle + conectado (mode=0 -> só idle)
        """
        if int(rat) not in (0, 2, 7):
            raise ValueError(f"RAT inválido para AT+EMMCHLCK: {rat}")
        if int(mode) not in (0, 3):
            raise ValueError(f"Modo inválido para AT+EMMCHLCK: {mode}")
        if not (0 <= int(earfcn) <= 262143):
            raise ValueError(f"EARFCN/ARFCN fora de faixa: {earfcn}")
        if pci is not None and not (0 <= int(pci) <= 1007):
            raise ValueError(f"PCI/PSC inválido: {pci}")

        if pci is None:
            lock_cmd = f"AT+EMMCHLCK=1,{rat},0,{earfcn},,{mode}"
        else:
            lock_cmd = f"AT+EMMCHLCK=1,{rat},0,{earfcn},{pci},{mode}"

        cmds: List[str] = []
        sleeps: Dict[int, float] = {}
        if rat_mode:
            code = RAT_CODES[rat_mode.lower()]
            cmds.append(f"AT+ERAT={code}")
            sleeps[len(cmds) - 1] = 0.5
        cmds.append(lock_cmd)
        if cycle_radio:
            cmds.append("AT+CFUN=4")
            sleeps[len(cmds) - 1] = 1.5
            cmds.append("AT+CFUN=1")
            sleeps[len(cmds) - 1] = 1.0
        cmds.append("AT+EMMCHLCK?")

        outs = self.at_batch(cmds, sleep_after=sleeps)
        return {
            "lock_cmd": lock_cmd,
            "lock_resp": outs[1] if rat_mode else outs[0],
            "verify": outs[-1],
        }

    def unlock_cell(self, cycle_radio: bool = True) -> Dict[str, str]:
        cmds = ["AT+EMMCHLCK=0"]
        sleeps: Dict[int, float] = {}
        if cycle_radio:
            cmds.extend(["AT+CFUN=4", "AT+CFUN=1"])
            sleeps[1] = 1.5
        cmds.append("AT+EMMCHLCK?")
        outs = self.at_batch(cmds, sleep_after=sleeps)
        return {"unlock_resp": outs[0], "verify": outs[-1]}

    def lock_bands(
        self,
        lte_bands: Optional[Sequence[int]] = None,
        nr_bands: Optional[Sequence[int]] = None,
        umts_bands: Optional[Sequence[int]] = None,
        gsm_hex: Optional[str] = None,
        cycle_radio: bool = True,
    ) -> Dict[str, object]:
        """Aplica bitmask de bandas via AT+EPBSEH preservando grupos não informados."""
        cur_raw = self.at("AT+EPBSEH?")
        cur = decode_epbseh_response(cur_raw)
        g_hex = gsm_hex or cur.get("gsm_hex") or DEFAULT_EPBSEH_GSM
        u_hex = encode_epbseh_words(umts_bands, 1) if umts_bands is not None else (cur.get("umts_hex") or DEFAULT_EPBSEH_UMTS)
        l_hex = encode_epbseh_words(lte_bands, 2) if lte_bands is not None else (cur.get("lte_hex") or DEFAULT_EPBSEH_LTE)
        n_hex = encode_epbseh_words(nr_bands, 3) if nr_bands is not None else (cur.get("nr_hex") or DEFAULT_EPBSEH_NR)

        set_cmd = f'AT+EPBSEH="{g_hex}","{u_hex}","{l_hex}","{n_hex}"'
        cmds = [set_cmd]
        sleeps: Dict[int, float] = {}
        if cycle_radio:
            cmds.extend(["AT+CFUN=4", "AT+CFUN=1"])
            sleeps[1] = 1.5
        cmds.append("AT+EPBSEH?")
        outs = self.at_batch(cmds, sleep_after=sleeps)
        return {
            "cmd": set_cmd,
            "resp": outs[0],
            "verify_raw": outs[-1],
            "bands": decode_epbseh_response(outs[-1]),
        }

    def restore_all_bands(self, cycle_radio: bool = True) -> Dict[str, object]:
        cmd = (
            f'AT+EPBSEH="{DEFAULT_EPBSEH_GSM}","{DEFAULT_EPBSEH_UMTS}",'
            f'"{DEFAULT_EPBSEH_LTE}","{DEFAULT_EPBSEH_NR}"'
        )
        cmds = [cmd]
        sleeps: Dict[int, float] = {}
        if cycle_radio:
            cmds.extend(["AT+CFUN=4", "AT+CFUN=1"])
            sleeps[1] = 1.5
        cmds.append("AT+EPBSEH?")
        outs = self.at_batch(cmds, sleep_after=sleeps)
        return {"resp": outs[0], "bands": decode_epbseh_response(outs[-1])}

    def scan_lte_bands(
        self,
        bands: Sequence[int],
        dwell: float = 5.0,
    ) -> Dict[int, List[CellEntry]]:
        """
        Varre uma lista de bandas 4G LTE isolando uma por vez via AT+EPBSEH,
        lê todas as células servidoras e vizinhas via AT+ECELL e restaura
        a configuração anterior de bandas, RAT e lock ao final.
        """
        if not bands:
            raise ValueError("Informe ao menos uma banda LTE para varrer.")
        safe_dwell = max(2.0, min(15.0, float(dwell)))
        orig_epbseh, orig_lock, orig_erat = self.at_batch(["AT+EPBSEH?", "AT+EMMCHLCK?", "AT+ERAT?"])
        orig_decoded = decode_epbseh_response(orig_epbseh)
        m_erat = re.search(r"\+ERAT:\s*\d+,\d+,(\d+)", orig_erat)
        orig_rat_pref = int(m_erat.group(1)) if m_erat else None

        results: Dict[int, List[CellEntry]] = {}
        try:
            self.at_batch(["AT+EMMCHLCK=0", "AT+ERAT=3"])
            for b in bands:
                l_hex = encode_epbseh_words([b], 2)
                g_hex = orig_decoded.get("gsm_hex") or DEFAULT_EPBSEH_GSM
                u_hex = orig_decoded.get("umts_hex") or DEFAULT_EPBSEH_UMTS
                n_hex = orig_decoded.get("nr_hex") or DEFAULT_EPBSEH_NR
                outs = self.at_batch(
                    [
                        f'AT+EPBSEH="{g_hex}","{u_hex}","{l_hex}","{n_hex}"',
                        "AT+CFUN=4",
                        "AT+CFUN=1",
                        "AT+ECELL",
                    ],
                    sleep_after={1: 1.0, 2: safe_dwell},
                )
                results[b] = self.parse_ecell(outs[3])
        finally:
            # Restaura bandas, RAT e lock originais
            g_hex = orig_decoded.get("gsm_hex") or DEFAULT_EPBSEH_GSM
            u_hex = orig_decoded.get("umts_hex") or DEFAULT_EPBSEH_UMTS
            l_hex = orig_decoded.get("lte_hex") or DEFAULT_EPBSEH_LTE
            n_hex = orig_decoded.get("nr_hex") or DEFAULT_EPBSEH_NR
            restore_cmds = [f'AT+EPBSEH="{g_hex}","{u_hex}","{l_hex}","{n_hex}"']
            if orig_rat_pref is not None:
                restore_cmds.append(f"AT+ERAT={orig_rat_pref}")
            m_lck = re.search(r"\+EMMCHLCK:\s*(1,[^\r\n]+)", orig_lock)
            if m_lck:
                restore_cmds.append(f"AT+EMMCHLCK={m_lck.group(1).strip()}")
            restore_cmds.extend(["AT+CFUN=4", "AT+CFUN=1"])
            self.at_batch(restore_cmds, sleep_after={len(restore_cmds) - 2: 1.0})
        return results
