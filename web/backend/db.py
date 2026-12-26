"""Camada SQLite para configurações, presets, sessões de telemetria, passagens Starlink e ERBs Anatel."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional

from .config import DEFAULT_ADMIN_PASS, DEFAULT_HOST, DEFAULT_UI_PIN, DEFAULT_USER_PASS

logger = logging.getLogger(__name__)

_MAX_SQLITE_INT = (1 << 63) - 1


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError) as exc:
        logger.warning("JSON inválido no SQLite ignorado: %s", exc)
        return default


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AppDatabase:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("PRAGMA synchronous=NORMAL")
            yield con
            con.commit()
        except Exception:
            try:
                con.rollback()
            except Exception:
                pass
            raise
        finally:
            con.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS presets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    description TEXT DEFAULT '',
                    config_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    ended_at REAL,
                    notes TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS telemetry_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    ts REAL NOT NULL,
                    rat TEXT,
                    band TEXT,
                    arfcn INTEGER,
                    pci INTEGER,
                    plmn TEXT,
                    cell_id TEXT,
                    rsrp REAL,
                    rsrq REAL,
                    sinr REAL,
                    dl_kbps REAL,
                    ul_kbps REAL,
                    temp_soc REAL,
                    temp_pa REAL,
                    raw_json TEXT,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_samples_session ON telemetry_samples(session_id, ts);

                CREATE TABLE IF NOT EXISTS starlink_passes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at REAL NOT NULL,
                    ended_at REAL,
                    earfcn INTEGER NOT NULL,
                    plmn TEXT DEFAULT '',
                    pcis_json TEXT DEFAULT '[]',
                    cell_ids_json TEXT DEFAULT '[]',
                    best_rsrp REAL,
                    best_sinr REAL,
                    got_ip INTEGER DEFAULT 0,
                    ipv4 TEXT DEFAULT '',
                    attach_ms INTEGER,
                    notes TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS anatel_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS anatel_equipments (
                    anatel_id TEXT PRIMARY KEY,
                    vendor TEXT,
                    mimo TEXT,
                    massive_mimo INTEGER DEFAULT 0,
                    names_json TEXT DEFAULT '[]'
                );

                CREATE TABLE IF NOT EXISTS anatel_sites (
                    station_id INTEGER PRIMARY KEY,
                    uf TEXT NOT NULL,
                    entity TEXT NOT NULL,
                    city TEXT NOT NULL,
                    address TEXT DEFAULT '',
                    lat REAL NOT NULL,
                    lon REAL NOT NULL,
                    tech_mask INTEGER DEFAULT 0,
                    has_massive_mimo INTEGER DEFAULT 0,
                    bands_text TEXT DEFAULT '',
                    vendors_text TEXT DEFAULT '',
                    techs_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_anatel_uf ON anatel_sites(uf);
                CREATE INDEX IF NOT EXISTS idx_anatel_latlon ON anatel_sites(lat, lon);
                CREATE INDEX IF NOT EXISTS idx_anatel_entity ON anatel_sites(entity);

                CREATE TABLE IF NOT EXISTS speedtest_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    kind TEXT NOT NULL,
                    dl_mbps REAL,
                    ul_mbps REAL,
                    ping_ms REAL,
                    jitter_ms REAL,
                    packet_loss REAL,
                    dl_latency_ms REAL,
                    ul_latency_ms REAL,
                    iface TEXT DEFAULT '',
                    server_id INTEGER,
                    server_name TEXT DEFAULT '',
                    server_location TEXT DEFAULT '',
                    isp TEXT DEFAULT '',
                    result_url TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    rf_summary TEXT DEFAULT '',
                    result_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_speedtest_runs_ts ON speedtest_runs(ts DESC);
                CREATE INDEX IF NOT EXISTS idx_speedtest_runs_kind ON speedtest_runs(kind, ts DESC);
                """
            )
            defaults = {
                "router_host": DEFAULT_HOST,
                "admin_pass": DEFAULT_ADMIN_PASS,
                "user_pass": DEFAULT_USER_PASS,
                "ookla_eula_accepted": "0",
                "antenna_lat": "",
                "antenna_lon": "",
                "poll_interval_sec": "2.0",
                "ui_pin": DEFAULT_UI_PIN,
                "starlink_earfcn": "3425",
                "starlink_plmn": "72435",
                "starlink_apn": "zap.vivo.com.br",
                "starlink_ipv4_only": "1",
                "starlink_force_plmn": "0",
                "starlink_fast_pdn": "1",
                "starlink_pause_mobiledog": "1",
                "starlink_keepalive": "1",
                "starlink_active": "0",
                "fan_mode": "factory",
                "fan_manual_gear": "3",
                "fan_temp_low": "55",
                "fan_temp_mid": "65",
                "fan_temp_turbo": "72",
                "fan_hysteresis": "3",
                "fan_boot_reapply": "0",
                "wifi_160_enforce": "0",
                "wifi_160_channel": "36",
                "privacy_locked": "0",
                "privacy_backup_json": "",
                "boot_reapply_enabled": "0",
                "boot_cpu_governor": "",
                "boot_hwnat_enabled": "",
                "boot_eth_led": "",
                "last_router_uptime": "",
            }
            for k, v in defaults.items():
                con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))

            # Semeia presets iniciais uma única vez (evita recriar presets deletados pelo usuário)
            seeded_row = con.execute("SELECT value FROM settings WHERE key = 'starter_presets_seeded'").fetchone()
            if not seeded_row or seeded_row["value"] != "1":
                existing_lower = {
                    r["name"].lower() for r in con.execute("SELECT name FROM presets").fetchall()
                }
                starter_presets = [
                    (
                        "Starlink Vivo D2D (EARFCN 3425 sem PCI)",
                        "4G Only + Banda B7 + EARFCN 3425 sem travar PCI",
                        {"type": "earfcn", "earfcn": 3425, "pci": None, "rat": "4g", "mode": 3, "lte_bands": [7]},
                    ),
                    (
                        "LTE Bandas Principais (B1+B3+B7+B28)",
                        "4G Only travado nas principais bandas LTE FDD",
                        {"type": "bands", "lte": [1, 3, 7, 28], "nr": None, "rat": "4g"},
                    ),
                    (
                        "5G SA Livre (n78 + todas bandas)",
                        "Remove locks, restaura bandas de fábrica e volta para 5G Only",
                        {"type": "unlock", "rat": "5g"},
                    ),
                    (
                        "Auto 5G+4G (B1+B3+B7+B28 + n78)",
                        "Destrava célula e ativa principais bandas Brasil",
                        {"type": "bands", "lte": [1, 3, 7, 28], "nr": [78], "rat": "4g5g"},
                    ),
                ]
                now = time.time()
                for name, desc, cfg in starter_presets:
                    if name.lower() in existing_lower:
                        continue
                    con.execute(
                        "INSERT OR IGNORE INTO presets(name, description, config_json, created_at) VALUES (?, ?, ?, ?)",
                        (name, desc, json.dumps(cfg), now),
                    )
                con.execute(
                    "INSERT OR REPLACE INTO settings(key, value) VALUES ('starter_presets_seeded', '1')"
                )

    # --- Settings ---
    def get_settings(self) -> Dict[str, str]:
        with self._lock, self._connect() as con:
            return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM settings")}

    def set_settings(self, updates: Dict[str, Any]) -> Dict[str, str]:
        with self._lock, self._connect() as con:
            for k, v in updates.items():
                con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (k, str(v)))
            return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM settings")}

    # --- Presets ---
    def list_presets(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as con:
            rows = con.execute("SELECT * FROM presets ORDER BY id ASC").fetchall()
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "description": r["description"],
                    "config": _safe_json_loads(r["config_json"], {}),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def save_preset(self, name: str, description: str, config: Dict[str, Any]) -> int:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Nome do preset não pode ser vazio.")
        now = time.time()
        cfg_json = json.dumps(config)
        with self._lock, self._connect() as con:
            # Verifica duplicata case-insensitive para evitar presets duplicados (ex.: N78 vs n78)
            existing = con.execute(
                "SELECT id FROM presets WHERE LOWER(name) = LOWER(?)", (clean_name,)
            ).fetchone()
            if existing:
                con.execute(
                    "UPDATE presets SET name = ?, description = ?, config_json = ?, created_at = ? WHERE id = ?",
                    (clean_name, description, cfg_json, now, existing["id"]),
                )
                return int(existing["id"])
            cur = con.execute(
                """
                INSERT INTO presets(name, description, config_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    description = excluded.description,
                    config_json = excluded.config_json,
                    created_at = excluded.created_at
                """,
                (clean_name, description, cfg_json, now),
            )
            return int(cur.lastrowid or 0)

    def delete_preset(self, preset_id: int) -> bool:
        with self._lock, self._connect() as con:
            cur = con.execute("DELETE FROM presets WHERE id = ?", (preset_id,))
            return cur.rowcount > 0

    # --- Sessions & Telemetry ---
    def start_session(self, name: str, notes: str = "") -> int:
        with self._lock, self._connect() as con:
            cur = con.execute(
                "INSERT INTO sessions(name, started_at, notes) VALUES (?, ?, ?)",
                (name, time.time(), notes),
            )
            return int(cur.lastrowid or 0)

    def stop_session(self, session_id: int) -> None:
        with self._lock, self._connect() as con:
            con.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (time.time(), session_id))

    def session_exists(self, session_id: int) -> bool:
        with self._lock, self._connect() as con:
            row = con.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone()
            return row is not None

    def delete_session(self, session_id: int) -> bool:
        with self._lock, self._connect() as con:
            cur = con.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            return cur.rowcount > 0

    def list_sessions(self, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        safe_offset = max(0, int(offset))
        with self._lock, self._connect() as con:
            rows = con.execute(
                """
                SELECT s.*, (SELECT COUNT(*) FROM telemetry_samples t WHERE t.session_id = s.id) AS sample_count
                FROM sessions s ORDER BY s.started_at DESC LIMIT ? OFFSET ?
                """,
                (safe_limit, safe_offset),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_sample(self, session_id: int, sample: Dict[str, Any]) -> None:
        with self._lock, self._connect() as con:
            con.execute(
                """
                INSERT INTO telemetry_samples(
                    session_id, ts, rat, band, arfcn, pci, plmn, cell_id,
                    rsrp, rsrq, sinr, dl_kbps, ul_kbps, temp_soc, temp_pa, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    sample.get("ts", time.time()),
                    sample.get("rat"),
                    sample.get("band"),
                    sample.get("arfcn"),
                    sample.get("pci"),
                    sample.get("plmn"),
                    sample.get("cell_id"),
                    sample.get("rsrp"),
                    sample.get("rsrq"),
                    sample.get("sinr"),
                    sample.get("dl_kbps"),
                    sample.get("ul_kbps"),
                    sample.get("temp_soc"),
                    sample.get("temp_pa"),
                    json.dumps(sample.get("raw", {})),
                ),
            )

    def get_session_samples(self, session_id: int) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as con:
            rows = con.execute(
                "SELECT * FROM telemetry_samples WHERE session_id = ? ORDER BY ts ASC", (session_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Starlink Passes ---
    def create_starlink_pass(
        self,
        earfcn: int,
        plmn: str,
        pci: Optional[int],
        cell_id: str,
        rsrp: Optional[float],
        sinr: Optional[float],
    ) -> int:
        with self._lock, self._connect() as con:
            cur = con.execute(
                """
                INSERT INTO starlink_passes(started_at, earfcn, plmn, pcis_json, cell_ids_json, best_rsrp, best_sinr)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    earfcn,
                    plmn,
                    json.dumps([pci] if pci is not None else []),
                    json.dumps([cell_id] if cell_id else []),
                    rsrp,
                    sinr,
                ),
            )
            return int(cur.lastrowid or 0)

    def update_starlink_pass(
        self,
        pass_id: int,
        pcis: List[int],
        cell_ids: List[str],
        best_rsrp: Optional[float],
        best_sinr: Optional[float],
        got_ip: bool,
        ipv4: str,
        attach_ms: Optional[int],
        ended: bool = False,
    ) -> None:
        with self._lock, self._connect() as con:
            con.execute(
                """
                UPDATE starlink_passes
                SET pcis_json=?, cell_ids_json=?, best_rsrp=?, best_sinr=?, got_ip=?, ipv4=?, attach_ms=?,
                    ended_at = CASE WHEN ? THEN ? ELSE ended_at END
                WHERE id = ?
                """,
                (
                    json.dumps(pcis),
                    json.dumps(cell_ids),
                    best_rsrp,
                    best_sinr,
                    1 if got_ip else 0,
                    ipv4,
                    attach_ms,
                    1 if ended else 0,
                    time.time(),
                    pass_id,
                ),
            )

    def list_starlink_passes(self, limit: int = 100) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(1000, int(limit)))
        with self._lock, self._connect() as con:
            rows = con.execute(
                "SELECT * FROM starlink_passes ORDER BY started_at DESC LIMIT ?", (safe_limit,)
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["pcis"] = _safe_json_loads(d.pop("pcis_json"), [])
                d["cell_ids"] = _safe_json_loads(d.pop("cell_ids_json"), [])
                out.append(d)
            return out

    # --- Anatel ---
    def replace_anatel_data(
        self,
        equipments: Iterable[tuple],
        sites: Iterable[tuple],
        meta: Dict[str, str],
        ufs_filter: Optional[List[str]] = None,
    ) -> int:
        eq_list = list(equipments) if equipments else []
        with self._lock, self._connect() as con:
            if eq_list:
                if ufs_filter is None:
                    con.execute("DELETE FROM anatel_equipments")
                con.executemany(
                    "INSERT OR REPLACE INTO anatel_equipments(anatel_id, vendor, mimo, massive_mimo, names_json) VALUES (?,?,?,?,?)",
                    eq_list,
                )
            if ufs_filter is not None:
                if not ufs_filter:
                    raise ValueError("Filtro de UFs vazio não pode apagar a tabela Anatel.")
                placeholders = ",".join("?" for _ in ufs_filter)
                con.execute(f"DELETE FROM anatel_sites WHERE uf IN ({placeholders})", ufs_filter)
            else:
                con.execute("DELETE FROM anatel_sites")
            count = 0
            batch: List[tuple] = []
            for row in sites:
                batch.append(row)
                if len(batch) >= 2000:
                    con.executemany(
                        """
                        INSERT OR REPLACE INTO anatel_sites(
                            station_id, uf, entity, city, address, lat, lon,
                            tech_mask, has_massive_mimo, bands_text, vendors_text, techs_json
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        batch,
                    )
                    count += len(batch)
                    batch.clear()
            if batch:
                con.executemany(
                    """
                    INSERT OR REPLACE INTO anatel_sites(
                        station_id, uf, entity, city, address, lat, lon,
                        tech_mask, has_massive_mimo, bands_text, vendors_text, techs_json
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    batch,
                )
                count += len(batch)
            for k, v in meta.items():
                con.execute("INSERT OR REPLACE INTO anatel_meta(key, value) VALUES (?, ?)", (k, str(v)))
            return count

    def get_anatel_status(self) -> Dict[str, Any]:
        with self._lock, self._connect() as con:
            meta = {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM anatel_meta")}
            total = con.execute("SELECT COUNT(*) FROM anatel_sites").fetchone()[0]
            ufs = [
                {"uf": r["uf"], "count": r["c"]}
                for r in con.execute("SELECT uf, COUNT(*) AS c FROM anatel_sites GROUP BY uf ORDER BY uf")
            ]
            eq_count = con.execute("SELECT COUNT(*) FROM anatel_equipments").fetchone()[0]
            return {"meta": meta, "total_sites": total, "equipment_count": eq_count, "ufs": ufs}

    def query_anatel_sites(
        self,
        south: Optional[float] = None,
        north: Optional[float] = None,
        west: Optional[float] = None,
        east: Optional[float] = None,
        uf: Optional[str] = None,
        operator: Optional[str] = None,
        tech: Optional[str] = None,
        band: Optional[str] = None,
        massive_mimo: bool = False,
        search: Optional[str] = None,
        limit: int = 800,
        ref_lat: Optional[float] = None,
        ref_lon: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(2000, int(limit)))
        clauses = ["1=1"]
        params: List[Any] = []
        if south is not None and north is not None and west is not None and east is not None:
            clauses.append("lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?")
            params.extend([south, north, west, east])
        if uf:
            clauses.append("uf = ?")
            params.append(uf.strip().upper())
        if operator:
            op_esc = _escape_like(operator.strip().upper())
            clauses.append("UPPER(entity) LIKE ? ESCAPE '\\'")
            params.append(f"%{op_esc}%")
        if tech:
            bit_map = {"NR": 1, "5G": 1, "LTE": 2, "4G": 2, "WCDMA": 4, "3G": 4, "GSM": 8, "2G": 8}
            bit = bit_map.get(tech.strip().upper())
            if bit:
                clauses.append("(tech_mask & ?) != 0")
                params.append(bit)
        if band:
            bnums = re.findall(r"\d+", band)
            if bnums:
                sub_clauses = []
                for bn in dict.fromkeys(bnums):
                    # bands_text armazena tokens separados por espaço (ex.: "B7 N78" ou "7 78")
                    sub_clauses.append(
                        "((' ' || UPPER(bands_text) || ' ') LIKE ? ESCAPE '\\' "
                        "OR (' ' || UPPER(bands_text) || ' ') LIKE ? ESCAPE '\\' "
                        "OR (' ' || UPPER(bands_text) || ' ') LIKE ? ESCAPE '\\' "
                        "OR (' ' || UPPER(bands_text) || ' ') LIKE ? ESCAPE '\\')"
                    )
                    params.extend([f"% {bn} %", f"% B{bn} %", f"% N{bn} %", f"% W{bn} %"])
                clauses.append("(" + " OR ".join(sub_clauses) + ")")
            else:
                bclean = _escape_like(band.strip().upper())
                if bclean:
                    clauses.append("UPPER(bands_text) LIKE ? ESCAPE '\\'")
                    params.append(f"%{bclean}%")
        if massive_mimo:
            clauses.append("has_massive_mimo = 1")
        if search:
            s = search.strip()
            s_esc = _escape_like(s)
            s_upper_esc = _escape_like(s.upper())
            if s.isdigit():
                sid_val = int(s) if len(s) <= 18 else -1
                if 0 <= sid_val <= _MAX_SQLITE_INT:
                    clauses.append(
                        "(station_id = ? OR UPPER(city) LIKE ? ESCAPE '\\' "
                        "OR UPPER(address) LIKE ? ESCAPE '\\' OR UPPER(entity) LIKE ? ESCAPE '\\')"
                    )
                    params.extend([sid_val, f"%{s_upper_esc}%", f"%{s_upper_esc}%", f"%{s_upper_esc}%"])
                else:
                    clauses.append(
                        "(UPPER(city) LIKE ? ESCAPE '\\' OR UPPER(address) LIKE ? ESCAPE '\\' "
                        "OR UPPER(entity) LIKE ? ESCAPE '\\')"
                    )
                    params.extend([f"%{s_esc}%", f"%{s_esc}%", f"%{s_upper_esc}%"])
            else:
                clauses.append(
                    "(UPPER(city) LIKE ? ESCAPE '\\' OR UPPER(address) LIKE ? ESCAPE '\\' "
                    "OR UPPER(entity) LIKE ? ESCAPE '\\')"
                )
                params.extend([f"%{s_upper_esc}%", f"%{s_upper_esc}%", f"%{s_upper_esc}%"])

        order_sql = ""
        if ref_lat is not None and ref_lon is not None:
            order_sql = " ORDER BY ((lat - ?) * (lat - ?) + (lon - ?) * (lon - ?)) ASC"
            params.extend([ref_lat, ref_lat, ref_lon, ref_lon])

        sql = f"SELECT * FROM anatel_sites WHERE {' AND '.join(clauses)}{order_sql} LIMIT ?"
        params.append(safe_limit)
        with self._lock, self._connect() as con:
            rows = con.execute(sql, params).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["techs"] = _safe_json_loads(d.pop("techs_json"), [])
                out.append(d)
            return out

    # ---------------- Speedtest history (WAN Ookla + LAN nx_speedd) ----------------
    def add_speedtest_run(self, record: Dict[str, Any]) -> Dict[str, Any]:
        ts_val = float(record.get("ts") or time.time())
        kind = str(record.get("kind") or "wan").strip().lower()
        if kind not in ("wan", "lan"):
            kind = "wan"
        payload_json = json.dumps(record.get("result") or {}, ensure_ascii=False)
        with self._lock, self._connect() as con:
            cur = con.execute(
                """
                INSERT INTO speedtest_runs (
                    ts, kind, dl_mbps, ul_mbps, ping_ms, jitter_ms, packet_loss,
                    dl_latency_ms, ul_latency_ms, iface, server_id, server_name,
                    server_location, isp, result_url, note, rf_summary, result_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts_val,
                    kind,
                    record.get("dl_mbps"),
                    record.get("ul_mbps"),
                    record.get("ping_ms"),
                    record.get("jitter_ms"),
                    record.get("packet_loss"),
                    record.get("dl_latency_ms"),
                    record.get("ul_latency_ms"),
                    str(record.get("iface") or ""),
                    record.get("server_id"),
                    str(record.get("server_name") or ""),
                    str(record.get("server_location") or ""),
                    str(record.get("isp") or ""),
                    str(record.get("result_url") or ""),
                    str(record.get("note") or "")[:300],
                    str(record.get("rf_summary") or "")[:300],
                    payload_json,
                ),
            )
            run_id = int(cur.lastrowid)
            row = con.execute("SELECT * FROM speedtest_runs WHERE id = ?", (run_id,)).fetchone()
            return self._row_to_speedtest_run(row)

    @staticmethod
    def _row_to_speedtest_run(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["result"] = _safe_json_loads(d.pop("result_json", "{}"), {})
        return d

    def list_speedtest_runs(self, kind: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit or 100)))
        clean_kind = (kind or "").strip().lower()
        with self._lock, self._connect() as con:
            if clean_kind in ("wan", "lan"):
                rows = con.execute(
                    "SELECT * FROM speedtest_runs WHERE kind = ? ORDER BY ts DESC, id DESC LIMIT ?",
                    (clean_kind, safe_limit),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM speedtest_runs ORDER BY ts DESC, id DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
            return [self._row_to_speedtest_run(r) for r in rows]

    def update_speedtest_note(self, run_id: int, note: str) -> bool:
        with self._lock, self._connect() as con:
            cur = con.execute(
                "UPDATE speedtest_runs SET note = ? WHERE id = ?",
                (str(note or "")[:300], int(run_id)),
            )
            return cur.rowcount > 0

    def delete_speedtest_run(self, run_id: int) -> bool:
        with self._lock, self._connect() as con:
            cur = con.execute("DELETE FROM speedtest_runs WHERE id = ?", (int(run_id),))
            return cur.rowcount > 0

    def clear_speedtest_runs(self, kind: Optional[str] = None) -> int:
        clean_kind = (kind or "").strip().lower()
        with self._lock, self._connect() as con:
            if clean_kind in ("wan", "lan"):
                cur = con.execute("DELETE FROM speedtest_runs WHERE kind = ?", (clean_kind,))
            else:
                cur = con.execute("DELETE FROM speedtest_runs")
            return int(cur.rowcount or 0)
