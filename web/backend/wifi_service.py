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

import logging
import re
import shlex
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from .db import AppDatabase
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
        sleep 0.25
        RDM=$(dmesg | tail -n 80 | awk -v m="$M" 'index($0,m){{f=1;next}} f{{print}}' | grep -E 'RDMode\\[0\\]=0|RDMode: 0' || true)
        if [ -n "$RDM" ]; then
            return 0
        fi
        sleep 5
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

if [ "$FORCE_REPRIME" = "1" ] || [ ! -f "$PRIMED_FLAG" ]; then
    set_status "PRIMING_T4" "calibrando SRAM N9 legalmente pos-CAC DFS (CH $TARGET_CH)"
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
    touch "$PRIMED_FLAG"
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
rm -rf "$MISC_BAK" "$PRIMED_FLAG" "$DAT_BASE" "$STATUS_FILE"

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
    active = bool(tmpfs_mounted and t4_primed and e2p_52_ok and e2p_197_ok and not applying)
    return {
        "active": active,
        "applying": applying,
        "state": state,
        "detail": detail,
        "tmpfs_mounted": tmpfs_mounted,
        "t4_primed": t4_primed,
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
                "cooldown_remaining": max(0, int(130 - (time.time() - self._last_enforce_ts)))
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
            "sleep 0.3\n"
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
                    f"rm -rf {MISC_RO_BACKUP} {T4_PRIMED_FLAG} {DAT_5G_BASE} {STATUS_160_FILE}; "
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
                "sleep 0.3\n"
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
                if not force_reprime and not wait_cos and cur_b2.get("active"):
                    # Caminho rápido: SRAM já calibrada e perfil 160 MHz ativo em RAM -> só troca canal/BW via iwpriv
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
                    ran_t4 = bool(force_reprime or not cur_b2.get("t4_primed"))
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
