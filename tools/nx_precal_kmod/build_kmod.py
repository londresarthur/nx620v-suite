#!/usr/bin/env python3
"""
Portable AArch64 Linux 4.19.x kernel module (.ko) builder for TP-Link NX620v.

Zero kernel-header / vendor-SDK dependency:
  1. Extracts exact `vermagic`, `struct module` layout (.gnu.linkonce.this_module),
     and `__versions` CRCs directly from the target unit's own `mt_wifi.ko`.
  2. Compiles C source with `zig cc --target=aarch64-linux-gnu` (freestanding,
     -mcmodel=small, -fno-pic, -fno-stack-protector, -mno-outline-atomics).
  3. Auto-generates `mod_glue.c` with exact `struct module`, `.modinfo`, and
     `__versions` entries matching every undefined symbol in the compiled object.
  4. Links `.ko` via `zig ld.lld -r` and runs strict ELF ABI verification before
     accepting the output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple


def _get_cstr(buf: bytes, off: int) -> str:
    end = buf.find(b"\x00", off)
    if end < 0:
        end = len(buf)
    return buf[off:end].decode("ascii", "replace")


def parse_elf64_sections(data: bytes) -> Tuple[List[Tuple[Any, ...]], Dict[str, Tuple[int, Tuple[Any, ...]]]]:
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise ValueError("Not a 64-bit little-endian ELF file")
    e_type, e_machine = struct.unpack_from("<HH", data, 16)
    if e_machine != 183:  # EM_AARCH64
        raise ValueError(f"Expected EM_AARCH64 (183), got {e_machine}")
    e_shoff = struct.unpack_from("<Q", data, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    secs = [struct.unpack_from("<IIQQQQIIQQ", data, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr_off = secs[e_shstrndx][4]
    sec_map = {_get_cstr(data, shstr_off + s[0]): (i, s) for i, s in enumerate(secs)}
    return secs, sec_map


def extract_ref_abi_bytes(data: bytes) -> Dict[str, Any]:
    """Extract vermagic, struct module layout, and __versions CRCs from a reference .ko ELF blob."""
    secs, sec_map = parse_elf64_sections(data)

    # 1. vermagic from .modinfo
    if ".modinfo" not in sec_map:
        raise ValueError("Reference .ko missing .modinfo section")
    _, mi_sec = sec_map[".modinfo"]
    vermagic = ""
    for item in data[mi_sec[4] : mi_sec[4] + mi_sec[5]].split(b"\x00"):
        s = item.decode("ascii", "replace")
        if s.startswith("vermagic="):
            vermagic = s.split("=", 1)[1]
            break
    if not vermagic:
        raise ValueError("Reference .ko missing vermagic in .modinfo")

    # 2. struct module layout from .gnu.linkonce.this_module + relas
    if ".gnu.linkonce.this_module" not in sec_map:
        raise ValueError("Reference .ko missing .gnu.linkonce.this_module")
    _, tm_sec = sec_map[".gnu.linkonce.this_module"]
    tm_size = tm_sec[5]
    tm_align = tm_sec[8] or 64
    tm_bytes = data[tm_sec[4] : tm_sec[4] + tm_size]

    # Locate module name offset inside this_module (find 'name=' in modinfo)
    ref_name = ""
    for item in data[mi_sec[4] : mi_sec[4] + mi_sec[5]].split(b"\x00"):
        s = item.decode("ascii", "replace")
        if s.startswith("name="):
            ref_name = s.split("=", 1)[1]
            break
    name_off = tm_bytes.find(ref_name.encode("ascii") + b"\x00") if ref_name else 0x18
    if name_off < 0:
        name_off = 0x18

    # Symtab for resolving init/exit relocations
    _, sym_sec = sec_map[".symtab"]
    str_sec = secs[sym_sec[6]]
    sym_names = [
        _get_cstr(data, str_sec[4] + struct.unpack_from("<I", data, sym_sec[4] + i * 24)[0])
        for i in range(sym_sec[5] // 24)
    ]

    init_off = 0x170
    exit_off = 0x318
    if ".rela.gnu.linkonce.this_module" in sec_map:
        _, rtm_sec = sec_map[".rela.gnu.linkonce.this_module"]
        for i in range(rtm_sec[5] // 24):
            r_offset, r_info, _ = struct.unpack_from("<QQq", data, rtm_sec[4] + i * 24)
            sname = sym_names[r_info >> 32]
            if sname == "init_module":
                init_off = r_offset
            elif sname == "cleanup_module":
                exit_off = r_offset

    # 3. __versions CRCs (64 bytes each: uint64 crc + char name[56])
    versions: Dict[str, int] = {}
    if "__versions" in sec_map:
        _, vsec = sec_map["__versions"]
        for off in range(0, vsec[5], 64):
            crc = struct.unpack_from("<Q", data, vsec[4] + off)[0]
            name = _get_cstr(data, vsec[4] + off + 8)
            if name:
                versions[name] = crc

    # 4. Reference module digest + embedded N9 firmware build tag (for TR-069 upgrade guard)
    ref_sha256 = hashlib.sha256(data).hexdigest()
    ref_md5 = hashlib.md5(data).hexdigest()
    n9_build_tag = ""
    m_n9 = re.search(rb"t-neptune-mp-mt7915[^\x00]{0,120}", data)
    if m_n9:
        n9_build_tag = m_n9.group(0).decode("ascii", "replace")
    dts = re.findall(rb"20\d{12}", data[m_n9.start() : m_n9.start() + 512]) if m_n9 else []
    n9_build_date = dts[-1].decode("ascii", "replace") if dts else ""

    return {
        "vermagic": vermagic,
        "this_module_size": tm_size,
        "this_module_align": tm_align,
        "name_off": name_off,
        "init_off": init_off,
        "exit_off": exit_off,
        "has_modversions": "__versions" in sec_map,
        "ref_sha256": ref_sha256,
        "ref_md5": ref_md5,
        "n9_build_tag": n9_build_tag,
        "n9_build_date": n9_build_date,
        "versions": versions,
    }


def extract_ref_abi(ref_ko_path: Path) -> Dict[str, Any]:
    """Extract vermagic, struct module layout, and __versions CRCs from a reference .ko file."""
    return extract_ref_abi_bytes(ref_ko_path.read_bytes())


def load_abi_json(abi_json_path: Path) -> Dict[str, Any]:
    raw = json.loads(abi_json_path.read_text(encoding="utf-8"))
    if "versions" in raw and isinstance(raw["versions"], dict):
        raw["versions"] = {
            k: (int(v, 16) if isinstance(v, str) else int(v))
            for k, v in raw["versions"].items()
        }
    return raw


def save_abi_json(abi: Dict[str, Any], abi_json_path: Path) -> None:
    abi_json_path.parent.mkdir(parents=True, exist_ok=True)
    serializable = dict(abi)
    serializable["versions"] = {k: f"0x{int(v):08x}" for k, v in sorted(abi.get("versions", {}).items())}
    abi_json_path.write_text(json.dumps(serializable, indent=2) + "\n", encoding="utf-8")


def extract_undef_symbols(obj_path: Path) -> List[str]:
    data = obj_path.read_bytes()
    secs, sec_map = parse_elf64_sections(data)
    _, sym_sec = sec_map[".symtab"]
    str_sec = secs[sym_sec[6]]
    undefs: List[str] = []
    for i in range(1, sym_sec[5] // 24):
        st_name, st_info, _, st_shndx, _, _ = struct.unpack_from("<IBBHQQ", data, sym_sec[4] + i * 24)
        if st_shndx == 0:  # SHN_UNDEF
            nm = _get_cstr(data, str_sec[4] + st_name)
            if nm and nm not in ("__this_module",):
                undefs.append(nm)
    return sorted(set(undefs))


def find_zig_cmd() -> List[str]:
    if shutil.which("zig"):
        return ["zig"]
    if shutil.which("uvx"):
        return ["uvx", "--from", "ziglang", "python-zig"]
    raise RuntimeError("Neither 'zig' nor 'uvx' found in PATH")


def generate_mod_glue_c(mod_name: str, abi: Dict[str, Any], undef_syms: List[str]) -> str:
    tm_size = int(abi["this_module_size"])
    tm_align = int(abi["this_module_align"])
    name_off = int(abi["name_off"])
    init_off = int(abi["init_off"])
    exit_off = int(abi["exit_off"])
    vermagic = abi["vermagic"]
    versions: Dict[str, int] = abi["versions"]

    if abi["has_modversions"]:
        needed = ["module_layout"] + [s for s in undef_syms if s != "module_layout"]
        missing = [s for s in needed if s not in versions]
        if missing:
            raise RuntimeError(
                f"ABORTED: Undefined symbol(s) missing from target mt_wifi.ko __versions CRCs: {missing}. "
                "Only use kernel symbols present in the target unit's mt_wifi.ko!"
            )
    else:
        needed = []

    lines = [
        "#include <stdint.h>",
        "",
        "extern int init_module(void);",
        "extern void cleanup_module(void);",
        "",
        "/* Exact struct module layout extracted from target mt_wifi.ko */",
        "struct nx_this_module {",
        f"    uint8_t pad0[{name_off}];",
        "    char name[56];",
        f"    uint8_t pad1[{init_off - (name_off + 56)}];",
        "    int (*init)(void);",
        f"    uint8_t pad2[{exit_off - (init_off + 8)}];",
        "    void (*exit)(void);",
        f"    uint8_t pad3[{tm_size - (exit_off + 8)}];",
        "} __attribute__((packed));",
        "",
        f"struct nx_this_module __this_module __attribute__((section(\".gnu.linkonce.this_module\"), aligned({tm_align}), used)) = {{",
        f"    .name = \"{mod_name}\",",
        "    .init = init_module,",
        "    .exit = cleanup_module,",
        "};",
        "",
        f"static const char __mod_license[] __attribute__((section(\".modinfo\"), used, aligned(1))) = \"license=GPL\";",
        f"static const char __mod_name[] __attribute__((section(\".modinfo\"), used, aligned(1))) = \"name={mod_name}\";",
        f"static const char __mod_depends[] __attribute__((section(\".modinfo\"), used, aligned(1))) = \"depends=\";",
        f"static const char __mod_vermagic[] __attribute__((section(\".modinfo\"), used, aligned(1))) = \"vermagic={vermagic}\";",
        "",
    ]

    if needed:
        lines.append("struct modversion_info { uint64_t crc; char name[56]; };")
        lines.append("static const struct modversion_info ____versions[] __attribute__((section(\"__versions\"), used, aligned(8))) = {")
        for sym in needed:
            crc = versions[sym]
            lines.append(f"    {{ 0x{crc:08x}ULL, \"{sym}\" }},")
        lines.append("};")

    return "\n".join(lines) + "\n"


def verify_ko_elf(ko_path: Path, abi: Dict[str, Any]) -> Dict[str, Any]:
    data = ko_path.read_bytes()
    secs, sec_map = parse_elf64_sections(data)
    e_type, e_machine = struct.unpack_from("<HH", data, 16)
    if e_type != 1:
        raise ValueError(f"Expected ET_REL (1), got {e_type}")
    if e_machine != 183:
        raise ValueError(f"Expected EM_AARCH64 (183), got {e_machine}")

    if ".gnu.linkonce.this_module" not in sec_map:
        raise ValueError("Output .ko missing .gnu.linkonce.this_module")
    for plt_sec in (".plt", ".init.plt"):
        if plt_sec not in sec_map or sec_map[plt_sec][1][1] != 8:
            raise ValueError(f"Output .ko missing SHT_NOBITS {plt_sec} section (required by ARM64_MODULE_PLTS)")
    tm_sz = sec_map[".gnu.linkonce.this_module"][1][5]
    if tm_sz != abi["this_module_size"]:
        raise ValueError(f"this_module size mismatch: {tm_sz} != {abi['this_module_size']}")

    # Check vermagic
    _, mi = sec_map[".modinfo"]
    mi_blob = data[mi[4] : mi[4] + mi[5]]
    expected_vm = f"vermagic={abi['vermagic']}".encode("ascii") + b"\x00"
    if expected_vm not in mi_blob:
        raise ValueError("Output .ko vermagic mismatch")

    # Check every undefined symbol is in __versions with exact CRC
    undefs = extract_undef_symbols(ko_path)
    ko_vers: Dict[str, int] = {}
    if abi["has_modversions"]:
        if "__versions" not in sec_map:
            raise ValueError("Output .ko missing __versions")
        _, vs = sec_map["__versions"]
        for off in range(0, vs[5], 64):
            crc = struct.unpack_from("<Q", data, vs[4] + off)[0]
            nm = _get_cstr(data, vs[4] + off + 8)
            if nm:
                ko_vers[nm] = crc
        for s in ["module_layout"] + undefs:
            if s not in ko_vers:
                raise ValueError(f"Undefined symbol '{s}' missing from output __versions")
            if ko_vers[s] != abi["versions"][s]:
                raise ValueError(f"CRC mismatch for '{s}': 0x{ko_vers[s]:x} != 0x{abi['versions'][s]:x}")

    # Check relocation types in .rela.text (ensure zero GOT/PLT relocations!)
    allowed_relas = {257, 261, 275, 277, 278, 282, 283, 284, 285, 286, 299}
    found_relas = set()
    if ".rela.text" in sec_map:
        _, rt = sec_map[".rela.text"]
        for i in range(rt[5] // 24):
            _, r_info, _ = struct.unpack_from("<QQq", data, rt[4] + i * 24)
            rtype = r_info & 0xffffffff
            found_relas.add(rtype)
            if rtype not in allowed_relas:
                raise ValueError(f"Unsupported kernel AArch64 relocation type {rtype} in .rela.text")

    return {
        "ok": True,
        "ko_size": len(data),
        "vermagic": abi["vermagic"],
        "this_module_size": tm_sz,
        "undef_symbols": undefs,
        "modversions_count": len(ko_vers),
        "text_reloc_types": sorted(found_relas),
    }


def build_ko_from_abi(src_c: Path, out_ko: Path, abi: Dict[str, Any], mod_name: str | None = None) -> Dict[str, Any]:
    mname = mod_name or src_c.stem
    zig = find_zig_cmd()

    cflags = [
        "--target=aarch64-freestanding-none",
        "-ffreestanding",
        "-fno-pic",
        "-fno-pie",
        "-fno-stack-protector",
        "-fno-asynchronous-unwind-tables",
        "-fno-unwind-tables",
        "-mno-outline-atomics",
        "-mcmodel=small",
        "-mgeneral-regs-only",
        "-O2",
        "-Wall",
        "-Werror",
        "-c",
    ]

    with tempfile.TemporaryDirectory(prefix="nx_kmod_") as td:
        tdp = Path(td)
        main_o = tdp / "main.o"
        glue_c = tdp / "mod_glue.c"
        glue_o = tdp / "mod_glue.o"

        r1 = subprocess.run(zig + ["cc"] + cflags + [str(src_c), "-o", str(main_o)], capture_output=True, text=True)
        if r1.returncode != 0:
            raise RuntimeError(f"Compile failed ({src_c.name}):\n{r1.stderr or r1.stdout}")

        undefs = extract_undef_symbols(main_o)
        glue_src = generate_mod_glue_c(mname, abi, undefs)
        glue_c.write_text(glue_src, encoding="utf-8")

        r2 = subprocess.run(zig + ["cc"] + cflags + [str(glue_c), "-o", str(glue_o)], capture_output=True, text=True)
        if r2.returncode != 0:
            raise RuntimeError(f"Glue compile failed:\n{r2.stderr or r2.stdout}")

        out_ko.parent.mkdir(parents=True, exist_ok=True)
        lds_path = tdp / "module.lds"
        lds_path.write_text(
            "SECTIONS {\n"
            "    .plt (NOLOAD) : { BYTE(0) }\n"
            "    .init.plt (NOLOAD) : { BYTE(0) }\n"
            "}\n",
            encoding="utf-8",
        )
        r3 = subprocess.run(
            zig + ["ld.lld", "-r", "-T", str(lds_path), "-o", str(out_ko), str(main_o), str(glue_o)],
            capture_output=True,
            text=True,
        )
        if r3.returncode != 0:
            raise RuntimeError(f"Link failed:\n{r3.stderr or r3.stdout}")

    info = verify_ko_elf(out_ko, abi)
    info["mod_name"] = mname
    info["out_ko"] = str(out_ko)
    return info


def build_ko(src_c: Path, out_ko: Path, ref_ko: Path, mod_name: str | None = None) -> Dict[str, Any]:
    return build_ko_from_abi(src_c, out_ko, extract_ref_abi(ref_ko), mod_name=mod_name)


def main() -> None:
    ap = argparse.ArgumentParser(description="Portable AArch64 .ko builder for NX620v (zero SDK needed)")
    ap.add_argument("--src", help="C source file for module")
    ap.add_argument("--ref-ko", help="Reference mt_wifi.ko extracted from target unit")
    ap.add_argument("--abi-json", help="Cached target ABI JSON (alternative to --ref-ko)")
    ap.add_argument("--dump-abi", help="Extract ABI from --ref-ko and write to this JSON path")
    ap.add_argument("--out", help="Output .ko path")
    ap.add_argument("--name", default=None, help="Kernel module name (defaults to src stem)")
    ap.add_argument("--verify-only", action="store_true", help="Only verify an existing --out .ko against target ABI")
    args = ap.parse_args()

    if not args.ref_ko and not args.abi_json:
        ap.error("Provide either --ref-ko or --abi-json")

    abi = extract_ref_abi(Path(args.ref_ko)) if args.ref_ko else load_abi_json(Path(args.abi_json))
    if args.dump_abi:
        save_abi_json(abi, Path(args.dump_abi))
        if not args.out:
            print(json.dumps({"ok": True, "vermagic": abi["vermagic"], "versions_count": len(abi["versions"]), "abi_json": args.dump_abi}, indent=2))
            return

    if not args.out:
        ap.error("--out is required unless only --dump-abi is used")

    if args.verify_only:
        res = verify_ko_elf(Path(args.out), abi)
    else:
        if not args.src:
            ap.error("--src is required to build")
        res = build_ko_from_abi(Path(args.src), Path(args.out), abi, args.name)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
