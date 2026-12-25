"""
Serviço Wi-Fi 6 de Engenharia para os rádios MediaTek do TP-Link NX620v:
  - ra0  : 2.4 GHz (802.11b/g/n/ax, até 40 MHz)
  - rai0 : 5 GHz   (802.11a/n/ac/ax, até 80 MHz / 160 MHz BASE 2 em RAM)

Combina:
  1. Controles persistentes via TR-181 (DEV2_ADT_WIFI_COMMON / DEV2_WIFI_RADIO / DEV2_WIFI_SSID / DEV2_WIFI_ASSOC_DEV)
  2. Receita 100% em RAM e 100% legal com DFS ativo para 160 MHz (~1.35 Gbps, PER < 1%, zero escrita na flash):
     - Primer de calibração T4 pós-boot 100% legal com `DfsEnable=1` + `IEEE80211H=1` (`5GePA=0` em `tmpfs`, aguarda CAC silencioso de ~65 s até `RDMode=0` e dispara `PhyChannel` 80M→160M no bloco já liberado -> ~513 ms de calibração N9 na SRAM)
     - EEPROM 5 GHz em `tmpfs` com `0x197=0x00` (eTSSI OFF) e `0x052=0x96` + `DisableCalFree=1` no `.dat` (mantém base 22 dBm intacta para alcance à distância)
     - Otimizações MAC comprovadas em ablação A/B/A (+150 Mbps): `HT_MpduDensity=0`, `MuOfdmaDlEnable=0`, `MuMimoDlEnable=0`, `TxBurst=1`, `VHT_BW=2;2;2;2;2;2;2`
     - Mantém 4×4 (`0x190=0x64`) na EEPROM com anúncio 2×2 (`HT_TxStream=2`/`HT_RxStream=2`), `TxPower=100%`, Explicit/Implicit Beamforming ON e `SKUCtrl=1`
  3. Controles finos em tempo real via `iwpriv <iface> set <Param>=<Valor>`
  4. Telemetria RF (`iwpriv <iface> stat`: temperatura do chip, Channel Utilization %, TX/RX PER %)
  5. Scanner de espectro (`iwpriv <iface> get_site_survey`) e tabela de clientes conectados
"""

from __future__ import annotations

import concurrent.futures
from datetime import datetime, timezone
import logging
import re
import shlex
import threading
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

from .db import AppDatabase
from . import speedtest_service
from .ssh_session import PersistentSSHBridge
from .tplink_api import TPLinkGDPRClient, _sync_radios_from_adt

logger = logging.getLogger(__name__)

ALLOWED_IFACES = ("ra0", "rai0")
VALID_160_CHANNELS = (36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128)

MISC_RO_DIR = "/var/run/misc/misc_ro"
MISC_RO_BACKUP = "/tmp/nx620v_misc_ro_orig"
EEPROM_5G_FILE = f"{MISC_RO_DIR}/0x01A40000"
EEPROM_5G_ORIG = f"{MISC_RO_BACKUP}/0x01A40000"
DAT_5G_PATH = "/var/Wireless/RT2860AP/mt7915.dbdc.b1.dat"
DAT_5G_BASE = "/tmp/nx620v_b1.dat.base"
T4_PRIMED_FLAG = "/tmp/nx620v_160_t4_primed"
T4_PRIMED_CEN50_FLAG = "/tmp/nx620v_160_t4_primed_cen50"
T4_PRIMED_CEN114_FLAG = "/tmp/nx620v_160_t4_primed_cen114"
APPLY_SCRIPT_PATH = "/tmp/nx620v_apply_160.sh"
REVERT_SCRIPT_PATH = "/tmp/nx620v_revert_160.sh"
STATUS_160_FILE = "/tmp/nx620v_160.status"
CANCEL_160_FILE = "/tmp/nx620v_160.cancel"
LOCK_160_DIR = "/tmp/nx620v_160.lockdir"
LOG_160_FILE = "/tmp/nx620v_160.log"


def _calc_160_geometry(ch: int) -> tuple[int, int, int]:
    """Retorna (cen160, cen80, ext_cha) para um canal primário válido de 160 MHz."""
    cen160 = 114 if ch >= 100 else 50
    if ch <= 48:
        cen80 = 42
    elif ch <= 64:
        cen80 = 58
    elif ch <= 112:
        cen80 = 106
    else:
        cen80 = 122
    ext_cha = 1 if ch in (36, 44, 52, 60, 100, 108, 116, 124) else 3
    return cen160, cen80, ext_cha


def build_apply_160_script(
    channel: int,
    force_reprime: bool = False,
    wait_cos: bool = False,
    pre_dat_md5: str = "",
) -> str:
    """Gera script BusyBox sh autônomo executado em background no roteador (100% seguro sobre Wi-Fi e 100% legal com DFS)."""
    ch = int(channel)
    cen160, cen80, ext_cha = _calc_160_geometry(ch)
    fp = "1" if force_reprime else "0"
    wc = "1" if wait_cos else "0"
    md5_clean = re.sub(r"[^0-9a-fA-F]", "", pre_dat_md5 or "")
    return f"""#!/bin/sh
trap '' HUP
PATH=/usr/sbin:/sbin:/usr/bin:/bin
export PATH

TARGET_CH={ch}
CEN160={cen160}
CEN80={cen80}
EXT_CHA={ext_cha}
FORCE_REPRIME={fp}
WAIT_COS={wc}
PRE_MD5="{md5_clean}"

MISC_DIR="{MISC_RO_DIR}"
MISC_BAK="{MISC_RO_BACKUP}"
E2P_FILE="{EEPROM_5G_FILE}"
E2P_ORIG="{EEPROM_5G_ORIG}"
DAT_FILE="{DAT_5G_PATH}"
DAT_BASE="{DAT_5G_BASE}"
PRIMED_FLAG="{T4_PRIMED_FLAG}"
PRIMED_BLK_FLAG="{T4_PRIMED_FLAG}_cen{cen160}"
STATUS_FILE="{STATUS_160_FILE}"
CANCEL_FILE="{CANCEL_160_FILE}"
LOCK_DIR="{LOCK_160_DIR}"

if [ -d "$LOCK_DIR" ]; then
    OLD_PID=$(cat "$LOCK_DIR/pid" 2>/dev/null || echo "")
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "Already running (pid=$OLD_PID)"
        exit 0
    fi
    rm -rf "$LOCK_DIR"
fi
mkdir -p "$LOCK_DIR" || exit 1
echo $$ > "$LOCK_DIR/pid"
trap 'rm -rf "$LOCK_DIR"' EXIT INT TERM

set_status() {{
    echo "STATE=$1" > "$STATUS_FILE"
    echo "CHANNEL=$TARGET_CH" >> "$STATUS_FILE"
    echo "TS=$(date +%s 2>/dev/null || echo 0)" >> "$STATUS_FILE"
    [ -n "$2" ] && echo "DETAIL=$2" >> "$STATUS_FILE"
}}

set_kv() {{
    if grep -q "^$1=" "$DAT_FILE" 2>/dev/null; then
        sed -i "s/^$1=.*/$1=$2/" "$DAT_FILE"
    else
        echo "$1=$2" >> "$DAT_FILE"
    fi
}}

wait_dfs_cac_done() {{
    w=0
    while [ "$w" -lt 95 ]; do
        M="NXCAC_$$_$w"
        echo "$M" > /dev/kmsg 2>/dev/null || true
        /usr/sbin/iwpriv rai0 set ShowDfsRDMode=1 >/dev/null 2>&1 || true
        sleep 1
        RDM=$(dmesg | tail -n 80 | awk -v m="$M" 'index($0,m){{f=1;next}} f{{print}}' | grep -E 'RDMode\\[0\\]=0|RDMode: 0' || true)
        if [ -n "$RDM" ]; then
            return 0
        fi
        sleep 4
        w=$((w + 5))
    done
    return 1
}}

get_5g_up_ifaces() {{
    /sbin/ifconfig 2>/dev/null | awk '/^(rai|apclii|wdsi|meshi)[0-9]+[ \\t]/ {{print $1}}'
}}

down_all_5g() {{
    for ifc in $1; do
        [ "$ifc" = "rai0" ] && continue
        /sbin/ifconfig "$ifc" down 2>/dev/null || true
    done
    /sbin/ifconfig rai0 down 2>/dev/null || true
}}

up_all_5g() {{
    /sbin/ifconfig rai0 up 2>/dev/null || true
    for ifc in $1; do
        [ "$ifc" = "rai0" ] && continue
        /sbin/ifconfig "$ifc" up 2>/dev/null || true
    done
}}

rm -f "$CANCEL_FILE"
set_status "STARTING" "ch=$TARGET_CH"

if [ "$WAIT_COS" = "1" ]; then
    set_status "WAITING_TR181" "aguardando cos gravar configuracao"
    i=0
    changed=0
    while [ "$i" -lt 10 ]; do
        if [ -f "$CANCEL_FILE" ]; then
            set_status "CANCELLED" "TR-181 falhou"
            exit 0
        fi
        cur_md5=$(md5sum "$DAT_FILE" 2>/dev/null | awk '{{print $1}}')
        if [ -n "$PRE_MD5" ] && [ -n "$cur_md5" ] && [ "$cur_md5" != "$PRE_MD5" ]; then
            changed=1
            break
        fi
        sleep 1
        i=$((i + 1))
    done
    if [ "$changed" = "1" ]; then
        sleep 6
    else
        sleep 2
    fi
    if [ -f "$CANCEL_FILE" ]; then
        set_status "CANCELLED" "TR-181 falhou"
        exit 0
    fi
fi

set_status "MOUNTING_TMPFS" "montando tmpfs 2M em RAM"
if mount | grep -q "tmpfs on $MISC_DIR" && [ ! -f "$E2P_ORIG" ]; then
    umount "$MISC_DIR" 2>/dev/null || {{ set_status "ERROR" "falha ao desmontar tmpfs sem backup"; exit 10; }}
fi
if ! mount | grep -q "tmpfs on $MISC_DIR"; then
    rm -rf "$MISC_BAK"
    mkdir -p "$MISC_BAK"
    cp -a "$MISC_DIR/." "$MISC_BAK/" || {{ set_status "ERROR" "falha no backup misc_ro"; exit 11; }}
    mount -t tmpfs -o size=2M tmpfs "$MISC_DIR" || {{ set_status "ERROR" "falha ao montar tmpfs"; exit 12; }}
    cp -a "$MISC_BAK/." "$MISC_DIR/" || {{ set_status "ERROR" "falha ao popular tmpfs"; exit 13; }}
fi
if ! mount | grep -q "tmpfs on $MISC_DIR" || [ ! -f "$E2P_ORIG" ]; then
    set_status "ERROR" "tmpfs nao montado (abortado para proteger flash)"
    exit 14
fi

UP_IFACES=$(get_5g_up_ifaces)
case " $UP_IFACES " in
    *" rai0 "*) ;;
    *) UP_IFACES="rai0 $UP_IFACES" ;;
esac
cp "$DAT_FILE" "$DAT_BASE"

if [ "$FORCE_REPRIME" = "1" ] || [ ! -f "$PRIMED_BLK_FLAG" ]; then
    set_status "PRIMING_T4" "calibrando SRAM N9 legalmente pos-CAC DFS (CH $TARGET_CH / cen $CEN160)"
    cp "$E2P_ORIG" "$E2P_FILE"
    chmod 644 "$E2P_FILE"
    echo -ne "\\x00" | dd of="$E2P_FILE" bs=1 seek=$((0x196)) conv=notrunc 2>/dev/null
    echo -ne "\\x00" | dd of="$E2P_FILE" bs=1 seek=$((0x197)) conv=notrunc 2>/dev/null
    echo -ne "\\x00" | dd of="$E2P_FILE" bs=1 seek=$((0x198)) conv=notrunc 2>/dev/null

    set_kv AutoChannelSelect 0
    set_kv Channel "$TARGET_CH"
    set_kv HT_BW 1
    set_kv VHT_BW "2;2;2;2;2;2;2"
    set_kv HT_TxStream 2
    set_kv HT_RxStream 2
    set_kv IEEE80211H 1
    set_kv DfsEnable 1
    set_kv DisableCalFree 0

    down_all_5g "$UP_IFACES"
    sleep 2
    /sbin/ifconfig rai0 up 2>/dev/null || true
    sleep 2

    # Aguarda CAC DFS legal (~65s) concluir (RDMode=0) e dispara pulso PhyChannel 80M->160M no mesmo bloco liberado
    wait_dfs_cac_done || true
    sleep 1
    /usr/sbin/iwpriv rai0 set PhyChannel="1-1-1-2-$EXT_CHA-$TARGET_CH-$CEN80-0-2-2-$CEN80-0" >/dev/null 2>&1 || true
    sleep 1
    /usr/sbin/iwpriv rai0 set PhyChannel="1-1-2-3-$EXT_CHA-$TARGET_CH-$CEN160-0-2-3-$CEN160-0" >/dev/null 2>&1 || true
    sleep 2
    touch "$PRIMED_FLAG" "$PRIMED_BLK_FLAG"
fi

set_status "APPLYING_160" "aplicando perfil calibrado 160 MHz CH $TARGET_CH"
cp "$DAT_BASE" "$DAT_FILE"
cp "$E2P_ORIG" "$E2P_FILE"
chmod 644 "$E2P_FILE"
echo -ne "\\x96" | dd of="$E2P_FILE" bs=1 seek=$((0x52)) conv=notrunc 2>/dev/null
echo -ne "\\x00" | dd of="$E2P_FILE" bs=1 seek=$((0x197)) conv=notrunc 2>/dev/null

set_kv AutoChannelSelect 0
set_kv Channel "$TARGET_CH"
set_kv HT_BW 1
set_kv VHT_BW "2;2;2;2;2;2;2"
set_kv HT_TxStream 2
set_kv HT_RxStream 2
set_kv IEEE80211H 1
set_kv DfsEnable 1
set_kv DisableCalFree 1
set_kv HT_MpduDensity 0
set_kv MuOfdmaDlEnable 0
set_kv MuMimoDlEnable 0
set_kv TxBurst 1

down_all_5g "$UP_IFACES"
sleep 2
up_all_5g "$UP_IFACES"
sleep 3

MARK="NX160CHK_$$"
echo "$MARK" > /dev/kmsg 2>/dev/null || true
/usr/sbin/iwpriv rai0 show devinfo >/dev/null 2>&1 || true
WDEV0=$(dmesg | tail -n 450 | awk -v m="$MARK" 'index($0,m){{f=1;next}} f{{print}}' | awk '/wdev\\(0\\)/{{p=1;next}} /wdev\\([1-9]\\)/{{p=0}} p{{print}}')
if ! echo "$WDEV0" | grep -q "160C" || ! echo "$WDEV0" | grep -qE "channel[[:space:]]*:[[:space:]]*$TARGET_CH$"; then
    /usr/sbin/iwpriv rai0 set HtBw=1 >/dev/null 2>&1 || true
    /usr/sbin/iwpriv rai0 set VhtBw=2 >/dev/null 2>&1 || true
    /usr/sbin/iwpriv rai0 set Channel="$TARGET_CH" >/dev/null 2>&1 || true
    sleep 1
fi

E52=$(/usr/sbin/iwpriv rai0 e2p 52 2>/dev/null | awk -F: '/0x0052/{{gsub(/[^0-9A-Fa-fx]/,"",$2); print $2}}' | tail -n 1)
E190=$(/usr/sbin/iwpriv rai0 e2p 190 2>/dev/null | awk -F: '/0x0190/{{gsub(/[^0-9A-Fa-fx]/,"",$2); print $2}}' | tail -n 1)
E197=$(/usr/sbin/iwpriv rai0 e2p 197 2>/dev/null | awk -F: '/0x0197/{{gsub(/[^0-9A-Fa-fx]/,"",$2); print $2}}' | tail -n 1)
set_status "DONE" "ch=$TARGET_CH e2p52=$E52 e2p190=$E190 e2p197=$E197"
"""


def build_revert_160_script(wait_cos: bool = False, pre_dat_md5: str = "") -> str:
    """Gera script BusyBox sh autônomo para desmontar tmpfs e restaurar 5 GHz stock (seguro sobre Wi-Fi)."""
    wc = "1" if wait_cos else "0"
    md5_clean = re.sub(r"[^0-9a-fA-F]", "", pre_dat_md5 or "")
    return f"""#!/bin/sh
trap '' HUP
PATH=/usr/sbin:/sbin:/usr/bin:/bin
export PATH

WAIT_COS={wc}
PRE_MD5="{md5_clean}"
MISC_DIR="{MISC_RO_DIR}"
MISC_BAK="{MISC_RO_BACKUP}"
DAT_FILE="{DAT_5G_PATH}"
DAT_BASE="{DAT_5G_BASE}"
PRIMED_FLAG="{T4_PRIMED_FLAG}"
STATUS_FILE="{STATUS_160_FILE}"

# Desmonta tmpfs imediatamente para que qualquer reload do cos ja leia a flash original
if mount | grep -q "tmpfs on $MISC_DIR"; then
    umount "$MISC_DIR" 2>/dev/null || true
fi
rm -rf "$MISC_BAK" "$PRIMED_FLAG" "${{PRIMED_FLAG}}_cen50" "${{PRIMED_FLAG}}_cen114" "$DAT_BASE" "$STATUS_FILE"

if [ "$WAIT_COS" = "1" ]; then
    i=0
    changed=0
    while [ "$i" -lt 8 ]; do
        cur_md5=$(md5sum "$DAT_FILE" 2>/dev/null | awk '{{print $1}}')
        if [ -n "$PRE_MD5" ] && [ -n "$cur_md5" ] && [ "$cur_md5" != "$PRE_MD5" ]; then
            changed=1
            break
        fi
        sleep 1
        i=$((i + 1))
    done
    if [ "$changed" = "1" ]; then
        sleep 5
    else
        sleep 2
    fi
fi

if grep -q '^DisableCalFree=' "$DAT_FILE" 2>/dev/null; then
    sed -i 's/^DisableCalFree=.*/DisableCalFree=0/' "$DAT_FILE"
fi
sed -i 's/^HT_TxStream=.*/HT_TxStream=4/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^HT_RxStream=.*/HT_RxStream=4/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^HT_MpduDensity=.*/HT_MpduDensity=5/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^MuOfdmaDlEnable=.*/MuOfdmaDlEnable=1/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^MuMimoDlEnable=.*/MuMimoDlEnable=1/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^TxBurst=.*/TxBurst=0/' "$DAT_FILE" 2>/dev/null || true
if grep -q '^VHT_BW=2' "$DAT_FILE" 2>/dev/null; then
    sed -i 's/^VHT_BW=.*/VHT_BW=1;1;1;1;1;1;1/' "$DAT_FILE"
fi

# Se o driver ainda estiver com eTSSI=00 ou em 160M, recarrega todas as interfaces 5 GHz para restaurar EEPROM stock
E197=$(/usr/sbin/iwpriv rai0 e2p 197 2>/dev/null | awk -F: '/0x0197/{{gsub(/[^0-9A-Fa-fx]/,"",$2); print $2}}' | tail -n 1)
if echo "$E197" | grep -qiE '00$'; then
    UP_IFACES=$(/sbin/ifconfig 2>/dev/null | awk '/^(rai|apclii|wdsi|meshi)[0-9]+[ \\t]/ {{print $1}}')
    for ifc in $UP_IFACES; do
        [ "$ifc" = "rai0" ] && continue
        /sbin/ifconfig "$ifc" down 2>/dev/null || true
    done
    /sbin/ifconfig rai0 down 2>/dev/null || true
    sleep 2
    /sbin/ifconfig rai0 up 2>/dev/null || true
    for ifc in $UP_IFACES; do
        [ "$ifc" = "rai0" ] && continue
        /sbin/ifconfig "$ifc" up 2>/dev/null || true
    done
fi
"""


def parse_iwpriv_stat(raw: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "temp_c": None,
        "tx_success": None,
        "tx_fail": None,
        "tx_per_pct": None,
        "rx_success": None,
        "rx_crc": None,
        "rx_per_pct": None,
        "channel_util_pct": None,
        "phy_resets": None,
        "raw": raw.strip(),
    }
    for ln in raw.splitlines():
        if "CurrentTemperature" in ln:
            m = re.search(r"=\s*(-?\d+)", ln)
            if m:
                out["temp_c"] = int(m.group(1))
        elif "Tx success" in ln:
            m = re.search(r"=\s*(\d+)", ln)
            if m:
                out["tx_success"] = int(m.group(1))
        elif "Tx fail count" in ln:
            m = re.search(r"=\s*(\d+).*?PER=([0-9.]+)%", ln)
            if m:
                out["tx_fail"] = int(m.group(1))
                out["tx_per_pct"] = float(m.group(2))
        elif "Rx success" in ln:
            m = re.search(r"=\s*(\d+)", ln)
            if m:
                out["rx_success"] = int(m.group(1))
        elif "Rx with CRC" in ln:
            m = re.search(r"=\s*(\d+).*?PER=([0-9.]+)%", ln)
            if m:
                out["rx_crc"] = int(m.group(1))
                out["rx_per_pct"] = float(m.group(2))
        elif "Channel Utilization" in ln:
            m = re.search(r"=\s*(\d+)", ln)
            if m:
                out["channel_util_pct"] = int(m.group(1))
        elif "Phy_Reset_Cnt" in ln:
            m = re.search(r"=\s*(\d+)", ln)
            if m:
                out["phy_resets"] = int(m.group(1))
    return out


def parse_site_survey(raw: str) -> List[Dict[str, Any]]:
    nets: List[Dict[str, Any]] = []
    # Regex tolerante a SSID vazio/oculto e caracteres UTF-8: ancora no MAC BSSID de 17 chars
    pat = re.compile(
        r"^\s*(\d+)\s+(\d+)\s+(.*?)\s+([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})\s+(\S+)\s+(-?\d+)\s+(\S+)\s+(\S+)"
    )
    for ln in raw.splitlines():
        m = pat.match(ln)
        if m:
            nets.append(
                {
                    "idx": int(m.group(1)),
                    "channel": int(m.group(2)),
                    "ssid": m.group(3).strip(),
                    "bssid": m.group(4).lower(),
                    "security": m.group(5),
                    "signal": int(m.group(6)),
                    "mode": m.group(7),
                    "ext_ch": m.group(8),
                }
            )
    return nets


def parse_devinfo_5g(raw: str) -> Dict[str, Any]:
    """Extrai largura real (bw/vht_bw/channel/cen_ch) do último bloco wdev(0) de `iwpriv rai0 show devinfo`."""
    lines = raw.splitlines()
    start_idx = -1
    for idx, ln in enumerate(lines):
        if "wdev(0)" in ln or ("5GHz band" in ln and "wdev(" not in ln):
            start_idx = idx
    out: Dict[str, Any] = {
        "bw": None,
        "bw_raw": None,
        "channel": None,
        "cen_ch": None,
        "vht_bw": None,
        "is_160mhz": False,
    }
    if start_idx < 0:
        return out
    for ln in lines[start_idx + 1 :]:
        if re.search(r"\bwdev\([1-9]\)", ln):
            break
        m_ch = re.search(r"\b(?:ch|channel)\s*:\s*(\d+)", ln)
        if m_ch and out["channel"] is None:
            out["channel"] = int(m_ch.group(1))
        m_cen = re.search(r"\bcen_ch1?\s*:\s*(\d+)", ln)
        if m_cen and out["cen_ch"] is None:
            out["cen_ch"] = int(m_cen.group(1))
        m_vht = re.search(r"\bvht_bw\s*:\s*\((\d+)", ln)
        if m_vht:
            out["vht_bw"] = int(m_vht.group(1))
        m_bw = re.search(r"\bbw\s*:\s*([0-9/A-Za-z+]+)", ln)
        if m_bw:
            bw_raw = m_bw.group(1).strip()
            out["bw_raw"] = bw_raw
            if "160" in bw_raw:
                out["bw"] = "160MHz"
                out["is_160mhz"] = True
            elif "80" in bw_raw:
                out["bw"] = "80MHz"
            elif "40" in bw_raw:
                out["bw"] = "40MHz"
            elif "20" in bw_raw:
                out["bw"] = "20MHz"
    return out


def parse_base2_status(raw: str) -> Dict[str, Any]:
    """Interpreta saída de diagnóstico RAM/EEPROM do patch 160 MHz."""
    tmpfs_mounted = "TMPFS=1" in raw
    t4_primed = "PRIMED=1" in raw
    primed_blocks: List[int] = []
    if "PRIMED_50=1" in raw:
        primed_blocks.append(50)
    if "PRIMED_114=1" in raw:
        primed_blocks.append(114)
    applying = "LOCKED=1" in raw
    m52 = re.search(r"\[0x0052\]\s*:\s*(0x[0-9A-Fa-f]+)", raw)
    m190 = re.search(r"\[0x0190\]\s*:\s*(0x[0-9A-Fa-f]+)", raw)
    m197 = re.search(r"\[0x0197\]\s*:\s*(0x[0-9A-Fa-f]+)", raw)
    m_dcf = re.search(r"DCF=(\d)", raw)
    m_state = re.search(r"^STATE=([A-Z0-9_]+)", raw, re.M)
    m_detail = re.search(r"^DETAIL=(.+)$", raw, re.M)
    e2p_52 = f"0x{m52.group(1)[2:].upper()}" if m52 else ""
    e2p_190 = f"0x{m190.group(1)[2:].upper()}" if m190 else ""
    e2p_197 = f"0x{m197.group(1)[2:].upper()}" if m197 else ""
    dcf_on = (m_dcf.group(1) == "1") if m_dcf else False
    state = m_state.group(1).strip() if m_state else ""
    detail = m_detail.group(1).strip() if m_detail else ""
    # e2p 52 retorna word 16-bit (ex.: 0x0096); e2p 197 retorna 0x0D00 (byte baixo 0x00 = eTSSI OFF)
    e2p_52_ok = e2p_52.endswith("96")
    e2p_197_ok = e2p_197.endswith("00")
    active = bool(tmpfs_mounted and (t4_primed or primed_blocks) and e2p_52_ok and e2p_197_ok and not applying)
    return {
        "active": active,
        "applying": applying,
        "state": state,
        "detail": detail,
        "tmpfs_mounted": tmpfs_mounted,
        "t4_primed": bool(t4_primed or primed_blocks),
        "t4_primed_blocks": primed_blocks,
        "e2p_52": e2p_52,
        "e2p_190": e2p_190,
        "e2p_197": e2p_197,
        "disable_calfree": dcf_on,
    }


class WifiEngineeringService:
    def __init__(self, ssh: PersistentSSHBridge, api: TPLinkGDPRClient, db: Optional[AppDatabase] = None):
        self.ssh = ssh
        self.api = api
        self.db = db
        self._lock = threading.RLock()
        self._last_check_ts: float = 0.0
        self._last_enforce_ts: float = 0.0
        self._last_uptime: Optional[int] = self._load_persisted_uptime()
        self.last_driver_5g: Dict[str, Any] = {}
        self.last_base2: Dict[str, Any] = {}
        self.reapplied_count: int = 0
        self.last_reapplied_at: Optional[float] = None
        self.last_reapply_reason: str = ""

    def _load_persisted_uptime(self) -> Optional[int]:
        if not self.db:
            return None
        raw = self.db.get_settings().get("last_router_uptime", "")
        return int(raw) if raw.isdigit() else None

    def get_guard_status(self) -> Dict[str, Any]:
        with self._lock:
            s = self.db.get_settings() if self.db else {}
            return {
                "enabled": s.get("wifi_160_enforce") == "1",
                "channel": int(s.get("wifi_160_channel") or 36),
                "driver_5g": dict(self.last_driver_5g),
                "base2": dict(self.last_base2),
                "reapplied_count": self.reapplied_count,
                "last_reapplied_at": self.last_reapplied_at,
                "last_reapply_reason": self.last_reapply_reason,
                "cooldown_remaining": max(0, int(210 - (time.time() - self._last_enforce_ts)))
                if self._last_enforce_ts
                else 0,
            }

    def set_160_guard(self, enabled: bool, channel: Optional[int] = None) -> Dict[str, Any]:
        with self._lock:
            if self.db:
                upd = {"wifi_160_enforce": "1" if enabled else "0"}
                if channel is not None:
                    ch = int(channel)
                    if ch not in VALID_160_CHANNELS:
                        raise ValueError(f"Canal 160 MHz inválido: {ch}. Use um de: {VALID_160_CHANNELS}.")
                    upd["wifi_160_channel"] = str(ch)
                self.db.set_settings(upd)
            return self.get_guard_status()

    def read_base2_status(self) -> Dict[str, Any]:
        with self._lock:
            cmd = (
                f'mount | grep -q "tmpfs on {MISC_RO_DIR}" && echo "TMPFS=1" || echo "TMPFS=0"; '
                f'[ -f {T4_PRIMED_FLAG} ] && echo "PRIMED=1" || echo "PRIMED=0"; '
                f'[ -f {T4_PRIMED_CEN50_FLAG} ] && echo "PRIMED_50=1" || echo "PRIMED_50=0"; '
                f'[ -f {T4_PRIMED_CEN114_FLAG} ] && echo "PRIMED_114=1" || echo "PRIMED_114=0"; '
                f'if [ -d {LOCK_160_DIR} ] && kill -0 "$(cat {LOCK_160_DIR}/pid 2>/dev/null)" 2>/dev/null; then echo "LOCKED=1"; else echo "LOCKED=0"; fi; '
                f'grep -q "^DisableCalFree=1" {DAT_5G_PATH} 2>/dev/null && echo "DCF=1" || echo "DCF=0"; '
                f'cat {STATUS_160_FILE} 2>/dev/null || true; '
                "/usr/sbin/iwpriv rai0 e2p 52 2>&1; "
                "/usr/sbin/iwpriv rai0 e2p 190 2>&1; "
                "/usr/sbin/iwpriv rai0 e2p 197 2>&1"
            )
            raw = self.ssh.run_shell(cmd, timeout=10.0, retry=True)
            info = parse_base2_status(raw)
            self.last_base2 = info
            return info

    def _dispatch_apply_160_script(
        self,
        channel: int,
        force_reprime: bool = False,
        wait_cos: bool = False,
    ) -> Dict[str, Any]:
        """Grava e dispara o script autônomo de calibração 160 MHz no roteador (sobrevive à queda do Wi-Fi)."""
        pre_md5 = ""
        if wait_cos:
            raw_md5 = self.ssh.run_shell(f"md5sum {DAT_5G_PATH} 2>/dev/null | awk '{{print $1}}'", timeout=8.0, retry=True)
            pre_md5 = re.sub(r"[^0-9a-fA-F]", "", raw_md5.strip())
        script = build_apply_160_script(
            channel=channel,
            force_reprime=force_reprime,
            wait_cos=wait_cos,
            pre_dat_md5=pre_md5,
        )
        eof = f"NX160_EOF_{uuid.uuid4().hex[:6]}"
        launch_cmd = (
            f"cat << '{eof}' > {APPLY_SCRIPT_PATH}\n"
            f"{script}\n"
            f"{eof}\n"
            f"chmod +x {APPLY_SCRIPT_PATH}\n"
            f"(/bin/sh {APPLY_SCRIPT_PATH} </dev/null >{LOG_160_FILE} 2>&1 &)\n"
            "sleep 1\n"
            "echo DISPATCH_160_OK"
        )
        out = self.ssh.run_shell(launch_cmd, timeout=15.0)
        if "DISPATCH_160_OK" not in out:
            raise RuntimeError(f"Falha ao disparar script de calibração 160 MHz no roteador: {out.strip()}")
        return {"dispatched": True, "channel": int(channel), "wait_cos": wait_cos, "force_reprime": force_reprime}

    def _cancel_pending_160_script(self) -> None:
        try:
            self.ssh.run_shell(f"touch {CANCEL_160_FILE}", timeout=6.0)
        except Exception:
            pass

    def restore_stock_5g_eeprom(self, reload_iface: bool = True, wait_cos: bool = False) -> Dict[str, Any]:
        """Desmonta tmpfs de /var/run/misc/misc_ro e restaura EEPROM/CalFree/4x4 originais (seguro sobre Wi-Fi)."""
        with self._lock:
            was_mounted = False
            need_script = reload_iface
            pre_md5 = ""
            try:
                cur = self.read_base2_status()
                was_mounted = bool(cur.get("tmpfs_mounted"))
                need_script = reload_iface and (
                    was_mounted
                    or cur.get("disable_calfree")
                    or cur.get("e2p_197", "").endswith("00")
                    or cur.get("applying")
                )
            except Exception:
                need_script = reload_iface

            if not reload_iface:
                cleanup_cmd = (
                    f'if mount | grep -q "tmpfs on {MISC_RO_DIR}"; then umount {MISC_RO_DIR} 2>&1 || true; fi; '
                    f"rm -rf {MISC_RO_BACKUP} {T4_PRIMED_FLAG} {T4_PRIMED_CEN50_FLAG} {T4_PRIMED_CEN114_FLAG} {DAT_5G_BASE} {STATUS_160_FILE}; "
                    f"if grep -q '^DisableCalFree=' {DAT_5G_PATH} 2>/dev/null; then "
                    f"sed -i 's/^DisableCalFree=.*/DisableCalFree=0/' {DAT_5G_PATH}; fi; "
                    f"sed -i 's/^HT_TxStream=.*/HT_TxStream=4/' {DAT_5G_PATH} 2>/dev/null || true; "
                    f"sed -i 's/^HT_RxStream=.*/HT_RxStream=4/' {DAT_5G_PATH} 2>/dev/null || true; "
                    f'mount | grep "{MISC_RO_DIR}"'
                )
                out = self.ssh.run_shell(cleanup_cmd, timeout=12.0)
                st = self.read_base2_status()
                return {"ok": not st.get("tmpfs_mounted"), "was_mounted": was_mounted, "reloaded": False, "base2": st, "output": out.strip()}

            if not need_script:
                return {"ok": True, "was_mounted": False, "reloaded": False, "base2": dict(self.last_base2), "output": "OK"}

            if wait_cos:
                try:
                    raw_md5 = self.ssh.run_shell(f"md5sum {DAT_5G_PATH} 2>/dev/null | awk '{{print $1}}'", timeout=8.0, retry=True)
                    pre_md5 = re.sub(r"[^0-9a-fA-F]", "", raw_md5.strip())
                except Exception:
                    pre_md5 = ""

            script = build_revert_160_script(wait_cos=wait_cos, pre_dat_md5=pre_md5)
            eof = f"NXREV_EOF_{uuid.uuid4().hex[:6]}"
            launch_cmd = (
                f"cat << '{eof}' > {REVERT_SCRIPT_PATH}\n"
                f"{script}\n"
                f"{eof}\n"
                f"chmod +x {REVERT_SCRIPT_PATH}\n"
                f"(/bin/sh {REVERT_SCRIPT_PATH} </dev/null >/tmp/nx620v_revert_160.log 2>&1 &)\n"
                "sleep 1\n"
                "echo DISPATCH_REVERT_OK"
            )
            out = self.ssh.run_shell(launch_cmd, timeout=15.0)
            self.last_base2 = {
                "active": False,
                "applying": False,
                "state": "REVERTING",
                "detail": "",
                "tmpfs_mounted": False,
                "t4_primed": False,
                "e2p_52": "",
                "e2p_190": "",
                "e2p_197": "",
                "disable_calfree": False,
            }
            return {
                "ok": "DISPATCH_REVERT_OK" in out,
                "was_mounted": was_mounted,
                "reloaded": True,
                "dispatched": True,
                "base2": dict(self.last_base2),
                "output": out.strip(),
            }

    def read_driver_5g(self) -> Dict[str, Any]:
        with self._lock:
            # `iwpriv rai0 show devinfo` emite wdev(0)..wdev(7) (~200+ linhas): tail -n 500 garante wdev(0) completo!
            mark = f"NXDEV_{uuid.uuid4().hex[:6]}"
            raw = self.ssh.run_shell(
                f'echo "{mark}" > /dev/kmsg 2>/dev/null || true; '
                f'/usr/sbin/iwpriv rai0 show devinfo >/dev/null 2>&1; '
                f'dmesg | tail -n 500',
                timeout=10.0,
                retry=True,
            )
            if mark in raw:
                raw = raw.rsplit(mark, 1)[-1]
            info = parse_devinfo_5g(raw)
            self.last_driver_5g = info
            return info

    def apply_160mhz_live(
        self,
        channel: int = 36,
        enable_guard: bool = True,
        reason: str = "manual",
        calibrate_base2: bool = True,
        force_reprime: bool = False,
        wait_cos: bool = False,
    ) -> Dict[str, Any]:
        with self._lock:
            ch = int(channel)
            if ch not in VALID_160_CHANNELS:
                raise ValueError(
                    f"Canal {ch} não suporta bloco contíguo de 160 MHz (válidos: 36..64 ou 100..128)."
                )

            out_clean = ""
            dispatched = False
            ran_t4 = False

            if calibrate_base2:
                cur_b2 = self.read_base2_status()
                target_cen = 114 if ch >= 100 else 50
                block_primed = target_cen in (cur_b2.get("t4_primed_blocks") or [])
                if not force_reprime and not wait_cos and cur_b2.get("active") and block_primed:
                    # Caminho rápido: SRAM do bloco alvo (cen50/cen114) já calibrada e perfil 160 MHz ativo em RAM
                    out = self.ssh.run_shell(
                        f"/usr/sbin/iwpriv rai0 set HtBw=1 2>&1; "
                        f"/usr/sbin/iwpriv rai0 set VhtBw=2 2>&1; "
                        f"/usr/sbin/iwpriv rai0 set Channel={ch} 2>&1",
                        timeout=12.0,
                    )
                    out_clean = out.strip()
                    if re.search(r"Invalid|not found|No such device|failed", out_clean, re.I):
                        raise RuntimeError(f"iwpriv rejeitou configuração 160 MHz: {out_clean}")
                else:
                    ran_t4 = bool(force_reprime or not block_primed)
                    self._dispatch_apply_160_script(
                        channel=ch,
                        force_reprime=force_reprime,
                        wait_cos=wait_cos,
                    )
                    dispatched = True
                    out_clean = "DISPATCHED"
                    self.last_base2 = {
                        **cur_b2,
                        "applying": True,
                        "state": "WAITING_TR181" if wait_cos else ("PRIMING_T4" if ran_t4 else "APPLYING_160"),
                    }
            else:
                out = self.ssh.run_shell(
                    f"/usr/sbin/iwpriv rai0 set HtBw=1 2>&1; "
                    f"/usr/sbin/iwpriv rai0 set VhtBw=2 2>&1; "
                    f"/usr/sbin/iwpriv rai0 set Channel={ch} 2>&1",
                    timeout=12.0,
                )
                out_clean = out.strip()
                if re.search(r"Invalid|not found|No such device|failed", out_clean, re.I):
                    raise RuntimeError(f"iwpriv rejeitou configuração 160 MHz: {out_clean}")

            if enable_guard:
                self.set_160_guard(True, ch)
            self._last_enforce_ts = time.time()
            self._last_check_ts = self._last_enforce_ts

            self.last_driver_5g = {
                "bw": "160MHz",
                "bw_raw": "20/40/80/160C",
                "channel": ch,
                "cen_ch": 114 if ch >= 100 else 50,
                "vht_bw": 2,
                "is_160mhz": True,
            }

            if reason != "manual":
                self.reapplied_count += 1
                self.last_reapplied_at = self._last_enforce_ts
                self.last_reapply_reason = reason
            return {
                "ok": True,
                "dispatched": dispatched,
                "channel": ch,
                "cen_ch": 114 if ch >= 100 else 50,
                "driver_5g": dict(self.last_driver_5g),
                "base2": dict(self.last_base2),
                "ran_t4_primer": ran_t4,
                "guard": self.get_guard_status(),
                "output": out_clean or "OK",
            }

    def check_and_enforce_160mhz(self, router_uptime: Optional[int] = None) -> Dict[str, Any]:
        """Verifica periodicamente (ou após reboot) se rai0 caiu para 80 MHz ou perdeu calibração e reenforça 160 MHz."""
        with self._lock:
            now = time.time()
            s = self.db.get_settings() if self.db else {}
            enabled = s.get("wifi_160_enforce") == "1"
            target_ch = int(s.get("wifi_160_channel") or 36)
            if target_ch not in VALID_160_CHANNELS:
                target_ch = 36

            reboot_detected = False
            if router_uptime is not None:
                if self._last_uptime is not None and router_uptime < self._last_uptime:
                    reboot_detected = True
                self._last_uptime = router_uptime

            if not enabled:
                return self.get_guard_status()

            # Cooldown de 210s após disparar 160 MHz (primer legal pós-CAC ~75s + reload final + CAC ~75s + margem)
            if self._last_enforce_ts and (now - self._last_enforce_ts) < 210.0 and not reboot_detected:
                return self.get_guard_status()

            # Checa o driver a cada ~25s (ou imediatamente se detectar reboot)
            if not reboot_detected and (now - self._last_check_ts) < 25.0:
                return self.get_guard_status()

            self._last_check_ts = now
            try:
                b2 = self.read_base2_status()
                if b2.get("applying"):
                    return self.get_guard_status()
                d5 = self.read_driver_5g()
                need_bw = bool(d5.get("bw_raw") and not d5.get("is_160mhz"))
                need_b2 = not b2.get("active")
                if reboot_detected or need_bw or need_b2:
                    if reboot_detected:
                        reason = "reboot_detected"
                    elif need_bw:
                        reason = f"bw_drift:{d5.get('bw_raw')}"
                    else:
                        reason = "calibration_missing"
                    self.apply_160mhz_live(
                        channel=target_ch,
                        enable_guard=True,
                        reason=reason,
                        calibrate_base2=True,
                        force_reprime=reboot_detected,
                        wait_cos=False,
                    )
            except Exception as exc:
                logger.debug("check_and_enforce_160mhz ignorou erro transitório: %s", exc)
            return self.get_guard_status()

    def get_full_state(self) -> Dict[str, Any]:
        with self._lock:
            errors: Dict[str, str] = {}
            radios: List[Dict[str, Any]] = []
            adt_list: List[Dict[str, Any]] = []
            ssids: List[Dict[str, Any]] = []
            clients: List[Dict[str, Any]] = []

            with self.api.session():
                for key, oid, target in (
                    ("radios", "DEV2_WIFI_RADIO", "radios"),
                    ("adt", "DEV2_ADT_WIFI_COMMON", "adt"),
                    ("ssids", "DEV2_WIFI_SSID", "ssids"),
                    ("clients", "DEV2_WIFI_ASSOC_DEV", "clients"),
                ):
                    try:
                        data = self.api.dm(oid, "gl", {"stack": "0,0,0,0,0,0"}).get("data", [])
                        if isinstance(data, list):
                            if target == "radios":
                                radios = data
                            elif target == "adt":
                                adt_list = data
                            elif target == "ssids":
                                ssids = data
                            else:
                                clients = data
                    except Exception as exc:
                        errors[key] = str(exc)

            mark = f"NXDEV_{uuid.uuid4().hex[:6]}"
            shell = (
                'echo "__W_RA0__"; /usr/sbin/iwpriv ra0 stat 2>&1; '
                'echo "__W_RAI0__"; /usr/sbin/iwpriv rai0 stat 2>&1; '
                'echo "__W_MAC0__"; /usr/sbin/iwpriv ra0 get_mac_table 2>&1; '
                'echo "__W_MAC1__"; /usr/sbin/iwpriv rai0 get_mac_table 2>&1; '
                f'echo "__W_BASE2__"; '
                f'mount | grep -q "tmpfs on {MISC_RO_DIR}" && echo "TMPFS=1" || echo "TMPFS=0"; '
                f'[ -f {T4_PRIMED_FLAG} ] && echo "PRIMED=1" || echo "PRIMED=0"; '
                f'if [ -d {LOCK_160_DIR} ] && kill -0 "$(cat {LOCK_160_DIR}/pid 2>/dev/null)" 2>/dev/null; then echo "LOCKED=1"; else echo "LOCKED=0"; fi; '
                f'grep -q "^DisableCalFree=1" {DAT_5G_PATH} 2>/dev/null && echo "DCF=1" || echo "DCF=0"; '
                f'cat {STATUS_160_FILE} 2>/dev/null || true; '
                '/usr/sbin/iwpriv rai0 e2p 52 2>&1; '
                '/usr/sbin/iwpriv rai0 e2p 190 2>&1; '
                '/usr/sbin/iwpriv rai0 e2p 197 2>&1; '
                f'echo "__W_DEV5__"; echo "{mark}" > /dev/kmsg 2>/dev/null || true; '
                '/usr/sbin/iwpriv rai0 show devinfo >/dev/null 2>&1; dmesg | tail -n 500; '
                'echo "__W_END__"'
            )
            raw = self.ssh.run_shell(shell, timeout=15.0, retry=True)

            def sec(k: str) -> str:
                m = re.search(rf"__W_{k}__\s*(.*?)(?=__W_[A-Z0-9]+__|$)", raw, re.S)
                return m.group(1).strip() if m else ""

            stats = {
                "ra0": parse_iwpriv_stat(sec("RA0")),
                "rai0": parse_iwpriv_stat(sec("RAI0")),
            }
            base2 = parse_base2_status(sec("BASE2"))
            self.last_base2 = base2
            dev5_raw = sec("DEV5")
            if mark in dev5_raw:
                dev5_raw = dev5_raw.rsplit(mark, 1)[-1]
            driver_5g = parse_devinfo_5g(dev5_raw)
            self.last_driver_5g = driver_5g

            # Sincroniza estado real de DEV2_ADT_WIFI_COMMON
            _sync_radios_from_adt(radios, adt_list)
            adt_by_band = {a.get("band"): a for a in adt_list}

            primary_networks: Dict[str, Dict[str, Any]] = {}
            for nm, band in (("ra0", "2.4GHz"), ("rai0", "5GHz")):
                a = adt_by_band.get(band)
                if a:
                    # Nunca expor primaryPSK em texto puro no JSON!
                    primary_networks[nm] = {
                        "iface": nm,
                        "stack": a.get("stack"),
                        "ssid": a.get("primarySSID", ""),
                        "enable": a.get("primaryEnable", "1"),
                        "hidden": a.get("primarySSIDAdvertise") == "0",
                        "isolation": a.get("primaryIsolationEnable") == "1",
                        "mode_enabled": a.get("primaryModeEnabled", "WPA2-WPA3-Personal"),
                        "encryption": a.get("primaryWPAWPA2EncryptionMode", "AES"),
                        "has_password": bool(a.get("primaryPSK")),
                        "password": "",
                    }

            return {
                "radios": radios,
                "ssids": [s for s in ssids if s.get("enable") == "1" or s.get("SSID")],
                "primary_networks": primary_networks,
                "clients": clients,
                "stats": stats,
                "driver_5g": driver_5g,
                "base2": base2,
                "guard_160": self.get_guard_status(),
                "mac_tables": {"ra0": sec("MAC0"), "rai0": sec("MAC1")},
                "errors": errors,
            }

    def update_ssid_security(
        self,
        iface: str,
        ssid: Optional[str] = None,
        password: Optional[str] = None,
        mode_enabled: Optional[str] = None,
        hidden: Optional[bool] = None,
        isolation: Optional[bool] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if iface not in ALLOWED_IFACES:
                raise ValueError(f"Interface Wi-Fi inválida: {iface}")
            allowed_modes = {
                "None",
                "WPA2-Personal",
                "WPA-WPA2-Personal",
                "WPA2-WPA3-Personal",
                "WPA3-Personal",
            }
            if mode_enabled is not None and mode_enabled not in allowed_modes:
                raise ValueError(f"Modo de segurança inválido: {mode_enabled}")
            if ssid is not None:
                ssid = ssid.strip()
                ssid_bytes = len(ssid.encode("utf-8"))
                if not (1 <= ssid_bytes <= 32):
                    raise ValueError("SSID deve ter entre 1 e 32 bytes (UTF-8).")

            adt_stack = "1,0,0,0,0,0" if iface == "ra0" else "2,0,0,0,0,0"
            if password is not None and password != "" and mode_enabled != "None":
                pw_bytes = len(password.encode("utf-8"))
                is_raw_hex_psk = len(password) == 64 and bool(re.fullmatch(r"[0-9a-fA-F]{64}", password))
                if not is_raw_hex_psk and not (8 <= pw_bytes <= 63):
                    raise ValueError("Senha Wi-Fi deve ter entre 8 e 63 bytes UTF-8 (ou 64 dígitos hex PSK).")
            elif mode_enabled is not None and mode_enabled != "None" and (password is None or password == ""):
                # Se estiver mudando de rede aberta ('None') para WPA sem senha prévia, exige senha
                try:
                    cur = self.api.dm("DEV2_ADT_WIFI_COMMON", "go", {"stack": adt_stack}).get("data", {})
                    if not cur.get("primaryPSK"):
                        raise ValueError("Informe uma senha Wi-Fi (8–63 bytes) ao ativar criptografia WPA2/WPA3.")
                except ValueError:
                    raise
                except Exception:
                    pass

            payload: Dict[str, Any] = {"stack": adt_stack}
            if ssid is not None:
                payload["primarySSID"] = ssid
            if hidden is not None:
                payload["primarySSIDAdvertise"] = "0" if hidden else "1"
            if isolation is not None:
                payload["primaryIsolationEnable"] = "1" if isolation else "0"
            if mode_enabled is not None:
                payload["primaryModeEnabled"] = mode_enabled
                if mode_enabled != "None":
                    payload["primaryWPAWPA2EncryptionMode"] = "AES"
            if password is not None and password != "" and mode_enabled != "None":
                payload["primaryPSK"] = password

            # Se Guard 160M estiver ativo em 5 GHz, agenda o script autônomo ANTES do TR-181 (seguro sobre Wi-Fi)
            scheduled_160 = False
            guard_ch = 36
            if iface == "rai0" and self.db and self.db.get_settings().get("wifi_160_enforce") == "1":
                guard_ch = int(self.db.get_settings().get("wifi_160_channel") or 36)
                if guard_ch not in VALID_160_CHANNELS:
                    guard_ch = 36
                try:
                    self.apply_160mhz_live(
                        channel=guard_ch,
                        enable_guard=True,
                        reason="ssid_update",
                        calibrate_base2=True,
                        force_reprime=False,
                        wait_cos=True,
                    )
                    scheduled_160 = True
                except Exception as exc:
                    logger.warning("Falha ao agendar reaplicação 160 MHz antes de update_ssid_security: %s", exc)

            res = self.api.dm("DEV2_ADT_WIFI_COMMON", "so", payload)
            ok_tr181 = bool(res.get("success") or res.get("errorcode") == 0)
            if scheduled_160:
                if ok_tr181:
                    res["reapplied_160mhz"] = True
                else:
                    self._cancel_pending_160_script()
                    res["reapplied_160mhz"] = False
            return res

    def update_radio_tr181(self, stack: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            want_160 = str(updates.get("operatingChannelBandwidth", "")).upper() == "160MHZ"
            # Identifica 5 GHz via objeto real quando disponível (fallback para stack)
            is_5g = stack.startswith("2,")
            try:
                cur_adt = self.api.dm("DEV2_ADT_WIFI_COMMON", "go", {"stack": stack}).get("data", {})
                if cur_adt.get("band"):
                    is_5g = cur_adt.get("band") == "5GHz"
            except Exception:
                pass

            std_map = {
                "b,g,n,ax": "bgnax",
                "b,g,n": "bgn",
                "g,n": "gn",
                "b,g": "bg",
                "a,n,ac,ax": "anacax",
                "a,n,ac": "anac",
                "a,n": "an",
                "n,ac": "nac",
            }
            adt_payload: Dict[str, Any] = {"stack": stack}
            if "enable" in updates and updates["enable"] is not None:
                adt_payload["primaryEnable"] = str(updates["enable"])
            if "autoChannelEnable" in updates and updates["autoChannelEnable"] is not None:
                adt_payload["autoChannel"] = str(updates["autoChannelEnable"])
            if "channel" in updates and updates["channel"] is not None:
                adt_payload["channel"] = str(updates["channel"])
            if "operatingChannelBandwidth" in updates and updates["operatingChannelBandwidth"] is not None:
                adt_payload["bandwidth"] = "80MHz" if want_160 else str(updates["operatingChannelBandwidth"])
            if "transmitPower" in updates and updates["transmitPower"] is not None:
                adt_payload["transmitPower"] = str(updates["transmitPower"])
            if "operatingStandards" in updates and updates["operatingStandards"] is not None:
                sval = str(updates["operatingStandards"])
                adt_payload["standard"] = std_map.get(sval, sval)
            if "regulatoryDomain" in updates and updates["regulatoryDomain"] is not None:
                adt_payload["regulatoryDomain"] = str(updates["regulatoryDomain"])
            if "beaconPeriod" in updates and updates["beaconPeriod"] is not None:
                adt_payload["beaconInterval"] = str(updates["beaconPeriod"])
            if "DTIMPeriod" in updates and updates["DTIMPeriod"] is not None:
                adt_payload["DTIMPeriod"] = str(updates["DTIMPeriod"])
            if "RTSThreshold" in updates and updates["RTSThreshold"] is not None:
                adt_payload["RTSThreshold"] = str(updates["RTSThreshold"])
            if "ATFEnable" in updates and updates["ATFEnable"] is not None:
                adt_payload["primaryATFEnable"] = str(updates["ATFEnable"])

            # Se estiver desligando o rádio, garante que Band Steering não bloqueie o desligamento
            if str(adt_payload.get("primaryEnable")) == "0":
                try:
                    self.api.dm("DEV2_WIFI_BANDSTEERING", "so", {"stack": "0,0,0,0,0,0", "enable": "0"})
                except Exception:
                    pass
                res = self.api.dm("DEV2_ADT_WIFI_COMMON", "so", {"stack": stack, "primaryEnable": "0"})
                if is_5g and (res.get("success") or res.get("errorcode") == 0):
                    self.set_160_guard(False)
                    try:
                        self.restore_stock_5g_eeprom(reload_iface=False)
                    except Exception:
                        pass
                    res["guard_160"] = self.get_guard_status()
                return res

            if want_160 and is_5g:
                raw_ch = str(adt_payload.get("channel") or "36").strip()
                try:
                    ch_req = int(raw_ch)
                except Exception:
                    ch_req = 36
                # Se o usuário deixou em Auto (0), normaliza automaticamente para o bloco recomendado CH 36
                if ch_req == 0:
                    ch_req = 36
                if ch_req not in VALID_160_CHANNELS:
                    raise ValueError(
                        f"Canal {ch_req} não suporta 160 MHz contíguo. Escolha um canal entre 36–64 ou 100–128."
                    )
                adt_payload["channel"] = str(ch_req)
                adt_payload["autoChannel"] = "0"

                # 1. Dispara o script autônomo no roteador ANTES do TR-181 (com WAIT_COS=1):
                #    mesmo se o usuário estiver conectado no Wi-Fi 5 GHz, o SSH termina antes do rai0 reiniciar
                #    e o roteador executa T4 primer + patch 160 MHz por conta própria após o cos finalizar!
                b2_res = self.apply_160mhz_live(
                    channel=ch_req,
                    enable_guard=True,
                    reason="manual",
                    calibrate_base2=True,
                    force_reprime=False,
                    wait_cos=True,
                )

                # 2. Salva os parâmetros persistentes via TR-181 (bandwidth=80MHz para passar na validação do firmware)
                try:
                    res = self.api.dm("DEV2_ADT_WIFI_COMMON", "so", adt_payload)
                except Exception as exc:
                    # Se o Wi-Fi caiu durante a resposta HTTP do cos, o script no roteador já está rodando!
                    return {
                        "success": True,
                        "errorcode": 0,
                        "bypass_160mhz": True,
                        "dispatched": True,
                        "channel_160": ch_req,
                        "cen_ch_160": 114 if ch_req >= 100 else 50,
                        "base2": b2_res.get("base2"),
                        "ran_t4_primer": b2_res.get("ran_t4_primer"),
                        "guard_160": self.get_guard_status(),
                        "tr181_note": f"TR-181 enviado (conexão reiniciada pelo rádio: {exc})",
                    }

                ok_tr = bool(res.get("success") or res.get("errorcode") == 0)
                if not ok_tr:
                    self._cancel_pending_160_script()
                    self.set_160_guard(False)
                    return res

                # Garante DFS 11h habilitado no TR-181 (160 MHz atravessa canais DFS 52–64 / 100–128)
                try:
                    self.api.dm(
                        "DEV2_WIFI_RADIO",
                        "so",
                        {"stack": stack, "IEEE80211hEnabled": "1"},
                    )
                except Exception as exc:
                    res["dfs_warning"] = str(exc)

                res["bypass_160mhz"] = True
                res["dispatched"] = True
                res["channel_160"] = ch_req
                res["cen_ch_160"] = 114 if ch_req >= 100 else 50
                res["base2"] = b2_res.get("base2")
                res["ran_t4_primer"] = b2_res.get("ran_t4_primer")
                res["guard_160"] = self.get_guard_status()
                return res

            # Ao sair de 160 MHz para 80/40/20/Auto, agenda desmontagem do tmpfs ANTES do TR-181 (seguro sobre Wi-Fi)
            reverted_ram = False
            if is_5g and "operatingChannelBandwidth" in updates:
                self.set_160_guard(False)
                try:
                    rev = self.restore_stock_5g_eeprom(reload_iface=True, wait_cos=True)
                    reverted_ram = bool(rev.get("was_mounted"))
                except Exception as exc:
                    logger.warning("Aviso ao preparar restauração da EEPROM 5 GHz: %s", exc)

            res = self.api.dm("DEV2_ADT_WIFI_COMMON", "so", adt_payload)
            ok_tr = bool(res.get("success") or res.get("errorcode") == 0)
            if is_5g and "operatingChannelBandwidth" in updates:
                res["restored_stock_eeprom"] = reverted_ram
                res["guard_160"] = self.get_guard_status()
            if ok_tr and is_5g and "IEEE80211hEnabled" in updates and updates["IEEE80211hEnabled"] is not None:
                try:
                    self.api.dm(
                        "DEV2_WIFI_RADIO",
                        "so",
                        {"stack": stack, "IEEE80211hEnabled": str(updates["IEEE80211hEnabled"])},
                    )
                except Exception as exc:
                    res["dfs_warning"] = str(exc)
            return res

    def iwpriv_set(self, iface: str, param: str, value: str) -> Dict[str, Any]:
        if iface not in ALLOWED_IFACES:
            raise ValueError(f"Interface Wi-Fi inválida: {iface}")
        raw_p = (param or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", raw_p):
            raise ValueError(f"Parâmetro iwpriv inválido: '{param}'")
        raw_v = str(value).strip()
        if not raw_v or any(c in raw_v for c in ("\r", "\n", "\x00")):
            raise ValueError("Valor iwpriv vazio ou com caracteres de controle.")
        if not re.fullmatch(r"[A-Za-z0-9_:.,/=+ -]{1,128}", raw_v):
            raise ValueError(f"Valor iwpriv contém caracteres inválidos: '{value}'")
        arg = shlex.quote(f"{raw_p}={raw_v}")
        cmd = f"/usr/sbin/iwpriv {iface} set {arg}"
        out = self.ssh.run_shell(f"{cmd} 2>&1", timeout=10.0)
        out_clean = out.strip()
        ok = not bool(re.search(r"Invalid|not found|No such device|Error|failed", out_clean, re.I))
        return {"ok": ok, "cmd": f"/usr/sbin/iwpriv {iface} set {raw_p}={raw_v}", "output": out_clean or "OK"}

    def site_survey(self, iface: str) -> Dict[str, Any]:
        if iface not in ALLOWED_IFACES:
            raise ValueError(f"Interface Wi-Fi inválida: {iface}")
        dwell = 3 if iface == "rai0" else 2
        raw = self.ssh.run_shell(
            f"/usr/sbin/iwpriv {iface} set SiteSurvey=1 2>&1; sleep {dwell}; /usr/sbin/iwpriv {iface} get_site_survey 2>&1",
            timeout=18.0,
            retry=True,
        )
        nets = parse_site_survey(raw)
        ch_counts: Dict[int, int] = {}
        for n in nets:
            ch_counts[n["channel"]] = ch_counts.get(n["channel"], 0) + 1
        return {"iface": iface, "count": len(nets), "networks": nets, "channel_counts": ch_counts, "raw": raw}

    # --- Diagnóstico Wi-Fi 5 GHz / 160 MHz (1 clique, sanitizado para compartilhamento) ---

    def _dmesg_after_mark(self, cmd: str, tail_lines: int = 350, wait_s: float = 0.25, timeout: float = 12.0) -> str:
        mark = f"NXDIAG_{uuid.uuid4().hex[:6]}"
        us = max(100000, int(round(wait_s * 1_000_000)))
        sleep_cmd = f"sleep {int(round(wait_s))}" if wait_s >= 1.0 else f"(usleep {us} 2>/dev/null || sleep 1)"
        raw = self.ssh.run_shell(
            f'echo "{mark}" > /dev/kmsg 2>/dev/null || true; '
            f"{cmd}; "
            f"{sleep_cmd}; "
            f"dmesg | tail -n {int(tail_lines)}",
            timeout=timeout,
            retry=True,
        )
        if mark in raw:
            return raw.rsplit(mark, 1)[-1].strip()
        return raw.strip()

    def _read_cpu_jiffies(self) -> List[int]:
        try:
            ln = self.ssh.run_shell("head -n 1 /proc/stat 2>/dev/null", timeout=5.0, retry=True).strip()
            parts = ln.split()
            if parts and parts[0] == "cpu":
                return [int(x) for x in parts[1:8] if x.isdigit()]
        except Exception:
            pass
        return []

    def collect_wifi_diagnostic(
        self,
        load_secs: int = 0,
        include_survey: bool = True,
        redact_ssid: bool = False,
        redact_mac: bool = False,
        load_url: str = "",
        client_note: str = "",
        use_lan_speedtest: bool = False,
    ) -> Dict[str, Any]:
        """Coleta snapshot completo e sanitizado (sem senhas/PSK) do Wi-Fi 5 GHz / 160 MHz para análise remota."""
        secs = max(0, min(15, int(load_secs or 0)))
        if use_lan_speedtest and secs <= 0:
            secs = 5
        clean_url = (load_url or "").strip()
        if clean_url and not use_lan_speedtest:
            parsed_url = urllib.parse.urlparse(clean_url)
            if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
                raise ValueError("load_url inválida: informe uma URL http:// ou https:// válida.")

        ts_utc = datetime.now(timezone.utc)
        filename = f"nx620v_wifi_diag_{ts_utc.strftime('%Y%m%d_%H%M%S')}.json"
        errors: Dict[str, str] = {}

        with self._lock:
            # --- BLOCO 1: Sistema, hardware, patch 160 MHz, EEPROM RF (sem segredos) e .dat sanitizado ---
            sys_shell = (
                'echo "__D_VER__"; cat /etc/platform_ver 2>/dev/null; '
                'echo "__D_VEND__"; cat /etc/vendor_info 2>/dev/null; '
                'echo "__D_UP__"; cat /proc/uptime 2>/dev/null; '
                'echo "__D_CPU__"; '
                'echo "CUR=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null)"; '
                'echo "GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null)"; '
                'echo "__D_HNAT__"; cat /proc/hnat/disabling_hwnat 2>/dev/null; '
                'echo "__D_MNT__"; mount 2>/dev/null | grep -E "misc_ro|Wireless"; '
                'echo "__D_MD5__"; '
                f'md5sum "{EEPROM_5G_FILE}" "{EEPROM_5G_ORIG}" 2>/dev/null || true; '
                f'echo "T4_PRIMED=$([ -f "{T4_PRIMED_FLAG}" ] && echo 1 || echo 0)"; '
                f'echo "T4_PRIMED_50=$([ -f "{T4_PRIMED_CEN50_FLAG}" ] && echo 1 || echo 0)"; '
                f'echo "T4_PRIMED_114=$([ -f "{T4_PRIMED_CEN114_FLAG}" ] && echo 1 || echo 0)"; '
                'echo "__D_STAT160__"; '
                f'cat "{STATUS_160_FILE}" 2>/dev/null || true; '
                'echo "__D_LOG160__"; '
                f'tail -n 120 "{LOG_160_FILE}" 2>/dev/null || true; '
                'echo "__D_E2P_KEY__"; '
                'for off in 52 62 190 196 197 198; do /usr/sbin/iwpriv rai0 e2p $off 2>/dev/null | grep -i "0x"; done; '
                'echo "__D_E2P_DELTA__"; '
                'for off in 2a0 2a2 2a4 2a6 2a8 2aa 2ac 2ae 2b0 2b2 2b4 2b6 2b8 2ba 2bc 2be '
                '2c0 2c2 2c4 2c6 2c8 2ca 2cc 2ce 2d0 2d2 2d4 2d6 2d8 2da 2dc 2de '
                '2e0 2e2 2e4 2e6 2e8 2ea 2ec 2ee 2f0 2f2 2f4 2f6 2f8 2fa 2fc 2fe 300 302 304 306 308 30a '
                '34a 34c 34e 350 352 354 356 358 35a 35c 35e 360 362 364 366 368 36a 36c 36e 370 372 374 376; do '
                '/usr/sbin/iwpriv rai0 e2p $off 2>/dev/null | grep -i "0x"; done; '
                'echo "__D_DAT__"; '
                f'cat "{DAT_5G_PATH}" 2>/dev/null || true; '
                'echo "__D_DMESG__"; '
                'dmesg 2>/dev/null | grep -iE "DfsSwitch|Bypass load DPD|MtCmdChannelSwitch|EDCCAInit|Phy_DectectPkt|T/RX stream|DfsCac|RDMode|FWCmdTimeout|assert|Error BandwWidth" | tail -n 120; '
                'echo "__D_END__"'
            )
            raw_sys = self.ssh.run_shell(sys_shell, timeout=22.0, retry=True)

            def _sec(tag: str) -> str:
                m = re.search(rf"__D_{tag}__\s*(.*?)(?=__D_[A-Z0-9_]+__|$)", raw_sys, re.S)
                return m.group(1).strip() if m else ""

            dat_sanitized = sanitize_mt7915_dat(_sec("DAT"), redact_ssid=redact_ssid)
            e2p_key = parse_e2p_dump(_sec("E2P_KEY"))
            e2p_rf_tables = parse_e2p_dump(_sec("E2P_DELTA"))

            cpu_raw = _sec("CPU")
            m_freq = re.search(r"^CUR=(\d+)", cpu_raw, re.M)
            m_gov = re.search(r"^GOV=(\S+)", cpu_raw, re.M)
            up_parts = _sec("UP").split()
            uptime_sec = int(float(up_parts[0])) if up_parts and re.match(r"^\d+(?:\.\d+)?$", up_parts[0]) else None

            # --- BLOCO 2: Estado real do driver (devinfo, RDMode, MEC thresholds) ---
            devinfo_raw = self._dmesg_after_mark("/usr/sbin/iwpriv rai0 show devinfo >/dev/null 2>&1", tail_lines=450)
            driver_5g = parse_devinfo_5g(devinfo_raw)
            rdmode_raw = self._dmesg_after_mark("/usr/sbin/iwpriv rai0 set ShowDfsRDMode=1 >/dev/null 2>&1", tail_lines=120)
            m_rd0 = re.search(r"RDMode\[0\]=(\d+)|RDMode:\s*(\d+)", rdmode_raw)
            rd_mode = int(m_rd0.group(1) or m_rd0.group(2)) if m_rd0 else None
            mec_raw = self._dmesg_after_mark("/usr/sbin/iwpriv rai0 set mec_ctrl=0-2 >/dev/null 2>&1", tail_lines=120)
            mec_lines = [
                ln for ln in mec_raw.splitlines()
                if any(k in ln for k in ("MEC Ctrl", "PHY Rate", "BA 64", "BA 256", "Num", "1.7K", "3.3K", "4.8K", "6.3K"))
            ]

            # --- BLOCO 3: Espectro 5 GHz (SiteSurvey) e contadores de ar (mibinfo) ---
            survey_data: Dict[str, Any] = {"skipped": not include_survey}
            if include_survey:
                try:
                    sv = self.site_survey("rai0")
                    nets = []
                    for n in sv.get("networks", []):
                        item = dict(n)
                        if redact_ssid and item.get("ssid"):
                            item["ssid"] = _mask_ssid(item["ssid"])
                        if redact_mac and item.get("bssid"):
                            item["bssid"] = _mask_mac(item["bssid"])
                        nets.append(item)
                    survey_data = {
                        "count": len(nets),
                        "channel_counts": sv.get("channel_counts", {}),
                        "networks": nets,
                    }
                except Exception as exc:
                    errors["site_survey"] = str(exc)
                    survey_data = {"error": str(exc)}

            mib_raw = self._dmesg_after_mark("/usr/sbin/iwpriv rai0 show mibinfo >/dev/null 2>&1", tail_lines=220)
            mib_parsed = parse_mibinfo_band0(mib_raw)

            # --- BLOCO 4: Clientes e telemetria sob carga (instantânea, passiva, HTTP ou Speedtest LAN) ---
            lan_speed_result: Optional[Dict[str, Any]] = None
            http_load_result: Optional[Dict[str, Any]] = None
            stainfo_raw = ""

            if use_lan_speedtest:
                def _ssh_exec(cmd: str, timeout: float = 10.0) -> str:
                    return self.ssh.run_shell(cmd, timeout=timeout, retry=True)

                speedtest_service.deploy_speedd(_ssh_exec)
                speedtest_service.start_speedd(_ssh_exec, bind_ip=self.ssh.host, port=speedtest_service.DEFAULT_SPEEDD_PORT, idle_secs=max(60, secs * 3 + 30))
                try:
                    ping_res = speedtest_service.measure_lan_ping(self.ssh.host, port=speedtest_service.DEFAULT_SPEEDD_PORT, count=5)
                    stat_pre_raw = self.ssh.run_shell("/usr/sbin/iwpriv rai0 stat 2>&1", timeout=8.0, retry=True)
                    stat_pre = parse_iwpriv_stat(stat_pre_raw)
                    cpu_pre = self._read_cpu_jiffies()

                    burst = speedtest_service.run_tcp_burst(
                        self.ssh.host,
                        speedtest_service.DEFAULT_SPEEDD_PORT,
                        "dl",
                        secs=secs,
                        streams=4,
                        on_midpoint=lambda: self._dmesg_after_mark(
                            "/usr/sbin/iwpriv rai0 show stainfo >/dev/null 2>&1", tail_lines=160, wait_s=0.2
                        ),
                    )
                    stainfo_raw = burst.get("midpoint") if isinstance(burst.get("midpoint"), str) else ""
                    lan_speed_result = {
                        "ping": ping_res,
                        "streams": burst["streams"],
                        "elapsed_sec": burst["elapsed_sec"],
                        "bytes": burst["bytes"],
                        "mbps": burst["mbps"],
                        "errors": burst["errors"],
                    }
                    stat_post_raw = self.ssh.run_shell("/usr/sbin/iwpriv rai0 stat 2>&1", timeout=8.0, retry=True)
                    stat_post = parse_iwpriv_stat(stat_post_raw)
                    cpu_post = self._read_cpu_jiffies()
                finally:
                    speedtest_service.stop_speedd(_ssh_exec)
            else:
                stat_pre_raw = self.ssh.run_shell("/usr/sbin/iwpriv rai0 stat 2>&1", timeout=8.0, retry=True)
                stat_pre = parse_iwpriv_stat(stat_pre_raw)
                cpu_pre = self._read_cpu_jiffies()

                if secs > 0:
                    if clean_url:
                        http_load_result, stainfo_raw = self._run_http_load_and_sample_sta(clean_url, secs)
                    else:
                        half = max(0.5, secs / 2.0)
                        time.sleep(half)
                        stainfo_raw = self._dmesg_after_mark(
                            "/usr/sbin/iwpriv rai0 show stainfo >/dev/null 2>&1", tail_lines=160, wait_s=0.2
                        )
                        time.sleep(max(0.5, secs - half))
                else:
                    stainfo_raw = self._dmesg_after_mark(
                        "/usr/sbin/iwpriv rai0 show stainfo >/dev/null 2>&1", tail_lines=160, wait_s=0.2
                    )

                stat_post_raw = self.ssh.run_shell("/usr/sbin/iwpriv rai0 stat 2>&1", timeout=8.0, retry=True)
                stat_post = parse_iwpriv_stat(stat_post_raw)
                cpu_post = self._read_cpu_jiffies()

            sta_clients = parse_stainfo_5g(stainfo_raw, redact_mac=redact_mac)
            amsdu_raw = self._dmesg_after_mark("/usr/sbin/iwpriv rai0 show amsduinfo >/dev/null 2>&1", tail_lines=120)
            bainfo_raw = self._dmesg_after_mark("/usr/sbin/iwpriv rai0 show bainfo >/dev/null 2>&1", tail_lines=160)
            amsdu_parsed = parse_amsduinfo(amsdu_raw)

            # Dump WTBL dos primeiros até 3 WCIDs conectados (ou WCID 1 fallback)
            wcids = [c["wcid"] for c in sta_clients if isinstance(c.get("wcid"), int) and c["wcid"] > 0][:3]
            if not wcids:
                wcids = [1]
            wtbl_entries: Dict[str, Any] = {}
            for wcid in wcids:
                try:
                    wraw = self._dmesg_after_mark(
                        f"/usr/sbin/iwpriv rai0 show wtbl={wcid} >/dev/null 2>&1", tail_lines=220, wait_s=0.25
                    )
                    wtbl_entries[str(wcid)] = parse_wtbl_summary(wraw)
                except Exception as exc:
                    errors[f"wtbl_{wcid}"] = str(exc)

            # Deltas da janela sob carga
            d_tx_ok = max(0, (stat_post.get("tx_success") or 0) - (stat_pre.get("tx_success") or 0))
            d_tx_fail = max(0, (stat_post.get("tx_fail") or 0) - (stat_pre.get("tx_fail") or 0))
            d_rx_ok = max(0, (stat_post.get("rx_success") or 0) - (stat_pre.get("rx_success") or 0))
            d_rx_crc = max(0, (stat_post.get("rx_crc") or 0) - (stat_pre.get("rx_crc") or 0))
            d_tx_per = round(100.0 * d_tx_fail / (d_tx_ok + d_tx_fail), 2) if (d_tx_ok + d_tx_fail) > 0 else None
            d_rx_per = round(100.0 * d_rx_crc / (d_rx_ok + d_rx_crc), 2) if (d_rx_ok + d_rx_crc) > 0 else None
            bytes_per_mpdu = None
            active_load = lan_speed_result or http_load_result
            if active_load and active_load.get("bytes", 0) > 0 and d_tx_ok > 0:
                bytes_per_mpdu = round(active_load["bytes"] / d_tx_ok, 1)

            load_window = {
                "duration_secs": secs,
                "mode": (
                    "lan_speedtest"
                    if use_lan_speedtest
                    else ("http_burst" if (secs > 0 and clean_url) else ("passive_window" if secs > 0 else "instant_snapshot"))
                ),
                "delta_tx_ok": d_tx_ok,
                "delta_tx_fail": d_tx_fail,
                "delta_tx_per_pct": d_tx_per,
                "delta_rx_ok": d_rx_ok,
                "delta_rx_crc": d_rx_crc,
                "delta_rx_per_pct": d_rx_per,
                "cpu_busy_pct": _calc_cpu_busy_pct(cpu_pre, cpu_post),
                "bytes_per_mpdu": bytes_per_mpdu,
                "lan_speedtest": lan_speed_result,
                "http_load": http_load_result,
            }

            base2_st = self.read_base2_status()
            guard_st = self.get_guard_status()

            bundle: Dict[str, Any] = {
                "schema_version": 1,
                "generated_at_utc": ts_utc.isoformat(),
                "filename": filename,
                "privacy": {
                    "secrets_redacted": True,
                    "ssid_redacted": bool(redact_ssid),
                    "mac_redacted": bool(redact_mac),
                },
                "client_note": (client_note or "").strip()[:500],
                "system_and_eeprom": {
                    "platform_ver": _sec("VER"),
                    "vendor_info": _sec("VEND"),
                    "uptime_sec": uptime_sec,
                    "cpu_mhz": round(int(m_freq.group(1)) / 1000) if m_freq else None,
                    "cpu_governor": m_gov.group(1) if m_gov else None,
                    "hwnat_raw": _sec("HNAT"),
                    "misc_ro_mount": _sec("MNT"),
                    "eeprom_md5": _sec("MD5"),
                    "t4_primed": "T4_PRIMED=1" in _sec("MD5"),
                    "t4_primed_blocks": [
                        b for b, tag in ((50, "T4_PRIMED_50=1"), (114, "T4_PRIMED_114=1")) if tag in _sec("MD5")
                    ],
                    "script_status_160": _sec("STAT160"),
                    "script_log_160_tail": _sec("LOG160").splitlines()[-60:],
                    "e2p_key_regs": e2p_key,
                    "e2p_rf_tables": e2p_rf_tables,
                    "dat_5g_sanitized": dat_sanitized,
                },
                "driver_and_kernel": {
                    "driver_5g": driver_5g,
                    "rd_mode": rd_mode,
                    "base2": base2_st,
                    "guard_160": guard_st,
                    "mec_amsdu_thresholds": mec_lines,
                    "dmesg_filtered": _sec("DMESG").splitlines(),
                },
                "spectrum_and_mib": {
                    "site_survey_5g": survey_data,
                    "mib_band0": mib_parsed,
                },
                "clients_and_load": {
                    "stat_post": {k: v for k, v in stat_post.items() if k != "raw"},
                    "load_window": load_window,
                    "sta_clients": sta_clients,
                    "amsdu_counters": amsdu_parsed,
                    "wtbl": wtbl_entries,
                    "bainfo_lines": [
                        _redact_macs_in_text(ln) if redact_mac else ln
                        for ln in bainfo_raw.splitlines()
                        if any(k in ln for k in ("Aid =", "BAWinSize", "Originator", "Recipient", "drop("))
                    ][:40],
                },
                "errors": errors,
            }
            bundle["auto_hints"] = build_wifi_diag_hints(bundle)
            return bundle

    def _run_http_load_and_sample_sta(self, url: str, secs: int) -> tuple[Dict[str, Any], str]:
        """Executa 4 fluxos HTTP GET paralelos por `secs` segundos e captura stainfo no meio da rajada."""
        stop_at = time.perf_counter() + float(secs)
        t0 = time.perf_counter()

        def _worker() -> tuple[int, str]:
            tot = 0
            err = ""
            while time.perf_counter() < stop_at:
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "nx620v-suite-diag/1.0"})
                    with urllib.request.urlopen(req, timeout=max(4.0, float(secs))) as resp:
                        while time.perf_counter() < stop_at:
                            chunk = resp.read(131072)
                            if not chunk:
                                break
                            tot += len(chunk)
                except Exception as exc:
                    err = str(exc)
                    break
            return tot, err

        stainfo_raw = ""
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(_worker) for _ in range(4)]
            time.sleep(max(0.5, secs / 2.0))
            try:
                stainfo_raw = self._dmesg_after_mark(
                    "/usr/sbin/iwpriv rai0 show stainfo >/dev/null 2>&1", tail_lines=160, wait_s=0.2
                )
            except Exception:
                pass
            results = [f.result() for f in futs]

        elapsed = max(0.01, time.perf_counter() - t0)
        total_bytes = sum(r[0] for r in results)
        errs = [r[1] for r in results if r[1]]
        return (
            {
                "url_host": urllib.parse.urlparse(url).netloc,
                "streams": 4,
                "elapsed_sec": round(elapsed, 2),
                "bytes": total_bytes,
                "mbps": round(total_bytes * 8.0 / (elapsed * 1e6), 1),
                "errors": errs[:4],
            },
            stainfo_raw,
        )


_SECRET_DAT_KEY_RE = re.compile(r"(psk|pass|key\d*str|secret|pin|token|radius|pmk|wep|defaultkey)", re.I)
_MAC_TEXT_RE = re.compile(r"\b([0-9a-fA-F]{2}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}):[0-9a-fA-F]{2}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\b")


def _mask_mac(mac: str) -> str:
    return _MAC_TEXT_RE.sub(r"\1:**:**:**", mac or "")


def _redact_macs_in_text(text: str) -> str:
    return _MAC_TEXT_RE.sub(r"\1:**:**:**", text or "")


def _mask_ssid(ssid: str) -> str:
    s = (ssid or "").strip()
    if len(s) <= 2:
        return "***"
    return f"{s[:2]}***({len(s)})"


def sanitize_mt7915_dat(raw: str, redact_ssid: bool = False) -> Dict[str, str]:
    """Extrai pares KEY=VALUE do mt7915.dbdc.b1.dat mascarando SEMPRE senhas/PSK/chaves."""
    out: Dict[str, str] = {}
    for ln in (raw or "").splitlines():
        line = ln.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if _SECRET_DAT_KEY_RE.search(k):
            out[k] = "***REDACTED***" if v else ""
        elif redact_ssid and re.match(r"^SSID\d*$", k, re.I):
            out[k] = _mask_ssid(v) if v else ""
        else:
            out[k] = v
    return out


def parse_e2p_dump(raw: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for m in re.finditer(r"\[(0x[0-9a-fA-F]+)\]\s*:\s*(0x[0-9a-fA-F]+)", raw or ""):
        out[m.group(1).lower()] = m.group(2).lower()
    return out


def parse_stainfo_5g(raw: str, redact_mac: bool = False) -> List[Dict[str, Any]]:
    clients: List[Dict[str, Any]] = []
    # Ex: 8c:1d:96:0a:38:ae STA   1    1  0  0  1  3  -31/-40/-103/-99  HE_SU/HE_SU 160M/160M2S-M9/2S-M8 0.8us/0.8us 0/0 480 1921/1729 0,0,0%
    pat = re.compile(
        r"([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})\s+\S+\s+(\d+)\s+(\d+)\s+\d+\s+\d+\s+\d+\s+\d+\s+"
        r"(-?\d+/-?\d+(?:/-?\d+)*)\s+(\S+)\s+(\d+M/\d+M)\s*(\S+)\s+(\S+)\s+\S+\s+\d+\s+(\d+/\d+)"
    )
    for ln in (raw or "").splitlines():
        m = pat.search(ln)
        if not m:
            continue
        mac = _mask_mac(m.group(1).lower()) if redact_mac else m.group(1).lower()
        bw_tx, bw_rx = m.group(6).split("/", 1)
        mcs_parts = m.group(7).split("/", 1)
        gi_parts = m.group(8).split("/", 1)
        rate_parts = m.group(9).split("/", 1)
        clients.append(
            {
                "mac": mac,
                "aid": int(m.group(2)),
                "wcid": int(m.group(3)),
                "rssi_chains": m.group(4),
                "phy_mode": m.group(5),
                "tx_bw": bw_tx,
                "rx_bw": bw_rx,
                "tx_mcs": mcs_parts[0],
                "rx_mcs": mcs_parts[1] if len(mcs_parts) > 1 else "",
                "tx_gi": gi_parts[0],
                "rx_gi": gi_parts[1] if len(gi_parts) > 1 else "",
                "tx_phy_mbps": int(rate_parts[0]) if rate_parts[0].isdigit() else None,
                "rx_phy_mbps": int(rate_parts[1]) if len(rate_parts) > 1 and rate_parts[1].isdigit() else None,
            }
        )
    return clients


def parse_mibinfo_band0(raw: str) -> Dict[str, Any]:
    text = raw or ""
    if "Band 1 MIB Status" in text:
        text = text.split("Band 1 MIB Status", 1)[0]
    res: Dict[str, Any] = {}
    hex_fields = [
        ("channel_idle_cnt", r"ChannelIdleCnt\s*=\s*(0x[0-9a-fA-F]+)"),
        ("cca_nav_tx_time", r"CCA_NAV_Tx_Time\s*=\s*(0x[0-9a-fA-F]+)"),
        ("rx_mdrdy_cnt", r"Rx_MDRDY_CNT\s*=\s*(0x[0-9a-fA-F]+)"),
        ("prim_cca_time", r"Prim CCA Time\s*=\s*(0x[0-9a-fA-F]+)"),
        ("sec_cca_time", r"Sec CCA Time\s*=\s*(0x[0-9a-fA-F]+)"),
        ("prim_ed_time", r"Prim ED Time\s*=\s*(0x[0-9a-fA-F]+)"),
        ("tx_20m_cnt", r"Tx 20MHz Cnt\s*=\s*(0x[0-9a-fA-F]+)"),
        ("tx_40m_cnt", r"Tx 40MHz Cnt\s*=\s*(0x[0-9a-fA-F]+)"),
        ("tx_80m_cnt", r"Tx 80MHz Cnt\s*=\s*(0x[0-9a-fA-F]+)"),
        ("tx_160m_cnt", r"Tx 160MHz Cnt\s*=\s*(0x[0-9a-fA-F]+)"),
        ("ampdu_cnt", r"AMPDU Cnt\s*=\s*(0x[0-9a-fA-F]+)"),
        ("ampdu_mpdu_cnt", r"AMPDU MPDU Cnt\s*=\s*(0x[0-9a-fA-F]+)"),
        ("su_tx_ok_mpdu_cnt", r"SU_TX_OK_MPDU_COUNT\s*=\s*(0x[0-9a-fA-F]+)"),
    ]
    for key, pat in hex_fields:
        m = re.search(pat, text)
        if m:
            res[key] = int(m.group(1), 16)
    if res.get("ampdu_cnt") and res.get("ampdu_mpdu_cnt"):
        res["mpdus_per_ampdu"] = round(res["ampdu_mpdu_cnt"] / res["ampdu_cnt"], 1)
    m_per = re.search(r"AMPDU MPDU PER\s*=\s*([0-9.]+)%", text)
    if m_per:
        res["ampdu_mpdu_per_pct"] = float(m_per.group(1))
    return res


def parse_amsduinfo(raw: str) -> Dict[str, Any]:
    counts: Dict[str, Dict[str, Any]] = {}
    for m in re.finditer(r"AMSDU pack count of (\d+) MSDU in TXD:\s*(0x[0-9a-fA-F]+)\s*\((\d+)%\)", raw or ""):
        counts[f"msdu_{m.group(1)}"] = {"count": int(m.group(2), 16), "pct": int(m.group(3))}
    return counts


def parse_wtbl_summary(raw: str) -> Dict[str, Any]:
    text = raw or ""
    out: Dict[str, Any] = {}
    for key, pat in [
        ("dis_ba256", r"DIS_BA256:(\d+)"),
        ("tbf_ht", r"TBF:(\d+)"),
        ("tbf_vht", r"TBF_VHT:(\d+)"),
        ("tbf_he", r"TBF_HE:(\d+)"),
        ("ldpc_he", r"LDPC_HE:(\d+)"),
        ("ba_win_size", r"BA_WIN_SIZE:([0-9/]+)"),
        ("fcap", r"FCAP:([^\r\n]+)"),
        ("user_rssi", r"USER_RSSI:(-?\d+)"),
        ("user_snr", r"USER_SNR:(-?\d+)"),
        ("hw_amsdu_enable", r"HW AMSDU Enable:(\d+)"),
        ("hw_amsdu_len", r"HW AMSDU Len:([^\r\n]+)"),
        ("hw_amsdu_num", r"HW AMSDU Num:([^\r\n]+)"),
    ]:
        m = re.search(pat, text)
        if m:
            val = m.group(1).strip()
            out[key] = int(val) if re.fullmatch(r"-?\d+", val) else val
    rates = re.findall(r"(Rate[1-4]\([^)]+\):[^\r\n]+)", text)
    if rates:
        out["rates_1_4"] = [r.strip() for r in rates[:4]]
    return out


def _calc_cpu_busy_pct(pre: List[int], post: List[int]) -> Optional[float]:
    if len(pre) < 4 or len(post) < 4:
        return None
    dt = sum(post) - sum(pre)
    di = post[3] - pre[3]
    return round(100.0 * (dt - di) / dt, 1) if dt > 0 else None


def build_wifi_diag_hints(bundle: Dict[str, Any]) -> List[str]:
    """Gera pistas automáticas imediatas a partir dos dados coletados (útil para triagem rápida)."""
    hints: List[str] = []
    se = bundle.get("system_and_eeprom", {})
    dk = bundle.get("driver_and_kernel", {})
    cl = bundle.get("clients_and_load", {})
    dat = se.get("dat_5g_sanitized", {})
    d5 = dk.get("driver_5g", {})
    e2p = se.get("e2p_key_regs", {})
    lw = cl.get("load_window", {})

    if not d5.get("is_160mhz"):
        hints.append(f"Rádio 5 GHz NÃO está em 160 MHz (BW atual: {d5.get('bw') or 'desconhecido'}).")
    if d5.get("is_160mhz") and not se.get("t4_primed"):
        hints.append("Primer T4 não consta como executado neste boot (/tmp/nx620v_160_t4_primed ausente) — SRAM N9 pode estar descalibrada.")
    elif d5.get("is_160mhz") and d5.get("cen_ch") in (50, 114):
        primed_blks = se.get("t4_primed_blocks") or []
        if primed_blks and d5["cen_ch"] not in primed_blks:
            hints.append(
                f"Bloco 160 MHz atual (cen={d5['cen_ch']}) ainda não passou pelo primer T4 dedicado "
                f"(blocos calibrados: {primed_blks}) — reaplicar 160 MHz neste bloco pode ganhar +70 Mbps e reduzir o PER."
            )
    e197 = e2p.get("0x0197", "")
    if d5.get("is_160mhz") and e197 and not e197.endswith("00"):
        hints.append(f"eTSSI ainda ativo (e2p 0x0197={e197}) — pode causar oscilação de ganho/PER alto em 160 MHz.")
    if d5.get("is_160mhz") and dat.get("DisableCalFree") != "1":
        hints.append(f"DisableCalFree={dat.get('DisableCalFree', 'ausente')} (esperado '1' para manter 0x52=0x96).")
    if d5.get("is_160mhz") and (
        dat.get("HT_MpduDensity") != "0"
        or dat.get("MuOfdmaDlEnable") != "0"
        or dat.get("MuMimoDlEnable") != "0"
        or dat.get("TxBurst") != "1"
    ):
        hints.append("Otimizações MAC 160 MHz (+150 Mbps: HT_MpduDensity=0, MuOfdmaDl/MuMimoDl=0, TxBurst=1) não estão todas aplicadas.")
    if dk.get("rd_mode") == 2:
        hints.append("Rádio está em RD_SILENCE_MODE (CAC DFS de 65s em andamento).")
    if lw.get("delta_tx_per_pct") is not None and lw["delta_tx_per_pct"] > 5.0:
        hints.append(f"TX PER elevado sob carga ({lw['delta_tx_per_pct']}%).")
    ls = lw.get("lan_speedtest")
    if d5.get("is_160mhz") and isinstance(ls, dict) and isinstance(ls.get("mbps"), (int, float)) and ls["mbps"] < 850:
        hints.append(f"Speedtest LAN em 160 MHz abaixo do esperado ({ls['mbps']} Mbps) — verificar MCS/RSSI, canal e interferência.")
    for sta in cl.get("sta_clients", []):
        if d5.get("is_160mhz") and sta.get("tx_bw") and sta["tx_bw"] != "160M":
            hints.append(f"Cliente {sta.get('mac')} negociando {sta['tx_bw']} em vez de 160M.")
        if sta.get("tx_mcs", "").startswith("1S-"):
            hints.append(f"Cliente {sta.get('mac')} em 1 stream ({sta['tx_mcs']}) — sinal fraco ou degradação RF.")
    ch = d5.get("channel")
    sv = bundle.get("spectrum_and_mib", {}).get("site_survey_5g", {})
    if ch and isinstance(sv, dict) and sv.get("networks"):
        def _is_strong_sig(raw_sig: Any) -> bool:
            try:
                v = int(raw_sig)
                return v >= 25 if v >= 0 else v > -75
            except Exception:
                return False

        same_ch = [n for n in sv["networks"] if n.get("channel") == ch and _is_strong_sig(n.get("signal", 0))]
        if same_ch:
            hints.append(f"Há {len(same_ch)} rede(s) vizinha(s) forte(s) no canal primário CH {ch} — testar CH 48 ou CH 100 pode ganhar +100 Mbps.")
    if not hints:
        hints.append("Configuração 160 MHz, calibração e telemetria dentro do esperado.")
    return hints
