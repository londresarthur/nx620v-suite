#!/usr/bin/env python3
"""Unified Wi-Fi 5 GHz Benchmark Harness (JSONL Schema v2) for TP-Link NX620v.

Enforces disciplined bench methodology:
  - Dual-sided telemetry: AP `stainfo` (4 chains) + Windows client `netsh` RSSI/signal.
  - Hardware power telemetry: `show txpwr` + `MT_WF_PHY_TPC_CTRL_STAT` (0x8308e7a0 / 0x8309e7a0).
  - Air/MAC counters via `show mibinfo` (never direct clear-on-read `0x820EDxxx` dumps).
  - Thermal stabilization check & delta dmesg capture per measurement point.
  - Mandatory router-side FixedRate watchdog + post-reset cooldown (>= 1 s).
  - Randomized or balanced ABBA ordering and dispersion stats (n, median, IQR, CI95).
"""

from __future__ import annotations

import json
import math
import random
import re
import statistics
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SPEEDD_BIN = REPO_ROOT / "web" / "backend" / "bin" / "nx_speedd"
SPEEDC_BIN = REPO_ROOT / "tools" / "nx_speedd" / "nx_speedc.exe"

# Two-sided t critical values (95% CI, alpha=0.05) for df = 1..30
_T_CRIT_95 = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571,
    6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
    11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131,
    16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086,
    25: 2.060, 30: 2.042,
}


def get_git_commit() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        return out.strip()
    except Exception:
        return "unknown"


def summarize_values(vals: Sequence[float]) -> Dict[str, Any]:
    xs = [float(v) for v in vals]
    n = len(xs)
    if n == 0:
        return {"n": 0, "median": None, "mean": None, "min": None, "max": None, "iqr": None, "ci95_half": None}
    s = sorted(xs)
    med = statistics.median(s)
    mean = statistics.fmean(s)
    mid = n // 2
    lo = s[:mid]
    hi = s[mid:] if (n % 2 == 0) else s[mid + 1 :]
    iqr = (statistics.median(hi) - statistics.median(lo)) if (lo and hi) else 0.0
    if n >= 2:
        sd = statistics.stdev(s)
        df = n - 1
        t_val = _T_CRIT_95.get(df, 1.96 if df > 30 else _T_CRIT_95[min(_T_CRIT_95.keys(), key=lambda k: abs(k - df))])
        ci_half = t_val * sd / math.sqrt(n)
    else:
        ci_half = None
    return {
        "n": n,
        "median": round(med, 2),
        "mean": round(mean, 2),
        "min": round(s[0], 2),
        "max": round(s[-1], 2),
        "iqr": round(iqr, 2),
        "ci95_half": round(ci_half, 2) if ci_half is not None else None,
    }


def build_abba_order(items: Sequence[Any]) -> List[Any]:
    """Return balanced ABBA sequence: [item0, item1, ..., itemN, itemN, ..., item1, item0]."""
    fwd = list(items)
    return fwd + list(reversed(fwd))


def build_randomized_order(items: Sequence[Any], seed: Optional[int] = None) -> List[Any]:
    rng = random.Random(seed)
    out = list(items)
    rng.shuffle(out)
    return out


def parse_netsh_wlan_interfaces(text: str) -> Dict[str, Any]:
    """Parse Windows `netsh wlan show interfaces` output (PT-BR and EN-US)."""
    res: Dict[str, Any] = {
        "connected": False,
        "ssid": None,
        "bssid": None,
        "channel": None,
        "signal_pct": None,
        "rssi_dbm": None,
        "rx_mbps": None,
        "tx_mbps": None,
        "radio_type": None,
    }
    for ln in text.splitlines():
        if ":" not in ln:
            continue
        k, v = ln.split(":", 1)
        kl = k.strip().lower()
        vl = v.strip()
        if kl in ("estado", "state"):
            res["connected"] = vl.lower() in ("conectado", "connected")
        elif kl == "ssid":
            res["ssid"] = vl
        elif kl in ("bssid", "bssid do ap", "ap bssid"):
            res["bssid"] = vl.lower()
        elif kl in ("canal", "channel"):
            m = re.search(r"\d+", vl)
            if m:
                res["channel"] = int(m.group(0))
        elif kl in ("sinal", "signal"):
            m = re.search(r"(\d+)\s*%", vl)
            if m:
                res["signal_pct"] = int(m.group(1))
        elif kl == "rssi":
            m = re.search(r"-?\d+", vl)
            if m:
                res["rssi_dbm"] = int(m.group(0))
        elif "recep" in kl or "receive rate" in kl:
            m = re.search(r"[\d.]+", vl.replace(",", "."))
            if m:
                res["rx_mbps"] = float(m.group(0))
        elif "transmiss" in kl or "transmit rate" in kl:
            m = re.search(r"[\d.]+", vl.replace(",", "."))
            if m:
                res["tx_mbps"] = float(m.group(0))
        elif "tipo de r" in kl or "radio type" in kl:
            res["radio_type"] = vl
    return res


def read_client_wlan_info() -> Dict[str, Any]:
    try:
        out = subprocess.check_output(
            ["netsh", "wlan", "show", "interfaces"],
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return parse_netsh_wlan_interfaces(out)
    except Exception as exc:
        return {"connected": False, "error": str(exc)}


def parse_stainfo_line(raw: str, sta_mac: str = "") -> Dict[str, Any]:
    """Parse AP `iwpriv rai0 show stainfo` output for the target STA."""
    mac_l = sta_mac.lower()
    chosen = ""
    for ln in raw.splitlines():
        if " STA " in ln or (mac_l and mac_l in ln.lower()):
            if not mac_l or mac_l in ln.lower():
                chosen = ln.strip()
    out: Dict[str, Any] = {"raw": chosen, "rssi_ap_4ch": None, "tx_rate": None, "rx_rate": None, "bw": None, "gi": None}
    if not chosen:
        return out
    m_rssi = re.search(r"(-?\d+)/(-?\d+)/(-?\d+)/(-?\d+)", chosen)
    if m_rssi:
        out["rssi_ap_4ch"] = [int(m_rssi.group(i)) for i in range(1, 5)]
    m_mcs = re.search(r"([1-4]S-M\d+)/([1-4]S-M\d+)", chosen)
    if m_mcs:
        out["tx_rate"] = m_mcs.group(1)
        out["rx_rate"] = m_mcs.group(2)
    m_bw = re.search(r"(20M|40M|80M|160M)/(20M|40M|80M|160M)", chosen)
    if m_bw:
        out["bw"] = f"{m_bw.group(1)}/{m_bw.group(2)}"
    m_gi = re.search(r"(0\.8us|1\.6us|3\.2us)/(0\.8us|1\.6us|3\.2us)", chosen)
    if m_gi:
        out["gi"] = f"{m_gi.group(1)}/{m_gi.group(2)}"
    return out


def parse_stat_counters(raw: str) -> Dict[str, Any]:
    """Parse `iwpriv rai0 stat` for Tx success/fail, Rx success/err, and temperature."""
    res: Dict[str, Any] = {"tx_ok": None, "tx_fail": None, "rx_ok": None, "rx_err": None, "temp_c": None}
    for pat, key in [
        (r"Tx success\s*=\s*(\d+)", "tx_ok"),
        (r"Tx fail count\s*=\s*(\d+)", "tx_fail"),
        (r"Rx success\s*=\s*(\d+)", "rx_ok"),
        (r"Rx with CRC\s*=\s*(\d+)", "rx_err"),
        (r"CurrentTemperature\s*=\s*(-?\d+)", "temp_c"),
    ]:
        m = re.search(pat, raw)
        if m:
            res[key] = int(m.group(1))
    return res


def parse_mib_counters(raw: str) -> Dict[str, Any]:
    """Extract key MAC/CCA/A-MPDU counters from `iwpriv rai0 show mibinfo`."""
    res: Dict[str, Any] = {}
    for pat, key in [
        (r"Bytes\s*/\s*MPDU\s*[:=]\s*([\d.]+)", "bytes_per_mpdu"),
        (r"MPDUs?\s*/\s*AMPDU\s*[:=]\s*([\d.]+)", "mpdus_per_ampdu"),
        (r"Channel\s*Idle\s*Cnt\s*[:=]\s*(\d+)", "channel_idle_cnt"),
        (r"P-CCA\s*Busy\s*[:=]\s*(\d+)", "p_cca_busy"),
        (r"S-CCA\s*Busy\s*[:=]\s*(\d+)", "s_cca_busy"),
        (r"P-ED\s*[:=]\s*(\d+)", "p_ed_time"),
        (r"False\s*CCA\s*[:=]\s*(\d+)", "false_cca"),
    ]:
        m = re.search(pat, raw, re.IGNORECASE)
        if m:
            val = m.group(1)
            res[key] = float(val) if "." in val else int(val)
    return res


def read_router_config_snapshot(modem: Any) -> Dict[str, Any]:
    """Capture live router RF/EEPROM/TPC/DLM configuration (strictly read-only)."""
    out = modem.run_shell(
        [
            "for o in 52 62 190 194 196 197; do /usr/sbin/iwpriv rai0 e2p $o; done",
            "for a in 002456ac e00a0808 8308e7a0 8309e7a0 830ab55c 8308a008 8308b008; do /usr/sbin/iwpriv rai0 mac $a; done",
            "/usr/sbin/iwpriv rai0 stat | grep -E 'CurrentTemperature|Tx success|Tx fail|Rx success|Rx with CRC'",
            "/usr/sbin/iwconfig rai0 | head -n 3",
        ],
        timeout=15.0,
    )
    e2p: Dict[str, str] = {}
    for m in re.finditer(r"e2p:\[0x([0-9a-fA-F]+)\]:(?:0x)?([0-9a-fA-F]+)", out):
        e2p[f"0x{m.group(1).lower()}"] = f"0x{m.group(2).lower()}"
    macs: Dict[str, str] = {}
    for m in re.finditer(r"mac:\[0x([0-9a-fA-F]+)\]:([0-9a-fA-F]{8})", out):
        macs[f"0x{m.group(1).lower().zfill(8)}"] = f"0x{m.group(2).lower()}"
    stat = parse_stat_counters(out)
    return {"e2p": e2p, "mac_regs": macs, "stat": stat}


def wait_thermal_stable(modem: Any, max_wait_s: int = 45, tol_c: int = 2) -> Optional[int]:
    """Wait until router temperature stabilizes within ±tol_c across 2 consecutive 5s readings."""
    last_t: Optional[int] = None
    t0 = time.time()
    while time.time() - t0 < max_wait_s:
        raw = modem.run_shell(["/usr/sbin/iwpriv rai0 stat | grep CurrentTemperature"], timeout=8.0)
        cur = parse_stat_counters(raw).get("temp_c")
        if cur is not None and last_t is not None and abs(cur - last_t) <= tol_c:
            return cur
        last_t = cur
        time.sleep(5.0)
    return last_t


def set_fixed_rate_guarded(modem: Any, fixed_rate: Optional[str], watchdog_s: int = 18) -> None:
    """Apply FixedRate with a mandatory router-side watchdog, or reset to AUTO via AutoRate=1 + 1s cooldown."""
    if not fixed_rate:
        modem.run_shell(["/usr/sbin/iwpriv rai0 set AutoRate=1; /usr/sbin/iwpriv rai0 set AutoRatePerBSS=1; sleep 1"], timeout=8.0)
        return
    modem.run_shell(
        [
            f"(sleep {int(watchdog_s)}; /usr/sbin/iwpriv rai0 set AutoRate=1 >/dev/null 2>&1; /usr/sbin/iwpriv rai0 set AutoRatePerBSS=1 >/dev/null 2>&1) </dev/null >/dev/null 2>&1 &",
            f"/usr/sbin/iwpriv rai0 set FixedRate={fixed_rate}",
        ],
        timeout=8.0,
    )


def ensure_speedd_running(modem: Any, bind_ip: str = "192.168.1.1", port: int = 5201, idle_s: int = 600) -> None:
    """Upload web/backend/bin/nx_speedd to /tmp/nx_speedd if needed and start it."""
    import sys as _sys
    kmod_dir = REPO_ROOT / "tools" / "nx_precal_kmod"
    if str(kmod_dir) not in _sys.path:
        _sys.path.insert(0, str(kmod_dir))
    from precal_manager import _upload_bytes_to_tmp

    _upload_bytes_to_tmp(modem, SPEEDD_BIN.read_bytes(), "/tmp/nx_speedd")
    modem.run_shell(
        [
            "chmod +x /tmp/nx_speedd",
            "killall nx_speedd 2>/dev/null || true; sleep 1",
            f"/tmp/nx_speedd {port} {bind_ip} {idle_s} >/tmp/nx_speedd.log 2>&1 &",
            "sleep 1",
            "ps | grep '[n]x_speedd' || true",
        ],
        timeout=15.0,
    )


def run_speedc(
    mode: str = "tcp_dl",
    host: str = "192.168.1.1",
    bind_ip: str = "192.168.1.2",
    port: int = 5201,
    udp_port: int = 5202,
    streams: int = 8,
    secs: int = 10,
    warmup: int = 2,
    target_mbps: int = 0,
    pkt_bytes: int = 1440,
) -> Dict[str, Any]:
    cmd = [
        str(SPEEDC_BIN),
        "--mode", mode,
        "--host", host,
        "--port", str(port),
        "--udp-port", str(udp_port),
        "--streams", str(streams),
        "--secs", str(secs),
        "--warmup", str(warmup),
        "--target-mbps", str(target_mbps),
        "--pkt-bytes", str(pkt_bytes),
    ]
    if bind_ip:
        cmd.extend(["--bind", bind_ip])
    out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, timeout=secs + warmup + 25)
    for ln in reversed(out.splitlines()):
        ln = ln.strip()
        if ln.startswith("{") and ln.endswith("}"):
            return json.loads(ln)
    raise RuntimeError(f"Saída inesperada do nx_speedc: {out}")


def append_v2_record(jsonl_path: Path, record: Dict[str, Any]) -> None:
    record = dict(record)
    record.setdefault("schema_version", 2)
    record.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    record.setdefault("git_commit", get_git_commit())
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
