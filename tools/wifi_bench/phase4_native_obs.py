#!/usr/bin/env python3
"""Phase 4 Native 5 GHz Observation, Surgical Isolation, E8 & DFS Audit Runner (JSONL v2).

Every measurement cell captures:
  - Dual-sided RSSI (AP 4-chain stainfo + Windows client netsh RSSI/signal)
  - Throughput + TX/RX PER + MIB CCA/Idle/MPDU counters + temperature
  - Batch hardware register snapshot via nx_rf_snapshot.ko (MAC/WF_PHY B0+B1/N9/MT7975 RFIC/EEPROM)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "cli"))
sys.path.insert(0, str(REPO_ROOT / "tools" / "nx_precal_kmod"))
sys.path.insert(0, str(REPO_ROOT / "tools" / "wifi_bench"))

import bench_harness as bh
import diff_snapshots as ds
import phase3_controls as p3
import rf_snapshot as rfs

DEFAULT_OUT = REPO_ROOT / "docs" / "wifi-mt7915" / "benchmarks" / "data" / "phase4_native_v2.jsonl"
SNAP_DIR = REPO_ROOT / "docs" / "wifi-mt7915" / "benchmarks" / "data" / "snapshots_v2"

# MT7975 RFIC registers verified safe / documented in mt7915/regs.h & live probe
MT7975_RF_OFFSETS = [
    0x0000, 0x0004, 0x0008, 0x000C, 0x0010, 0x0014, 0x0018, 0x001C,
    0x002C, 0x0034, 0x0038, 0x0070,
    0x03A1, 0x03A5, 0x03AC,
    0x0A00, 0x0A18, 0x0A1C, 0x0A84, 0x0A94, 0x0AA4,
]


def default_rf_pairs() -> List[Tuple[int, int]]:
    return [(wf, reg) for wf in range(4) for reg in MT7975_RF_OFFSETS]


def wait_dfs_cac_complete(modem: Any, max_wait_s: int = 85) -> bool:
    """Poll ShowDfsRDMode until RDMode: 0 (RD_NORMAL_MODE), returning True if ready."""
    t0 = time.time()
    while time.time() - t0 < max_wait_s:
        out = modem.run_shell(
            [
                "dmesg -c >/dev/null 2>&1 || true",
                "/usr/sbin/iwpriv rai0 set ShowDfsRDMode=1",
                "dmesg | tail -n 12",
            ],
            timeout=8.0,
        )
        if "RDMode: 0" in out or "RD_NORMAL_MODE" in out or "RDMode[0]=0" in out:
            return True
        if "RDMode: 2" in out or "RDMode: 1" in out or "RD_SILENCE_MODE" in out:
            time.sleep(5.0)
            continue
        if (time.time() - t0) >= 8.0:
            return True
        time.sleep(4.0)
    return False


def switch_channel_native(modem: Any, ch: int, bw_mhz: int, wait_cac_s: int = 85) -> bool:
    """Switch channel/BW via native iwpriv HtBw/VhtBw/Channel (preserves DfsSwitchCheck & CAC)."""
    ht_bw = 0 if bw_mhz == 20 else 1
    vht_bw = 0 if bw_mhz <= 40 else (1 if bw_mhz == 80 else 2)
    modem.run_shell(
        [
            f"/usr/sbin/iwpriv rai0 set HtBw={ht_bw}",
            f"/usr/sbin/iwpriv rai0 set VhtBw={vht_bw}",
            f"/usr/sbin/iwpriv rai0 set Channel={ch}",
            "sleep 2",
        ],
        timeout=18.0,
    )
    is_dfs = (52 <= ch <= 144) or (bw_mhz == 160 and ch <= 128)
    if is_dfs and wait_cac_s > 0:
        return wait_dfs_cac_complete(modem, max_wait_s=wait_cac_s)
    return True


def save_snap(name: str, snap: Dict[str, Any]) -> str:
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    p = SNAP_DIR / f"{name}.json"
    p.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")
    return str(p.relative_to(REPO_ROOT))


def cmd_matrix_a(args: argparse.Namespace) -> None:
    modem = p3.connect_modem()
    bh.ensure_speedd_running(modem)
    channels = [int(x) for x in args.channels.split(",")]
    bws = [int(x) for x in args.bws.split(",")]

    for bw in bws:
        bw_code = {20: 0, 40: 1, 80: 2, 160: 3}[bw]
        for ch in channels:
            if bw == 160 and ch not in (36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128):
                continue
            print(f"\n=== [Matrix A] CH {ch} @ {bw} MHz ===")
            p3.wifi_disconnect()
            switch_channel_native(modem, ch, bw)
            snap = rfs.capture_rf_snapshot(modem, mac_addrs=rfs.SAFE_CORE_MAC_ADDRS, rf_pairs=default_rf_pairs(), dump_e2p=True)
            snap_rel = save_snap(f"matA_ch{ch}_bw{bw}", snap)
            p3.wifi_connect(args.ssid, wait_s=5.0)
            try:
                for mcs_name, mcs_num in (("AUTO", None), ("2S-M9", 9), ("2S-M10", 10), ("2S-M11", 11)):
                    fr = None if mcs_num is None else f"1-8-{bw_code}-{mcs_num}-2-0-0-0-1-0"
                    rec = p3.measure_point(
                        modem,
                        label=f"MATA_CH{ch}_BW{bw}_{mcs_name}",
                        rate_name=fr or "AUTO",
                        reps=args.reps,
                        secs=args.secs,
                        warmup=args.warmup,
                        proto=args.proto,
                        extra={"experiment": "MatrixA", "ch": ch, "bw_mhz": bw, "mcs": mcs_name, "snap_file": snap_rel},
                    )
                    bh.append_v2_record(args.out, rec)
                    print(f"  {rec['label']}: med={rec['median_mbps']} Mbps | PER={rec['tx_per_pct']}% | cli={rec['rssi_client_dbm']} | ap={rec['rssi_ap_4ch']}")
            finally:
                p3.wifi_disconnect()


def cmd_matrix_b(args: argparse.Namespace) -> None:
    modem = p3.connect_modem()
    bh.ensure_speedd_running(modem)
    bw = args.bw
    bw_code = {80: 2, 160: 3}[bw]
    ch = args.channel

    p3.wifi_disconnect()
    switch_channel_native(modem, ch, bw)
    snap = rfs.capture_rf_snapshot(modem, mac_addrs=rfs.SAFE_CORE_MAC_ADDRS, rf_pairs=default_rf_pairs(), dump_e2p=True)
    snap_rel = save_snap(f"matB_ch{ch}_bw{bw}", snap)

    # FixedRate=[WCID]-[Mode=8 HE_SU]-[BW]-[MCS]-[Nss]-[SGI]-[Preamble]-[STBC]-[LDPC=1]-[SPE_EN]
    cases = [
        ("1S_M9_GI08_SPE0",  f"1-8-{bw_code}-9-1-0-0-0-1-0"),
        ("1S_M10_GI08_SPE0", f"1-8-{bw_code}-10-1-0-0-0-1-0"),
        ("1S_M11_GI08_SPE0", f"1-8-{bw_code}-11-1-0-0-0-1-0"),
        ("1S_M10_GI08_SPE1", f"1-8-{bw_code}-10-1-0-0-0-1-1"),
        ("1S_M11_GI08_SPE1", f"1-8-{bw_code}-11-1-0-0-0-1-1"),
        ("2S_M9_GI08",       f"1-8-{bw_code}-9-2-0-0-0-1-0"),
        ("2S_M10_GI08",      f"1-8-{bw_code}-10-2-0-0-0-1-0"),
        ("2S_M11_GI08",      f"1-8-{bw_code}-11-2-0-0-0-1-0"),
        ("2S_M10_GI16",      f"1-8-{bw_code}-10-2-1-0-0-1-0"),
        ("2S_M11_GI16",      f"1-8-{bw_code}-11-2-1-0-0-1-0"),
        ("2S_M10_GI32",      f"1-8-{bw_code}-10-2-2-0-0-1-0"),
        ("2S_M11_GI32",      f"1-8-{bw_code}-11-2-2-0-0-1-0"),
        ("1S_M10_STBC1",     f"1-8-{bw_code}-10-1-0-0-1-1-0"),
    ]
    p3.wifi_connect(args.ssid, wait_s=5.0)
    try:
        for cname, fr in cases:
            rec = p3.measure_point(
                modem,
                label=f"MATB_CH{ch}_BW{bw}_{cname}",
                rate_name=fr,
                reps=args.reps,
                secs=args.secs,
                warmup=args.warmup,
                proto=args.proto,
                extra={"experiment": "MatrixB", "ch": ch, "bw_mhz": bw, "case": cname, "snap_file": snap_rel},
            )
            bh.append_v2_record(args.out, rec)
            print(f"  {rec['label']}: med={rec['median_mbps']} Mbps | PER={rec['tx_per_pct']}% | cli={rec['rssi_client_dbm']} | ap={rec['rssi_ap_4ch']}")
    finally:
        p3.wifi_disconnect()


def cmd_e8_primaries(args: argparse.Namespace) -> None:
    modem = p3.connect_modem()
    bh.ensure_speedd_running(modem)
    chans = [int(x) for x in args.channels.split(",")]
    order = bh.build_randomized_order(chans * args.rounds, seed=42)
    print(f"[E8] Ordem aleatória ({len(order)} pontos): {order}")
    for step, ch in enumerate(order, 1):
        p3.wifi_disconnect()
        # Recalibrate target primary channel cleanly inside its 160 MHz block
        switch_channel_native(modem, ch, 80)
        switch_channel_native(modem, ch, 160)
        p3.wifi_connect(args.ssid, wait_s=5.0)
        try:
            for mcs_name in ("AUTO", "2S-M9"):
                rec = p3.measure_point(
                    modem,
                    label=f"E8_S{step:02d}_CH{ch}_{mcs_name}",
                    rate_name=mcs_name,
                    reps=2,
                    secs=args.secs,
                    warmup=args.warmup,
                    proto=args.proto,
                    extra={"experiment": "E8", "step": step, "prim_ch": ch},
                )
                bh.append_v2_record(args.out, rec)
                print(f"  [E8 {step}/{len(order)}] CH{ch} {mcs_name}: med={rec['median_mbps']} Mbps | PER={rec['tx_per_pct']}% | mib={rec['runs'][-1].get('mib')}")
        finally:
            p3.wifi_disconnect()


def cmd_dfs_audit(args: argparse.Namespace) -> None:
    modem = p3.connect_modem()
    out = modem.run_shell(
        [
            "dmesg -c >/dev/null 2>&1 || true",
            "for c in ShowDfsRDMode ShowDfsCh ShowDfsBw ShowDfsRegion ShowDfsNOP; do /usr/sbin/iwpriv rai0 set ${c}=1; done",
            "/usr/sbin/iwpriv rai0 show txpwr",
            "dmesg",
        ],
        timeout=15.0,
    )
    print(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="Runner da Fase 4 — Observação Nativa 5 GHz (JSONL v2)")
    ap.add_argument("--ssid", default=os.environ.get("NX620V_WIFI_SSID", ""))
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--secs", type=int, default=8)
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--proto", choices=["tcp_dl", "udp_dl"], default="tcp_dl")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pa = sub.add_parser("matrix-a")
    pa.add_argument("--channels", default="36,48,52,64,100,116,149,161")
    pa.add_argument("--bws", default="80")

    pb = sub.add_parser("matrix-b")
    pb.add_argument("--channel", type=int, default=100)
    pb.add_argument("--bw", type=int, choices=[80, 160], default=160)

    pe8 = sub.add_parser("e8-primaries")
    pe8.add_argument("--channels", default="100,108,116")
    pe8.add_argument("--rounds", type=int, default=2)

    sub.add_parser("dfs-audit")

    args = ap.parse_args()
    {"matrix-a": cmd_matrix_a, "matrix-b": cmd_matrix_b, "e8-primaries": cmd_e8_primaries, "dfs-audit": cmd_dfs_audit}[args.cmd](args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
