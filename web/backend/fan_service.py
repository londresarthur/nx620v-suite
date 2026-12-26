"""
Controle da ventoinha (Cooler) do TP-Link NX620v:
- 4 marchas reais via /proc/tp_led (FAN0/FAN1/FAN2):
    Gear 0 = OFF   (FAN0=1)
    Gear 1 = LOW   (FAN0=0, FAN1=1, FAN2=0)
    Gear 2 = MID   (FAN0=0, FAN1=0, FAN2=1)
    Gear 3 = TURBO (FAN0=0, FAN1=0, FAN2=0)
- Tacômetro de RPM real via /lib/modules/fan_speed.ko + /proc/fan-speed/*/speed
- Modos:
    * 'manual' : pausa /bin/thermal_engine e fixa a marcha escolhida (0..3) — com fail-safe térmico de emergência (>= 92°C)
    * 'curve'  : pausa /bin/thermal_engine e aplica curva térmica customizada com histerese
    * 'factory': retoma /bin/thermal_engine (controle de fábrica)
- Shutdown seguro: ao encerrar a suíte, devolve /bin/thermal_engine (SIGCONT) para não deixar o roteador sem proteção térmica.
"""

from __future__ import annotations

import logging
import math
import re
import threading
from typing import Any, Dict, Optional

from .db import AppDatabase
from .ssh_session import PersistentSSHBridge

logger = logging.getLogger(__name__)

GEAR_META = {
    0: {"name": "OFF", "pct": 0},
    1: {"name": "LOW", "pct": 35},
    2: {"name": "MID", "pct": 70},
    3: {"name": "TURBO", "pct": 100},
}

EMERGENCY_TEMP_C = 92.0
_PEAK_SENSORS = (
    "soc_max",
    "nrpa_ntc",
    "ltepa_ntc",
    "md_5g",
    "md_4g",
    "md_rf",
    "rf_ntc",
    "soc_dram_ntc",
    "pmic",
    "wifi_2g",
    "wifi_5g",
)


class FanService:
    def __init__(self, ssh: PersistentSSHBridge, db: AppDatabase):
        self.ssh = ssh
        self.db = db
        self._lock = threading.RLock()
        self._tach_inited = False
        self.last_gear: int = 0
        self.last_rpm: Optional[int] = None
        self.last_peak_temp: Optional[float] = None
        self.last_peak_sensor: str = ""
        self.emergency_override: bool = False
        self._boost_depth: int = 0
        self._boost_prev_gear: int = 0
        self._last_uptime: Optional[int] = self._load_persisted_uptime()
        self.config = self._load_cfg()

    def _load_persisted_uptime(self) -> Optional[int]:
        raw = self.db.get_settings().get("last_router_uptime", "")
        return int(raw) if raw.isdigit() else None

    def _load_cfg(self) -> Dict[str, Any]:
        s = self.db.get_settings()
        return {
            "mode": s.get("fan_mode", "factory") or "factory",  # manual | curve | factory
            "manual_gear": int(s.get("fan_manual_gear", "3") or 3),
            "temp_low": float(s.get("fan_temp_low", "55") or 55),
            "temp_mid": float(s.get("fan_temp_mid", "65") or 65),
            "temp_turbo": float(s.get("fan_temp_turbo", "72") or 72),
            "hysteresis": float(s.get("fan_hysteresis", "3") or 3),
            "boot_reapply": s.get("fan_boot_reapply", "0") == "1",
        }

    def set_boot_reapply(self, enabled: bool) -> Dict[str, Any]:
        with self._lock:
            self.db.set_settings({"fan_boot_reapply": "1" if enabled else "0"})
            self.config["boot_reapply"] = bool(enabled)
            return self.get_status()

    def _save_cfg(self) -> None:
        self.db.set_settings(
            {
                "fan_mode": self.config["mode"],
                "fan_manual_gear": str(self.config["manual_gear"]),
                "fan_temp_low": str(self.config["temp_low"]),
                "fan_temp_mid": str(self.config["temp_mid"]),
                "fan_temp_turbo": str(self.config["temp_turbo"]),
                "fan_hysteresis": str(self.config["hysteresis"]),
            }
        )

    def ensure_tachometer(self) -> None:
        if self._tach_inited:
            return
        cmd = (
            "insmod /lib/modules/fan_speed.ko 2>/dev/null || true; "
            "echo pullsel 11 1 > /sys/devices/platform/10005000.pinctrl/mt_gpio 2>/dev/null || true; "
            'for f in /proc/fan-speed/*; do [ -e "$f/switch" ] && echo 1 > "$f/switch" 2>/dev/null; done; '
            "echo __TACH_OK__"
        )
        try:
            out = self.ssh.run_shell(cmd, timeout=8.0)
            if "__TACH_OK__" in out:
                self._tach_inited = True
        except Exception as exc:
            logger.debug("ensure_tachometer falhou (tentará novamente): %s", exc)

    @staticmethod
    def parse_gear_from_tpled(raw: str) -> Optional[int]:
        vals: Dict[str, int] = {}
        for ln in (raw or "").splitlines():
            m = re.match(r"^(FAN[012])\s+\d+\s+\d+\s+\d+\s+\d+\s+(\d+)", ln.strip())
            if m:
                vals[m.group(1)] = int(m.group(2))
        if not vals:
            return None
        if vals.get("FAN0", 1) == 1:
            return 0
        f1, f2 = vals.get("FAN1", 0), vals.get("FAN2", 0)
        if f1 == 1 and f2 == 0:
            return 1
        if f1 == 0 and f2 == 1:
            return 2
        return 3

    def _apply_gear_hw(self, gear: int, pause_thermal_engine: bool = True) -> None:
        gear = max(0, min(3, int(gear)))
        parts = []
        if pause_thermal_engine:
            parts.append("killall -STOP thermal_engine 2>/dev/null || true")
        parts.append(f"/lib/fan_speed set {gear}")
        self.ssh.run_shell("; ".join(parts), timeout=8.0)
        self.last_gear = gear

    def acquire_turbo_boost(self) -> Dict[str, Any]:
        """Força ventoinha em TURBO (100%) temporariamente (ex.: durante Speedtest), preservando o estado anterior."""
        with self._lock:
            if self._boost_depth == 0:
                self._boost_prev_gear = self.last_gear
            self._boost_depth += 1
            prev_mode = self.config.get("mode", "factory")
            prev_gear = self.last_gear
            # Não carrega fan_speed.ko em modo factory (evita módulo extra fora do boot padrão da TP-Link);
            # `/lib/fan_speed set 3` opera direto em `/proc/tp_led`.
            self._apply_gear_hw(3, pause_thermal_engine=True)
            return {"prev_mode": prev_mode, "prev_gear": prev_gear, "boost_depth": self._boost_depth}

    def release_turbo_boost(self) -> Dict[str, Any]:
        """Restaura o modo/marcha anteriores da ventoinha ao encerrar o boost temporário."""
        with self._lock:
            if self._boost_depth > 0:
                self._boost_depth -= 1
            if self._boost_depth > 0:
                return self.get_status()
            mode = self.config.get("mode", "factory")
            try:
                if mode == "factory":
                    # Devolve controle ao thermal_engine de fábrica
                    self.ssh.run_shell("killall -CONT thermal_engine 2>/dev/null || true", timeout=8.0)
                elif mode == "manual":
                    target = int(self.config.get("manual_gear", 3))
                    if self.emergency_override and target < 3:
                        target = 3
                    self._apply_gear_hw(target, pause_thermal_engine=True)
                elif mode == "curve":
                    if self.last_peak_temp is not None:
                        target = self._compute_curve_gear(self.last_peak_temp, self._boost_prev_gear)
                    else:
                        target = self._boost_prev_gear
                    self._apply_gear_hw(target, pause_thermal_engine=True)
            except Exception as exc:
                logger.warning("Falha ao restaurar estado da ventoinha pós-boost: %s", exc)
            return self.get_status()

    def restore_thermal_engine_on_shutdown(self) -> None:
        """Retoma `thermal_engine` no encerramento do servidor para nunca deixar a ventoinha congelada sem watchdog."""
        with self._lock:
            if self.config.get("mode") in ("manual", "curve") and self.ssh.connected:
                try:
                    self.ssh.run_shell("killall -CONT thermal_engine 2>/dev/null || true", timeout=4.0)
                    logger.info("thermal_engine retomado (SIGCONT) no encerramento do servidor.")
                except Exception as exc:
                    logger.warning("Não foi possível retomar thermal_engine no shutdown: %s", exc)

    def set_mode(
        self,
        mode: str,
        manual_gear: Optional[int] = None,
        temp_low: Optional[float] = None,
        temp_mid: Optional[float] = None,
        temp_turbo: Optional[float] = None,
        hysteresis: Optional[float] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            new_cfg = self._load_cfg()
            if mode not in ("manual", "curve", "factory"):
                raise ValueError("Modo inválido (use manual, curve ou factory).")
            new_cfg["mode"] = mode
            if manual_gear is not None:
                g = int(manual_gear)
                if not (0 <= g <= 3):
                    raise ValueError("Marcha manual deve estar entre 0 (OFF) e 3 (TURBO).")
                new_cfg["manual_gear"] = g

            for key, raw_val in (
                ("temp_low", temp_low),
                ("temp_mid", temp_mid),
                ("temp_turbo", temp_turbo),
                ("hysteresis", hysteresis),
            ):
                if raw_val is not None:
                    fval = float(raw_val)
                    if not math.isfinite(fval):
                        raise ValueError(f"Valor térmico inválido para {key}.")
                    new_cfg[key] = fval

            if not (20.0 <= new_cfg["temp_low"] < new_cfg["temp_mid"] < new_cfg["temp_turbo"] <= 105.0):
                raise ValueError(
                    "Curva térmica inválida: exija 20 <= temp_low < temp_mid < temp_turbo <= 105 °C."
                )
            if not (0.5 <= new_cfg["hysteresis"] <= 15.0):
                raise ValueError("Histerese deve estar entre 0.5 e 15.0 °C.")

            # Aplica no hardware ANTES de persistir no SQLite (evita divergência DB vs roteador em erro SSH)
            self.ensure_tachometer()
            if mode == "factory":
                out = self.ssh.run_shell(
                    "killall -CONT thermal_engine 2>/dev/null || true; pidof thermal_engine || true",
                    timeout=8.0,
                )
                if not out.strip():
                    logger.warning("Modo factory ativado, mas pidof thermal_engine retornou vazio.")
                self.emergency_override = False
            elif mode == "manual":
                self._apply_gear_hw(new_cfg["manual_gear"], pause_thermal_engine=True)
                self.emergency_override = False
            elif mode == "curve":
                self.ssh.run_shell("killall -STOP thermal_engine 2>/dev/null || true", timeout=8.0)
                if self.last_peak_temp is not None:
                    target = self._compute_curve_gear_cfg(new_cfg, self.last_peak_temp, self.last_gear)
                    self._apply_gear_hw(target, pause_thermal_engine=True)
                self.emergency_override = False

            self.config = new_cfg
            self._save_cfg()
            return self.get_status()

    @staticmethod
    def _compute_curve_gear_cfg(cfg: Dict[str, Any], temp: float, current_gear: int) -> int:
        lo = cfg["temp_low"]
        mid = cfg["temp_mid"]
        hi = cfg["temp_turbo"]
        h = cfg["hysteresis"]
        if temp >= hi:
            return 3
        if temp >= mid:
            return 3 if (current_gear == 3 and temp >= hi - h) else 2
        if temp >= lo:
            if current_gear >= 2 and temp >= mid - h:
                return 2
            return 1
        if current_gear >= 1 and temp >= lo - h:
            return 1
        return 0

    def _compute_curve_gear(self, temp: float, current_gear: int) -> int:
        return self._compute_curve_gear_cfg(self.config, temp, current_gear)

    def evaluate_telemetry(
        self,
        thermals: Dict[str, Optional[float]],
        tpled_raw: str = "",
        rpm_raw: str = "",
        router_uptime: Optional[int] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            rebooted = False
            if router_uptime is not None:
                if self._last_uptime is not None and router_uptime < self._last_uptime:
                    rebooted = True
                    self._tach_inited = False  # Recarrega módulo fan_speed.ko pós-reboot
                self._last_uptime = router_uptime

            if rebooted and not self.config.get("boot_reapply", False) and self.config.get("mode") != "factory":
                self.config["mode"] = "factory"
                self.emergency_override = False
                self._save_cfg()
                try:
                    self.ssh.run_shell("killall -CONT thermal_engine 2>/dev/null || true", timeout=8.0)
                except Exception as exc:
                    logger.debug("Erro ao retomar thermal_engine pós-reboot: %s", exc)

            # Só carrega fan_speed.ko / ajusta pull-up GPIO 11 quando o usuário ativa controle manual ou curva
            # (em modo factory, evita carregar módulo fora do boot padrão da TP-Link sem necessidade).
            if self.config["mode"] in ("manual", "curve"):
                self.ensure_tachometer()
            if tpled_raw:
                parsed_gear = self.parse_gear_from_tpled(tpled_raw)
                if parsed_gear is not None:
                    self.last_gear = parsed_gear
            if rpm_raw:
                nums = re.findall(r"\b(\d+)\b", rpm_raw)
                if nums:
                    val = int(nums[-1])
                    self.last_rpm = val if val < 25000 else None
                else:
                    self.last_rpm = None
            else:
                self.last_rpm = None

            # Calcula temperatura de pico entre SoC, PAs, RF, DRAM, PMIC e Wi-Fi
            peak_t: Optional[float] = None
            peak_k = ""
            for k in _PEAK_SENSORS:
                v = thermals.get(k)
                if v is not None and (peak_t is None or v > peak_t):
                    peak_t = v
                    peak_k = k
            self.last_peak_temp = peak_t
            self.last_peak_sensor = peak_k

            if self._boost_depth > 0:
                # Mantém TURBO travado enquanto o Speedtest estiver ativo
                if self.last_gear != 3:
                    try:
                        self._apply_gear_hw(3, pause_thermal_engine=True)
                    except Exception as exc:
                        logger.debug("Falha ao manter TURBO durante boost: %s", exc)
                return self.get_status()

            if self.config["mode"] == "curve" and peak_t is not None:
                self.emergency_override = False
                desired = self._compute_curve_gear(peak_t, self.last_gear)
                if desired != self.last_gear:
                    try:
                        self._apply_gear_hw(desired, pause_thermal_engine=True)
                    except Exception as exc:
                        logger.debug("Falha ao aplicar marcha da curva: %s", exc)
            elif self.config["mode"] == "manual":
                desired = self.config["manual_gear"]
                # Fail-safe térmico de emergência: se manual OFF/LOW e pico >= 92°C, força TURBO
                if desired < 3 and peak_t is not None and peak_t >= EMERGENCY_TEMP_C:
                    self.emergency_override = True
                    desired = 3
                elif self.emergency_override and peak_t is not None and peak_t >= EMERGENCY_TEMP_C - 5.0:
                    desired = 3
                else:
                    self.emergency_override = False
                if desired != self.last_gear:
                    try:
                        self._apply_gear_hw(desired, pause_thermal_engine=True)
                    except Exception as exc:
                        logger.debug("Falha ao aplicar marcha manual: %s", exc)

            return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            meta = GEAR_META.get(self.last_gear, GEAR_META[0])
            return {
                "mode": self.config["mode"],
                "gear": self.last_gear,
                "gear_name": meta["name"],
                "pct": meta["pct"],
                "rpm": self.last_rpm,
                "peak_temp": self.last_peak_temp,
                "peak_sensor": self.last_peak_sensor,
                "boot_reapply": bool(self.config.get("boot_reapply", False)),
                "emergency_override": self.emergency_override,
                "boost_active": self._boost_depth > 0,
                "config": dict(self.config),
            }
