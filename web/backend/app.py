"""
Servidor FastAPI da NX620v Efira Web Suite.
- WebSocket /ws/telemetry em tempo real (polling configurável + ubus listen push)
- REST API cobrindo 100% dos controles do catálogo NX620v / RG500L-EU / BBA 3.0
- Modo Starlink D2D Turbo Attach + histórico de passagens
- Anatel Licenciamento (sync oficial + mapa + estimador de ERB servidora)
- Gravação de sessões em SQLite + exportação CSV/JSONL + captura tcpdump .pcap
"""

from __future__ import annotations

import asyncio
import csv
import hmac
import io
import json
import logging
import math
import mimetypes
import queue
import re
import time

# Windows registry often maps .js to text/plain, breaking ES module loading in browsers
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .anatel_service import BR_UFS, AnatelService
from .config import DEFAULT_ADMIN_PASS, DEFAULT_HOST, DEFAULT_UI_PIN
from .db import AppDatabase
from . import lpac_bridge
from .esim_service import EsimError, EsimService
from .fan_service import FanService
from .modem_service import ModemService
from .rf_calc import (
    SUPPORTED_LTE_BANDS,
    SUPPORTED_NR_BANDS,
    SUPPORTED_UMTS_BANDS,
    earfcn_to_info,
    nrarfcn_to_bands,
)
from .ssh_session import PersistentSSHBridge, SSHError, UbusListenerThread
from . import speedtest_service
from .starlink_service import StarlinkHunterService
from .system_suites import SystemSuitesService
from .terminal_service import handle_terminal_websocket
from .tplink_api import TPLinkAPIError, TPLinkGDPRClient
from .wifi_service import WifiEngineeringService

logger = logging.getLogger("nx620v.app")

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
DATA_DIR = ROOT_DIR / "data"

db = AppDatabase(DATA_DIR / "nx620v_suite.db")
_cfg = db.get_settings()

_init_host = _cfg.get("router_host") or DEFAULT_HOST
_init_pass = _cfg.get("admin_pass") or DEFAULT_ADMIN_PASS

api_client = TPLinkGDPRClient(
    host=_init_host,
    password=_init_pass,
    username="admin",
)
ssh_bridge = PersistentSSHBridge(
    host=_init_host,
    user="admin",
    password=_init_pass,
    api=api_client,
)
modem_svc = ModemService(ssh_bridge, api_client)
fan_svc = FanService(ssh_bridge, db)
wifi_svc = WifiEngineeringService(ssh_bridge, api_client, db)
sys_svc = SystemSuitesService(ssh_bridge, api_client, db)
starlink_svc = StarlinkHunterService(modem_svc, db)
anatel_svc = AnatelService(db)
esim_svc = EsimService(ssh_bridge)


class RuntimeState:
    def __init__(self) -> None:
        self.ws_clients: Set[WebSocket] = set()
        self.ws_client_meta: Dict[WebSocket, Dict[str, Any]] = {}
        self.last_telemetry: Dict[str, Any] = {}
        self.ubus_events: Deque[Dict[str, Any]] = deque(maxlen=150)
        self.recording_session_id: Optional[int] = None
        self.poll_interval: float = float(_cfg.get("poll_interval_sec", "2.0") or 2.0)
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.poll_task: Optional[asyncio.Task] = None
        self.wake_event: Optional[asyncio.Event] = None
        self._ubus_idle_since: Optional[float] = None
        self._last_tower_key: Optional[tuple] = None
        self._cached_towers: List[Dict[str, Any]] = []

    def visible_tabs(self) -> Set[str]:
        return {
            str(meta.get("tab") or "live")
            for ws, meta in list(self.ws_client_meta.items())
            if ws in self.ws_clients and meta.get("visible", True)
        }

    def wake(self) -> None:
        if self.wake_event is not None:
            self.wake_event.set()


state = RuntimeState()
speedtest_mgr = speedtest_service.SpeedtestRunManager(
    ssh_bridge=ssh_bridge,
    fan_svc=fan_svc,
    db=db,
    get_telemetry_fn=lambda: state.last_telemetry,
)


def _on_ubus_event(topic: str, raw_line: str) -> None:
    evt = {"ts": time.time(), "topic": topic, "raw": raw_line}
    state.ubus_events.append(evt)
    starlink_svc.on_ubus_event(topic, raw_line)
    if state.loop and state.ws_clients:
        # Envia eventos ubus apenas para abas visíveis em Engenharia (não desperdiça tráfego nas demais abas)
        asyncio.run_coroutine_threadsafe(_broadcast({"type": "ubus", "event": evt}, only_tabs={"eng"}), state.loop)


ubus_listener = UbusListenerThread(ssh_bridge, _on_ubus_event)
sys_svc.on_restart_ubus = ubus_listener.restart


def _sync_ubus_listener_demand(need_ubus: bool, now: float) -> None:
    """Mantém `ubus listen` ativo apenas quando Starlink D2D está armado ou Engenharia está visível."""
    if need_ubus:
        state._ubus_idle_since = None
        if not ubus_listener.running and not (ubus_listener._thread and ubus_listener._thread.is_alive()):
            ubus_listener.start()
        return
    if ubus_listener._thread and ubus_listener._thread.is_alive():
        if state._ubus_idle_since is None:
            state._ubus_idle_since = now
        elif (now - state._ubus_idle_since) >= 15.0:
            state._ubus_idle_since = None
            ubus_listener.stop()
    else:
        state._ubus_idle_since = None


async def _broadcast(msg: Dict[str, Any], only_tabs: Optional[Set[str]] = None) -> None:
    dead: List[WebSocket] = []
    payload = json.dumps(msg, ensure_ascii=False)
    for ws in list(state.ws_clients):
        meta = state.ws_client_meta.get(ws) or {"tab": "live", "visible": True}
        if only_tabs is not None:
            if not meta.get("visible", True) or str(meta.get("tab") or "live") not in only_tabs:
                continue
        elif not meta.get("visible", True):
            # Não desperdiça serialização/push em abas ocultas em segundo plano
            continue
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        state.ws_clients.discard(ws)
        state.ws_client_meta.pop(ws, None)


async def _collect_full_telemetry(
    include_web: bool,
    include_extra: bool,
    include_at: bool,
    run_guards: bool = True,
    include_ca: bool = True,
    *,
    include_bands: Optional[bool] = None,
    extra_scope: Optional[str] = None,
    include_wifi: bool = True,
    include_thermals: bool = True,
    include_throttling: bool = True,
    include_sys_net: bool = True,
    estimate_towers: bool = True,
) -> Dict[str, Any]:
    tel = await asyncio.to_thread(
        modem_svc.collect_telemetry,
        include_web,
        include_extra,
        include_at,
        include_ca,
        include_bands=include_bands,
        extra_scope=extra_scope,
        include_wifi=include_wifi,
        include_thermals=include_thermals,
        include_throttling=include_throttling,
        include_sys_net=include_sys_net,
    )
    sys_up = (tel.get("system") or {}).get("uptime_sec")
    dev_up = sys_up if sys_up is not None else (tel.get("web") or {}).get("device", {}).get("upTime")
    up_int = int(dev_up) if str(dev_up if dev_up is not None else "").isdigit() else None
    fan_st = await asyncio.to_thread(
        fan_svc.evaluate_telemetry,
        tel.get("thermals") or {},
        tel.pop("_fan_tpled_raw", ""),
        tel.pop("_fan_rpm_raw", ""),
        up_int,
    )
    tel["fan"] = fan_st
    if run_guards:
        tel["wifi_160_guard"] = await asyncio.to_thread(wifi_svc.check_and_enforce_160mhz, up_int)
        tel["boot_reapply"] = await asyncio.to_thread(sys_svc.check_and_reapply_on_boot, up_int)
    else:
        tel["wifi_160_guard"] = wifi_svc.get_guard_status()
        tel["boot_reapply"] = sys_svc.get_boot_reapply_status()
    tel["boot_all"] = _get_boot_all_status()
    sl_status = await asyncio.to_thread(starlink_svc.process_telemetry, tel)
    tel["starlink"] = sl_status
    tel["recording_session_id"] = state.recording_session_id
    tel["ubus_running"] = ubus_listener.running

    # Estimativa de torre Anatel sob demanda (somente em Visão Geral / Anatel) com cache por célula servidora
    if estimate_towers:
        s_cfg = await asyncio.to_thread(db.get_settings)
        lat_s, lon_s = s_cfg.get("antenna_lat", ""), s_cfg.get("antenna_lon", "")
        serving = tel.get("serving")
        if lat_s and lon_s and serving and not sl_status.get("satellite_detected"):
            tkey = (
                lat_s,
                lon_s,
                serving.get("operator") or "",
                serving.get("rat_name") or "",
                serving.get("band") or "",
            )
            if tkey != state._last_tower_key:
                try:
                    est = await asyncio.to_thread(
                        anatel_svc.estimate_serving_tower,
                        float(lat_s),
                        float(lon_s),
                        tkey[2],
                        tkey[3],
                        tkey[4],
                    )
                    state._cached_towers = est[:5]
                    state._last_tower_key = tkey
                except Exception:
                    state._cached_towers = []
            tel["estimated_towers"] = state._cached_towers
        else:
            tel["estimated_towers"] = []
    elif state._cached_towers:
        tel["estimated_towers"] = state._cached_towers
    return tel


async def _wait_or_wake(seconds: float) -> None:
    if state.wake_event is None:
        await asyncio.sleep(seconds)
        return
    try:
        await asyncio.wait_for(state.wake_event.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass
    finally:
        state.wake_event.clear()


async def _telemetry_loop() -> None:
    tick = 0
    while True:
        try:
            now = time.time()
            vis_tabs = state.visible_tabs()
            has_visible_ui = bool(vis_tabs)
            recording_on = state.recording_session_id is not None
            starlink_on = starlink_svc.active
            fan_active = fan_svc.config.get("mode") in ("manual", "curve")
            guards_active = (
                wifi_svc.is_guard_enabled()
                or sys_svc.is_boot_reapply_enabled()
                or bool(fan_svc.config.get("boot_reapply", False))
            )

            # ubus listen sob demanda (somente Starlink ativo ou aba Engenharia visível)
            await asyncio.to_thread(_sync_ubus_listener_demand, starlink_on or ("eng" in vis_tabs), now)

            # Modo 1: 100% ocioso (sem aba visível, sem gravação, sem Starlink, cooler em factory)
            if not has_visible_ui and not recording_on and not starlink_on and not fan_active:
                if guards_active:
                    # Apenas 1 `read` em `/proc/uptime` a cada 15s (0 forks, 0 AT, 0 iwpriv) para detectar reboot
                    up_int = await asyncio.to_thread(modem_svc.read_uptime_only)
                    if up_int is not None:
                        await asyncio.to_thread(fan_svc.evaluate_telemetry, {}, "", "", up_int)
                        await asyncio.to_thread(wifi_svc.check_and_enforce_160mhz, up_int)
                        await asyncio.to_thread(sys_svc.check_and_reapply_on_boot, up_int)
                # Sem guards ativos: repouso absoluto (ZERO comandos ao roteador até o usuário abrir/voltar à aba!)
                await _wait_or_wake(15.0)
                continue

            # Modo 2: Segundo plano com apenas controle térmico do cooler ativo (manual/curva)
            if not has_visible_ui and not recording_on and not starlink_on and fan_active:
                include_wifi_bg = (now - modem_svc._last_wifi_ts) >= 15.0
                tel = await _collect_full_telemetry(
                    include_web=False,
                    include_extra=False,
                    include_at=False,
                    run_guards=guards_active,
                    include_ca=False,
                    include_bands=False,
                    extra_scope="none",
                    include_wifi=include_wifi_bg,
                    include_thermals=True,
                    include_throttling=False,
                    include_sys_net=False,
                    estimate_towers=False,
                )
                if state.last_telemetry:
                    merged = dict(state.last_telemetry)
                    merged["ts"] = tel["ts"]
                    merged["thermals"] = tel["thermals"]
                    merged["fan"] = tel["fan"]
                    if include_wifi_bg:
                        merged["wifi_live"] = tel["wifi_live"]
                        merged["wifi_radios"] = tel["wifi_radios"]
                    if tel.get("system", {}).get("uptime_sec") is not None:
                        merged_sys = dict(merged.get("system") or {})
                        merged_sys["uptime_sec"] = tel["system"]["uptime_sec"]
                        merged["system"] = merged_sys
                    state.last_telemetry = merged
                else:
                    state.last_telemetry = tel
                tick += 1
                await _wait_or_wake(5.0)
                continue

            # Modo 3: UI visível, gravação ou Starlink D2D ativo — coleta estritamente sob demanda por aba
            if starlink_on:
                interval = 2.0
                include_at = True
                include_ca = False
                include_bands = ("radio" in vis_tabs) and (
                    not modem_svc.has_cached_bands() or (now - modem_svc._last_bands_ts) >= 60.0
                )
                extra_scope = "none"
                include_wifi = bool(vis_tabs & {"live", "wifi"} or fan_active) and (
                    (now - modem_svc._last_wifi_ts) >= 10.0
                )
                include_thermals = has_visible_ui or recording_on or fan_active
                include_throttling = has_visible_ui and ((now - modem_svc._last_throt_ts) >= 10.0)
                estimate_towers = bool(vis_tabs & {"live", "anatel"})
            else:
                speedtest_busy = speedtest_mgr.is_running()
                interval = max(2.0, min(15.0, state.poll_interval))
                want_cell = recording_on or bool(vis_tabs & {"live", "starlink", "radio", "anatel", "speedtest"})
                include_at = (not esim_svc.busy) and (not speedtest_busy) and want_cell and (
                    (modem_svc._last_at_ts == 0.0) or ((now - modem_svc._last_at_ts) >= 15.0)
                )
                include_ca = include_at and (recording_on or bool(vis_tabs & {"live", "speedtest"}))
                include_bands = (not esim_svc.busy) and (not speedtest_busy) and ("radio" in vis_tabs) and (
                    (not modem_svc.has_cached_bands()) or ((now - modem_svc._last_bands_ts) >= 60.0)
                )

                # RF extra dividido por aba: ZERO comandos desperdiçados fora da aba que exibe!
                need_ov_extra = (
                    (not esim_svc.busy)
                    and (not speedtest_busy)
                    and ("live" in vis_tabs)
                    and ((modem_svc._last_extra_overview_ts == 0.0) or ((now - modem_svc._last_extra_overview_ts) >= 60.0))
                )
                need_mimo_extra = (
                    (not esim_svc.busy)
                    and (not speedtest_busy)
                    and ("mimo" in vis_tabs)
                    and ((modem_svc._last_extra_mimo_ts == 0.0) or ((now - modem_svc._last_extra_mimo_ts) >= 30.0))
                )
                if need_ov_extra and need_mimo_extra:
                    extra_scope = "all"
                elif need_ov_extra:
                    extra_scope = "overview"
                elif need_mimo_extra:
                    extra_scope = "mimo"
                else:
                    extra_scope = "none"

                # Wi-Fi `iwpriv stat` no máximo a cada 10s e apenas em Visão Geral / Wi-Fi / Speedtest / cooler ativo
                # (pausado durante execução ativa de Speedtest para evitar contenção de `iwpriv` no driver `mt_wifi`)
                include_wifi = (not speedtest_busy) and bool(vis_tabs & {"live", "wifi", "speedtest"} or fan_active) and (
                    (modem_svc._last_wifi_ts == 0.0) or ((now - modem_svc._last_wifi_ts) >= 10.0)
                )
                include_thermals = bool(vis_tabs & {"live", "hardware", "wifi", "speedtest"}) or recording_on or fan_active
                include_throttling = (not speedtest_busy) and has_visible_ui and (
                    (modem_svc._last_throt_ts == 0.0) or ((now - modem_svc._last_throt_ts) >= 10.0)
                )
                estimate_towers = (not speedtest_busy) and bool(vis_tabs & {"live", "anatel"})

            tel = await _collect_full_telemetry(
                include_web=False,
                include_extra=False,
                include_at=include_at,
                run_guards=guards_active and (not speedtest_mgr.is_running()),
                include_ca=include_ca,
                include_bands=include_bands,
                extra_scope=extra_scope,
                include_wifi=include_wifi,
                include_thermals=include_thermals,
                include_throttling=include_throttling,
                include_sys_net=True,
                estimate_towers=estimate_towers,
            )
            state.last_telemetry = tel

            # Gravação de sessão no SQLite (inclui dl_kbps / ul_kbps e bandas CA agregadas)
            if state.recording_session_id is not None:
                serving = tel.get("serving")
                ca_data = tel.get("ca") or {}
                therms = tel.get("thermals") or {}
                sys_m = tel.get("system") or {}
                pa_temp = max(
                    [v for k, v in therms.items() if k in ("nrpa_ntc", "ltepa_ntc", "md_5g", "md_4g") and v is not None],
                    default=None,
                )
                dl_mbps = sys_m.get("dl_mbps")
                ul_mbps = sys_m.get("ul_mbps")
                band_recorded = (ca_data.get("combo") or None) or (serving.get("band") if serving else None)
                await asyncio.to_thread(
                    db.add_sample,
                    state.recording_session_id,
                    {
                        "ts": tel["ts"],
                        "rat": serving.get("rat_name") if serving else tel.get("rat_active_name"),
                        "band": band_recorded,
                        "arfcn": serving.get("arfcn") if serving else None,
                        "pci": serving.get("pci") if serving else None,
                        "plmn": serving.get("plmn") if serving else None,
                        "cell_id": serving.get("cell_id") if serving else None,
                        "rsrp": serving.get("rsrp") if serving else None,
                        "rsrq": serving.get("rsrq") if serving else None,
                        "sinr": serving.get("sinr") if serving else None,
                        "dl_kbps": round(float(dl_mbps) * 1000.0, 1) if dl_mbps is not None else None,
                        "ul_kbps": round(float(ul_mbps) * 1000.0, 1) if ul_mbps is not None else None,
                        "temp_soc": therms.get("soc_max"),
                        "temp_pa": pa_temp,
                        "raw": {
                            "lock": tel.get("lock"),
                            "ipv4": tel.get("ipv4"),
                            "reg_4g": tel.get("reg_4g"),
                            "ca": ca_data.get("combo") or "",
                            "ca_bw_mhz": ca_data.get("total_dl_bw_mhz"),
                        },
                    },
                )

            if state.ws_clients and has_visible_ui:
                await _broadcast({"type": "telemetry", "data": tel})
            tick += 1
            await _wait_or_wake(interval)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            err_payload = {"type": "error", "ts": time.time(), "message": str(exc)}
            if state.ws_clients:
                await _broadcast(err_payload)
            await _wait_or_wake(3.0)


@asynccontextmanager
async def lifespan(_: FastAPI):
    state.loop = asyncio.get_running_loop()
    state.wake_event = asyncio.Event()
    # Só inicia ubus listen no boot se Starlink D2D já estiver armado (demais casos sob demanda na aba Engenharia)
    if starlink_svc.active:
        ubus_listener.start()
    state.poll_task = asyncio.create_task(_telemetry_loop())
    try:
        yield
    finally:
        if state.poll_task:
            state.poll_task.cancel()
            try:
                await state.poll_task
            except asyncio.CancelledError:
                pass
        ubus_listener.stop()
        try:
            await asyncio.to_thread(speedtest_mgr.cancel)
        except Exception:
            pass
        # Devolve o controle térmico ao thermal_engine antes de fechar o SSH (evita cooler travado)
        try:
            await asyncio.to_thread(fan_svc.restore_thermal_engine_on_shutdown)
        except Exception:
            logger.exception("Falha ao restaurar thermal_engine no shutdown")
        ssh_bridge.close()


app = FastAPI(title="nx620v-suite Web NOC", version="3.0.0", lifespan=lifespan)


@app.exception_handler(ValueError)
@app.exception_handler(KeyError)
@app.exception_handler(OverflowError)
async def _handle_bad_request(_: Request, exc: Exception):
    return JSONResponse(status_code=400, content={"detail": str(exc), "error_type": type(exc).__name__})


@app.exception_handler(SSHError)
@app.exception_handler(TPLinkAPIError)
async def _handle_upstream_error(_: Request, exc: Exception):
    return JSONResponse(status_code=502, content={"detail": str(exc), "error_type": type(exc).__name__})


@app.exception_handler(TimeoutError)
async def _handle_timeout_error(_: Request, exc: TimeoutError):
    return JSONResponse(
        status_code=504,
        content={"detail": str(exc) or "Tempo limite excedido ao comunicar com o roteador.", "error_type": "TimeoutError"},
    )


@app.exception_handler(Exception)
async def _handle_unexpected_error(request: Request, exc: Exception):
    logger.exception("Erro interno em %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Erro interno no servidor.", "error_type": type(exc).__name__},
    )


# --- Autenticação PIN opcional (centralizada e timing-safe) ---

def get_effective_pin() -> str:
    return db.get_settings().get("ui_pin", "").strip()


def _pin_matches(provided: Optional[str], expected: str) -> bool:
    if not expected:
        return True
    return hmac.compare_digest((provided or "").strip(), expected)


def check_pin(x_ui_pin: Optional[str] = Header(default=None), pin: Optional[str] = Query(default=None)) -> None:
    expected = get_effective_pin()
    if not _pin_matches(x_ui_pin or pin, expected):
        raise HTTPException(status_code=401, detail="PIN incorreto ou ausente.")


# --- Schemas ---

class SettingsUpdate(BaseModel):
    router_host: Optional[str] = None
    admin_pass: Optional[str] = None
    user_pass: Optional[str] = None
    antenna_lat: Optional[str] = None
    antenna_lon: Optional[str] = None
    poll_interval_sec: Optional[float] = None
    ui_pin: Optional[str] = None


class EarfcnLockReq(BaseModel):
    earfcn: int
    pci: Optional[int] = None
    rat: int = 7
    mode: int = 3
    rat_mode: Optional[str] = "4g"
    cycle: bool = True


class Nr5gLockReq(BaseModel):
    enable: bool = True
    nrarfcn: Optional[int] = None
    pci: Optional[int] = None
    band: Optional[int] = None
    scs: int = 30


class BandLockReq(BaseModel):
    lte: Optional[List[int]] = None
    nr: Optional[List[int]] = None
    umts: Optional[List[int]] = None
    cycle: bool = True


class RatReq(BaseModel):
    mode: str
    persist_web: bool = False
    cycle: bool = True


class UnlockReq(BaseModel):
    target_rat: Optional[str] = None
    restore_bands: bool = True


class MimoReq(BaseModel):
    tech: str  # "4g" or "5g"
    mode: str  # "4x4" or "2x2"


class StarlinkActivateReq(BaseModel):
    earfcn: int = 3425
    plmn: str = "72435"
    apn: str = "zap.vivo.com.br"
    ipv4_only: bool = True
    force_plmn: bool = False
    fast_pdn: bool = True
    pause_mobiledog: bool = True
    keepalive: bool = True


class PresetReq(BaseModel):
    name: str
    description: str = ""
    config: Dict[str, Any]


class LedReq(BaseModel):
    name: str
    brightness: Optional[int] = None
    trigger: Optional[str] = None


class AtReq(BaseModel):
    cmd: str
    via_mobile_cli: bool = False


class EsimEnableReq(BaseModel):
    iccid: str
    reset: str = "cfun0"


class EsimDeleteReq(BaseModel):
    iccid: str
    confirm: str  # 4 últimos dígitos do ICCID


class EsimNicknameReq(BaseModel):
    iccid: str
    nickname: str = ""


class EsimNotifyReq(BaseModel):
    seqs: List[int]


class EsimDownloadReq(BaseModel):
    code: str
    confirm: str = ""
    send_imei: bool = False


class EsimDecisionReq(BaseModel):
    accept: bool


class Tr181Req(BaseModel):
    oid: str
    operation: str = "go"
    data: Dict[str, Any] = {}


class EsbpReq(BaseModel):
    action: str = "get"
    name: str
    value: Optional[str] = None


class PlmnReq(BaseModel):
    mode: str = "auto"
    plmn: str = ""
    rat: int = 7


class SmsSendReq(BaseModel):
    number: str
    text: str


class VoiceReq(BaseModel):
    action: str
    param: str = ""


class ApnIaReq(BaseModel):
    apn: str
    pdp_type: int = 1
    roaming_type: int = 1


class AnatelSyncReq(BaseModel):
    ufs: Optional[List[str]] = None


class FanConfigReq(BaseModel):
    mode: str  # manual | curve | factory
    manual_gear: Optional[int] = None
    temp_low: Optional[float] = None
    temp_mid: Optional[float] = None
    temp_turbo: Optional[float] = None
    hysteresis: Optional[float] = None


class WifiRadioUpdateReq(BaseModel):
    stack: str
    updates: Dict[str, Any]


class WifiIwprivReq(BaseModel):
    iface: str
    param: str
    value: str


class WifiForce160Req(BaseModel):
    channel: int = 36
    enable_guard: bool = True
    calibrate_base2: bool = True
    force_reprime: bool = False


class WifiGuard160Req(BaseModel):
    enabled: bool
    channel: Optional[int] = None


class WifiSsidUpdateReq(BaseModel):
    iface: str
    ssid: Optional[str] = None
    password: Optional[str] = None
    mode_enabled: Optional[str] = None
    hidden: Optional[bool] = None
    isolation: Optional[bool] = None


class WifiDiagReq(BaseModel):
    load_secs: int = 0
    include_survey: bool = True
    redact_ssid: bool = False
    redact_mac: bool = False
    load_url: str = ""
    client_note: str = ""
    use_lan_speedtest: bool = False


class WifiSpeedtestReq(BaseModel):
    duration_secs: int = 5
    streams: int = 4
    mode: str = "both"  # both | dl | ul
    iface: str = "rai0"
    note: str = ""


class SpeedtestEulaReq(BaseModel):
    accepted: bool = True


class SpeedtestInstallReq(BaseModel):
    force: bool = False


class SpeedtestWanStartReq(BaseModel):
    server_id: Optional[int] = None
    iface: str = ""
    note: str = ""


class SpeedtestNoteReq(BaseModel):
    note: str = ""


class CpuGovReq(BaseModel):
    governor: str


class HwnatToggleReq(BaseModel):
    enabled: bool


class SwitchOptReq(BaseModel):
    hw_led: Optional[int] = None
    port_mirror: Optional[int] = None
    master_led: Optional[int] = None


class WanCfgUpdateReq(BaseModel):
    updates: Dict[str, Any]


class PdnActionReq(BaseModel):
    action: str
    apn: str = "zap.vivo.com.br"
    ip_type: int = 1


class SuiteCliReq(BaseModel):
    suite: str
    args: str = ""


class RouterDiagReq(BaseModel):
    tool: str
    target: str
    iface: str = ""
    count: int = 4


class PowerActionReq(BaseModel):
    action: str


class BootReapplyReq(BaseModel):
    enabled: bool


class DiagStreamReq(BaseModel):
    enabled: bool
    port: int = 10001


# --- Endpoints Principais ---

@app.get("/api/auth/check")
async def auth_check(x_ui_pin: Optional[str] = Header(default=None), pin: Optional[str] = Query(default=None)):
    expected = await asyncio.to_thread(get_effective_pin)
    return {"pin_required": bool(expected), "authorized": _pin_matches(x_ui_pin or pin, expected)}


@app.get("/api/bootstrap", dependencies=[Depends(check_pin)])
async def get_bootstrap():
    s = await asyncio.to_thread(db.get_settings)
    safe_s = {k: ("••••" if k in ("admin_pass", "user_pass", "ui_pin") and v else v) for k, v in s.items()}
    return {
        "settings": safe_s,
        "supported_bands": {"umts": SUPPORTED_UMTS_BANDS, "lte": SUPPORTED_LTE_BANDS, "nr": SUPPORTED_NR_BANDS},
        "ufs": BR_UFS,
        "presets": await asyncio.to_thread(db.list_presets),
        "starlink": starlink_svc.get_status(),
        "fan": fan_svc.get_status(),
        "wifi_160_guard": wifi_svc.get_guard_status(),
        "boot_reapply": sys_svc.get_boot_reapply_status(),
        "boot_all": _get_boot_all_status(),
        "starlink_passes": await asyncio.to_thread(db.list_starlink_passes, 50),
        "anatel": await asyncio.to_thread(db.get_anatel_status),
        "anatel_sync": anatel_svc.get_sync_state(),
        "sessions": await asyncio.to_thread(db.list_sessions),
        "recording_session_id": state.recording_session_id,
        "telemetry": state.last_telemetry,
    }


@app.post("/api/settings", dependencies=[Depends(check_pin)])
async def update_settings(req: SettingsUpdate):
    updates = {k: v for k, v in req.model_dump().items() if v is not None and v != "••••"}
    if "router_host" in updates:
        host_clean = str(updates["router_host"]).strip()
        if not host_clean or re.search(r"[\s/\\;|&]", host_clean):
            raise HTTPException(400, "router_host inválido.")
        updates["router_host"] = host_clean
    if "poll_interval_sec" in updates:
        poll_val = float(updates["poll_interval_sec"])
        if not math.isfinite(poll_val):
            raise HTTPException(400, "poll_interval_sec inválido.")
        poll_val = max(2.0, min(15.0, poll_val))
        updates["poll_interval_sec"] = poll_val
    for coord_key, lo, hi in (("antenna_lat", -90.0, 90.0), ("antenna_lon", -180.0, 180.0)):
        if coord_key in updates:
            val_s = str(updates[coord_key]).strip()
            if val_s:
                try:
                    coord_f = float(val_s)
                except ValueError as exc:
                    raise HTTPException(400, f"{coord_key} deve ser numérico.") from exc
                if not (math.isfinite(coord_f) and lo <= coord_f <= hi):
                    raise HTTPException(400, f"{coord_key} fora do intervalo [{lo}, {hi}].")
            updates[coord_key] = val_s

    saved = await asyncio.to_thread(db.set_settings, updates)
    if "poll_interval_sec" in updates:
        state.poll_interval = float(updates["poll_interval_sec"])
    if "router_host" in updates or "admin_pass" in updates:
        host = saved.get("router_host") or DEFAULT_HOST
        pwd = saved.get("admin_pass") or DEFAULT_ADMIN_PASS
        api_client.configure(host, pwd, "admin")
        ssh_bridge.configure(host, pwd, "admin")
    if "antenna_lat" in updates or "antenna_lon" in updates:
        state._last_tower_key = None
        state.wake()
    return {"ok": True}


@app.get("/api/telemetry", dependencies=[Depends(check_pin)])
async def get_telemetry_now(fresh: bool = False):
    if fresh or not state.last_telemetry:
        try:
            vis_tabs = state.visible_tabs()
            extra_scope = "all" if fresh else ("mimo" if "mimo" in vis_tabs else "none")
            tel = await _collect_full_telemetry(
                include_web=False,
                include_extra=fresh,
                include_at=True,
                run_guards=False,
                include_ca=not starlink_svc.active,
                include_bands=fresh or ("radio" in vis_tabs),
                extra_scope=extra_scope,
                include_wifi=True,
                include_thermals=True,
                include_throttling=True,
                include_sys_net=True,
                estimate_towers=True,
            )
            state.last_telemetry = tel
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Roteador indisponível ou reconectando: {exc}")
    return state.last_telemetry


@app.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket, pin: Optional[str] = Query(default=None)):
    expected = await asyncio.to_thread(get_effective_pin)
    if not _pin_matches(pin, expected):
        await ws.close(code=4401)
        return
    await ws.accept()
    state.ws_clients.add(ws)
    state.ws_client_meta[ws] = {"tab": "live", "visible": True}
    state.wake()
    try:
        if state.last_telemetry:
            await ws.send_text(json.dumps({"type": "telemetry", "data": state.last_telemetry}, ensure_ascii=False))
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text('{"type":"pong"}')
                continue
            if msg.startswith("{"):
                try:
                    data = json.loads(msg)
                except Exception:
                    continue
                if isinstance(data, dict) and data.get("type") == "client_state":
                    prev = state.ws_client_meta.get(ws) or {"tab": "live", "visible": True}
                    new_tab = str(data.get("tab") or prev.get("tab") or "live")[:24]
                    new_vis = bool(data.get("visible", True))
                    state.ws_client_meta[ws] = {"tab": new_tab, "visible": new_vis}
                    if new_vis and new_tab == "eng" and (prev.get("tab") != "eng" or not prev.get("visible")):
                        for evt in list(state.ubus_events)[-20:]:
                            await ws.send_text(json.dumps({"type": "ubus", "event": evt}, ensure_ascii=False))
                    if new_vis and (new_tab != prev.get("tab") or not prev.get("visible")):
                        state.wake()
    except WebSocketDisconnect:
        pass
    finally:
        state.ws_clients.discard(ws)
        state.ws_client_meta.pop(ws, None)


@app.websocket("/ws/terminal")
async def ws_terminal(
    ws: WebSocket,
    pin: Optional[str] = Query(default=None),
    cols: int = Query(default=120),
    rows: int = Query(default=30),
):
    expected = await asyncio.to_thread(get_effective_pin)
    if not _pin_matches(pin, expected):
        await ws.close(code=4401)
        return
    cfg = await asyncio.to_thread(db.get_settings)
    host = cfg.get("router_host") or DEFAULT_HOST
    pwd = cfg.get("admin_pass") or DEFAULT_ADMIN_PASS
    await handle_terminal_websocket(
        ws=ws,
        host=host,
        user="admin",
        password=pwd,
        api=api_client,
        cols=cols,
        rows=rows,
    )


# --- Starlink D2D ---

@app.post("/api/starlink/activate", dependencies=[Depends(check_pin)])
async def starlink_activate(req: StarlinkActivateReq):
    res = await asyncio.to_thread(starlink_svc.activate, req.model_dump())
    ubus_listener.start()
    state.wake()
    return res


@app.post("/api/starlink/restore", dependencies=[Depends(check_pin)])
async def starlink_restore(target_rat: str = Query(default="5g")):
    res = await asyncio.to_thread(starlink_svc.restore_normal, target_rat)
    state.wake()
    return res


@app.get("/api/starlink/status", dependencies=[Depends(check_pin)])
async def starlink_status():
    return {"status": starlink_svc.get_status(), "passes": await asyncio.to_thread(db.list_starlink_passes, 100)}


@app.post("/api/starlink/trigger-pdn", dependencies=[Depends(check_pin)])
async def starlink_trigger_pdn(apn: str = Query(default="zap.vivo.com.br")):
    out = await asyncio.to_thread(modem_svc.fast_trigger_pdn, apn)
    return {"output": out}


# --- Rádio & Locks ---

@app.post("/api/radio/lock-earfcn", dependencies=[Depends(check_pin)])
async def lock_earfcn(req: EarfcnLockReq):
    return await asyncio.to_thread(modem_svc.lock_earfcn, req.earfcn, req.pci, req.rat, req.mode, req.rat_mode, req.cycle)


@app.post("/api/radio/lock-5g", dependencies=[Depends(check_pin)])
async def lock_5g(req: Nr5gLockReq):
    clear_out = None
    if req.enable:
        clear_out = await asyncio.to_thread(ssh_bridge.at, "AT+EMMCHLCK=0")
        if "ERROR" in (clear_out or "").upper():
            raise HTTPException(502, f"Falha ao limpar lock LTE antes do lock 5G: {clear_out.strip()}")
    res = await asyncio.to_thread(api_client.set_5g_cell_lock, req.enable, req.nrarfcn, req.pci, req.band, req.scs)
    if clear_out is not None and isinstance(res, dict):
        res["lte_lock_clear"] = clear_out.strip()
    return res


@app.post("/api/radio/lock-bands", dependencies=[Depends(check_pin)])
async def lock_bands(req: BandLockReq):
    return await asyncio.to_thread(modem_svc.lock_bands, req.lte, req.nr, req.umts, req.cycle)


@app.post("/api/radio/unlock", dependencies=[Depends(check_pin)])
async def unlock_radio(req: UnlockReq):
    return await asyncio.to_thread(modem_svc.unlock_all, req.target_rat, req.restore_bands, True)


@app.post("/api/radio/rat", dependencies=[Depends(check_pin)])
async def set_rat(req: RatReq):
    return await asyncio.to_thread(modem_svc.set_rat, req.mode, req.persist_web, req.cycle)


@app.post("/api/radio/5g-opt", dependencies=[Depends(check_pin)])
async def set_5g_opt(opt: str = Query(...)):
    return {"resp": await asyncio.to_thread(modem_svc.set_5g_opt, opt)}


@app.post("/api/radio/epratl", dependencies=[Depends(check_pin)])
async def set_epratl(enable: bool = Query(...), rat: Optional[int] = Query(default=None)):
    return {"resp": await asyncio.to_thread(modem_svc.set_epratl, enable, rat)}


@app.post("/api/radio/mimo", dependencies=[Depends(check_pin)])
async def set_mimo(req: MimoReq):
    return await asyncio.to_thread(modem_svc.set_mimo, req.tech, req.mode)


@app.post("/api/radio/fast-dormancy", dependencies=[Depends(check_pin)])
async def set_fd(param: str = Query(...)):
    return await asyncio.to_thread(modem_svc.set_fast_dormancy, param)


@app.post("/api/radio/plmn", dependencies=[Depends(check_pin)])
async def set_plmn(req: PlmnReq):
    return {"resp": await asyncio.to_thread(modem_svc.set_plmn_selection, req.mode, req.plmn, req.rat)}


@app.post("/api/radio/cycle", dependencies=[Depends(check_pin)])
async def cycle_radio():
    return {"resp": await asyncio.to_thread(ssh_bridge.at_batch, ["AT+CFUN=4", "AT+CFUN=1"], {0: 1.5})}


@app.post("/api/radio/scan-bands", dependencies=[Depends(check_pin)])
async def scan_bands(bands: str = Query(default="1,3,7,28"), dwell: float = Query(default=4.5)):
    b_list = [int(x) for x in re.findall(r"\d+", bands)]
    if not b_list or any(b < 1 or b > 96 for b in b_list):
        raise HTTPException(400, "Informe ao menos uma banda LTE válida (1-96).")
    if not math.isfinite(dwell):
        raise HTTPException(400, "Parâmetro dwell inválido.")
    res = await asyncio.to_thread(modem_svc.scan_lte_bands, b_list, max(2.0, min(12.0, dwell)))
    return {"results": res}


@app.get("/api/radio/scan-operators", dependencies=[Depends(check_pin)])
async def scan_operators():
    return {"raw": await asyncio.to_thread(modem_svc.scan_operators)}


@app.get("/api/radio/apn-ia", dependencies=[Depends(check_pin)])
async def get_apn_ia():
    return {"raw": await asyncio.to_thread(modem_svc.get_apn_ia)}


@app.post("/api/radio/apn-ia", dependencies=[Depends(check_pin)])
async def set_apn_ia(req: ApnIaReq):
    return {"raw": await asyncio.to_thread(modem_svc.set_apn_ia, req.apn, req.pdp_type, req.roaming_type)}


@app.get("/api/rf/calc", dependencies=[Depends(check_pin)])
async def rf_calc(channel: int = Query(...)):
    lte = earfcn_to_info(channel)
    nr_freq, nr_bands = nrarfcn_to_bands(channel)
    return {
        "channel": channel,
        "lte": {"band": lte[0].band, "name": lte[0].name, "duplex": lte[0].duplex, "freq_mhz": lte[1]} if lte else None,
        "nr": {"freq_mhz": nr_freq, "bands": nr_bands} if nr_freq is not None else None,
    }


# --- Presets ---

@app.get("/api/presets", dependencies=[Depends(check_pin)])
async def list_presets():
    return {"presets": await asyncio.to_thread(db.list_presets)}


@app.post("/api/presets", dependencies=[Depends(check_pin)])
async def save_preset(req: PresetReq):
    pid = await asyncio.to_thread(db.save_preset, req.name, req.description, req.config)
    return {"id": pid, "presets": await asyncio.to_thread(db.list_presets)}


@app.delete("/api/presets/{preset_id}", dependencies=[Depends(check_pin)])
async def delete_preset(preset_id: int):
    deleted = await asyncio.to_thread(db.delete_preset, preset_id)
    if not deleted:
        raise HTTPException(404, "Preset não encontrado.")
    return {"presets": await asyncio.to_thread(db.list_presets)}


@app.post("/api/presets/{preset_id}/apply", dependencies=[Depends(check_pin)])
async def apply_preset(preset_id: int):
    presets = await asyncio.to_thread(db.list_presets)
    preset = next((p for p in presets if p["id"] == preset_id), None)
    if not preset:
        raise HTTPException(404, "Preset não encontrado")
    cfg = preset["config"]
    ptype = cfg.get("type")
    if ptype == "earfcn":
        if cfg.get("earfcn") is None:
            raise HTTPException(400, "Preset de EARFCN sem campo 'earfcn' válido.")
        earfcn_val = int(cfg["earfcn"])
        raw_rat = cfg.get("rat")
        rat_code = int(cfg.get("rat_code", raw_rat if isinstance(raw_rat, int) else 7))
        rat_mode = cfg.get("rat_mode") or (raw_rat if isinstance(raw_rat, str) else "4g")
        if cfg.get("lte_bands"):
            await asyncio.to_thread(modem_svc.lock_bands, cfg["lte_bands"], None, None, False)
        return await asyncio.to_thread(
            modem_svc.lock_earfcn, earfcn_val, cfg.get("pci"), rat_code, int(cfg.get("mode", 3)), rat_mode, True
        )
    if ptype == "bands":
        await asyncio.to_thread(modem_svc.unlock_all, cfg.get("rat"), False, False)
        return await asyncio.to_thread(modem_svc.lock_bands, cfg.get("lte"), cfg.get("nr"), cfg.get("umts"), True)
    if ptype == "unlock":
        return await asyncio.to_thread(modem_svc.unlock_all, cfg.get("rat", "5g"), True, True)
    raise HTTPException(400, f"Tipo de preset desconhecido: {ptype}")


# --- Cooler / Ventoinha ---

@app.get("/api/fan/status", dependencies=[Depends(check_pin)])
async def fan_status():
    return fan_svc.get_status()


@app.post("/api/fan/config", dependencies=[Depends(check_pin)])
async def fan_config(req: FanConfigReq):
    res = await asyncio.to_thread(
        fan_svc.set_mode,
        req.mode,
        req.manual_gear,
        req.temp_low,
        req.temp_mid,
        req.temp_turbo,
        req.hysteresis,
    )
    state.wake()
    return res


@app.post("/api/fan/boot-reapply", dependencies=[Depends(check_pin)])
async def fan_boot_reapply(req: BootReapplyReq):
    fan_st = await asyncio.to_thread(fan_svc.set_boot_reapply, req.enabled)
    state.wake()
    return {"fan": fan_st, "boot_all": _get_boot_all_status()}


# --- Wi-Fi 6 Engenharia ---

@app.get("/api/wifi/state", dependencies=[Depends(check_pin)])
async def wifi_state():
    return await asyncio.to_thread(wifi_svc.get_full_state)


@app.post("/api/wifi/radio", dependencies=[Depends(check_pin)])
async def wifi_update_radio(req: WifiRadioUpdateReq):
    res = await asyncio.to_thread(wifi_svc.update_radio_tr181, req.stack, req.updates)
    modem_svc._last_wifi_ts = 0.0
    state.wake()
    return res


@app.post("/api/wifi/iwpriv", dependencies=[Depends(check_pin)])
async def wifi_iwpriv_set(req: WifiIwprivReq):
    return await asyncio.to_thread(wifi_svc.iwpriv_set, req.iface, req.param, req.value)


@app.post("/api/wifi/survey", dependencies=[Depends(check_pin)])
async def wifi_survey(iface: str = Query(default="ra0")):
    return await asyncio.to_thread(wifi_svc.site_survey, iface)


@app.post("/api/wifi/force-160", dependencies=[Depends(check_pin)])
async def wifi_force_160(req: WifiForce160Req):
    res = await asyncio.to_thread(
        wifi_svc.apply_160mhz_live,
        req.channel,
        req.enable_guard,
        "manual",
        req.calibrate_base2,
        req.force_reprime,
    )
    modem_svc._last_wifi_ts = 0.0
    state.wake()
    return res


@app.post("/api/wifi/revert-160-ram", dependencies=[Depends(check_pin)])
async def wifi_revert_160_ram():
    wifi_svc.set_160_guard(False)
    res = await asyncio.to_thread(wifi_svc.restore_stock_5g_eeprom, True)
    res["guard"] = wifi_svc.get_guard_status()
    modem_svc._last_wifi_ts = 0.0
    state.wake()
    return res


@app.post("/api/wifi/guard-160", dependencies=[Depends(check_pin)])
async def wifi_guard_160(req: WifiGuard160Req):
    res = await asyncio.to_thread(wifi_svc.set_160_guard, req.enabled, req.channel)
    state.wake()
    return res


@app.post("/api/wifi/ssid", dependencies=[Depends(check_pin)])
async def wifi_update_ssid(req: WifiSsidUpdateReq):
    try:
        res = await asyncio.to_thread(
            wifi_svc.update_ssid_security,
            req.iface,
            req.ssid,
            req.password,
            req.mode_enabled,
            req.hidden,
            req.isolation,
        )
        modem_svc._last_wifi_ts = 0.0
        state.wake()
        return res
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/wifi/diagnostic", dependencies=[Depends(check_pin)])
async def wifi_diagnostic(req: WifiDiagReq):
    try:
        return await asyncio.to_thread(
            wifi_svc.collect_wifi_diagnostic,
            req.load_secs,
            req.include_survey,
            req.redact_ssid,
            req.redact_mac,
            req.load_url,
            req.client_note,
            req.use_lan_speedtest,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/wifi/speedtest", dependencies=[Depends(check_pin)])
async def wifi_lan_speedtest(req: WifiSpeedtestReq):
    try:
        def _exec():
            return speedtest_service.run_lan_speedtest(
                host=ssh_bridge.host,
                run_shell_fn=lambda cmd, timeout=10.0: ssh_bridge.run_shell(cmd, timeout=timeout, retry=True),
                duration_secs=req.duration_secs,
                streams=req.streams,
                mode=req.mode,
                iface=req.iface,
                fan_svc=fan_svc,
                use_boost=True,
            )

        return await asyncio.to_thread(_exec)
    except ValueError as e:
        raise HTTPException(400, str(e))


# --- Speedtest Unificado (WAN Quectel / Ookla CLI + LAN Wi-Fi / nx_speedd + Histórico SQLite) ---

@app.get("/api/speedtest/status", dependencies=[Depends(check_pin)])
async def speedtest_status():
    eula_ok = db.get_settings().get("ookla_eula_accepted") == "1"
    st = await asyncio.to_thread(speedtest_service.get_ookla_status, ssh_bridge, eula_ok)
    st["active"] = speedtest_mgr.get_active_state()
    st["running"] = speedtest_mgr.is_running()
    return st


@app.post("/api/speedtest/eula", dependencies=[Depends(check_pin)])
async def speedtest_set_eula(req: SpeedtestEulaReq):
    db.set_settings({"ookla_eula_accepted": "1" if req.accepted else "0"})
    return {"ok": True, "eula_accepted": bool(req.accepted)}


@app.post("/api/speedtest/install", dependencies=[Depends(check_pin)])
async def speedtest_install(req: SpeedtestInstallReq):
    try:
        st = await asyncio.to_thread(speedtest_service.install_ookla_on_router, ssh_bridge, req.force)
        st["eula_accepted"] = db.get_settings().get("ookla_eula_accepted") == "1"
        return st
    except speedtest_service.SpeedtestError as exc:
        raise HTTPException(502, str(exc))


@app.delete("/api/speedtest/install", dependencies=[Depends(check_pin)])
async def speedtest_uninstall():
    if speedtest_mgr.is_running():
        raise HTTPException(409, "Cancele o teste em andamento antes de remover o binário.")
    return await asyncio.to_thread(speedtest_service.remove_ookla_from_router, ssh_bridge)


@app.get("/api/speedtest/servers", dependencies=[Depends(check_pin)])
async def speedtest_servers(
    q: str = Query(default=""),
    refresh: bool = Query(default=False),
    limit: int = Query(default=40, ge=5, le=100),
):
    return await asyncio.to_thread(speedtest_service.search_ookla_servers, ssh_bridge, q, refresh, limit)


@app.post("/api/speedtest/servers/sync", dependencies=[Depends(check_pin)])
async def speedtest_servers_sync(req: SpeedtestInstallReq):
    try:
        return await asyncio.to_thread(speedtest_service.sync_servers_csv, req.force)
    except Exception as exc:
        raise HTTPException(502, f"Falha ao sincronizar catálogo de servidores: {exc}")


@app.post("/api/speedtest/wan/start", dependencies=[Depends(check_pin)])
async def speedtest_wan_start(req: SpeedtestWanStartReq):
    try:
        return speedtest_mgr.start_wan(server_id=req.server_id, iface=req.iface, note=req.note)
    except speedtest_service.SpeedtestError as exc:
        msg = str(exc)
        code = 409 if "em execução" in msg else 400
        raise HTTPException(code, msg)


@app.post("/api/speedtest/lan/start", dependencies=[Depends(check_pin)])
async def speedtest_lan_start(req: WifiSpeedtestReq):
    try:
        return speedtest_mgr.start_lan(
            duration_secs=req.duration_secs,
            streams=req.streams,
            mode=req.mode,
            iface=req.iface,
            note=req.note,
        )
    except speedtest_service.SpeedtestError as exc:
        msg = str(exc)
        code = 409 if "em execução" in msg else 400
        raise HTTPException(code, msg)


@app.post("/api/speedtest/cancel", dependencies=[Depends(check_pin)])
async def speedtest_cancel():
    return await asyncio.to_thread(speedtest_mgr.cancel)


@app.get("/api/speedtest/stream", dependencies=[Depends(check_pin)])
async def speedtest_stream(request: Request):
    sub_q = speedtest_mgr.subscribe()

    async def _gen():
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.to_thread(sub_q.get, True, 0.5)
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            speedtest_mgr.unsubscribe(sub_q)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/speedtest/history", dependencies=[Depends(check_pin)])
async def speedtest_history(
    kind: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    runs = await asyncio.to_thread(db.list_speedtest_runs, kind, limit)
    return {"runs": runs}


@app.patch("/api/speedtest/history/{run_id}", dependencies=[Depends(check_pin)])
async def speedtest_update_note(run_id: int, req: SpeedtestNoteReq):
    ok = await asyncio.to_thread(db.update_speedtest_note, run_id, req.note)
    if not ok:
        raise HTTPException(404, "Registro não encontrado.")
    return {"ok": True}


@app.delete("/api/speedtest/history/{run_id}", dependencies=[Depends(check_pin)])
async def speedtest_delete_run(run_id: int):
    ok = await asyncio.to_thread(db.delete_speedtest_run, run_id)
    if not ok:
        raise HTTPException(404, "Registro não encontrado.")
    return {"ok": True}


@app.delete("/api/speedtest/history", dependencies=[Depends(check_pin)])
async def speedtest_clear_history(kind: Optional[str] = Query(default=None)):
    deleted = await asyncio.to_thread(db.clear_speedtest_runs, kind)
    return {"ok": True, "deleted": deleted}


@app.get("/api/speedtest/history/export", dependencies=[Depends(check_pin)])
async def speedtest_export_history(
    fmt: str = Query(default="csv", alias="format"),
    kind: Optional[str] = Query(default=None),
):
    runs = await asyncio.to_thread(db.list_speedtest_runs, kind, 500)
    clean_fmt = (fmt or "csv").strip().lower()
    if clean_fmt == "json":
        body = json.dumps({"exported_at": time.time(), "runs": runs}, ensure_ascii=False, indent=2)
        return Response(
            content=body.encode("utf-8"),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="nx620v_speedtest_history.json"'},
        )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "timestamp_iso", "kind", "dl_mbps", "ul_mbps", "ping_ms", "jitter_ms",
        "packet_loss_pct", "dl_latency_iqm_ms", "ul_latency_iqm_ms", "iface",
        "server_id", "server_name", "server_location", "isp", "rf_summary", "note", "result_url",
    ])
    for r in runs:
        iso_t = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(r.get("ts") or 0)))
        writer.writerow([
            r.get("id"), iso_t, r.get("kind"), r.get("dl_mbps"), r.get("ul_mbps"),
            r.get("ping_ms"), r.get("jitter_ms"), r.get("packet_loss"),
            r.get("dl_latency_ms"), r.get("ul_latency_ms"), r.get("iface"),
            r.get("server_id"), r.get("server_name"), r.get("server_location"),
            r.get("isp"), r.get("rf_summary"), r.get("note"), r.get("result_url"),
        ])
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="nx620v_speedtest_history.csv"'},
    )


# --- Hardware, LEDs, Mobiledog, Rede, Captura .pcap ---

@app.get("/api/hw/leds", dependencies=[Depends(check_pin)])
async def get_leds():
    return {"leds": await asyncio.to_thread(modem_svc.get_leds)}


@app.post("/api/hw/leds", dependencies=[Depends(check_pin)])
async def set_led(req: LedReq):
    return await asyncio.to_thread(modem_svc.set_led, req.name, req.brightness, req.trigger)


@app.post("/api/hw/mobiledog", dependencies=[Depends(check_pin)])
async def ctrl_mobiledog(action: str = Query(...)):
    return await asyncio.to_thread(modem_svc.control_mobiledog, action)


@app.get("/api/hw/hwnat", dependencies=[Depends(check_pin)])
async def get_hwnat(view: str = Query(default="binded")):
    return {"raw": await asyncio.to_thread(modem_svc.get_hwnat, view)}


@app.get("/api/hw/interfaces", dependencies=[Depends(check_pin)])
async def get_ifaces():
    return {"raw": await asyncio.to_thread(modem_svc.get_network_interfaces)}


@app.get("/api/hw/wifi", dependencies=[Depends(check_pin)])
async def get_wifi():
    return await asyncio.to_thread(api_client.get_wifi_summary)


@app.post("/api/hw/ssh-renew", dependencies=[Depends(check_pin)])
async def renew_ssh(restart: bool = Query(default=False)):
    return await asyncio.to_thread(api_client.ensure_ssh_enabled, 7200, restart)


@app.get("/api/hw/pcap", dependencies=[Depends(check_pin)])
async def download_pcap(
    interface: str = Query(default="ccmni2"),
    duration: int = Query(default=10, ge=1, le=60),
    bpf: str = Query(default=""),
):
    data = await asyncio.to_thread(ssh_bridge.capture_pcap, interface, duration, bpf)
    safe_iface = re.sub(r"[^A-Za-z0-9_.-]", "_", interface)
    fname = f"nx620v_{safe_iface}_{int(time.time())}.pcap"
    return Response(content=data, media_type="application/vnd.tcpdump.pcap", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# --- Suítes Completas de Sistema, Rede, Switch RTL8367S, CPUFreq, PDN, CLI & Diagnóstico ---

@app.get("/api/suites/overview", dependencies=[Depends(check_pin)])
async def suites_overview():
    return await asyncio.to_thread(sys_svc.get_full_overview)


@app.post("/api/suites/cpu-governor", dependencies=[Depends(check_pin)])
async def suites_cpu_governor(req: CpuGovReq):
    try:
        return await asyncio.to_thread(sys_svc.set_cpu_governor, req.governor)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/suites/hwnat", dependencies=[Depends(check_pin)])
async def suites_hwnat_toggle(req: HwnatToggleReq):
    return await asyncio.to_thread(sys_svc.set_hwnat_enabled, req.enabled)


@app.post("/api/suites/switch", dependencies=[Depends(check_pin)])
async def suites_switch_opt(req: SwitchOptReq):
    try:
        return await asyncio.to_thread(sys_svc.set_switch_option, req.hw_led, req.port_mirror, req.master_led)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/suites/wan-cfg", dependencies=[Depends(check_pin)])
async def suites_wan_cfg(req: WanCfgUpdateReq):
    try:
        return await asyncio.to_thread(sys_svc.update_wan_cfg, req.updates)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/suites/pdn", dependencies=[Depends(check_pin)])
async def suites_pdn_status():
    return await asyncio.to_thread(sys_svc.get_pdn_rrc_status)


@app.post("/api/suites/pdn", dependencies=[Depends(check_pin)])
async def suites_pdn_action(req: PdnActionReq):
    try:
        return await asyncio.to_thread(sys_svc.pdn_action, req.action, req.apn, req.ip_type)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/suites/cemode", dependencies=[Depends(check_pin)])
async def suites_cemode(mode: int = Query(...)):
    try:
        return await asyncio.to_thread(sys_svc.set_cemode, mode)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/suites/cli", dependencies=[Depends(check_pin)])
async def suites_cli(req: SuiteCliReq):
    try:
        return await asyncio.to_thread(sys_svc.run_suite_cli, req.suite, req.args)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/suites/diag", dependencies=[Depends(check_pin)])
async def suites_diag(req: RouterDiagReq):
    try:
        return await asyncio.to_thread(sys_svc.run_router_diag, req.tool, req.target, req.iface, req.count)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/suites/logs", dependencies=[Depends(check_pin)])
async def suites_logs(source: str = Query(default="dmesg"), lines: int = Query(default=80), filt: str = Query(default="")):
    try:
        return await asyncio.to_thread(sys_svc.get_logs, source, lines, filt)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/suites/power", dependencies=[Depends(check_pin)])
async def suites_power(req: PowerActionReq):
    try:
        return await asyncio.to_thread(sys_svc.power_action, req.action)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/suites/diag-stream", dependencies=[Depends(check_pin)])
async def suites_diag_stream_status():
    return await asyncio.to_thread(sys_svc.get_diag_stream_status)


@app.post("/api/suites/diag-stream", dependencies=[Depends(check_pin)])
async def suites_diag_stream_toggle(req: DiagStreamReq):
    try:
        return await asyncio.to_thread(sys_svc.set_diag_stream, req.enabled, req.port)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/suites/privacy", dependencies=[Depends(check_pin)])
async def suites_privacy_status():
    return await asyncio.to_thread(sys_svc.get_privacy_status)


@app.post("/api/suites/privacy/disable", dependencies=[Depends(check_pin)])
async def suites_privacy_disable():
    return await asyncio.to_thread(sys_svc.disable_external_telemetry)


@app.post("/api/suites/privacy/revert", dependencies=[Depends(check_pin)])
async def suites_privacy_revert():
    return await asyncio.to_thread(sys_svc.revert_external_telemetry)


@app.get("/api/suites/boot-reapply", dependencies=[Depends(check_pin)])
async def suites_boot_reapply_status():
    return sys_svc.get_boot_reapply_status()


@app.post("/api/suites/boot-reapply", dependencies=[Depends(check_pin)])
async def suites_boot_reapply_toggle(req: BootReapplyReq):
    br = await asyncio.to_thread(sys_svc.set_boot_reapply, req.enabled)
    state.wake()
    return {**br, "boot_all": _get_boot_all_status()}


@app.post("/api/suites/boot-reapply/run", dependencies=[Depends(check_pin)])
async def suites_boot_reapply_run():
    return await asyncio.to_thread(sys_svc.apply_saved_boot_profile)


def _get_boot_all_status() -> Dict[str, Any]:
    sys_on = sys_svc.get_boot_reapply_status().get("enabled", False)
    wifi_on = wifi_svc.get_guard_status().get("enabled", False)
    fan_on = fan_svc.get_status().get("boot_reapply", False)
    items = {"system": bool(sys_on), "wifi_160": bool(wifi_on), "fan": bool(fan_on)}
    active_count = sum(1 for v in items.values() if v)
    return {
        "all_enabled": active_count == len(items),
        "any_enabled": active_count > 0,
        "active_count": active_count,
        "total": len(items),
        "items": items,
    }


def _revert_all_mods() -> Dict[str, Any]:
    steps: Dict[str, Any] = {}

    # 1. Desativar todos os guards pós-boot e modo Starlink
    try:
        starlink_svc.deactivate_for_revert()
        sys_svc.set_boot_reapply(False)
        wifi_svc.set_160_guard(False)
        fan_svc.set_boot_reapply(False)
        steps["boot_guards"] = {"ok": True, "detail": "Todos os toggles pós-boot e Starlink desativados"}
    except Exception as exc:
        steps["boot_guards"] = {"ok": False, "error": str(exc)}

    # 2. Reverter RF / Modem celular (locks, bandas, RAT, 5G SA+NSA, MIMO 4x4, CEMODE, EFD, mobiledog, WAN cfg)
    try:
        rf_warnings: List[str] = []
        modem_svc.control_mobiledog("resume")
        modem_svc.unlock_all(target_rat="auto", restore_bands=True, cycle=False)
        rf_cmds = [
            "AT+EGCELLLOCK=0",
            "AT+E5GOPT=7",
            'AT+EGMC=1,"rx_mimo_set",1,1,1,1,1,1',
            'AT+ESBP=6,"SBP_NR_SA_RX_DOWNGRADE",0',
            "AT+CEMODE=2",
            "AT+EFD=2,1",
            "AT+CFUN=4",
            "AT+CFUN=1",
        ]
        rf_out = ssh_bridge.at_batch(rf_cmds, sleep_after={6: 1.5})
        # Aguarda estabilização após CFUN=1 antes de reprogramar TR-181 e APN IA
        time.sleep(1.5)
        try:
            wan_res = api_client.dm(
                "DEV2_LTE_WAN_CFG",
                "so",
                {
                    "stack": "1,0,0,0,0,0",
                    "networkPreferredModeSelected": "5G Preferred",
                    "dataSwitchStatus": "1",
                    "roamingEnabled": "1",
                    "NATEnabled": "1",
                    "bridgeModeSwitch": "0",
                    "antennaType": "0",
                },
            )
            if not wan_res.get("success", True):
                rf_warnings.append(f"DEV2_LTE_WAN_CFG: {wan_res.get('error')}")
        except Exception as exc:
            rf_warnings.append(f"DEV2_LTE_WAN_CFG: {exc}")
        try:
            apn = db.get_settings().get("starlink_apn") or "zap.vivo.com.br"
            modem_svc.set_apn_ia(apn, pdp_type=3, roaming_type=3)
        except Exception as exc:
            rf_warnings.append(f"set_apn_ia: {exc}")
        steps["rf_modem"] = {
            "ok": len(rf_warnings) == 0,
            "detail": "Locks removidos, bandas/MIMO 4x4/5G Preferred/RF restaurados",
            "at_count": len(rf_out),
            **({"warnings": rf_warnings} if rf_warnings else {}),
        }
    except Exception as exc:
        steps["rf_modem"] = {"ok": False, "error": str(exc)}

    # 3. Reverter Wi-Fi 6 mods (80 MHz padrão, rádios ligados — preserva SSID, senha, TxP e domínio)
    try:
        wifi_errors: List[str] = []
        for stack, bw in (("1,0,0,0,0,0", "Auto"), ("2,0,0,0,0,0", "80MHz")):
            try:
                wres = api_client.dm(
                    "DEV2_ADT_WIFI_COMMON",
                    "so",
                    {
                        "stack": stack,
                        "primaryEnable": "1",
                        "bandwidth": bw,
                        "autoChannel": "1",
                    },
                )
                if not wres.get("success", True):
                    wifi_errors.append(f"stack {stack}: {wres.get('error')}")
            except Exception as exc:
                wifi_errors.append(f"stack {stack}: {exc}")
        try:
            wifi_svc.restore_stock_5g_eeprom(reload_iface=True)
        except Exception as exc:
            wifi_errors.append(f"restore_5g_eeprom: {exc}")
        ssh_bridge.run_shell("/usr/sbin/iwpriv rai0 set HtBw=1; /usr/sbin/iwpriv rai0 set VhtBw=1", timeout=10.0)
        steps["wifi"] = {
            "ok": len(wifi_errors) == 0,
            "detail": "2.4G/5G ligados, 5G em 80 MHz padrão e tmpfs EEPROM desmontado (SSID, senha e TxP preservados)",
            **({"warnings": wifi_errors} if wifi_errors else {}),
        }
    except Exception as exc:
        steps["wifi"] = {"ok": False, "error": str(exc)}

    # 4. Reverter Cooler para controle de fábrica (thermal_engine)
    try:
        fan_svc.set_mode("factory")
        steps["fan"] = {"ok": True, "detail": "Cooler devolvido ao controle de fábrica (thermal_engine)"}
    except Exception as exc:
        steps["fan"] = {"ok": False, "error": str(exc)}

    # 5. Reverter Hardware / Kernel / Switch (CPU schedutil, HWNAT ON, ETH LEDs ON, Master LED ON)
    try:
        r_cpu = sys_svc.set_cpu_governor("schedutil")
        r_nat = sys_svc.set_hwnat_enabled(True)
        r_sw = sys_svc.set_switch_option(hw_led=1, port_mirror=0, master_led=1)
        hw_ok = bool(r_cpu.get("ok")) and bool(r_nat.get("ok")) and bool(r_sw.get("ok"))
        if hw_ok:
            db.set_settings({"boot_cpu_governor": "", "boot_hwnat_enabled": "", "boot_eth_led": "", "boot_master_led": ""})
        steps["hardware"] = {
            "ok": hw_ok,
            "detail": "CPU schedutil, HWNAT ON, ETH LEDs ON, port_mirror OFF",
        }
    except Exception as exc:
        steps["hardware"] = {"ok": False, "error": str(exc)}

    # 6. Reverter Telemetria Externa / Privacidade & Diag Stream
    try:
        r_priv = sys_svc.revert_external_telemetry()
        sys_svc.set_diag_stream(False)
        steps["privacy"] = {
            "ok": bool(r_priv.get("ok", True)),
            "detail": "Telemetria e daemons originais restaurados",
            **({"errors": r_priv.get("errors")} if r_priv.get("errors") else {}),
        }
    except Exception as exc:
        steps["privacy"] = {"ok": False, "error": str(exc)}

    ok_all = all(v.get("ok") for v in steps.values())
    return {
        "ok": ok_all,
        "steps": steps,
        "boot_all": _get_boot_all_status(),
        "boot_reapply": sys_svc.get_boot_reapply_status(),
        "wifi_160_guard": wifi_svc.get_guard_status(),
        "fan": fan_svc.get_status(),
    }


@app.get("/api/suites/boot-all", dependencies=[Depends(check_pin)])
async def suites_boot_all_status():
    return {
        "boot_all": _get_boot_all_status(),
        "boot_reapply": sys_svc.get_boot_reapply_status(),
        "wifi_160_guard": wifi_svc.get_guard_status(),
        "fan": fan_svc.get_status(),
    }


@app.post("/api/suites/boot-all", dependencies=[Depends(check_pin)])
async def suites_boot_all_toggle(req: BootReapplyReq):
    br = await asyncio.to_thread(sys_svc.set_boot_reapply, req.enabled)
    wg = await asyncio.to_thread(wifi_svc.set_160_guard, req.enabled)
    fn = await asyncio.to_thread(fan_svc.set_boot_reapply, req.enabled)
    state.wake()
    return {
        "enabled": req.enabled,
        "boot_all": _get_boot_all_status(),
        "boot_reapply": br,
        "wifi_160_guard": wg,
        "fan": fn,
    }


@app.post("/api/suites/revert-all", dependencies=[Depends(check_pin)])
async def suites_revert_all():
    return await asyncio.to_thread(_revert_all_mods)


# --- SMS, USSD, Voz, SIM, GNSS ---

@app.get("/api/sim/info", dependencies=[Depends(check_pin)])
async def sim_info():
    return await asyncio.to_thread(modem_svc.get_sim_info)


@app.get("/api/sim/ef", dependencies=[Depends(check_pin)])
async def sim_ef(file_id: str = Query(default="6F7B")):
    return {"file_id": file_id, "raw": await asyncio.to_thread(modem_svc.read_sim_ef, file_id)}


@app.get("/api/esim/info", dependencies=[Depends(check_pin)])
async def esim_info():
    try:
        return await asyncio.to_thread(esim_svc.read_info)
    except EsimError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.post("/api/esim/enable", dependencies=[Depends(check_pin)])
async def esim_enable(req: EsimEnableReq):
    try:
        return await asyncio.to_thread(esim_svc.enable, req.iccid, req.reset)
    except EsimError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/esim/lpac", dependencies=[Depends(check_pin)])
async def esim_lpac_status():
    return lpac_bridge.status()


@app.post("/api/esim/lpac/install", dependencies=[Depends(check_pin)])
async def esim_lpac_install():
    try:
        return await asyncio.to_thread(lpac_bridge.install)
    except (lpac_bridge.LpacError, OSError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/api/esim/notifications", dependencies=[Depends(check_pin)])
async def esim_notifications():
    try:
        return await asyncio.to_thread(esim_svc.read_with_lpac)
    except EsimError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get("/api/esim/job", dependencies=[Depends(check_pin)])
async def esim_job():
    return {"job": esim_svc.job_status()}


@app.post("/api/esim/notifications/send", dependencies=[Depends(check_pin)])
async def esim_send_notifications(req: EsimNotifyReq):
    try:
        return {"job": esim_svc.start_send_notifications(req.seqs)}
    except EsimError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/esim/download", dependencies=[Depends(check_pin)])
async def esim_download(req: EsimDownloadReq):
    try:
        return {"job": esim_svc.start_download(req.code, req.confirm, req.send_imei)}
    except EsimError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/esim/download/decision", dependencies=[Depends(check_pin)])
async def esim_download_decision(req: EsimDecisionReq):
    try:
        return {"job": esim_svc.decide_download(req.accept)}
    except EsimError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/esim/nickname", dependencies=[Depends(check_pin)])
async def esim_nickname(req: EsimNicknameReq):
    try:
        return await asyncio.to_thread(esim_svc.set_nickname, req.iccid, req.nickname)
    except EsimError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/esim/delete", dependencies=[Depends(check_pin)])
async def esim_delete(req: EsimDeleteReq):
    try:
        return await asyncio.to_thread(esim_svc.delete, req.iccid, req.confirm)
    except EsimError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/sms/list", dependencies=[Depends(check_pin)])
async def sms_list(box: int = Query(default=0)):
    return {"box": box, "raw": await asyncio.to_thread(modem_svc.sms_list, box)}


@app.post("/api/sms/send", dependencies=[Depends(check_pin)])
async def sms_send(req: SmsSendReq):
    return {"raw": await asyncio.to_thread(modem_svc.sms_send, req.number, req.text)}


@app.post("/api/ussd/send", dependencies=[Depends(check_pin)])
async def ussd_send(code: str = Query(...)):
    return {"raw": await asyncio.to_thread(modem_svc.send_ussd, code)}


@app.post("/api/voice", dependencies=[Depends(check_pin)])
async def voice_ctrl(req: VoiceReq):
    return {"raw": await asyncio.to_thread(modem_svc.voice_action, req.action, req.param)}


@app.get("/api/gnss/test", dependencies=[Depends(check_pin)])
async def gnss_test():
    return {"raw": await asyncio.to_thread(modem_svc.test_gnss)}


# --- Engenharia (AT, ESBP, TR-181, ubus) ---

@app.post("/api/eng/at", dependencies=[Depends(check_pin)])
async def eng_at(req: AtReq):
    if req.via_mobile_cli:
        out = await asyncio.to_thread(modem_svc.send_at_via_atcid, req.cmd)
    else:
        out = await asyncio.to_thread(ssh_bridge.at, req.cmd, 20.0)
    return {"cmd": req.cmd, "output": out}


@app.post("/api/eng/esbp", dependencies=[Depends(check_pin)])
async def eng_esbp(req: EsbpReq):
    return {"output": await asyncio.to_thread(modem_svc.set_esbp, req.action, req.name, req.value)}


@app.post("/api/eng/tr181", dependencies=[Depends(check_pin)])
async def eng_tr181(req: Tr181Req):
    return await asyncio.to_thread(api_client.dm, req.oid, req.operation, req.data)


@app.get("/api/eng/ubus", dependencies=[Depends(check_pin)])
async def eng_ubus():
    return {"running": ubus_listener.running, "events": list(state.ubus_events)}


# --- Gravação de Sessões & Exportação ---

@app.post("/api/sessions/start", dependencies=[Depends(check_pin)])
async def session_start(name: str = Query(default="Sessão RF")):
    if state.recording_session_id is not None:
        await asyncio.to_thread(db.stop_session, state.recording_session_id)
    sid = await asyncio.to_thread(db.start_session, name)
    state.recording_session_id = sid
    state.wake()
    return {"session_id": sid, "sessions": await asyncio.to_thread(db.list_sessions)}


@app.post("/api/sessions/stop", dependencies=[Depends(check_pin)])
async def session_stop():
    if state.recording_session_id is not None:
        await asyncio.to_thread(db.stop_session, state.recording_session_id)
        state.recording_session_id = None
    return {"recording_session_id": None, "sessions": await asyncio.to_thread(db.list_sessions)}


@app.get("/api/sessions", dependencies=[Depends(check_pin)])
async def sessions_list(limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0)):
    return {
        "recording_session_id": state.recording_session_id,
        "sessions": await asyncio.to_thread(db.list_sessions, limit, offset),
    }


@app.delete("/api/sessions/{session_id}", dependencies=[Depends(check_pin)])
async def session_delete(session_id: int):
    if state.recording_session_id == session_id:
        await asyncio.to_thread(db.stop_session, session_id)
        state.recording_session_id = None
    deleted = await asyncio.to_thread(db.delete_session, session_id)
    if not deleted:
        raise HTTPException(404, "Sessão não encontrada.")
    return {
        "deleted": True,
        "recording_session_id": state.recording_session_id,
        "sessions": await asyncio.to_thread(db.list_sessions),
    }


@app.get("/api/sessions/{session_id}/export", dependencies=[Depends(check_pin)])
async def session_export(session_id: int, fmt: str = Query(default="csv")):
    fmt_clean = (fmt or "csv").strip().lower()
    if fmt_clean not in ("csv", "jsonl"):
        raise HTTPException(400, "Formato de exportação inválido (use 'csv' ou 'jsonl').")
    if not await asyncio.to_thread(db.session_exists, session_id):
        raise HTTPException(404, "Sessão não encontrada.")
    rows = await asyncio.to_thread(db.get_session_samples, session_id)
    if fmt_clean == "jsonl":
        body = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
        return PlainTextResponse(
            body,
            headers={"Content-Disposition": f'attachment; filename="session_{session_id}.jsonl"'},
        )
    buf = io.StringIO()
    cols = [
        "ts", "rat", "band", "arfcn", "pci", "plmn", "cell_id",
        "rsrp", "rsrq", "sinr", "dl_kbps", "ul_kbps", "temp_soc", "temp_pa",
    ]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return PlainTextResponse(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="session_{session_id}.csv"'},
    )


# --- Anatel Licenciamento & Mapa ---

@app.get("/api/anatel/status", dependencies=[Depends(check_pin)])
async def anatel_status():
    return {"db": await asyncio.to_thread(db.get_anatel_status), "sync": anatel_svc.get_sync_state()}


@app.post("/api/anatel/sync", dependencies=[Depends(check_pin)])
async def anatel_sync(req: AnatelSyncReq):
    return anatel_svc.start_sync_async(req.ufs)


@app.get("/api/anatel/sites", dependencies=[Depends(check_pin)])
async def anatel_sites(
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
    limit: int = Query(default=800, ge=1, le=2000),
):
    sites = await asyncio.to_thread(
        db.query_anatel_sites, south, north, west, east, uf, operator, tech, band, massive_mimo, search, limit
    )
    return {"count": len(sites), "sites": sites}


@app.get("/api/anatel/estimate", dependencies=[Depends(check_pin)])
async def anatel_estimate(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    operator: str = Query(default=""),
    tech: str = Query(default=""),
    band: str = Query(default=""),
    radius_km: float = Query(default=15.0, ge=0.5, le=200.0),
):
    return {"towers": await asyncio.to_thread(anatel_svc.estimate_serving_tower, lat, lon, operator, tech, band, radius_km)}


# --- Arquivos Estáticos / SPA ---

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico")
async def favicon():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<rect width="64" height="64" rx="16" fill="#355CA8"/>'
        '<text x="32" y="42" text-anchor="middle" fill="#fff" '
        'font-family="Roboto,sans-serif" font-size="28" font-weight="700">NX</text>'
        "</svg>"
    )
    return Response(content=svg, media_type="image/svg+xml")
