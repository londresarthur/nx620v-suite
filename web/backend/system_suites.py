"""
Suítes avançadas de Sistema, Hardware, Rede, Switch RTL8367S, CPUFreq, HWNAT/WARP,
Antena LTE/5G, PDN/IMS/Roaming, Diagnóstico local e Launchers CLI (mipc_wan_cli,
mobile_cli, ubus) para o TP-Link NX620v.
"""

from __future__ import annotations

import json
import logging
import re
import shlex
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .config import SSH_STRICT_HOST_KEY
from .db import AppDatabase
from .ssh_session import PersistentSSHBridge, clear_known_host
from .tplink_api import TPLinkGDPRClient

logger = logging.getLogger(__name__)

ALLOWED_GOVERNORS = {"conservative", "ondemand", "userspace", "powersave", "performance", "schedutil"}
ALLOWED_SUITES = (
    "mipc_wan_cli",
    "mobile_cli",
    "ubus",
    "iwpriv",
    "hwnat",
    "ethtool",
    "tc",
    "iptables",
    "thermal_intf",
    "nvram_test",
    "shell",
)
TELEMETRY_DAEMONS = ("cwmp", "obuspa", "cloud-brd", "cloud_client", "cloud_https", "qoeStatisticsHandler")
WATCHED_DAEMONS = (
    "ql_ril_service",
    "atcid",
    "mobile",
    "mobiledog",
    "thermal_engine",
    "thermal_core",
    "dnsmasq",
    "dhcpd",
    "dropbear",
    "telnetd",
    "cwmp",
    "obuspa",
    "cloud-brd",
    "cloud_client",
    "cloud_https",
    "qoeStatisticsHandler",
    "upnpd",
    "ipsecVpn",
    "meshMonitor",
)

_PRIVACY_OIDS = (
    "DEV2_MANAGEMENT_SERVER",
    "FW_CHECK",
    "FW_AUTO_UPGRADE",
    "FW_FORCE_UPGRADE",
    "DEV2_BULKDATA",
)

_DIAG_TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,252}$")
_SHELL_META_RE = re.compile(r"[;&|`$><\r\n\x00]")


def _match_daemon_lines(ps_text: str, dname: str) -> List[tuple[str, str]]:
    """Extrai (pid, state) apenas de processos cujo executável (basename de argv[0]) corresponde a `dname`."""
    results: List[tuple[str, str]] = []
    for ln in ps_text.splitlines():
        parts = ln.split()
        if len(parts) < 5 or not parts[0].isdigit():
            continue
        pid = parts[0]
        state = parts[3]
        cmd_tok = parts[4].strip("[]")
        exe_base = cmd_tok.rsplit("/", 1)[-1]
        if exe_base == dname:
            results.append((pid, state))
    return results


class SystemSuitesService:
    def __init__(
        self,
        ssh: PersistentSSHBridge,
        api: TPLinkGDPRClient,
        db: Optional[AppDatabase] = None,
        on_restart_ubus: Optional[Callable[[], None]] = None,
    ):
        self.ssh = ssh
        self.api = api
        self.db = db
        self.on_restart_ubus = on_restart_ubus
        self._lock = threading.RLock()
        self._last_uptime: Optional[int] = self._load_persisted_uptime()
        self._last_reapply_ts: float = 0.0
        self.reapply_count: int = 0
        self.last_reapply_actions: List[str] = []

    def _load_persisted_uptime(self) -> Optional[int]:
        if not self.db:
            return None
        raw = self.db.get_settings().get("last_router_uptime", "")
        return int(raw) if raw.isdigit() else None

    def get_full_overview(self) -> Dict[str, Any]:
        with self._lock:
            wan_cfg: Dict[str, Any] = {}
            dhcp_clients: List[Dict[str, Any]] = []
            easymesh: Dict[str, Any] = {}
            errors: Dict[str, str] = {}
            with self.api.session():
                try:
                    wan_cfg = self.api.dm("DEV2_LTE_WAN_CFG", "go", {"stack": "1,0,0,0,0,0"}).get("data", {})
                except Exception as exc:
                    errors["wan_cfg"] = str(exc)
                try:
                    dhcp_clients = self.api.dm("DEV2_DHCPV4_SRV_POOL_CLIENT", "gl", {"stack": "0,0,0,0,0,0"}).get("data", [])
                except Exception as exc:
                    errors["dhcp_clients"] = str(exc)
                try:
                    easymesh = self.api.dm("DEV2_X_TP_EASYMESH", "go", {"stack": "0,0,0,0,0,0"}).get("data", {})
                except Exception as exc:
                    errors["easymesh"] = str(exc)

            # Leituras rotuladas (evita deslocamento posicional se algum nó faltar) + df -P (sem quebra de linha)
            shell = (
                'echo "__S_CPU__"; '
                'echo "CUR=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null)"; '
                'echo "GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null)"; '
                'echo "AGOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors 2>/dev/null)"; '
                'echo "AFREQ=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_frequencies 2>/dev/null)"; '
                'echo "__S_CONN__"; '
                'echo "COUNT=$(cat /proc/sys/net/netfilter/nf_conntrack_count 2>/dev/null)"; '
                'echo "MAX=$(cat /proc/sys/net/netfilter/nf_conntrack_max 2>/dev/null)"; '
                'echo "__S_ANT__"; '
                'cat /proc/tp_lte_ant_switch 2>/dev/null; '
                'cat /proc/tp_led_switch 2>/dev/null; '
                'echo "__S_ETH__"; '
                'export PATH=/sbin:/usr/sbin:/bin:/usr/bin; '
                'for i in eth0 eth1; do echo "IF=$i"; ethtool $i 2>/dev/null | grep -iE "Speed:|Duplex:|Link detected:"; done; '
                'echo "__S_SW__"; '
                'cat /proc/rtl8367s/hw_led /proc/rtl8367s/port_mirror 2>/dev/null; '
                'echo "__S_HNAT__"; '
                'cat /proc/hnat/disabling_hwnat 2>/dev/null; '
                'cat /proc/warp_ctrl/warp0/stat 2>/dev/null | grep -iE "Idx|WIFI|log_evel"; '
                'cat /proc/warp_ctrl/warp1/stat 2>/dev/null | grep -iE "Idx|WIFI|log_evel"; '
                'echo "__S_DF__"; df -P / /data /tmp 2>/dev/null; '
                'echo "__S_ARP__"; cat /proc/net/arp 2>/dev/null; '
                'echo "__S_ROUTE__"; /sbin/route -n 2>/dev/null | head -n 20; '
                'echo "__S_PS__"; ps 2>/dev/null; '
                'echo "__S_MTD__"; grep -E "rootfs|md1img|user_data|nvram|nvdata|boot_" /proc/mtd 2>/dev/null; '
                'echo "__S_END__"'
            )
            raw = self.ssh.run_shell(shell, timeout=15.0, retry=True)

            def sec(k: str) -> str:
                m = re.search(rf"__S_{k}__\s*(.*?)(?=__S_[A-Z0-9]+__|$)", raw, re.S)
                return m.group(1).strip() if m else ""

            # Parse CPUFreq por rótulo explícito
            cpu_kv: Dict[str, str] = {}
            for ln in sec("CPU").splitlines():
                if "=" in ln:
                    k, v = ln.split("=", 1)
                    cpu_kv[k.strip()] = v.strip()
            cur_khz = int(cpu_kv["CUR"]) if cpu_kv.get("CUR", "").isdigit() else None
            gov = cpu_kv.get("GOV", "")
            avail_govs = cpu_kv.get("AGOV", "").split() if cpu_kv.get("AGOV") else []
            avail_mhz = [round(int(f) / 1000) for f in cpu_kv.get("AFREQ", "").split() if f.isdigit()]

            # Parse Conntrack por rótulo explícito
            conn_kv: Dict[str, str] = {}
            for ln in sec("CONN").splitlines():
                if "=" in ln:
                    k, v = ln.split("=", 1)
                    conn_kv[k.strip()] = v.strip()
            ct_count = int(conn_kv["COUNT"]) if conn_kv.get("COUNT", "").isdigit() else None
            ct_max = int(conn_kv["MAX"]) if conn_kv.get("MAX", "").isdigit() else None

            # Parse Antena & Master LED
            ant_raw = sec("ANT")
            main_gpio = re.search(r"MAIN ANT GPIO\(\d+\)=(\d)", ant_raw)
            div_gpio = re.search(r"DIV ANT GPIO\(\d+\)=(\d)", ant_raw)
            led_sw = re.search(r"led_switch=(\d)", ant_raw)

            # Parse Ethernet ethtool (limpa speed/duplex quando link está down)
            eth_info: Dict[str, Dict[str, Any]] = {}
            cur_if = None
            for ln in sec("ETH").splitlines():
                if ln.startswith("IF="):
                    cur_if = ln.split("=", 1)[1].strip()
                    eth_info[cur_if] = {"speed": None, "duplex": None, "link": False}
                elif cur_if:
                    if "Speed:" in ln:
                        val = ln.split(":", 1)[1].strip()
                        eth_info[cur_if]["speed"] = None if "unknown" in val.lower() else val
                    elif "Duplex:" in ln:
                        val = ln.split(":", 1)[1].strip()
                        eth_info[cur_if]["duplex"] = None if "unknown" in val.lower() else val
                    elif "Link detected:" in ln:
                        eth_info[cur_if]["link"] = "yes" in ln.lower()
            for info in eth_info.values():
                if not info["link"]:
                    info["speed"] = None
                    info["duplex"] = None

            # Parse Switch RTL8367S
            sw_raw = sec("SW")
            hw_led_m = re.search(r"hw_led=(\d)", sw_raw)
            mirror_m = re.search(r"port_mirror\s*=\s*(\d)", sw_raw)

            # Parse HWNAT
            hnat_raw = sec("HNAT")
            dis_m = re.search(r"disabling_hwnat=(\d)", hnat_raw)
            hwnat_enabled = (dis_m.group(1) == "0") if dis_m else None

            # Parse Storage df -P
            storage: List[Dict[str, Any]] = []
            seen_mounts = set()
            for ln in sec("DF").splitlines()[1:]:
                parts = ln.split()
                if len(parts) >= 6 and parts[1].isdigit() and parts[2].isdigit() and parts[3].isdigit():
                    mnt = parts[5]
                    if mnt in seen_mounts:
                        continue
                    seen_mounts.add(mnt)
                    storage.append(
                        {
                            "fs": parts[0],
                            "mount": mnt,
                            "total_mb": round(int(parts[1]) / 1024.0, 1),
                            "used_mb": round(int(parts[2]) / 1024.0, 1),
                            "avail_mb": round(int(parts[3]) / 1024.0, 1),
                            "use_pct": parts[4],
                        }
                    )

            # Parse ARP
            arp_list: List[Dict[str, str]] = []
            for ln in sec("ARP").splitlines()[1:]:
                parts = ln.split()
                if len(parts) >= 6:
                    arp_list.append({"ip": parts[0], "flags": parts[2], "mac": parts[3], "dev": parts[5]})

            # Parse Daemons (basename exato + detecção de T, T+, T<, TN)
            ps_text = sec("PS")
            daemons: List[Dict[str, Any]] = []
            for dname in WATCHED_DAEMONS:
                matches = _match_daemon_lines(ps_text, dname)
                if matches:
                    pid, st = matches[0]
                    daemons.append(
                        {
                            "name": dname,
                            "running": True,
                            "paused": st.upper().startswith("T"),
                            "pid": pid,
                            "state": st,
                            "count": len(matches),
                        }
                    )
                else:
                    daemons.append(
                        {"name": dname, "running": False, "paused": False, "pid": "", "state": "OFF", "count": 0}
                    )

            return {
                "cpufreq": {
                    "cur_mhz": round(cur_khz / 1000) if cur_khz else None,
                    "governor": gov,
                    "available_governors": avail_govs,
                    "available_mhz": avail_mhz,
                },
                "conntrack": {
                    "count": ct_count,
                    "max": ct_max,
                    "pct": round((ct_count / ct_max) * 100.0, 1) if ct_count is not None and ct_max else None,
                },
                "antenna": {
                    "main_gpio": int(main_gpio.group(1)) if main_gpio else None,
                    "div_gpio": int(div_gpio.group(1)) if div_gpio else None,
                    "tr181_type": wan_cfg.get("antennaType"),
                    "raw": ant_raw,
                },
                "master_led": int(led_sw.group(1)) if led_sw else None,
                "wan_cfg": {
                    "dataSwitchStatus": wan_cfg.get("dataSwitchStatus"),
                    "roamingEnabled": wan_cfg.get("roamingEnabled"),
                    "imsSwitch": wan_cfg.get("imsSwitch"),
                    "NATEnabled": wan_cfg.get("NATEnabled"),
                    "bridgeModeSwitch": wan_cfg.get("bridgeModeSwitch"),
                    "antennaType": wan_cfg.get("antennaType"),
                    "networkPreferredModeSelected": wan_cfg.get("networkPreferredModeSelected"),
                },
                "easymesh": easymesh,
                "ethernet": eth_info,
                "switch_rtl8367s": {
                    "hw_led": int(hw_led_m.group(1)) if hw_led_m else None,
                    "port_mirror": int(mirror_m.group(1)) if mirror_m else None,
                },
                "hwnat": {"enabled": hwnat_enabled, "raw": hnat_raw},
                "storage": storage,
                "mtd_slots": sec("MTD"),
                "arp": arp_list,
                "dhcp_clients": dhcp_clients,
                "routes": sec("ROUTE"),
                "daemons": daemons,
                "errors": errors,
            }

    def set_cpu_governor(self, governor: str) -> Dict[str, Any]:
        with self._lock:
            gov = (governor or "").strip().lower()
            if gov not in ALLOWED_GOVERNORS:
                raise ValueError(f"Governor inválido: {governor}")
            cmd = (
                f"for g in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo {gov} > $g 2>&1; done; "
                'echo "GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null)"; '
                'echo "FREQ=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null)"'
            )
            out = self.ssh.run_shell(cmd, timeout=8.0)
            m_gov = re.search(r"^GOV=(.+)$", out, re.M)
            m_freq = re.search(r"^FREQ=(\d+)$", out, re.M)
            actual_gov = m_gov.group(1).strip() if m_gov else ""
            if actual_gov != gov:
                raise RuntimeError(f"Governor '{gov}' não foi aplicado (atual: '{actual_gov or 'desconhecido'}').")
            if self.db:
                self.db.set_settings({"boot_cpu_governor": gov})
            return {
                "ok": True,
                "governor": actual_gov,
                "cur_mhz": round(int(m_freq.group(1)) / 1000) if m_freq else None,
                "raw": out,
            }

    def set_hwnat_enabled(self, enabled: bool) -> Dict[str, Any]:
        with self._lock:
            val = "0" if enabled else "1"
            out = self.ssh.run_shell(
                f"echo {val} > /proc/hnat/disabling_hwnat 2>&1; cat /proc/hnat/disabling_hwnat 2>&1",
                timeout=8.0,
            )
            m = re.search(r"disabling_hwnat=(\d)", out)
            if m and m.group(1) != val:
                raise RuntimeError(f"Falha ao alterar HWNAT (saída: {out.strip()}).")
            if self.db:
                self.db.set_settings({"boot_hwnat_enabled": "1" if enabled else "0"})
            return {"ok": True, "enabled": enabled, "raw": out}

    def set_switch_option(
        self,
        hw_led: Optional[int] = None,
        port_mirror: Optional[int] = None,
        master_led: Optional[int] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            cmds: List[str] = []
            hw_v: Optional[int] = None
            pm_v: Optional[int] = None
            ml_v: Optional[int] = None
            if hw_led is not None:
                hw_v = 1 if int(hw_led) else 0
                cmds.append(f"echo {hw_v} > /proc/rtl8367s/hw_led 2>&1")
            if port_mirror is not None:
                pm_v = 1 if int(port_mirror) else 0
                cmds.append(f"echo {pm_v} > /proc/rtl8367s/port_mirror 2>&1")
            if master_led is not None:
                ml_v = 1 if int(master_led) else 0
                cmds.append(f"echo {ml_v} > /proc/tp_led_switch 2>&1")
                if ml_v == 0:
                    cmds.append(
                        'for f in /sys/class/leds/*/brightness; do [ -w "$f" ] && echo 0 > "$f" 2>/dev/null || true; done'
                    )
            if not cmds:
                raise ValueError("Nenhuma opção informada")
            cmds.append("cat /proc/rtl8367s/hw_led /proc/rtl8367s/port_mirror /proc/tp_led_switch 2>&1")
            out = self.ssh.run_shell("; ".join(cmds), timeout=8.0)
            if hw_v is not None:
                m_led = re.search(r"hw_led=(\d)", out)
                if m_led and int(m_led.group(1)) != hw_v:
                    raise RuntimeError(f"Falha ao gravar hw_led={hw_v} (saída: {out.strip()}).")
                if self.db:
                    self.db.set_settings({"boot_eth_led": str(hw_v)})
            if ml_v is not None:
                m_ml = re.search(r"led_switch=(\d)", out)
                if m_ml and int(m_ml.group(1)) != ml_v:
                    raise RuntimeError(f"Falha ao gravar tp_led_switch={ml_v} (saída: {out.strip()}).")
                if self.db:
                    self.db.set_settings({"boot_master_led": str(ml_v)})
            return {"ok": True, "raw": out}

    def update_wan_cfg(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            allowed = {"antennaType", "dataSwitchStatus", "roamingEnabled", "imsSwitch", "NATEnabled", "bridgeModeSwitch"}
            payload: Dict[str, Any] = {"stack": "1,0,0,0,0,0"}
            for k, v in updates.items():
                if k not in allowed:
                    raise ValueError(f"Campo WAN não permitido: {k}")
                if v is not None:
                    sv = "1" if v is True else ("0" if v is False else str(v).strip())
                    if sv not in ("0", "1"):
                        raise ValueError(f"Valor inválido para {k}: '{v}' (use '0' ou '1').")
                    payload[k] = sv
            if len(payload) == 1:
                raise ValueError("Nenhum campo WAN válido informado")
            return self.api.dm("DEV2_LTE_WAN_CFG", "so", payload)

    def get_pdn_rrc_status(self) -> Dict[str, Any]:
        apn = "zap.vivo.com.br"
        if self.db:
            apn = re.sub(r"[^A-Za-z0-9._-]", "", self.db.get_settings().get("starlink_apn") or "") or apn
        ubus_arg = shlex.quote(f'{{"apn":"{apn}"}}')
        shell = (
            'echo "__P_CSCON__"; /usr/sbin/mobile_cli send_at_cmd "AT+CSCON?" 2>&1; '
            'echo "__P_CEMODE__"; /usr/sbin/mobile_cli send_at_cmd "AT+CEMODE?" 2>&1; '
            'echo "__P_CGDCONT__"; /usr/sbin/mobile_cli send_at_cmd "AT+CGDCONT?" 2>&1; '
            'echo "__P_CGACT__"; /usr/sbin/mobile_cli send_at_cmd "AT+CGACT?" 2>&1; '
            'echo "__P_CGPADDR__"; /usr/sbin/mobile_cli send_at_cmd "AT+CGPADDR" 2>&1; '
            'echo "__P_IMS__"; /usr/sbin/mobile_cli get_ims_switch 2>&1; '
            'echo "__P_DATA__"; /usr/sbin/mobile_cli get_rt_param 2>&1; '
            f'echo "__P_UBUS__"; /bin/ubus call modem_pdn status {ubus_arg} 2>&1; '
            'echo "__P_END__"'
        )
        raw = self.ssh.run_shell(shell, timeout=15.0, retry=True)

        def sec(k: str) -> str:
            m = re.search(rf"__P_{k}__\s*(.*?)(?=__P_[A-Z0-9]+__|$)", raw, re.S)
            return m.group(1).strip() if m else ""

        cscon = sec("CSCON")
        rrc_state = "UNKNOWN"
        m_rrc = re.search(r"\+CSCON:\s*(?:\d+,)?(\d+)", cscon)
        if m_rrc:
            rrc_state = "CONNECTED" if m_rrc.group(1) == "1" else "IDLE"
        return {
            "rrc_state": rrc_state,
            "cscon": self.ssh.clean_at(cscon),
            "cemode": self.ssh.clean_at(sec("CEMODE")),
            "cgdcont": self.ssh.clean_at(sec("CGDCONT")),
            "cgact": self.ssh.clean_at(sec("CGACT")),
            "cgpaddr": self.ssh.clean_at(sec("CGPADDR")),
            "ims": sec("IMS"),
            "data_call": sec("DATA"),
            "ubus_pdn": sec("UBUS"),
        }

    def pdn_action(self, action: str, apn: str = "zap.vivo.com.br", ip_type: int = 1) -> Dict[str, Any]:
        safe_apn = re.sub(r"[^A-Za-z0-9._-]", "", apn or "").strip()
        if not safe_apn:
            raise ValueError("APN inválida ou vazia.")
        ipt = int(ip_type)
        if ipt not in (1, 2, 3):
            raise ValueError("ip_type deve ser 1 (IPv4), 2 (IPv6) ou 3 (IPv4v6).")
        if action == "start":
            payload = f'{{"apn":"{safe_apn}","pincode":"","user":"","password":"","auth_type":0,"ip_type":{ipt}}}'
            cmd = f"/bin/ubus call modem_pdn start {shlex.quote(payload)} 2>&1"
        elif action == "stop":
            cmd = f"/bin/ubus call modem_pdn stop {shlex.quote(json.dumps({'apn': safe_apn}))} 2>&1"
        elif action == "status":
            cmd = f"/bin/ubus call modem_pdn status {shlex.quote(json.dumps({'apn': safe_apn}))} 2>&1"
        elif action == "data_act":
            cmd = "mipc_wan_cli --data_call_act 2>&1"
        elif action == "data_deact":
            cmd = "mipc_wan_cli --data_call_deact 2>&1"
        else:
            raise ValueError(f"Ação PDN inválida: {action}")
        return {"cmd": cmd, "output": self.ssh.run_shell(cmd, timeout=12.0)}

    def set_cemode(self, mode: int) -> Dict[str, Any]:
        if mode not in (0, 1, 2, 3):
            raise ValueError("CEMODE deve ser 0, 1, 2 ou 3")
        return {"output": self.ssh.at(f"AT+CEMODE={mode}")}

    def run_suite_cli(self, suite: str, args: str) -> Dict[str, Any]:
        if suite not in ALLOWED_SUITES:
            raise ValueError(f"Suite não permitida: {suite}")
        bin_map = {
            "mipc_wan_cli": "mipc_wan_cli",
            "mobile_cli": "/usr/sbin/mobile_cli",
            "ubus": "ubus",
            "iwpriv": "iwpriv",
            "hwnat": "hwnat",
            "ethtool": "ethtool",
            "tc": "tc",
            "iptables": "iptables",
            "thermal_intf": "thermal_intf",
            "nvram_test": "nvram_test",
            "shell": "",
        }
        clean_args = (args or "").strip()
        if suite == "shell":
            if not clean_args:
                raise ValueError("Comando shell vazio")
            cmd = f"export PATH=/sbin:/usr/sbin:/bin:/usr/bin; {clean_args}"
            out = self.ssh.run_shell(f"{cmd} 2>&1", timeout=25.0)
            return {"suite": suite, "cmd": clean_args, "output": out or "(sem saída)"}
        # Para suítes de binário fixo, bloqueia encadeamento/redirecionamento de shell e faz quoting por argumento
        if clean_args and _SHELL_META_RE.search(clean_args):
            raise ValueError(
                "Argumentos de suíte dedicada não permitem metacaracteres de shell (;, |, &, $, `, <, >). "
                "Use a suíte 'shell' explicitamente se precisar de pipes/redirecionamentos."
            )
        try:
            argv = shlex.split(clean_args) if clean_args else []
        except ValueError as exc:
            raise ValueError(f"Erro de sintaxe nos argumentos (aspas desbalanceadas): {exc}") from exc
        binary = bin_map[suite]
        quoted_args = " ".join(shlex.quote(a) for a in argv)
        cmd = f"export PATH=/sbin:/usr/sbin:/bin:/usr/bin; {binary} {quoted_args}".strip()
        out = self.ssh.run_shell(f"{cmd} 2>&1", timeout=25.0)
        return {"suite": suite, "cmd": f"{suite} {clean_args}".strip(), "output": out or "(sem saída)"}

    # --- Privacidade: Desativar/Reverter Telemetria Externa (TP-Link Cloud/CWMP/TR-369) & Auto-Upgrade ---

    def _read_privacy_tr181(self) -> tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
        snap: Dict[str, Dict[str, Any]] = {}
        errs: Dict[str, str] = {}
        with self.api.session():
            for oid in _PRIVACY_OIDS:
                try:
                    r = self.api.dm(oid, "go", {"stack": "0,0,0,0,0,0"})
                    if r.get("success") and isinstance(r.get("data"), dict):
                        snap[oid] = r["data"]
                    else:
                        errs[oid] = f"errorcode={r.get('errorcode')}"
                except Exception as exc:
                    errs[oid] = str(exc)
        return snap, errs

    def get_privacy_status(self) -> Dict[str, Any]:
        with self._lock:
            tr, tr_errors = self._read_privacy_tr181()
            ps_raw = self.ssh.run_shell("ps 2>/dev/null", timeout=8.0, retry=True)
            daemons = []
            for d in TELEMETRY_DAEMONS:
                matches = _match_daemon_lines(ps_raw, d)
                if matches:
                    pid, st = matches[0]
                    daemons.append(
                        {"name": d, "running": True, "paused": st.upper().startswith("T"), "pid": pid, "state": st}
                    )
                else:
                    daemons.append({"name": d, "running": False, "paused": False, "pid": "", "state": "OFF"})

            ms = tr.get("DEV2_MANAGEMENT_SERVER", {})
            fc = tr.get("FW_CHECK", {})
            fa = tr.get("FW_AUTO_UPGRADE", {})
            ff = tr.get("FW_FORCE_UPGRADE", {})
            bd = tr.get("DEV2_BULKDATA", {})
            s = self.db.get_settings() if self.db else {}
            return {
                "locked": s.get("privacy_locked") == "1",
                "has_backup": bool(s.get("privacy_backup_json")),
                "tr181": {
                    "enableCWMP": ms.get("enableCWMP"),
                    "periodicInformEnable": ms.get("periodicInformEnable"),
                    "upgradesManaged": ms.get("upgradesManaged"),
                    "cwmpURL": ms.get("URL"),
                    "fwCheckEnable": fc.get("enable"),
                    "fwAutoUpgradeEnable": fa.get("enable"),
                    "fwForceUpgradeEnable": ff.get("enable"),
                    "bulkDataEnable": bd.get("enable"),
                },
                "tr181_errors": tr_errors,
                "daemons": daemons,
            }

    def disable_external_telemetry(self) -> Dict[str, Any]:
        with self._lock:
            current, read_errors = self._read_privacy_tr181()
            # Só grava backup quando TODAS as 5 leituras TR-181 tiveram sucesso (evita fabricar defaults falsos)
            if self.db and not read_errors and len(current) == len(_PRIVACY_OIDS):
                s = self.db.get_settings()
                if not s.get("privacy_backup_json"):
                    backup = {
                        "DEV2_MANAGEMENT_SERVER": {
                            k: current["DEV2_MANAGEMENT_SERVER"][k]
                            for k in ("enableCWMP", "periodicInformEnable", "upgradesManaged")
                            if k in current["DEV2_MANAGEMENT_SERVER"]
                        },
                        "FW_CHECK": {"enable": current["FW_CHECK"].get("enable")},
                        "FW_AUTO_UPGRADE": {"enable": current["FW_AUTO_UPGRADE"].get("enable")},
                        "FW_FORCE_UPGRADE": {"enable": current["FW_FORCE_UPGRADE"].get("enable")},
                        "DEV2_BULKDATA": {"enable": current["DEV2_BULKDATA"].get("enable")},
                    }
                    self.db.set_settings({"privacy_backup_json": json.dumps(backup, ensure_ascii=False)})

            results: Dict[str, Any] = {}
            writes = [
                ("DEV2_MANAGEMENT_SERVER", {"stack": "0,0,0,0,0,0", "enableCWMP": "0", "periodicInformEnable": "0", "upgradesManaged": "0"}),
                ("FW_CHECK", {"stack": "0,0,0,0,0,0", "enable": "0"}),
                ("FW_AUTO_UPGRADE", {"stack": "0,0,0,0,0,0", "enable": "0"}),
                ("FW_FORCE_UPGRADE", {"stack": "0,0,0,0,0,0", "enable": "0"}),
                ("DEV2_BULKDATA", {"stack": "0,0,0,0,0,0", "enable": "0"}),
            ]
            with self.api.session():
                for oid, payload in writes:
                    try:
                        r = self.api.dm(oid, "so", payload)
                        results[oid] = {
                            "success": bool(r.get("success") or r.get("errorcode") == 0),
                            "errorcode": r.get("errorcode"),
                        }
                    except Exception as exc:
                        results[oid] = {"success": False, "error": str(exc)}

            stop_cmd = "; ".join(f"killall -STOP {d} 2>/dev/null || true" for d in TELEMETRY_DAEMONS)
            self.ssh.run_shell(stop_cmd, timeout=8.0)

            ok_all = all(v.get("success") for v in results.values())
            if self.db and any(v.get("success") for v in results.values()):
                self.db.set_settings({"privacy_locked": "1"})
            return {
                "ok": ok_all,
                "action": "disabled",
                "backup_read_errors": read_errors,
                "tr181_results": results,
                "status": self.get_privacy_status(),
            }

    def revert_external_telemetry(self) -> Dict[str, Any]:
        with self._lock:
            s = self.db.get_settings() if self.db else {}
            backup: Dict[str, Dict[str, Any]] = {}
            if s.get("privacy_backup_json"):
                try:
                    backup = json.loads(s["privacy_backup_json"])
                except Exception:
                    backup = {}

            if not backup:
                backup = {
                    "DEV2_MANAGEMENT_SERVER": {"enableCWMP": "1", "periodicInformEnable": "1", "upgradesManaged": "0"},
                    "FW_CHECK": {"enable": "1"},
                    "FW_AUTO_UPGRADE": {"enable": "0"},
                    "FW_FORCE_UPGRADE": {"enable": "1"},
                    "DEV2_BULKDATA": {"enable": "0"},
                }

            results: Dict[str, Any] = {}
            with self.api.session():
                for oid, fields in backup.items():
                    if not fields:
                        continue
                    payload = {"stack": "0,0,0,0,0,0", **{k: str(v) for k, v in fields.items() if v is not None}}
                    if len(payload) == 1:
                        continue
                    try:
                        r = self.api.dm(oid, "so", payload)
                        results[oid] = {
                            "success": bool(r.get("success") or r.get("errorcode") == 0),
                            "errorcode": r.get("errorcode"),
                        }
                    except Exception as exc:
                        results[oid] = {"success": False, "error": str(exc)}

            cont_cmd = "; ".join(f"killall -CONT {d} 2>/dev/null || true" for d in TELEMETRY_DAEMONS)
            self.ssh.run_shell(cont_cmd, timeout=8.0)

            ok_all = all(v.get("success") for v in results.values()) if results else True
            if self.db and ok_all:
                self.db.set_settings({"privacy_locked": "0"})
            return {
                "ok": ok_all,
                "action": "reverted",
                "tr181_results": results,
                "status": self.get_privacy_status(),
            }

    # --- Auto-Reaplicação Pós-Reboot ---

    def is_boot_reapply_enabled(self) -> bool:
        with self._lock:
            s = self.db.get_settings() if self.db else {}
            return s.get("boot_reapply_enabled") == "1"

    def get_boot_reapply_status(self) -> Dict[str, Any]:
        with self._lock:
            s = self.db.get_settings() if self.db else {}
            ts_val = self._last_reapply_ts or None
            return {
                "enabled": s.get("boot_reapply_enabled") == "1",
                "saved": {
                    "cpu_governor": s.get("boot_cpu_governor") or "",
                    "hwnat_enabled": s.get("boot_hwnat_enabled") or "",
                    "eth_led": s.get("boot_eth_led") or "",
                    "master_led": s.get("boot_master_led") or "",
                    "privacy_locked": s.get("privacy_locked") == "1",
                },
                "reapply_count": self.reapply_count,
                "last_reapply_at": ts_val,
                "last_reapplied_at": ts_val,
                "last_actions": list(self.last_reapply_actions),
            }

    def set_boot_reapply(self, enabled: bool) -> Dict[str, Any]:
        with self._lock:
            if self.db:
                self.db.set_settings({"boot_reapply_enabled": "1" if enabled else "0"})
            return self.get_boot_reapply_status()

    def apply_saved_boot_profile(self) -> Dict[str, Any]:
        with self._lock:
            s = self.db.get_settings() if self.db else {}
            actions: List[str] = []
            errors: List[str] = []
            gov = (s.get("boot_cpu_governor") or "").strip().lower()
            if gov in ALLOWED_GOVERNORS:
                try:
                    self.set_cpu_governor(gov)
                    actions.append(f"cpu_gov={gov}")
                except Exception as exc:
                    errors.append(f"cpu_gov: {exc}")
            hwnat_s = s.get("boot_hwnat_enabled") or ""
            if hwnat_s in ("0", "1"):
                try:
                    self.set_hwnat_enabled(hwnat_s == "1")
                    actions.append(f"hwnat={hwnat_s}")
                except Exception as exc:
                    errors.append(f"hwnat: {exc}")
            eth_led_s = s.get("boot_eth_led") or ""
            if eth_led_s in ("0", "1"):
                try:
                    self.set_switch_option(hw_led=int(eth_led_s))
                    actions.append(f"eth_led={eth_led_s}")
                except Exception as exc:
                    errors.append(f"eth_led: {exc}")
            master_led_s = s.get("boot_master_led") or ""
            if master_led_s in ("0", "1"):
                try:
                    self.set_switch_option(master_led=int(master_led_s))
                    actions.append(f"master_led={master_led_s}")
                except Exception as exc:
                    errors.append(f"master_led: {exc}")
            if s.get("privacy_locked") == "1":
                try:
                    stop_cmd = "; ".join(f"killall -STOP {d} 2>/dev/null || true" for d in TELEMETRY_DAEMONS)
                    self.ssh.run_shell(stop_cmd, timeout=8.0)
                    actions.append("telemetry_daemons=PAUSED")
                except Exception as exc:
                    errors.append(f"privacy: {exc}")
            if actions:
                self._last_reapply_ts = time.time()
                self.reapply_count += 1
                self.last_reapply_actions = actions
            st = self.get_boot_reapply_status()
            st["errors"] = errors
            st["ok"] = len(errors) == 0
            return st

    def check_and_reapply_on_boot(self, router_uptime: Optional[int] = None) -> Dict[str, Any]:
        with self._lock:
            s = self.db.get_settings() if self.db else {}
            rebooted = False
            if router_uptime is not None:
                if self._last_uptime is not None and router_uptime < self._last_uptime:
                    rebooted = True
                self._last_uptime = router_uptime
                if self.db:
                    self.db.set_settings({"last_router_uptime": str(router_uptime)})

            if s.get("boot_reapply_enabled") == "1" and rebooted:
                if time.time() - self._last_reapply_ts > 30.0:
                    self.apply_saved_boot_profile()
            return self.get_boot_reapply_status()

    def run_router_diag(self, tool: str, target: str, iface: str = "", count: int = 4) -> Dict[str, Any]:
        raw_target = (target or "").strip()
        if not raw_target or not _DIAG_TARGET_RE.fullmatch(raw_target):
            raise ValueError(f"Destino inválido: '{target}'. Use IP ou hostname válido (sem espaços/metacaracteres).")
        raw_if = (iface or "").strip()
        if raw_if and not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", raw_if):
            raise ValueError(f"Interface inválida: '{iface}'.")
        cnt = max(1, min(10, int(count)))
        if tool == "ping":
            if_opt = f"-I {shlex.quote(raw_if)} " if raw_if else ""
            cmd = f"ping -c {cnt} -W 2 {if_opt}-- {shlex.quote(raw_target)} 2>&1"
        elif tool == "traceroute":
            if_opt = f"-i {shlex.quote(raw_if)} " if raw_if else ""
            cmd = f"traceroute -m 15 -w 2 -n {if_opt}-- {shlex.quote(raw_target)} 2>&1"
        elif tool == "nslookup":
            cmd = f"nslookup {shlex.quote(raw_target)} 2>&1"
        else:
            raise ValueError(f"Ferramenta de diagnóstico inválida: {tool}")
        out = self.ssh.run_shell(cmd, timeout=25.0)
        return {"tool": tool, "target": raw_target, "cmd": cmd, "output": out}

    def get_logs(self, source: str = "dmesg", lines: int = 80, filt: str = "") -> Dict[str, Any]:
        n = max(10, min(300, int(lines)))
        raw_filt = (filt or "").strip()
        compiled: Optional[re.Pattern[str]] = None
        if raw_filt:
            if len(raw_filt) > 160 or any(c in raw_filt for c in ("\r", "\n", "\x00")):
                raise ValueError("Filtro regex inválido.")
            try:
                compiled = re.compile(raw_filt, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"Expressão regular inválida no filtro de logs: {exc}") from exc

        if source == "ubus_log":
            cmd = f'/bin/ubus call log read \'{{"lines":{n},"stream":false,"oneshot":true}}\' 2>&1'
            raw = self.ssh.run_shell(cmd, timeout=12.0, retry=True)
            # Formata JSON do logd sem truncar no meio com tail -n, e aplica filtro regex
            formatted = raw
            try:
                parsed = json.loads(raw)
                entries = parsed.get("log") if isinstance(parsed, dict) else None
                if isinstance(entries, list):
                    rows = []
                    for e in entries:
                        if isinstance(e, dict):
                            ts_s = e.get("time", "")
                            prio = e.get("priority", "")
                            msg = e.get("msg", "")
                            line_str = f"[{ts_s}] ({prio}) {msg}".strip()
                        else:
                            line_str = str(e)
                        if compiled is None or compiled.search(line_str):
                            rows.append(line_str)
                    formatted = "\n".join(rows[-n:])
            except (ValueError, TypeError):
                if compiled is not None:
                    formatted = "\n".join(ln for ln in raw.splitlines() if compiled.search(ln))[-n:]
            return {"source": source, "output": formatted}

        if source == "dmesg":
            base = "dmesg"
        elif source == "logread":
            base = "logread"
        else:
            raise ValueError(f"Fonte de log inválida: {source}")

        if raw_filt:
            # Permite '|' e regex ERE com shlex.quote seguro
            cmd = f"{base} 2>&1 | grep -iE -- {shlex.quote(raw_filt)} | tail -n {n}"
        else:
            cmd = f"{base} 2>&1 | tail -n {n}"
        return {"source": source, "output": self.ssh.run_shell(cmd, timeout=12.0, retry=True)}

    def power_action(self, action: str) -> Dict[str, Any]:
        if action == "rf_cycle":
            return {"ok": True, "output": self.ssh.at_batch(["AT+CFUN=4", "AT+CFUN=1"], {0: 1.5})}
        if action == "airplane_on":
            return {"ok": True, "output": self.ssh.at("AT+CFUN=4")}
        if action == "airplane_off":
            return {"ok": True, "output": self.ssh.at("AT+CFUN=1")}
        if action == "modem_reboot":
            return {"ok": True, "dispatched": True, "output": self.ssh.at("AT+CFUN=1,1")}
        if action == "clean_ubus":
            # NUNCA executar `killall ubus` (mata chamadas ubus call modem_pdn do firmware e derruba 5G SA!).
            # Reinicia apenas o listener da própria suíte de forma segura.
            if self.on_restart_ubus is not None:
                self.on_restart_ubus()
                return {
                    "ok": True,
                    "output": "Listener ubus da suíte reiniciado com segurança (sem killall ubus / sem risco ao 5G SA).",
                }
            return {"ok": True, "output": "Nenhuma ação necessária (killall ubus desativado por segurança do 5G SA)."}
        if action == "router_reboot":
            # Agenda reboot após 0.5s em subshell desacoplado para o SSH retornar o marcador antes de cair
            if SSH_STRICT_HOST_KEY:
                clear_known_host(self.ssh.host, self.ssh.port)
            try:
                out = self.ssh.run_shell("(sleep 0.5; reboot) >/dev/null 2>&1 & echo REBOOT_SCHEDULED", timeout=6.0)
                return {"ok": True, "dispatched": True, "output": out.strip() or "Reboot agendado!"}
            except Exception as exc:
                return {
                    "ok": True,
                    "dispatched": True,
                    "may_have_applied": True,
                    "output": f"Comando de reboot enviado (conexão encerrada pelo roteador: {exc})",
                }
        raise ValueError(f"Ação de energia inválida: {action}")

    # --- MediaTek Remote Diag Stream (TCP via built-in emdlogger1, RAM-only) ---

    def _detect_lan_ip(self) -> str:
        raw = self.ssh.run_shell(
            "ifconfig br0 2>/dev/null | awk '/inet addr:/{sub(/addr:/,\"\",$2); print $2; exit}'",
            timeout=5.0,
        ).strip()
        m = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", raw)
        return m.group(1) if m else self.ssh.host

    def get_diag_stream_status(self) -> Dict[str, Any]:
        raw = self.ssh.run_shell(
            'echo "__D_IP__"; '
            'ifconfig br0 2>/dev/null | awk \'/inet addr:/{sub(/addr:/,"",$2); print $2; exit}\'; '
            'echo "__D_PS__"; ps 2>/dev/null | grep -E "emdlogger1|log_controld" | grep -v grep; '
            'echo "__D_NET__"; netstat -tlpn 2>/dev/null | grep emdlogger1; '
            'echo "__D_END__"',
            timeout=8.0,
        )

        def sec(k: str) -> str:
            m = re.search(rf"__D_{k}__\s*(.*?)(?=__D_[A-Z0-9]+__|$)", raw, re.S)
            return m.group(1).strip() if m else ""

        ip_m = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", sec("IP"))
        lan_ip = ip_m.group(1) if ip_m else self.ssh.host

        ps_txt = sec("PS")
        emd_pid: Optional[int] = None
        lc_running = False
        for ln in ps_txt.splitlines():
            parts = ln.split()
            if not parts:
                continue
            if "emdlogger1" in ln and parts[0].isdigit():
                emd_pid = int(parts[0])
            if "log_controld" in ln:
                lc_running = True

        listen_ip: Optional[str] = None
        listen_port: Optional[int] = None
        for ln in sec("NET").splitlines():
            m = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3}):(\d+)\b", ln)
            if m:
                listen_ip = m.group(1)
                listen_port = int(m.group(2))
                break

        eff_ip = listen_ip or lan_ip
        eff_port = listen_port or 10001
        return {
            "running": bool(listen_port is not None or emd_pid is not None),
            "listening": bool(listen_port is not None),
            "ip": eff_ip,
            "port": eff_port,
            "pid": emd_pid,
            "log_controld": lc_running,
            "endpoint": f"{eff_ip}:{eff_port}",
        }

    def set_diag_stream(self, enabled: bool, port: int = 10001) -> Dict[str, Any]:
        port_i = int(port)
        if not (1024 <= port_i <= 65535):
            raise ValueError("Porta TCP inválida (use 1024–65535)")

        if not enabled:
            self.ssh.run_shell(
                "killall emdlogger1 log_controld 2>/dev/null || true; "
                "sleep 0.5; "
                "killall -9 emdlogger1 log_controld 2>/dev/null || true; "
                "sleep 0.3; "
                "if [ -f /tmp/system_diag.bak ]; then "
                "cp /tmp/system_diag.bak /tmp/config_uci/system && rm -f /tmp/system_diag.bak; "
                "fi",
                timeout=10.0,
            )
            return self.get_diag_stream_status()

        lan_ip = self._detect_lan_ip()

        # Stop existing instances and snapshot original RAM config once
        orig_cfg = self.ssh.run_shell(
            "killall emdlogger1 log_controld 2>/dev/null || true; "
            "sleep 0.3; "
            "killall -9 emdlogger1 log_controld 2>/dev/null || true; "
            "if [ ! -f /tmp/system_diag.bak ] && [ -f /tmp/config_uci/system ]; then "
            "cp /tmp/config_uci/system /tmp/system_diag.bak; "
            "fi; "
            "echo '__CFG_START__'; "
            "cat /tmp/system_diag.bak 2>/dev/null || cat /tmp/config_uci/system 2>/dev/null; "
            "echo '__CFG_END__'",
            timeout=10.0,
        )
        m = re.search(r"__CFG_START__\s*(.*?)__CFG_END__", orig_cfg, re.S)
        cfg_text = (m.group(1) if m else "").replace("\r\n", "\n").replace("\r", "\n")

        def _set_opt(text: str, key: str, val: str) -> str:
            pat = re.compile(rf"^(\s*option\s+{re.escape(key)}\s+).*$", re.M)
            if pat.search(text):
                return pat.sub(rf"\g<1>'{val}'", text)
            return text.rstrip("\n") + f"\n\toption {key} '{val}'\n"

        cfg_text = _set_opt(cfg_text, "md_start", "1")
        cfg_text = _set_opt(cfg_text, "md_save_mode", "4")
        cfg_text = _set_opt(cfg_text, "md_log_ip", lan_ip)
        cfg_text = _set_opt(cfg_text, "md_log_port", str(port_i))
        if not cfg_text.endswith("\n"):
            cfg_text += "\n"

        # Write LF-clean config into RAM (/tmp/config_uci/system) and start built-in daemons
        start_cmd = (
            "cat <<'__DIAG_CFG__' > /tmp/config_uci/system\n"
            f"{cfg_text}"
            "__DIAG_CFG__\n"
            "/usr/bin/emdlogger1 >/dev/null 2>&1 &\n"
            "sleep 1.5\n"
            "/usr/bin/log_controld >/dev/null 2>&1 &"
        )
        self.ssh.run_shell(start_cmd, timeout=12.0)

        # Wait briefly until PCWiFiEngine binds the TCP listener
        status = self.get_diag_stream_status()
        for _ in range(8):
            if status.get("listening"):
                break
            time.sleep(0.5)
            status = self.get_diag_stream_status()
        return status
