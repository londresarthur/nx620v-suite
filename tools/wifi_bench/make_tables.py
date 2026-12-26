#!/usr/bin/env python3
"""Benchmark data validator and Markdown table generator for docs/wifi-mt7915.

Reads raw JSONL and companion text dumps from docs/wifi-mt7915/benchmarks/data/,
normalizes legacy schemas (v1/pillar/goal/m4/m5) and v2 unified schema, checks
for empty or truncated files, computes dispersion statistics (n, median, min, max,
IQR), and can emit or verify Markdown summary tables.

Usage:
    python tools/wifi_bench/make_tables.py --check
    python tools/wifi_bench/make_tables.py --inventory
    python tools/wifi_bench/make_tables.py --table m5_validation_results.jsonl
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DATA_DIR = REPO_ROOT / "docs" / "wifi-mt7915" / "benchmarks" / "data"

RSSI_RE = re.compile(r"(-?\d+/-?\d+/-?\d+/-?\d+)")


def _extract_rssi_ap(rec: Dict[str, Any]) -> Optional[str]:
    for key in ("rssi_ap_4ch", "rssi_chains", "rssi"):
        v = rec.get(key)
        if isinstance(v, list) and len(v) == 4:
            return "/".join(str(x) for x in v)
        if isinstance(v, str) and "/" in v:
            return v
    sta = rec.get("sta")
    if isinstance(sta, str):
        m = RSSI_RE.search(sta)
        if m:
            return m.group(1)
    for sub_key in ("runs", "dl_runs", "auto_runs"):
        runs = rec.get(sub_key)
        if isinstance(runs, list) and runs:
            for r in runs:
                if isinstance(r, dict):
                    got = _extract_rssi_ap(r)
                    if got:
                        return got
    return None


def _extract_run_mbps(rec: Dict[str, Any]) -> List[float]:
    for key in ("runs", "dl_runs", "auto_runs"):
        runs = rec.get(key)
        if isinstance(runs, list) and runs:
            vals = []
            for r in runs:
                if isinstance(r, dict) and isinstance(r.get("mbps"), (int, float)):
                    vals.append(float(r["mbps"]))
            if vals:
                return vals
    for key in ("median_mbps", "dl_med", "mbps"):
        v = rec.get(key)
        if isinstance(v, (int, float)):
            return [float(v)]
    return []


def _extract_per(rec: Dict[str, Any]) -> Optional[float]:
    for key in ("median_per", "median_tx_per", "dl_per", "tx_per_pct", "tx_per"):
        v = rec.get(key)
        if isinstance(v, (int, float)):
            return float(v)
    return None


def _extract_temp(rec: Dict[str, Any]) -> Optional[float]:
    for key in ("temp", "temp_c", "temp_end_c"):
        v = rec.get(key)
        if isinstance(v, (int, float)):
            return float(v)
    for key in ("runs", "dl_runs", "auto_runs"):
        runs = rec.get(key)
        if isinstance(runs, list):
            temps = [float(r["temp_c"]) for r in runs if isinstance(r, dict) and isinstance(r.get("temp_c"), (int, float))]
            if not temps:
                temps = [float(r["temp"]) for r in runs if isinstance(r, dict) and isinstance(r.get("temp"), (int, float))]
            if temps:
                return statistics.median(temps)
    return None


def _iqr(vals: List[float]) -> float:
    if len(vals) < 2:
        return 0.0
    s = sorted(vals)
    mid = len(s) // 2
    lower = s[:mid]
    upper = s[mid:] if len(s) % 2 == 0 else s[mid + 1 :]
    if not lower or not upper:
        return s[-1] - s[0]
    return statistics.median(upper) - statistics.median(lower)


def normalize_record(rec: Dict[str, Any]) -> Dict[str, Any]:
    vals = _extract_run_mbps(rec)
    med = statistics.median(vals) if vals else None
    mn = min(vals) if vals else rec.get("min_mbps")
    mx = max(vals) if vals else rec.get("max_mbps")
    iqr = _iqr(vals) if vals else None
    n = len(vals) if vals else int(rec.get("reps") or 0)
    schema = "v2" if rec.get("schema_version") == 2 else (
        "goal_p2b" if "dl_med" in rec else (
            "goal_p1" if "median_tx_per" in rec else (
                "goal_p2" if "auto_runs" in rec else "pillar_v1"
            )
        )
    )
    return {
        "label": str(rec.get("label") or ""),
        "schema": schema,
        "n": n,
        "median_mbps": round(med, 1) if med is not None else None,
        "min_mbps": round(float(mn), 1) if mn is not None else None,
        "max_mbps": round(float(mx), 1) if mx is not None else None,
        "iqr_mbps": round(iqr, 1) if iqr is not None else None,
        "tx_per_pct": _extract_per(rec),
        "rssi_ap_4ch": _extract_rssi_ap(rec),
        "rssi_client_dbm": rec.get("rssi_client_dbm"),
        "temp_c": _extract_temp(rec),
    }


def audit_data_dir(data_dir: Path) -> Dict[str, Any]:
    files = sorted(data_dir.iterdir())
    empty_files: List[str] = []
    tiny_files: List[Tuple[str, int]] = []
    jsonl_reports: List[Dict[str, Any]] = []
    parse_errors: List[str] = []

    for p in files:
        if not p.is_file():
            continue
        sz = p.stat().st_size
        if sz == 0:
            empty_files.append(p.name)
            continue
        if sz < 200 and p.suffix == ".txt":
            tiny_files.append((p.name, sz))

        if p.suffix == ".jsonl":
            recs: List[Dict[str, Any]] = []
            schemas = set()
            has_client_rssi = False
            for idx, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if not ln.strip():
                    continue
                try:
                    raw = json.loads(ln)
                except json.JSONDecodeError as exc:
                    parse_errors.append(f"{p.name}:{idx}: {exc}")
                    continue
                norm = normalize_record(raw)
                schemas.add(norm["schema"])
                if norm["rssi_client_dbm"] is not None:
                    has_client_rssi = True
                recs.append(norm)
            jsonl_reports.append(
                {
                    "file": p.name,
                    "bytes": sz,
                    "records": len(recs),
                    "schemas": sorted(schemas),
                    "has_client_rssi": has_client_rssi,
                    "labels_sample": [r["label"] for r in recs[:3]],
                }
            )

    return {
        "data_dir": str(data_dir),
        "total_files": len([p for p in files if p.is_file()]),
        "jsonl_count": len(jsonl_reports),
        "empty_files": empty_files,
        "tiny_txt_files": tiny_files,
        "parse_errors": parse_errors,
        "jsonl_files": jsonl_reports,
    }


def format_inventory_markdown(audit: Dict[str, Any]) -> str:
    lines = [
        "| Arquivo `.jsonl` | Registros | Esquema | RSSI Cliente | Amostra de `label`s |",
        "|---|---:|---|---|---|",
    ]
    for item in audit["jsonl_files"]:
        labels = ", ".join(f"`{x}`" for x in item["labels_sample"])
        has_cli = "Sim" if item["has_client_rssi"] else "Não (só AP)"
        sch = ", ".join(item["schemas"])
        lines.append(f"| `{item['file']}` | {item['records']} | `{sch}` | {has_cli} | {labels} |")
    if audit["empty_files"] or audit["tiny_txt_files"]:
        lines.append("")
        lines.append("**Alertas de integridade em arquivos auxiliares:**")
        for fn in audit["empty_files"]:
            lines.append(f"- `{fn}`: **0 B (vazio — não citar como evidência)**")
        for fn, sz in audit["tiny_txt_files"]:
            lines.append(f"- `{fn}`: **{sz} B (incompleto/truncado)**")
    return "\n".join(lines)


def format_table_markdown(jsonl_path: Path) -> str:
    rows = []
    for ln in jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip():
            continue
        rows.append(normalize_record(json.loads(ln)))
    lines = [
        f"### Tabela gerada de `{jsonl_path.name}` ({len(rows)} registros)",
        "",
        "| Label | `n` | Mediana (Mbps) | Min–Max (Mbps) | IQR | `TX PER` | RSSI AP (4ch) | Temp |",
        "|---|---:|---:|---:|---:|---:|---|---:|",
    ]
    for r in rows:
        med = f"{r['median_mbps']:.1f}" if r["median_mbps"] is not None else "—"
        mm = f"{r['min_mbps']:.1f}–{r['max_mbps']:.1f}" if (r["min_mbps"] is not None and r["max_mbps"] is not None) else "—"
        iqr = f"{r['iqr_mbps']:.1f}" if r["iqr_mbps"] is not None else "—"
        per = f"{r['tx_per_pct']:.2f}%" if r["tx_per_pct"] is not None else "—"
        rssi = r["rssi_ap_4ch"] or "—"
        temp = f"{r['temp_c']:.0f}°C" if r["temp_c"] is not None else "—"
        lines.append(f"| `{r['label']}` | {r['n']} | {med} | {mm} | {iqr} | {per} | `{rssi}` | {temp} |")
    return "\n".join(lines)


def check_doc_links(docs_root: Path) -> List[str]:
    link_re = re.compile(r"\[[^\]]+\]\(([^)#\s]+)")
    broken: List[str] = []
    for md in sorted(docs_root.rglob("*.md")):
        txt = md.read_text(encoding="utf-8", errors="replace")
        for m in link_re.finditer(txt):
            target = m.group(1)
            if target.startswith(("http://", "https://", "mailto:", "file://")):
                continue
            resolved = (md.parent / target).resolve()
            if not resolved.exists():
                broken.append(f"{md.relative_to(docs_root)} -> {target}")
    return broken


def main() -> int:
    ap = argparse.ArgumentParser(description="Validador de benchmarks e gerador de tabelas para docs/wifi-mt7915")
    ap.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="Diretório benchmarks/data")
    ap.add_argument("--check", action="store_true", help="Valida JSONL, arquivos vazios e links internos dos docs")
    ap.add_argument("--inventory", action="store_true", help="Imprime tabela Markdown de inventário dos JSONL")
    ap.add_argument("--table", type=str, default=None, help="Gera tabela Markdown para um arquivo .jsonl específico")
    args = ap.parse_args()

    audit = audit_data_dir(args.data_dir)

    if args.table:
        p = args.data_dir / args.table
        if not p.exists():
            print(f"Erro: arquivo não encontrado: {p}", file=sys.stderr)
            return 2
        print(format_table_markdown(p))
        return 0

    if args.inventory:
        print(format_inventory_markdown(audit))
        return 0

    # Default or --check
    docs_root = args.data_dir.parent.parent
    broken_links = check_doc_links(docs_root) if docs_root.exists() else []
    summary = {
        "jsonl_files": audit["jsonl_count"],
        "total_files": audit["total_files"],
        "parse_errors": audit["parse_errors"],
        "empty_files": audit["empty_files"],
        "tiny_txt_files": audit["tiny_txt_files"],
        "broken_doc_links": broken_links,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if audit["parse_errors"] or broken_links:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
