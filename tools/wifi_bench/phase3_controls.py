#!/usr/bin/env python3
"""Phase 3 Decisive Control Experiments Runner (JSONL Schema v2) — TP-Link NX620v.

Subcommands:
  e3  Distance/RSSI sweep point (records dual-sided AP + Windows client netsh RSSI,
      show txpwr, TPC 0x8308e7a0/0x8309e7a0, M9/M10/M11 TCP + UDP).
  e1  TxPower 100/50/25/10/100% control with client RSSI + show txpwr + TPC regs.
  e2  PPDU duration sweep in fixed 2S-M10 (HT_BAWinSize 16/32/64/128/256, ABBA order).
  e4  Positive DPD control: destructive AM/AM+AM/PM LUT on all 4 antennas (unity Flatness).
  e0  Cold-boot identity LUT + unity Flatness test (no iPA unit calibration).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "cli"))
sys.path.insert(0, str(REPO_ROOT / "tools" / "nx_precal_kmod"))
sys.path.insert(0, str(REPO_ROOT / "tools" / "wifi_bench"))

import bench_harness as bh
import precal_manager as pm
from nx620v_suite import build_clients, load_saved_config

DEFAULT_OUT = REPO_ROOT / "docs" / "wifi-mt7915" / "benchmarks" / "data" / "phase3_controls_v2.jsonl"

FIXED_RATES_160 = {
    "AUTO": None,
    "2S-M7": "1-8-3-7-2-0-0-0-1-0",
    "2S-M8": "1-8-3-8-2-0-0-0-1-0",
    "2S-M9": "1-8-3-9-2-0-0-0-1-0",
    "2S-M10": "1-8-3-10-2-0-0-0-1-0",
    "2S-M11": "1-8-3-11-2-0-0-0-1-0",
}


def connect_modem() -> Any:
    load_dotenv(REPO_ROOT / ".env")
    cfg = load_saved_config()
    host = os.environ.get("NX620V_HOST") or cfg.get("host") or "192.168.1.1"
    admin_pass = os.environ.get("NX620V_ADMIN_PASS") or cfg.get("admin_pass") or ""
    _, modem = build_clients(host, admin_pass, use_api=False)
    return modem


def wifi_connect(ssid: str, wait_s: float = 4.0, expected_ip: str = "192.168.1.2", max_wait_s: float = 15.0) -> Dict[str, Any]:
    subprocess.run(["netsh", "wlan", "connect", f"name={ssid}"], capture_output=True, timeout=10)
    time.sleep(min(wait_s, 3.0))
    t0 = time.time()
    info = bh.read_client_wlan_info()
    ip_bytes = expected_ip.encode("ascii")
    while time.time() - t0 < max_wait_s:
        info = bh.read_client_wlan_info()
        ip_out = subprocess.run(["ipconfig"], capture_output=True, timeout=8).stdout or b""
        if info.get("ssid") == ssid and ip_bytes in ip_out:
            time.sleep(1.0)
            return bh.read_client_wlan_info()
        time.sleep(1.0)
    return info


def wifi_disconnect() -> None:
    subprocess.run(["netsh", "wlan", "disconnect"], capture_output=True, text=True, timeout=10)


def measure_point(
    modem: Any,
    label: str,
    rate_name: str,
    reps: int = 3,
    secs: int = 10,
    warmup: int = 2,
    proto: str = "tcp_dl",
    target_mbps: int = 1600,
    bind_ip: str = "",
    sta_mac: str = "",
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    fixed_str = FIXED_RATES_160.get(rate_name, rate_name if rate_name != "AUTO" else None)
    cfg_snap = bh.read_router_config_snapshot(modem)
    txpwr_raw = modem.run_shell(
        [
            "dmesg -c >/dev/null 2>&1 || true",
            "/usr/sbin/iwpriv rai0 show txpwr",
            "echo __TXPWR_BEGIN__",
            "dmesg | tail -n 55",
        ],
        timeout=12.0,
    )
    if "__TXPWR_BEGIN__" in txpwr_raw:
        txpwr_raw = txpwr_raw.split("__TXPWR_BEGIN__", 1)[1].strip()
    modem.run_shell(["dmesg -c >/dev/null 2>&1 || true"], timeout=6.0)

    runs: List[Dict[str, Any]] = []
    try:
        for i in range(reps):
            st_before = bh.parse_stat_counters(modem.run_shell(["/usr/sbin/iwpriv rai0 stat"], timeout=8.0))
            client_before = bh.read_client_wlan_info()
            bh.set_fixed_rate_guarded(modem, fixed_str, watchdog_s=secs + warmup + 10)
            try:
                spd = bh.run_speedc(
                    mode=proto,
                    host="192.168.1.1",
                    bind_ip=bind_ip,
                    secs=secs,
                    warmup=warmup,
                    target_mbps=target_mbps,
                )
            finally:
                if fixed_str:
                    bh.set_fixed_rate_guarded(modem, None)

            raw_after = modem.run_shell(
                [
                    "/usr/sbin/iwpriv rai0 stat",
                    "dmesg -c >/dev/null 2>&1 || true",
                    "/usr/sbin/iwpriv rai0 show stainfo",
                    "/usr/sbin/iwpriv rai0 show mibinfo",
                    "dmesg",
                ],
                timeout=14.0,
            )
            st_after = bh.parse_stat_counters(raw_after)
            sta_info = bh.parse_stainfo_line(raw_after, sta_mac=sta_mac)
            mib_info = bh.parse_mib_counters(raw_after)
            client_after = bh.read_client_wlan_info()

            d_tx_ok = (st_after["tx_ok"] - st_before["tx_ok"]) if (st_after["tx_ok"] is not None and st_before["tx_ok"] is not None) else None
            d_tx_fail = (st_after["tx_fail"] - st_before["tx_fail"]) if (st_after["tx_fail"] is not None and st_before["tx_fail"] is not None) else None
            d_rx_ok = (st_after["rx_ok"] - st_before["rx_ok"]) if (st_after["rx_ok"] is not None and st_before["rx_ok"] is not None) else None
            d_rx_err = (st_after["rx_err"] - st_before["rx_err"]) if (st_after["rx_err"] is not None and st_before["rx_err"] is not None) else None
            tx_per = round(100.0 * d_tx_fail / (d_tx_ok + d_tx_fail), 2) if (d_tx_ok is not None and d_tx_fail is not None and (d_tx_ok + d_tx_fail) > 0) else None
            rx_per = round(100.0 * d_rx_err / (d_rx_ok + d_rx_err), 2) if (d_rx_ok is not None and d_rx_err is not None and (d_rx_ok + d_rx_err) > 0) else None

            runs.append(
                {
                    "rep": i + 1,
                    "mbps": spd.get("mbps"),
                    "speedc": spd,
                    "tx_ok": d_tx_ok,
                    "tx_fail": d_tx_fail,
                    "tx_per_pct": tx_per,
                    "rx_ok": d_rx_ok,
                    "rx_err": d_rx_err,
                    "rx_per_pct": rx_per,
                    "temp_start_c": st_before.get("temp_c"),
                    "temp_end_c": st_after.get("temp_c"),
                    "rssi_ap_4ch": sta_info.get("rssi_ap_4ch"),
                    "tx_rate_sta": sta_info.get("tx_rate"),
                    "rx_rate_sta": sta_info.get("rx_rate"),
                    "bw_sta": sta_info.get("bw"),
                    "gi_sta": sta_info.get("gi"),
                    "rssi_client_dbm": client_after.get("rssi_dbm") if client_after.get("rssi_dbm") is not None else client_before.get("rssi_dbm"),
                    "signal_client_pct": client_after.get("signal_pct") if client_after.get("signal_pct") is not None else client_before.get("signal_pct"),
                    "mib": mib_info,
                }
            )
    finally:
        bh.set_fixed_rate_guarded(modem, None)

    dmesg_delta = modem.run_shell(["dmesg | tail -n 25"], timeout=8.0)
    mbps_stats = bh.summarize_values([r["mbps"] for r in runs if r.get("mbps") is not None])
    per_stats = bh.summarize_values([r["tx_per_pct"] for r in runs if r.get("tx_per_pct") is not None])
    cli_rssis = [r["rssi_client_dbm"] for r in runs if r.get("rssi_client_dbm") is not None]

    rec = {
        "schema_version": 2,
        "label": label,
        "rate_name": rate_name,
        "fixed_rate": fixed_str,
        "proto": proto,
        "secs": secs,
        "warmup": warmup,
        "reps": reps,
        "mbps_stats": mbps_stats,
        "tx_per_stats": per_stats,
        "median_mbps": mbps_stats["median"],
        "tx_per_pct": per_stats["median"],
        "rssi_client_dbm": round(sum(cli_rssis) / len(cli_rssis), 1) if cli_rssis else None,
        "rssi_ap_4ch": next((r["rssi_ap_4ch"] for r in runs if r.get("rssi_ap_4ch")), None),
        "temp_end_c": runs[-1].get("temp_end_c") if runs else None,
        "router_config": cfg_snap,
        "txpwr_head": txpwr_raw[:1500],
        "dmesg_delta": dmesg_delta[-1200:],
        "runs": runs,
        "extra": extra or {},
    }
    return rec


def cmd_e3(args: argparse.Namespace) -> None:
    modem = connect_modem()
    bh.ensure_speedd_running(modem)
    wifi_connect(args.ssid)
    try:
        for rate in ("AUTO", "2S-M9", "2S-M10", "2S-M11"):
            rec = measure_point(
                modem,
                label=f"E3_{args.dist_label}_{rate}",
                rate_name=rate,
                reps=args.reps,
                secs=args.secs,
                warmup=args.warmup,
                proto=args.proto,
                extra={"experiment": "E3", "dist_label": args.dist_label},
            )
            bh.append_v2_record(args.out, rec)
            print(f"[E3] {rec['label']}: med={rec['median_mbps']} Mbps | PER={rec['tx_per_pct']}% | cli_rssi={rec['rssi_client_dbm']} | ap_rssi={rec['rssi_ap_4ch']}")
    finally:
        wifi_disconnect()


def cmd_e1(args: argparse.Namespace) -> None:
    modem = connect_modem()
    bh.ensure_speedd_running(modem)
    wifi_connect(args.ssid)
    try:
        for txp in (100, 50, 25, 10, 100):
            modem.run_shell([f"/usr/sbin/iwpriv rai0 set TxPower={txp}; sleep 2"], timeout=10.0)
            for rate in ("2S-M9", "2S-M10", "2S-M11"):
                rec = measure_point(
                    modem,
                    label=f"E1_TXP{txp}_{rate}",
                    rate_name=rate,
                    reps=args.reps,
                    secs=args.secs,
                    warmup=args.warmup,
                    proto=args.proto,
                    extra={"experiment": "E1", "txp_pct": txp},
                )
                bh.append_v2_record(args.out, rec)
                tpc0 = rec["router_config"]["mac_regs"].get("0x8308e7a0")
                print(f"[E1] {rec['label']}: med={rec['median_mbps']} Mbps | PER={rec['tx_per_pct']}% | cli_rssi={rec['rssi_client_dbm']} | TPC0={tpc0} | T={rec['temp_end_c']}C")
    finally:
        modem.run_shell(["/usr/sbin/iwpriv rai0 set TxPower=100"], timeout=8.0)
        wifi_disconnect()


def cmd_e2(args: argparse.Namespace) -> None:
    modem = connect_modem()
    bh.ensure_speedd_running(modem)
    wifi_connect(args.ssid)
    wins = bh.build_abba_order([16, 32, 64, 128, 256])
    rate = args.rate
    try:
        for idx, ba in enumerate(wins, 1):
            modem.run_shell([f"/usr/sbin/iwpriv rai0 set HT_BAWinSize={ba}; sleep 1"], timeout=10.0)
            rec = measure_point(
                modem,
                label=f"E2_STEP{idx:02d}_BA{ba}_{rate}",
                rate_name=rate,
                reps=args.reps,
                secs=args.secs,
                warmup=args.warmup,
                proto=args.proto,
                extra={"experiment": "E2", "ba_win": ba, "abba_idx": idx, "rate": rate},
            )
            bh.append_v2_record(args.out, rec)
            print(f"[E2] {rec['label']}: med={rec['median_mbps']} Mbps | PER={rec['tx_per_pct']}% | cli_rssi={rec['rssi_client_dbm']}")
    finally:
        modem.run_shell(["/usr/sbin/iwpriv rai0 set HT_BAWinSize=256"], timeout=8.0)
        wifi_disconnect()


def cmd_e4(args: argparse.Namespace) -> None:
    modem = connect_modem()
    bh.ensure_speedd_running(modem)
    ident = pm._get_target_identity(modem)
    bin_p, _ = pm.precal_cache_paths(ident["mac_slug"])
    blob = bin_p.read_bytes()
    tpl_sx0 = blob[4096:6144] if args.channel >= 100 else blob[0:2048]
    tpl_sx1 = blob[6144:8192] if args.channel >= 100 else blob[2048:4096]
    dest_sx0 = pm.build_destructive_dpd_blob(tpl_sx0)
    dest_sx1 = pm.build_destructive_dpd_blob(tpl_sx1)

    wifi_connect(args.ssid)
    try:
        for rate in ("2S-M7", "2S-M9", "2S-M10", "2S-M11"):
            rec = measure_point(modem, f"E4_BASELINE_{rate}", rate, reps=args.reps, secs=args.secs, warmup=args.warmup, proto=args.proto, extra={"experiment": "E4", "phase": "baseline", "channel": args.channel})
            bh.append_v2_record(args.out, rec)
            regs = rec["router_config"]["mac_regs"]
            print(f"[E4 BASE] {rec['label']}: med={rec['median_mbps']} Mbps | PER={rec['tx_per_pct']}% | b55c={regs.get('0x830ab55c')} a008={regs.get('0x8308a008')} b008={regs.get('0x8308b008')}")
        wifi_disconnect()

        print("[E4] Aplicando LUT DPD propositalmente destrutiva (4 antenas, Flatness unitária)...")
        apply_dest = pm.cmd_precal_apply(modem, channel=args.channel, custom_sx0=dest_sx0, custom_sx1=dest_sx1)
        wifi_connect(args.ssid)
        for rate in ("2S-M7", "2S-M9", "2S-M10", "2S-M11"):
            rec = measure_point(modem, f"E4_DESTRUCTIVE_{rate}", rate, reps=args.reps, secs=args.secs, warmup=args.warmup, proto=args.proto, extra={"experiment": "E4", "phase": "destructive", "channel": args.channel, "apply": apply_dest})
            bh.append_v2_record(args.out, rec)
            regs = rec["router_config"]["mac_regs"]
            print(f"[E4 DEST] {rec['label']}: med={rec['median_mbps']} Mbps | PER={rec['tx_per_pct']}% | b55c={regs.get('0x830ab55c')} a008={regs.get('0x8308a008')} b008={regs.get('0x8308b008')}")
    finally:
        wifi_disconnect()
        print("[E4] Restaurando cache iPA limpo...")
        pm.cmd_precal_apply(modem, channel=args.channel)


def cmd_e0(args: argparse.Namespace) -> None:
    modem = connect_modem()
    bh.ensure_speedd_running(modem)
    ident = pm._get_target_identity(modem)
    bin_p, _ = pm.precal_cache_paths(ident["mac_slug"])
    blob = bin_p.read_bytes()
    tpl_sx0 = blob[4096:6144] if args.channel >= 100 else blob[0:2048]
    tpl_sx1 = blob[6144:8192] if args.channel >= 100 else blob[2048:4096]
    id_sx0 = pm.build_identity_dpd_blob(tpl_sx0)
    id_sx1 = pm.build_identity_dpd_blob(tpl_sx1)

    wifi_connect(args.ssid)
    try:
        rec_pre = measure_point(modem, "E0_COLD_PRE_IDENTITY_AUTO", "AUTO", reps=2, secs=6, warmup=1, proto="tcp_dl", extra={"experiment": "E0", "phase": "pre"})
        bh.append_v2_record(args.out, rec_pre)
        print(f"[E0 PRE] {rec_pre['label']}: med={rec_pre['median_mbps']} Mbps | PER={rec_pre['tx_per_pct']}%")
        wifi_disconnect()

        print("[E0] Aplicando LUT identidade pura + Flatness unitária (sem dados medidos iPA)...")
        apply_res = pm.cmd_precal_apply(modem, channel=args.channel, custom_sx0=id_sx0, custom_sx1=id_sx1)
        wifi_connect(args.ssid)
        for rate in ("AUTO", "2S-M9", "2S-M10"):
            rec = measure_point(modem, f"E0_POST_IDENTITY_{rate}", rate, reps=args.reps, secs=args.secs, warmup=args.warmup, proto=args.proto, extra={"experiment": "E0", "phase": "post_identity", "apply": apply_res})
            bh.append_v2_record(args.out, rec)
            print(f"[E0 POST] {rec['label']}: med={rec['median_mbps']} Mbps | PER={rec['tx_per_pct']}%")
    finally:
        wifi_disconnect()


def main() -> int:
    ap = argparse.ArgumentParser(description="Executor dos controles decisivos da Fase 3 (JSONL v2)")
    ap.add_argument("--ssid", default=os.environ.get("NX620V_WIFI_SSID", ""))
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--secs", type=int, default=10)
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--proto", choices=["tcp_dl", "udp_dl"], default="tcp_dl")
    sub = ap.add_subparsers(dest="exp", required=True)

    p3 = sub.add_parser("e3", help="Varredura de distância / RSSI do cliente")
    p3.add_argument("--dist-label", required=True, help="Rótulo da posição (ex.: near_22dBm, mid_35dBm)")

    sub.add_parser("e1", help="Controle TxPower 100/50/25/10/100 com RSSI do cliente + TPC")
    p2 = sub.add_parser("e2", help="Varredura de duração de PPDU/A-MPDU (ABBA)")
    p2.add_argument("--rate", default="2S-M11", help="Taxa fixa para E2 (padrão: 2S-M11)")

    p4 = sub.add_parser("e4", help="Controle positivo de DPD (LUT destrutiva nas 4 antenas)")
    p4.add_argument("--channel", type=int, default=100)

    p0 = sub.add_parser("e0", help="Boot frio com LUT identidade + Flatness unitária")
    p0.add_argument("--channel", type=int, default=100)

    args = ap.parse_args()
    {"e3": cmd_e3, "e1": cmd_e1, "e2": cmd_e2, "e4": cmd_e4, "e0": cmd_e0}[args.exp](args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
