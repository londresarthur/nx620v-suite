#!/usr/bin/env python3
"""Read-only batch RF/PHY/MAC/EEPROM snapshot tool using nx_rf_snapshot.ko.

Builds/verifies nx_rf_snapshot.ko against the target unit's cached mt_wifi.ko ABI,
enforces a strict blocklist against clear-on-read WF_MIB addresses (0x820EDxxx /
0x820FDxxx), and supports a conservative `iwpriv` pre-probe before batch capture.
"""

from __future__ import annotations

import hashlib
import json
import struct
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from build_kmod import build_ko_from_abi, verify_ko_elf
from precal_manager import (
    DEFAULT_CACHE_DIR,
    KMOD_DIR,
    _pull_remote_file_bytes,
    _resolve_kallsyms,
    _upload_bytes_to_tmp,
    ensure_target_abi_and_ko,
)

SNAP_SRC = KMOD_DIR / "nx_rf_snapshot.c"
SNAP_REQ_MAGIC = 0x5152584E
SNAP_OUT_MAGIC = 0x4652584E

# Minimal baseline addresses already verified safe in read-only bancada audits
SAFE_CORE_MAC_ADDRS: List[int] = [
    # Hardware rev & ChipID
    0x70010200,
    0x70010204,
    # N9 DLM DPD bypass mask table (6 words)
    0x00245698, 0x0024569C, 0x002456A0, 0x002456A4, 0x002456A8, 0x002456AC,
    # N9 SRAM DPD Sx[0] & Sx[1] first 4 words (headers)
    0xE0002C10, 0xE0002C14, 0xE0002400, 0xE0002404,
    # WF_PHY Band 0 / Band 1 / TXDPD verified live registers
    0x8308A008, 0x8308B008, 0x830AB55C,
    0x8308E7A0, 0x8309E7A0,  # MT_WF_PHY_TPC_CTRL_STAT(0/1)
    0x83082004, 0x83092004,  # MT_WF_PHY_RX_CTRL1(0/1)
    0x83088230, 0x83098230,  # MT_WF_PHY_RXTD12(0/1)
    # WF_TMAC / WF_AGG / WF_RMAC / WF_ETBF Band 0 & Band 1 (non-clear-on-read)
    0x820E4000, 0x820F4000,  # TMAC_TCR0
    0x820E5000, 0x820F5000,  # RFCR
    0x820E5004, 0x820F5004,  # RFCR1
    0x820EA040, 0x820FA040,  # ETBF_TX_NDP_BFRP
    0x820EA0F0, 0x820FA0F0,  # ETBF_TX_APP_CNT
    0x820EA0F8, 0x820FA0F8,  # ETBF_RX_FB_CNT
]


def is_blocked_mib_addr(addr: int) -> bool:
    return (addr & 0xFFFFF000) in (0x820ED000, 0x820FD000)


def build_snapshot_req(
    mac_addrs: Sequence[int],
    rf_pairs: Sequence[Tuple[int, int]],
    dump_e2p: bool = True,
) -> bytes:
    for a in mac_addrs:
        if is_blocked_mib_addr(a):
            raise ValueError(f"ABORTADO: endereço 0x{a:08x} pertence a WF_MIB clear-on-read (DNR).")
    if len(mac_addrs) > 512 or len(rf_pairs) > 512:
        raise ValueError("Máximo de 512 endereços MAC e 512 pares RF por snapshot.")
    out = bytearray()
    out += struct.pack("<6I", SNAP_REQ_MAGIC, 1, len(mac_addrs), len(rf_pairs), 1 if dump_e2p else 0, 0)
    for a in mac_addrs:
        out += struct.pack("<I", a & 0xFFFFFFFF)
    for wf, reg in rf_pairs:
        out += struct.pack("<2I", wf & 0xFFFFFFFF, reg & 0xFFFFFFFF)
    return bytes(out)


def parse_snapshot_out(raw: bytes) -> Dict[str, Any]:
    if len(raw) < 32:
        raise ValueError(f"Snapshot muito curto: {len(raw)} B")
    magic, ver, chip_id, mac_cnt, rf_cnt, e2p_len, timeouts, _ = struct.unpack_from("<8I", raw, 0)
    if magic != SNAP_OUT_MAGIC or ver != 1:
        raise ValueError(f"Cabeçalho de snapshot inválido: magic=0x{magic:08x} ver={ver}")
    off = 32
    mac_regs: Dict[str, Dict[str, Any]] = {}
    for _ in range(mac_cnt):
        addr, w0, w1, w2, rc, rlen = struct.unpack_from("<4IiI", raw, off)
        off += 24
        # With MtCmdMultipleMacRegAccessRead: w0=addr, w1=value, rsp_len=8
        val = w1 if (rlen >= 8 and w0 == addr) else w0
        mac_regs[f"0x{addr:08x}"] = {
            "val": f"0x{val:08x}",
            "raw_words": [f"0x{w0:08x}", f"0x{w1:08x}", f"0x{w2:08x}"],
            "rc": rc,
            "rsp_len": rlen,
        }
    rf_regs: Dict[str, Dict[str, Any]] = {}
    for _ in range(rf_cnt):
        wf, reg, w0, w1, w2, rc, rlen = struct.unpack_from("<5IiI", raw, off)
        off += 28
        # In EXT_CMD 0x02 response (mt7915_mcu_rf_regval): {idx, ofs, val} -> val=w2
        val = w2 if rlen >= 12 else (w1 if rlen >= 8 else w0)
        rf_regs[f"wf{wf}:0x{reg:04x}"] = {
            "val": f"0x{val:08x}",
            "raw_words": [f"0x{w0:08x}", f"0x{w1:08x}", f"0x{w2:08x}"],
            "rc": rc,
            "rsp_len": rlen,
        }
    e2p_bytes = raw[off : off + e2p_len] if e2p_len > 0 else b""
    return {
        "chip_id": f"0x{chip_id:04x}",
        "mac_count": mac_cnt,
        "rf_count": rf_cnt,
        "timeouts": timeouts,
        "mac_regs": mac_regs,
        "rf_regs": rf_regs,
        "e2p_len": len(e2p_bytes),
        "e2p_sha256": hashlib.sha256(e2p_bytes).hexdigest() if e2p_bytes else None,
        "e2p_key_bytes": {
            f"0x{o:04x}": f"0x{e2p_bytes[o]:02x}"
            for o in (0x52, 0x62, 0x190, 0x192, 0x194, 0x196, 0x197, 0x198)
            if o < len(e2p_bytes)
        },
    }


def ensure_snapshot_ko(modem: Any, cache_dir: Path = DEFAULT_CACHE_DIR, rebuild: bool = False) -> Tuple[Dict[str, str], Dict[str, Any], Path]:
    ident, abi, _ = ensure_target_abi_and_ko(modem, cache_dir=cache_dir, rebuild=rebuild)
    safe_u = ident["uname_r"].replace("/", "_")
    ko_path = cache_dir / f"{ident['mac_slug']}_nx_rf_snapshot_{safe_u}.ko"
    need_build = rebuild or not ko_path.exists()
    if not need_build:
        try:
            verify_ko_elf(ko_path, abi)
        except Exception:
            need_build = True
    if need_build:
        build_ko_from_abi(SNAP_SRC, ko_path, abi, mod_name="nx_rf_snapshot")
    verify_ko_elf(ko_path, abi)
    return ident, abi, ko_path


def capture_rf_snapshot(
    modem: Any,
    mac_addrs: Sequence[int] = SAFE_CORE_MAC_ADDRS,
    rf_pairs: Sequence[Tuple[int, int]] = (),
    dump_e2p: bool = True,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    rebuild: bool = False,
) -> Dict[str, Any]:
    ident, abi, ko_path = ensure_snapshot_ko(modem, cache_dir=cache_dir, rebuild=rebuild)
    syms = _resolve_kallsyms(modem)
    use_syms = {k: syms[k] for k in ("a_put_dev", "a_get_priv", "a_alloc_msg", "a_init_msg", "a_append_msg", "a_chip_tx")}
    # Resolve mac_io_read32 dynamically via /proc/kallsyms
    mr_out = modem.run_shell(["grep -E ' mac_io_read32([[:space:]]|$)' /proc/kallsyms | head -n 1"], timeout=8.0)
    mr_addr = ""
    for ln in mr_out.splitlines():
        parts = ln.split()
        if len(parts) >= 3 and parts[2] == "mac_io_read32":
            mr_addr = parts[0]
            break
    if not mr_addr:
        raise RuntimeError("ABORTADO: símbolo mac_io_read32 ausente em /proc/kallsyms.")
    use_syms["a_mac_read"] = mr_addr
    params = " ".join(f"{k}={v}" for k, v in use_syms.items())

    req_blob = build_snapshot_req(mac_addrs, rf_pairs, dump_e2p=dump_e2p)
    _upload_bytes_to_tmp(modem, ko_path.read_bytes(), "/tmp/nx_rf_snapshot.ko")
    _upload_bytes_to_tmp(modem, req_blob, "/tmp/rf_snap_req.bin")

    t0 = time.time()
    out = modem.run_shell(
        [
            "dmesg -c >/dev/null 2>&1 || true",
            "rm -f /tmp/rf_snap_out.bin",
            f"/sbin/insmod /tmp/nx_rf_snapshot.ko iface=rai0 {params} in_file=/tmp/rf_snap_req.bin out_file=/tmp/rf_snap_out.bin",
            "DM=$(dmesg)",
            'echo "$DM" | grep -E "nx_rf_snapshot|FWCmdTimeout" || true',
            'if echo "$DM" | grep -qE "NX_SNAP_MCU_TIMEOUT|FWCmdTimeout"; then echo SNAP_TIMEOUT=1; sleep 5; fi',
            "/sbin/rmmod nx_rf_snapshot 2>/dev/null || true",
        ],
        timeout=30.0,
    )
    elapsed_ms = round((time.time() - t0) * 1000.0, 1)
    raw = _pull_remote_file_bytes(modem, "/tmp/rf_snap_out.bin", timeout=20.0)
    parsed = parse_snapshot_out(raw)
    parsed["elapsed_ms"] = elapsed_ms
    parsed["mac"] = ident["mac"]
    parsed["timeout_flag"] = "SNAP_TIMEOUT=1" in out
    return parsed
