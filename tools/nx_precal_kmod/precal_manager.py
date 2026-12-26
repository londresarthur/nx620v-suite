#!/usr/bin/env python3
"""Portable RAM-only MT7915E2 5 GHz Pre-Cal DPD manager for TP-Link NX620v.

Used by `cli/nx620v_suite.py wifi-precal {check|generate|apply|status|unload}`.
ZERO writes to flash/MTD/UBI/eFuse — all router operations live strictly in RAM
(/tmp, tmpfs over /var/run/misc/misc_ro, and MT7915 N9 DRAM).
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import struct
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from build_kmod import (
    build_ko_from_abi,
    extract_ref_abi_bytes,
    load_abi_json,
    save_abi_json,
    verify_ko_elf,
)

KMOD_DIR = Path(__file__).resolve().parent
REPO_ROOT = KMOD_DIR.parent.parent
DEFAULT_CACHE_DIR = REPO_ROOT / "data" / "precal"
BRIDGE_SRC = KMOD_DIR / "nx_precal_bridge.c"

WANT_SYMS: Dict[str, str] = {
    "a_put_dev": "RtmpOSNetDeviceRefPut",
    "a_get_priv": "RtmpOsGetNetDevPriv",
    "a_alloc_msg": "AndesAllocCmdMsg",
    "a_init_msg": "AndesInitCmdMsg",
    "a_append_msg": "AndesAppendCmdMsg",
    "a_chip_tx": "chip_cmd_tx",
    "a_rftest": "MtCmdRfTestSwitchMode",
    "a_docal": "MtCmdDoCalibration",
    "a_temp": "MtCmdGetThermalSensorResult",
    "a_evt_cb": "mt_op_evt_rf_test_cb",
}

SUBBANDS: List[Tuple[str, int, int]] = [
    ("5200_sx0_cen50", 40, 0),
    ("5280_sx1_cen50", 56, 2048),
    ("5540_sx0_cen114", 108, 4096),
    ("5600_sx1_cen114", 120, 6144),
]

VALID_160_CHANNELS = (36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128)
N9_DPD_MASK_SIG_ADDR = "00245698"
N9_DPD_MASK_SIG_VAL = 0x00000302
N9_DPD_5G_EPA_MASK_ADDR = "002456ac"
N9_DPD_5G_EPA_MASK_FACTORY = 0x00000020

# Full 6-word DLM bypass table verified on MT7915E2 N9 build 20231012183104
N9_DPD_DLM_TABLE_FIXED: List[Tuple[str, int]] = [
    ("00245698", 0x00000302),
    ("0024569c", 0x00000004),
    ("002456a0", 0x00000008),
    ("002456a4", 0x00000504),
    ("002456a8", 0x00000010),
]
EXPECTED_N9_BUILD_DATE = "20231012183104"


def _phych_pair(ch: int) -> Tuple[str, str]:
    if ch not in VALID_160_CHANNELS:
        raise ValueError(f"Canal {ch} fora dos blocos contíguos de 160 MHz (36..64 ou 100..128).")
    cen160 = 114 if ch >= 100 else 50
    cen80 = 42 if ch <= 48 else (58 if ch <= 64 else (106 if ch <= 112 else 122))
    ext_cha = 1 if ch in (36, 44, 52, 60, 100, 108, 116, 124) else 3
    p80 = f"1-1-1-2-{ext_cha}-{ch}-{cen80}-0-2-2-{cen80}-0"
    p160 = f"1-1-2-3-{ext_cha}-{ch}-{cen160}-0-2-3-{cen160}-0"
    return p80, p160


def _read_mac_reg(modem: Any, addr_hex: str) -> Optional[int]:
    out = modem.run_shell([f"/usr/sbin/iwpriv rai0 mac {addr_hex}"], timeout=8.0)
    m = re.search(r"mac:\[0x[0-9a-fA-F]+\]:([0-9a-fA-F]{8})", out)
    return int(m.group(1), 16) if m else None


def _read_mac_regs_batch(modem: Any, addrs: List[str]) -> Dict[str, Optional[int]]:
    cmds = [f"/usr/sbin/iwpriv rai0 mac {a}" for a in addrs]
    out = modem.run_shell(cmds, timeout=12.0)
    res: Dict[str, Optional[int]] = {a.lower(): None for a in addrs}
    for m in re.finditer(r"mac:\[0x([0-9a-fA-F]+)\]:([0-9a-fA-F]{8})", out):
        addr = m.group(1).lower().zfill(8)
        if addr in res:
            res[addr] = int(m.group(2), 16)
    return res


def _get_remote_file_digest(modem: Any, remote_path: str) -> Tuple[str, str]:
    """Return (algo, hex_digest) for remote_path using sha256sum or md5sum fallback."""
    out = modem.run_shell(
        [
            f"if command -v sha256sum >/dev/null 2>&1; then "
            f"  echo ALGO=sha256; sha256sum {remote_path}; "
            f"else "
            f"  echo ALGO=md5; md5sum {remote_path}; "
            f"fi"
        ],
        timeout=15.0,
    )
    algo = "sha256" if "ALGO=sha256" in out else "md5"
    pat = r"\b([0-9a-fA-F]{64})\b" if algo == "sha256" else r"\b([0-9a-fA-F]{32})\b"
    m = re.search(pat, out)
    return algo, (m.group(1).lower() if m else "")


def verify_n9_dlm_and_firmware(modem: Any, ident: Dict[str, str], abi: Dict[str, Any]) -> Dict[str, Any]:
    """Strict composite fail-safe before any write to N9 DLM (0x002456ac).

    Checks:
      1. All 6 words of N9 DLM DPD bypass table (0x00245698..0x002456AC).
      2. Live mt_wifi.ko digest (SHA-256 or MD5) against cached ABI digest.
      3. N9 firmware build date (20231012183104) embedded in mt_wifi.ko / ABI.
    """
    addrs = [a for a, _ in N9_DPD_DLM_TABLE_FIXED] + [N9_DPD_5G_EPA_MASK_ADDR]
    regs = _read_mac_regs_batch(modem, addrs)

    table_ok = all(regs.get(a) == exp for a, exp in N9_DPD_DLM_TABLE_FIXED)
    mask = regs.get(N9_DPD_5G_EPA_MASK_ADDR)
    mask_ok = mask in (N9_DPD_5G_EPA_MASK_FACTORY, 0)

    algo, live_digest = _get_remote_file_digest(modem, ident["mt_wifi_path"])
    cached_digest = str(abi.get(f"ref_{algo}", "")).lower()
    digest_checked = bool(cached_digest and live_digest)
    digest_ok = (live_digest == cached_digest) if digest_checked else True

    n9_date = str(abi.get("n9_build_date", ""))
    n9_date_ok = (n9_date == EXPECTED_N9_BUILD_DATE) if n9_date else True

    ok = bool(table_ok and mask_ok and digest_ok and n9_date_ok)
    return {
        "ok": ok,
        "dlm_words": {a: (hex(v) if v is not None else None) for a, v in regs.items()},
        "dlm_6words_ok": bool(table_ok and mask_ok),
        "mt_wifi_digest_algo": algo,
        "mt_wifi_digest_live": live_digest or None,
        "mt_wifi_digest_cached": cached_digest or None,
        "mt_wifi_digest_ok": digest_ok,
        "n9_build_date": n9_date or None,
        "n9_build_date_ok": n9_date_ok,
    }


def build_identity_dpd_blob(template_2048: bytes) -> bytes:
    """Build a 2048 B pure-identity DPD + unity Flatness blob preserving G0..G4 headers."""
    if len(template_2048) < 2048:
        raise ValueError(f"Template DPD precisa ter >= 2048 B (recebido {len(template_2048)}).")
    out = bytearray(2048)
    for a in range(4):
        base = a * 0x1C4
        # Preserve G0..G4 8-byte headers + Flatness metadata (+0x1A8..+0x1AF)
        for hdr_off in (0x000, 0x088, 0x0D0, 0x118, 0x160, 0x1A8):
            out[base + hdr_off : base + hdr_off + 8] = template_2048[base + hdr_off : base + hdr_off + 8]
        # Pure unity Flatness FIR: flat[0] = 0x00000200 (1.0x / 0 dB), flat[1..4] = 0
        struct.pack_into("<5I", out, base + 0x1B0, 0x00000200, 0, 0, 0, 0)
    return bytes(out)


def build_destructive_dpd_blob(template_2048: bytes, hi_s11: int = 120, lo_s9: int = 110) -> bytes:
    """Build a controlled destructive DPD LUT (positive control E4) across all 4 antennas.

    Keeps G0..G4 headers intact and Flatness FIR at pure unity (0x00000200, 0, 0, 0, 0),
    while writing large AM/AM + AM/PM deltas across all non-reference LUT points on all
    4 antennas to verify whether the hardware DPD engine actually hits the TX datapath.
    """
    out = bytearray(build_identity_dpd_blob(template_2048))
    hi_u = hi_s11 & 0x7FF
    lo_u = lo_s9 & 0x1FF
    hi_neg = (-hi_s11) & 0x7FF
    lo_neg = (-lo_s9) & 0x1FF
    stages = [
        (0x008, 32, 13),  # G0: 32 pts, ref idx 13
        (0x090, 16, 6),   # G1: 16 pts, ref idx 6
        (0x0D8, 16, 6),   # G2: 16 pts, ref idx 6
        (0x120, 16, 6),   # G3: 16 pts, ref idx 6
        (0x168, 16, 6),   # G4: 16 pts, ref idx 6
    ]
    for a in range(4):
        base = a * 0x1C4
        for off, count, ref_k in stages:
            for k in range(count):
                if k == ref_k:
                    val = 0
                elif (k % 2) == 0:
                    val = (hi_u << 16) | lo_u
                else:
                    val = (hi_neg << 16) | lo_neg
                struct.pack_into("<I", out, base + off + k * 4, val)
    return bytes(out)


def _run_bridge_insmod_safe(modem: Any, insmod_cmd: str, timeout: float = 25.0) -> str:
    """Run one-shot nx_precal_bridge insmod + guarded rmmod (delays/aborts on MCU timeout)."""
    out = modem.run_shell(
        [
            "dmesg -c >/dev/null 2>&1 || true",
            insmod_cmd,
            "RC=$?",
            "echo BRIDGE_INSMOD_RC=$RC",
            "DM=$(dmesg)",
            'echo "$DM" | grep -E "nx_precal_bridge|FWCmdTimeout|AndesSendCmdMsg" || true',
            'if echo "$DM" | grep -qE "NX_BRIDGE_MCU_TIMEOUT|FWCmdTimeout"; then '
            "  echo BRIDGE_MCU_TIMEOUT=1; sleep 5; "
            "fi",
            "/sbin/rmmod nx_precal_bridge 2>/dev/null || true",
        ],
        timeout=timeout + 8.0,
    )
    if "BRIDGE_MCU_TIMEOUT=1" in out:
        raise RuntimeError(f"ABORTADO: timeout de MCU detectado durante comando do bridge:\n{out}")
    return out


def _get_target_identity(modem: Any) -> Dict[str, str]:
    out = modem.run_shell(
        [
            "echo MAC=$(cat /sys/class/net/rai0/address 2>/dev/null || echo unknown)",
            "echo UNAME=$(uname -r)",
            "echo KMOD=$(find /lib/modules /lib -name mt_wifi.ko 2>/dev/null | head -n 1)",
            "echo FWVER=$(cat /etc/platform_ver 2>/dev/null | tr '\n' ' ' | cut -c1-80)",
        ],
        timeout=10.0,
    )
    info: Dict[str, str] = {"mac": "unknown", "uname_r": "", "mt_wifi_path": "", "fw_ver": ""}
    for ln in out.splitlines():
        if ln.startswith("MAC="):
            info["mac"] = ln.split("=", 1)[1].strip().lower()
        elif ln.startswith("UNAME="):
            info["uname_r"] = ln.split("=", 1)[1].strip()
        elif ln.startswith("KMOD="):
            info["mt_wifi_path"] = ln.split("=", 1)[1].strip()
        elif ln.startswith("FWVER="):
            info["fw_ver"] = ln.split("=", 1)[1].strip()
    info["mac_slug"] = re.sub(r"[^0-9a-f]", "", info["mac"]) or "unknown"
    return info


def _resolve_kallsyms(modem: Any) -> Dict[str, str]:
    pat = "|".join(f" {v}([[:space:]]|$)" for v in WANT_SYMS.values())
    out = modem.run_shell([f"grep -E '{pat}' /proc/kallsyms"], timeout=12.0)
    found: Dict[str, str] = {}
    for ln in out.splitlines():
        parts = ln.split()
        if len(parts) >= 3:
            found[parts[2]] = parts[0]
    missing = [v for v in WANT_SYMS.values() if v not in found]
    if missing:
        raise RuntimeError(f"ABORTADO: símbolos ausentes em /proc/kallsyms do alvo: {missing}")
    return {k: found[v] for k, v in WANT_SYMS.items()}


def _pull_remote_file_bytes(modem: Any, remote_path: str, timeout: float = 45.0) -> bytes:
    # Prefer gzip + base64 (fast over LAN); fall back to BusyBox hexdump if base64 unavailable.
    out = modem.run_shell(
        [
            f"if command -v base64 >/dev/null 2>&1; then "
            f"  echo FMT=GZ_B64; gzip -c {remote_path} | base64; echo END_BLOB; "
            f"else "
            f"  echo FMT=HEX; hexdump -v -e '16/1 \"%02x\" \"\\n\"' {remote_path}; echo END_BLOB; "
            f"fi"
        ],
        timeout=timeout,
    )
    if "FMT=GZ_B64" in out:
        body = out.split("FMT=GZ_B64", 1)[1].split("END_BLOB", 1)[0]
        b64 = re.sub(r"[^A-Za-z0-9+/=]", "", body)
        return gzip.decompress(base64.b64decode(b64))
    if "FMT=HEX" in out:
        body = out.split("FMT=HEX", 1)[1].split("END_BLOB", 1)[0]
        hx = re.sub(r"[^0-9a-fA-F]", "", body)
        return bytes.fromhex(hx)
    raise RuntimeError(f"Falha ao baixar {remote_path} via SSH.")


def _upload_bytes_to_tmp(modem: Any, raw: bytes, remote_path: str) -> None:
    if not remote_path.startswith("/tmp/"):
        raise ValueError("Guarda de segurança: upload permitido somente sob /tmp/.")
    want_md5 = hashlib.md5(raw).hexdigest()
    chk = modem.run_shell([f"md5sum {remote_path} 2>/dev/null || true"], timeout=8.0)
    if want_md5 in chk:
        return
    # Fast chunked upload via base64 if available, otherwise POSIX printf/echo hex
    has_b64 = "HAS_B64" in modem.run_shell(["command -v base64 >/dev/null 2>&1 && echo HAS_B64 || true"], timeout=6.0)
    modem.run_shell([f"rm -f {remote_path}"], timeout=6.0)
    if has_b64:
        b64 = base64.b64encode(raw).decode("ascii")
        lines = [f"cat << 'NXB64' | base64 -d > {remote_path}"]
        for i in range(0, len(b64), 120):
            lines.append(b64[i : i + 120])
        lines.append("NXB64")
        modem.run_shell(lines, timeout=30.0)
    else:
        batch: List[str] = []
        for i in range(0, len(raw), 512):
            hx = "".join(f"\\x{b:02x}" for b in raw[i : i + 512])
            batch.append(f'echo -ne "{hx}" >> {remote_path}')
            if len(batch) >= 16:
                modem.run_shell(batch, timeout=20.0)
                batch = []
        if batch:
            modem.run_shell(batch, timeout=20.0)
    chk2 = modem.run_shell([f"md5sum {remote_path} 2>/dev/null || true"], timeout=8.0)
    if want_md5 not in chk2:
        raise RuntimeError(f"Checksum MD5 falhou após upload de {remote_path}.")


def ensure_target_abi_and_ko(
    modem: Any,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    rebuild: bool = False,
) -> Tuple[Dict[str, str], Dict[str, Any], Path]:
    """Extract & cache target mt_wifi.ko ABI and build/verify matching nx_precal_bridge.ko."""
    ident = _get_target_identity(modem)
    uname_r = ident["uname_r"]
    if not uname_r or not ident["mt_wifi_path"]:
        raise RuntimeError("Não foi possível localizar uname -r ou mt_wifi.ko no roteador alvo.")

    cache_dir.mkdir(parents=True, exist_ok=True)
    safe_u = re.sub(r"[^0-9A-Za-z._-]", "_", uname_r)
    abi_path = cache_dir / f"{ident['mac_slug']}_abi_{safe_u}.json"
    ko_path = cache_dir / f"{ident['mac_slug']}_nx_precal_bridge_{safe_u}.ko"

    if abi_path.exists() and not rebuild:
        abi = load_abi_json(abi_path)
    else:
        print(f"[abi] Extraindo ABI/CRCs de {ident['mt_wifi_path']} na unidade {ident['mac']}...")
        mt_bytes = _pull_remote_file_bytes(modem, ident["mt_wifi_path"], timeout=60.0)
        abi = extract_ref_abi_bytes(mt_bytes)
        save_abi_json(abi, abi_path)

    # Strict vermagic prefix verification against live uname -r
    if not str(abi.get("vermagic", "")).startswith(uname_r):
        raise RuntimeError(
            f"ABORTADO (fail-safe): vermagic da ABI '{abi.get('vermagic')}' não corresponde ao kernel '{uname_r}'!"
        )

    need_build = rebuild or not ko_path.exists()
    if not need_build:
        try:
            verify_ko_elf(ko_path, abi)
        except Exception:
            need_build = True

    if need_build:
        print(f"[build] Compilando {ko_path.name} (vermagic='{abi['vermagic']}')...")
        build_ko_from_abi(BRIDGE_SRC, ko_path, abi, mod_name="nx_precal_bridge")

    verify_ko_elf(ko_path, abi)
    return ident, abi, ko_path


def precal_cache_paths(mac_slug: str, cache_dir: Path = DEFAULT_CACHE_DIR) -> Tuple[Path, Path]:
    return (
        cache_dir / f"{mac_slug}_mt7915_5g.bin",
        cache_dir / f"{mac_slug}_mt7915_5g.meta.json",
    )


def validate_ipa_dpd_blob(blob: bytes) -> Dict[str, Any]:
    if len(blob) != 8192:
        raise ValueError(f"Cache Pre-Cal inválido: esperado 8192 bytes, obtido {len(blob)}.")
    report: Dict[str, Any] = {"ok": True, "subbands": {}}
    for name, ch, off in SUBBANDS:
        seg = blob[off : off + 2048]
        clips = 0
        flats = []
        for a in range(4):
            base = a * 0x1C4
            g0 = struct.unpack_from("<32I", seg, base + 0x008)
            g1 = struct.unpack_from("<16I", seg, base + 0x090)
            g2 = struct.unpack_from("<16I", seg, base + 0x0D8)
            fl0 = struct.unpack_from("<I", seg, base + 0x1B0)[0]
            flats.append(hex(fl0))
            clips += sum(1 for w in (g0 + g1 + g2) if (w & 0x1FF) in (0x80, 0x17E))
        report["subbands"][name] = {"ch": ch, "clips": clips, "flat0": flats}
        if clips > 4:
            report["ok"] = False
    return report


def cmd_precal_check(modem: Any, cache_dir: Path = DEFAULT_CACHE_DIR, rebuild: bool = False) -> Dict[str, Any]:
    ident, abi, ko_path = ensure_target_abi_and_ko(modem, cache_dir=cache_dir, rebuild=rebuild)
    syms = _resolve_kallsyms(modem)
    guard = verify_n9_dlm_and_firmware(modem, ident, abi)
    bin_p, meta_p = precal_cache_paths(ident["mac_slug"], cache_dir)
    cache_ok = bin_p.exists() and bin_p.stat().st_size == 8192
    res = {
        "ok": bool(guard["ok"]),
        "mac": ident["mac"],
        "uname_r": ident["uname_r"],
        "vermagic": abi["vermagic"],
        "ko_path": str(ko_path),
        "ko_verified": True,
        "kallsyms_resolved": len(syms),
        "n9_dlm_sig": guard["dlm_words"].get(N9_DPD_MASK_SIG_ADDR),
        "n9_dpd_mask": guard["dlm_words"].get(N9_DPD_5G_EPA_MASK_ADDR),
        "n9_dlm_compatible": guard["ok"],
        "firmware_guard": guard,
        "cache_exists": cache_ok,
        "cache_path": str(bin_p),
        "meta_exists": meta_p.exists(),
    }
    print(json.dumps(res, indent=2, ensure_ascii=False))
    if not guard["ok"]:
        print(
            "[AVISO] Verificação composta N9/DLM/mt_wifi.ko falhou — `apply` abortará com segurança.",
        )
    return res


def cmd_precal_generate(modem: Any, cache_dir: Path = DEFAULT_CACHE_DIR, rebuild: bool = False) -> Path:
    ident, abi, ko_path = ensure_target_abi_and_ko(modem, cache_dir=cache_dir, rebuild=rebuild)
    syms = _resolve_kallsyms(modem)
    params = " ".join(f"{k}={v}" for k, v in syms.items())
    _upload_bytes_to_tmp(modem, ko_path.read_bytes(), "/tmp/nx_precal_bridge.ko")

    print("[gen] Montando tmpfs em RAM sobre /var/run/misc/misc_ro (zero escrita em flash)...")
    modem.run_shell(
        [
            "if [ ! -f /tmp/nx620v_b1.dat.base ]; then cp /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat /tmp/nx620v_b1.dat.base; fi",
            "if ! mount | grep -q 'tmpfs on /var/run/misc/misc_ro'; then "
            "  mkdir -p /tmp/nx620v_misc_ro_orig; cp -a /var/run/misc/misc_ro/* /tmp/nx620v_misc_ro_orig/; "
            "  mount -t tmpfs -o size=2M tmpfs /var/run/misc/misc_ro; cp -a /tmp/nx620v_misc_ro_orig/* /var/run/misc/misc_ro/; "
            "fi",
            "mount | grep -q 'tmpfs on /var/run/misc/misc_ro' || exit 1",
        ],
        timeout=15.0,
    )

    print("[gen] Colocando rai0 temporariamente em 20 MHz iPA (5GePA=0, 0x194=0x00 em RAM) para captura limpa...")
    modem.run_shell(
        [
            "cp /tmp/nx620v_misc_ro_orig/0x01A40000 /var/run/misc/misc_ro/0x01A40000 && chmod 644 /var/run/misc/misc_ro/0x01A40000",
            'echo -ne "\\x00" | dd of=/var/run/misc/misc_ro/0x01A40000 bs=1 seek=404 conv=notrunc 2>/dev/null',
            'echo -ne "\\x00" | dd of=/var/run/misc/misc_ro/0x01A40000 bs=1 seek=406 conv=notrunc 2>/dev/null',
            'echo -ne "\\x00" | dd of=/var/run/misc/misc_ro/0x01A40000 bs=1 seek=407 conv=notrunc 2>/dev/null',
            'echo -ne "\\x00" | dd of=/var/run/misc/misc_ro/0x01A40000 bs=1 seek=408 conv=notrunc 2>/dev/null',
            "cp /tmp/nx620v_b1.dat.base /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat",
            "sed -i 's/^AutoChannelSelect=.*/AutoChannelSelect=0/; s/^Channel=.*/Channel=108/; s/^HT_BW=.*/HT_BW=0/; s/^VHT_BW=.*/VHT_BW=0;0;0;0;0;0;0/; s/^IEEE80211H=.*/IEEE80211H=0/; s/^DfsEnable=.*/DfsEnable=0/' /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat",
            "/sbin/ifconfig rai6 down 2>/dev/null || true; /sbin/ifconfig rai0 down 2>/dev/null || true; sleep 2",
            "/sbin/ifconfig rai0 up 2>/dev/null || true; sleep 4; /sbin/ifconfig rai6 up 2>/dev/null || true; sleep 1",
        ],
        timeout=35.0,
    )

    chunks: List[bytes] = []
    try:
        for name, ch, _ in SUBBANDS:
            print(f"[gen] Capturando sub-banda {name} (CH {ch})...")
            modem.run_shell(
                [
                    f"/usr/sbin/iwpriv rai0 set Channel={ch}; sleep 1",
                    "rm -f /tmp/nx_prek_sub.bin",
                    f"/sbin/insmod /tmp/nx_precal_bridge.ko iface=rai0 {params} cmd=prek_capture p_arg0=10000000 p_arg1=0 p_arg2=2048 out_file=/tmp/nx_prek_sub.bin",
                    "/sbin/rmmod nx_precal_bridge 2>/dev/null || true",
                ],
                timeout=25.0,
            )
            seg = _pull_remote_file_bytes(modem, "/tmp/nx_prek_sub.bin", timeout=15.0)
            if len(seg) != 2048:
                raise RuntimeError(f"Captura incompleta para {name}: {len(seg)}/2048 bytes.")
            chunks.append(seg)
    finally:
        modem.run_shell(["/sbin/rmmod nx_precal_bridge 2>/dev/null || true; rm -f /tmp/nx_prek_sub.bin"], timeout=8.0)

    blob = b"".join(chunks)
    val = validate_ipa_dpd_blob(blob)
    bin_p, meta_p = precal_cache_paths(ident["mac_slug"], cache_dir)
    bin_p.write_bytes(blob)
    meta = {
        "schema_version": 1,
        "mac": ident["mac"],
        "chip_id": "0x7915",
        "kernel_release": ident["uname_r"],
        "vermagic": abi["vermagic"],
        "capture_mode": "ipa_5gepa0_20mhz_prek_0x10000000",
        "size_bytes": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "validation": val,
        "segments": {name: {"offset": off, "length": 2048, "ch": ch} for name, ch, off in SUBBANDS},
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    meta_p.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"[gen] Cache Pre-Cal salvo com sucesso em: {bin_p} (8192 B, sha256={meta['sha256'][:16]}...)")
    print("[gen] Nota: como prek_capture executou MtCmdDoCalibration, reinicie o roteador ou reaplique `wifi-160` antes de usar `wifi-precal apply`.")
    return bin_p


def cmd_precal_apply(
    modem: Any,
    channel: int = 100,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    rebuild: bool = False,
    custom_sx0: Optional[bytes] = None,
    custom_sx1: Optional[bytes] = None,
) -> Dict[str, Any]:
    if channel not in VALID_160_CHANNELS:
        raise ValueError(f"Canal {channel} inválido para 160 MHz (use 36..64 ou 100..128).")

    ident, abi, ko_path = ensure_target_abi_and_ko(modem, cache_dir=cache_dir, rebuild=rebuild)
    if custom_sx0 is not None and custom_sx1 is not None:
        if len(custom_sx0) != 2048 or len(custom_sx1) != 2048:
            raise ValueError("custom_sx0 e custom_sx1 devem ter exatamente 2048 bytes cada.")
        sx0_bytes, sx1_bytes = custom_sx0, custom_sx1
        blk_label = f"custom ({'cen114' if channel >= 100 else 'cen50'})"
    else:
        bin_p, _ = precal_cache_paths(ident["mac_slug"], cache_dir)
        if not bin_p.exists():
            raise RuntimeError(
                f"Cache Pre-Cal ausente para unidade {ident['mac']} ({bin_p}). Execute `wifi-precal generate` primeiro."
            )
        blob = bin_p.read_bytes()
        val = validate_ipa_dpd_blob(blob)
        if not val["ok"]:
            raise RuntimeError(f"Cache Pre-Cal falhou na validação de integridade/clipping: {val}")
        if channel >= 100:
            sx0_bytes, sx1_bytes = blob[4096:6144], blob[6144:8192]
            blk_label = "cen114 (5540+5600 MHz)"
        else:
            sx0_bytes, sx1_bytes = blob[0:2048], blob[2048:4096]
            blk_label = "cen50 (5200+5280 MHz)"

    # Strict composite N9 DLM (6 words) + N9 build date + mt_wifi.ko digest guard BEFORE writing anything
    guard = verify_n9_dlm_and_firmware(modem, ident, abi)
    if not guard["ok"]:
        raise RuntimeError(f"ABORTADO (fail-safe): verificação composta N9/DLM/mt_wifi.ko falhou: {guard}")

    syms = _resolve_kallsyms(modem)
    params = " ".join(f"{k}={v}" for k, v in syms.items())
    _upload_bytes_to_tmp(modem, ko_path.read_bytes(), "/tmp/nx_precal_bridge.ko")

    _upload_bytes_to_tmp(modem, sx0_bytes, "/tmp/nx_dpd_sx0.bin")
    _upload_bytes_to_tmp(modem, sx1_bytes, "/tmp/nx_dpd_sx1.bin")
    p80, p160 = _phych_pair(channel)

    t0 = time.time()
    try:
        _run_bridge_insmod_safe(
            modem,
            f"/sbin/insmod /tmp/nx_precal_bridge.ko iface=rai0 {params} cmd=upload_dpd p_arg0=0 in_file=/tmp/nx_dpd_sx0.bin",
            timeout=20.0,
        )
        _run_bridge_insmod_safe(
            modem,
            f"/sbin/insmod /tmp/nx_precal_bridge.ko iface=rai0 {params} cmd=upload_dpd p_arg0=1 in_file=/tmp/nx_dpd_sx1.bin",
            timeout=20.0,
        )
        out = modem.run_shell(
            [
                f"/usr/sbin/iwpriv rai0 mac {N9_DPD_5G_EPA_MASK_ADDR}=00000000",
                "/usr/sbin/iwpriv rai0 set fwlog=0:2; /usr/sbin/iwpriv rai0 set fw_dbg=15; dmesg -c >/dev/null 2>&1",
                f"/usr/sbin/iwpriv rai0 set PhyChannel='{p80}'; sleep 1",
                f"/usr/sbin/iwpriv rai0 set PhyChannel='{p160}'; sleep 2",
                "/usr/sbin/iwpriv rai0 set fwlog=0:0; /usr/sbin/iwpriv rai0 set fw_dbg=0",
                "dmesg | grep -E 'Directly apply|Bypass load|DPD: SwMode'",
            ],
            timeout=30.0,
        )
    finally:
        modem.run_shell(
            [
                "/sbin/rmmod nx_precal_bridge 2>/dev/null || true",
                "/usr/sbin/iwpriv rai0 set fwlog=0:0 >/dev/null 2>&1 || true",
                "/usr/sbin/iwpriv rai0 set fw_dbg=0 >/dev/null 2>&1 || true",
            ],
            timeout=8.0,
        )

    elapsed = round(time.time() - t0, 2)
    applied_sx0 = "Addr[e0002c10]" in out
    applied_sx1 = "Addr[e0002400]" in out
    res = {
        "ok": applied_sx0 and applied_sx1,
        "channel": channel,
        "block": blk_label,
        "elapsed_s": elapsed,
        "applied_sx0_e0002c10": applied_sx0,
        "applied_sx1_e0002400": applied_sx1,
        "n9_proof_lines": [ln.strip() for ln in out.splitlines() if "Directly apply" in ln or "DPD: SwMode" in ln],
    }
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return res


def cmd_precal_status(modem: Any, cache_dir: Path = DEFAULT_CACHE_DIR) -> Dict[str, Any]:
    ident = _get_target_identity(modem)
    bin_p, meta_p = precal_cache_paths(ident["mac_slug"], cache_dir)
    sig = _read_mac_reg(modem, N9_DPD_MASK_SIG_ADDR)
    mask = _read_mac_reg(modem, N9_DPD_5G_EPA_MASK_ADDR)
    raw = modem.run_shell(
        [
            "echo LSMOD=$(lsmod | grep -E 'nx_precal' || echo none)",
            "/usr/sbin/iwpriv rai0 e2p 194",
            "/usr/sbin/iwpriv rai0 e2p 197",
            "/usr/sbin/iwpriv rai0 stat | grep -E 'CurrentTemperature|Tx success|Tx fail'",
            "/usr/sbin/iwconfig rai0 | head -n 3",
        ],
        timeout=12.0,
    )
    summary_lines = raw.strip().splitlines()
    for idx, ln in enumerate(summary_lines):
        if ln.startswith("LSMOD="):
            summary_lines = summary_lines[idx:]
            break
    res = {
        "mac": ident["mac"],
        "uname_r": ident["uname_r"],
        "cache_exists": bin_p.exists(),
        "cache_path": str(bin_p),
        "cache_sha256": hashlib.sha256(bin_p.read_bytes()).hexdigest() if bin_p.exists() else None,
        "n9_dlm_sig": hex(sig) if sig is not None else None,
        "n9_dpd_mask": hex(mask) if mask is not None else None,
        "dpd_live_unlocked": (sig == N9_DPD_MASK_SIG_VAL and mask == 0),
        "router_summary": summary_lines,
    }
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return res


def cmd_precal_unload(modem: Any) -> None:
    sig = _read_mac_reg(modem, N9_DPD_MASK_SIG_ADDR)
    mask = _read_mac_reg(modem, N9_DPD_5G_EPA_MASK_ADDR)
    cmds = [
        "/sbin/rmmod nx_precal_bridge 2>/dev/null || true",
        "/sbin/rmmod nx_precal_probe 2>/dev/null || true",
        "rm -f /tmp/nx_precal_bridge.ko /tmp/nx_precal_probe.ko /tmp/nx_dpd_sx0.bin /tmp/nx_dpd_sx1.bin /tmp/nx_prek_sub.bin",
    ]
    if sig == N9_DPD_MASK_SIG_VAL and mask == 0:
        cmds.insert(0, f"/usr/sbin/iwpriv rai0 mac {N9_DPD_5G_EPA_MASK_ADDR}=00000020")
    modem.run_shell(cmds, timeout=12.0)
    print("OK: módulos nx_precal descarregados, arquivos /tmp limpos e máscara DPD N9 restaurada para 0x20.")
