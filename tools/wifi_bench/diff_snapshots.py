#!/usr/bin/env python3
"""Bit-by-bit register diff analyzer for MT7915 / MT7975 RF snapshots.

Compares two snapshot dicts (e.g. 80 MHz vs 160 MHz, or WF_PHY Band 0 0x8308xxxx
vs Band 1 0x8309xxxx, or MT7975 wf0..1 vs wf2..3) and highlights changed bits.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple


def _hex_to_int(v: Any) -> int:
    if isinstance(v, dict):
        v = v.get("val", "0x0")
    return int(str(v), 16)


def changed_bits_list(xor_val: int) -> List[int]:
    return [b for b in range(32) if (xor_val >> b) & 1]


def diff_register_maps(map_a: Dict[str, Any], map_b: Dict[str, Any]) -> List[Dict[str, Any]]:
    keys = sorted(set(map_a.keys()) & set(map_b.keys()))
    diffs: List[Dict[str, Any]] = []
    for k in keys:
        va = _hex_to_int(map_a[k])
        vb = _hex_to_int(map_b[k])
        if va != vb:
            x = va ^ vb
            diffs.append(
                {
                    "reg": k,
                    "a": f"0x{va:08x}",
                    "b": f"0x{vb:08x}",
                    "xor": f"0x{x:08x}",
                    "bits": changed_bits_list(x),
                }
            )
    return diffs


def diff_phy_band0_vs_band1(mac_regs: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Compare Band 0 PHY (0x8308xxxx) against Band 1 PHY (0x8309xxxx) inside one snapshot."""
    b0: Dict[str, Any] = {}
    b1: Dict[str, Any] = {}
    for k, v in mac_regs.items():
        addr = int(k, 16)
        if (addr & 0xFFFF0000) == 0x83080000:
            b0[f"+0x{addr & 0xFFFF:04x}"] = v
        elif (addr & 0xFFFF0000) == 0x83090000:
            b1[f"+0x{addr & 0xFFFF:04x}"] = v
    return diff_register_maps(b0, b1)


def diff_rf_chains(rf_regs: Dict[str, Any], wf_a: int = 0, wf_b: int = 2) -> List[Dict[str, Any]]:
    """Compare MT7975 RFIC registers of chain wf_a vs wf_b inside one snapshot."""
    ma: Dict[str, Any] = {}
    mb: Dict[str, Any] = {}
    pa = f"wf{wf_a}:"
    pb = f"wf{wf_b}:"
    for k, v in rf_regs.items():
        if k.startswith(pa):
            ma[k[len(pa):]] = v
        elif k.startswith(pb):
            mb[k[len(pb):]] = v
    return diff_register_maps(ma, mb)


def format_diff_markdown(title: str, diffs: List[Dict[str, Any]]) -> str:
    if not diffs:
        return f"### {title}\n*(0 registradores divergentes)*\n"
    lines = [
        f"### {title} ({len(diffs)} divergências)",
        "",
        "| Registrador | Valor A | Valor B | XOR | Bits alterados |",
        "|---|---|---|---|---|",
    ]
    for d in diffs:
        bits = ", ".join(str(b) for b in d["bits"])
        lines.append(f"| `{d['reg']}` | `{d['a']}` | `{d['b']}` | `{d['xor']}` | `{bits}` |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Diff bit-a-bit entre dois snapshots RF JSON")
    ap.add_argument("snap_a", type=Path)
    ap.add_argument("snap_b", type=Path)
    args = ap.parse_args()
    a = json.loads(args.snap_a.read_text(encoding="utf-8"))
    b = json.loads(args.snap_b.read_text(encoding="utf-8"))
    print(format_diff_markdown("MAC/PHY/N9 Diff (A vs B)", diff_register_maps(a.get("mac_regs", {}), b.get("mac_regs", {}))))
    print(format_diff_markdown("MT7975 RFIC Diff (A vs B)", diff_register_maps(a.get("rf_regs", {}), b.get("rf_regs", {}))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
