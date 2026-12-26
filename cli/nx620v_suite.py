#!/usr/bin/env python3
"""
NX620v Radio Control Suite — Ferramenta completa (CLI + Menu Interativo)
para travamento de EARFCN (com ou sem PCI), Band Lock (4G/5G/3G), 5G Cell Lock,
RAT Lock, Scanner de Bandas e Monitor de Sinal em tempo real no TP-Link NX620v
(Quectel RG500L-EU / MediaTek T750).

Zero dependências externas (100% biblioteca padrão Python + OpenSSH do sistema).
"""

from __future__ import annotations

import argparse
import concurrent.futures
from datetime import datetime, timezone
import getpass
import importlib.util
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from modem_at import E5GOPT_CODES, RAT_CODES, CellEntry, ModemATError, RG500LModem
from rf_calc import (
    SUPPORTED_LTE_BANDS,
    SUPPORTED_NR_BANDS,
    earfcn_to_info,
    format_arfcn_summary,
    format_plmn,
    parse_band_list,
)
from tplink_api import TPLinkAPIError, TPLinkGDPRClient

CONFIG_PATH = Path(__file__).with_name("nx620v_config.json")


def _first_metric(*vals: object) -> str:
    for v in vals:
        if v is None:
            continue
        s = str(v).strip()
        if s and s not in ("0", "-", "N/A", "null"):
            return s
    return "-"


def load_saved_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_config(host: str, admin_pass: str) -> None:
    CONFIG_PATH.write_text(
        json.dumps({"host": host, "admin_pass": admin_pass}, indent=2),
        encoding="utf-8",
    )
    if os.name != "nt":
        try:
            os.chmod(CONFIG_PATH, 0o600)
        except OSError:
            pass


def resolve_creds(args: argparse.Namespace, need_admin: bool = True) -> tuple[str, str]:
    cfg = load_saved_config()
    host = args.host or os.environ.get("NX620V_HOST") or cfg.get("host") or "192.168.1.1"
    admin_pass = args.admin_pass or os.environ.get("NX620V_ADMIN_PASS") or cfg.get("admin_pass") or ""
    if need_admin and not admin_pass:
        admin_pass = getpass.getpass(f"Senha admin/SSH de {host}: ")
    return host, admin_pass


def build_clients(host: str, admin_pass: str, use_api: bool = True) -> tuple[Optional[TPLinkGDPRClient], RG500LModem]:
    api: Optional[TPLinkGDPRClient] = None
    if use_api and admin_pass:
        api = TPLinkGDPRClient(host=host)
        # Armazena credenciais sem abrir sessão HTTP antecipada (evita derrubar 192.168.1.1 no navegador)
        api.configure(password=admin_pass, username="admin")
    modem = RG500LModem(host=host, ssh_user="admin", ssh_password=admin_pass, api_client=api)
    return api, modem


def print_cells_table(cells: List[CellEntry]) -> None:
    if not cells:
        print("  (nenhuma célula detectada em AT+ECELL)")
        return
    hdr = f"  {'Tipo':<8} {'RAT':<9} {'Banda':<6} {'ARFCN':<8} {'Freq(MHz)':<10} {'PCI':<5} {'RSRP':<8} {'RSRQ':<7} {'SINR':<6} {'CellID':<11} {'PLMN'}"
    print(hdr)
    print("  " + "-" * (len(hdr) - 2))
    for c in cells:
        role = "SERV" if c.is_serving else "NEIGH"
        freq_s = f"{c.freq_mhz:.2f}" if c.freq_mhz is not None else "-"
        pci_s = str(c.pci) if c.pci is not None else "-"
        arfcn_s = str(c.arfcn) if c.arfcn is not None else "-"
        rsrp_s = f"{c.rsrp_dbm:.1f}" if c.rsrp_dbm is not None else "-"
        rsrq_s = f"{c.rsrq_db:.1f}" if c.rsrq_db is not None else "-"
        sinr_s = f"{c.sinr_db:.1f}" if c.sinr_db is not None else "-"
        plmn = format_plmn(c.mcc, c.mnc) or "-"
        cid = c.cell_id if c.cell_id.upper() not in ("", "0", "00FFFFFFF", "FFFFFFF", "FFFFFFFF") else "-"
        print(
            f"  {role:<8} {c.rat_name[:9]:<9} {c.band_label:<6} {arfcn_s:<8} "
            f"{freq_s:<10} {pci_s:<5} {rsrp_s:<8} {rsrq_s:<7} {sinr_s:<6} {cid:<11} {plmn}"
        )


def cmd_status(api: Optional[TPLinkGDPRClient], modem: RG500LModem) -> None:
    st = modem.get_status()
    print("\n================ NX620v / RG500L-EU STATUS ================")
    web_cells: list = []
    if api:
        try:
            with api.session():
                dev = api.get_device_info()
                wan = api.get_wan_cfg()
                link = api.get_link_cfg()
                locks = api.get_web_locks()
                web_cells = api.get_serving_cells()
            print(f"Modelo / FW : {dev.get('X_TP_DeviceModel')} | {dev.get('softwareVersion')} | Uptime: {dev.get('upTime')}s")
            print(f"Web RAT     : {wan.get('networkPreferredModeSelected')} | Conectado: {link.get('connectedBand') or '-'} ({link.get('workMode') or '-'}) | IPv4: {link.get('ipv4') or '-'}")
            l4 = locks.get("4g", {})
            l5 = locks.get("5g", {})
            print(f"Web 4G Lock : enable={l4.get('lteCelllockEnable')} EARFCN={l4.get('EARFCN')} PCI={l4.get('pci')}")
            print(f"Web 5G Lock : enable={l5.get('nrCelllockEnable')} NRARFCN={l5.get('NRARFCN')} PCI={l5.get('pci')} Band={l5.get('band')} SCS={l5.get('scs')}")
        except Exception as exc:
            print(f"[aviso] Falha ao ler resumo Web API: {exc}")

    print(f"Modem RAT   : ativo={st['rat_active_name']} | preferido={st['rat_pref_name']} ({st['erat_raw'].splitlines()[0] if st['erat_raw'] else '-'})")
    ca = st.get("ca") or {}
    if ca.get("summary"):
        print(f"CA (SSH)    : {ca['summary']}")
    print(f"5G Option   : {st['e5gopt_name']}")
    print(f"AT CellLock : {st['emmchlck'].splitlines()[0] if st['emmchlck'] else '-'}")
    cereg_l = st["cereg"].splitlines()[0] if st.get("cereg") else "-"
    c5g_l = st["c5greg"].splitlines()[0] if st.get("c5greg") else "-"
    csq_l = st["csq"].splitlines()[0] if st.get("csq") else "-"
    print(f"Registro    : {cereg_l} | 5G: {c5g_l} | CSQ: {csq_l}")
    bands = st.get("bands") or {}
    if bands:
        print(f"Bandas 3G   : {', '.join(bands.get('umts', [])) or '(nenhuma)'}")
        print(f"Bandas 4G   : {', '.join(bands.get('lte', [])) or '(nenhuma)'}")
        print(f"Bandas 5G   : {', '.join(bands.get('nr', [])) or '(nenhuma)'}")
    ca_carriers = ca.get("carriers") or []
    if ca_carriers:
        print("\nPortadoras CA (AT+EDMFAPP=6,4 + 6,10):")
        for c in ca_carriers:
            bw = f"{c.get('dl_bw_mhz') or '-'}/{c.get('ul_bw_mhz') or '-'} MHz"
            freq = f"{c['freq_mhz']:.2f} MHz" if c.get("freq_mhz") is not None else "-"
            sig = f"RSRP={c['rsrp']}" if c.get("rsrp") is not None else "RSRP=-"
            if c.get("sinr") is not None:
                sig += f" SINR={c['sinr']}"
            print(f"  {str(c.get('role')):<7} {str(c.get('tech')):<3} {str(c.get('band')):<5} BW={bw:<13} ARFCN={str(c.get('arfcn') or '-'):<8} PCI={str(c.get('pci') or '-'):<5} {freq:<12} {sig}")
    print("\nCélulas (AT+ECELL):")
    print_cells_table(st["cells"])
    if web_cells:
        print("\nDetalhes Web API (DEV2_LTE_SERVING_CELL_INFO):")
        for c in web_cells:
            rsrp = _first_metric(c.get("RSRP"), c.get("SSRSRP"))
            rsrq = _first_metric(c.get("RSRQ"), c.get("SSRSRQ"))
            sinr = _first_metric(c.get("SNR"), c.get("SSSINR"))
            print(
                f"  Band={c.get('band') or '-'} ARFCN={c.get('ARFCN') or '-'} PCI={c.get('PCI') or '-'} "
                f"BW={c.get('downBandWidth') or '-'}/{c.get('upBandWidth') or '-'}kHz "
                f"RSRP={rsrp} RSRQ={rsrq} SINR={sinr} CQI={c.get('CQI') or '-'} RI={c.get('RI') or '-'} "
                f"Mod={c.get('downlinkModType') or '-'}/{c.get('uplinkModType') or '-'} {c.get('ENCGI') or ''}"
            )
    print("===========================================================\n")


def cmd_lock_earfcn(
    modem: RG500LModem,
    earfcn: int,
    pci: Optional[int] = None,
    rat: int = 7,
    mode: int = 3,
    rat_mode: Optional[str] = "4g",
    cycle: bool = True,
    wait_check: float = 5.0,
) -> None:
    if rat == 7:
        info = earfcn_to_info(earfcn)
        if info:
            print(f"Alvo 4G: EARFCN {earfcn} -> {info[0].name} ({info[1]:.2f} MHz)")
        else:
            print(f"Aviso: EARFCN {earfcn} não está na tabela padrão LTE.")
    pci_txt = f"PCI={pci}" if pci is not None else "SEM TRAVAR PCI (livre)"
    print(f"Aplicando lock: RAT={rat}, canal={earfcn}, {pci_txt}, mode={mode} ({'idle+conectado' if mode == 3 else 'idle'})...")
    res = modem.lock_earfcn(earfcn=earfcn, pci=pci, rat=rat, mode=mode, rat_mode=rat_mode, cycle_radio=cycle)
    print(f"  Comando : {res['lock_cmd']}")
    print(f"  Resposta: {res['lock_resp']}")
    print(f"  Estado  : {res['verify']}")
    if cycle and wait_check > 0:
        print(f"Aguardando {wait_check:.0f}s para verificar registro...")
        time.sleep(wait_check)
        st = modem.get_status()
        print(f"  Registro: {st['cereg'].splitlines()[0] if st['cereg'] else '-'} | CSQ: {st['csq'].splitlines()[0] if st['csq'] else '-'}")
        print_cells_table(st["cells"])


def cmd_lock_5g(
    api: Optional[TPLinkGDPRClient],
    modem: RG500LModem,
    nrarfcn: int,
    pci: int,
    band: int,
    scs: int = 30,
) -> None:
    if not api:
        raise RuntimeError("5G Cell Lock precisa da API Web /superadmin autenticada.")
    print(f"Aplicando 5G SA Cell Lock via DEV2_LTE_5G_CELL_LOCK: NR-ARFCN={nrarfcn}, PCI={pci}, Band=n{band}, SCS={scs}kHz...")
    modem.at("AT+EMMCHLCK=0")
    res = api.set_web_5g_cell_lock(enable=True, nrarfcn=nrarfcn, pci=pci, band=band, scs=scs)
    print("Resposta Web API:", json.dumps(res))


def cmd_lock_bands(
    modem: RG500LModem,
    lte_spec: Optional[str],
    nr_spec: Optional[str],
    umts_spec: Optional[str],
    cycle: bool = True,
) -> None:
    lte_b = parse_band_list(lte_spec, "B") if lte_spec is not None else None
    nr_b = parse_band_list(nr_spec, "N") if nr_spec is not None else None
    umts_b = parse_band_list(umts_spec, "W") if umts_spec is not None else None
    res = modem.lock_bands(lte_bands=lte_b, nr_bands=nr_b, umts_bands=umts_b, cycle_radio=cycle)
    print(f"Comando : {res['cmd']}")
    print(f"Resposta: {res['resp']}")
    b = res.get("bands") or {}
    print(f"Bandas ativas -> 3G: {b.get('umts')} | 4G: {b.get('lte')} | 5G: {b.get('nr')}")


def cmd_unlock(
    api: Optional[TPLinkGDPRClient],
    modem: RG500LModem,
    target_rat: Optional[str] = None,
    keep_bands: bool = False,
) -> None:
    print("Removendo AT+EMMCHLCK, AT+EPRATL e PLMN manual...")
    u = modem.unlock_cell(cycle_radio=False)
    print("  AT+EMMCHLCK=0 ->", u["unlock_resp"])
    extra_outs = modem.at_batch(["AT+EPRATL=0", "AT+COPS=0"])
    print("  AT+EPRATL=0 ->", extra_outs[0])
    print("  AT+COPS=0   ->", extra_outs[1])
    if api:
        try:
            with api.session():
                api.set_web_4g_cell_lock(enable=False)
                api.set_web_5g_cell_lock(enable=False)
            print("  Web UI 4G/5G Cell Lock desativados.")
        except Exception as exc:
            print(f"  [aviso] Web UI unlock: {exc}")
    if not keep_bands:
        print("Restaurando todas as bandas de fábrica (AT+EPBSEH)...")
        rb = modem.restore_all_bands(cycle_radio=False)
        print("  EPBSEH ->", rb["resp"])
    if target_rat:
        print(f"Definindo RAT para '{target_rat}'...")
        print("  AT+ERAT ->", modem.set_rat(target_rat))
    print("Reiniciando rádio (CFUN 4 -> 1)...")
    modem.cycle_radio(wait=1.5)
    time.sleep(4)
    cmd_status(api, modem)


def cmd_scan_bands(modem: RG500LModem, bands_spec: str, dwell: float) -> None:
    bands = parse_band_list(bands_spec, "B")
    if not bands:
        raise ValueError("Informe ao menos uma banda LTE válida (ex.: B1,B3,B7,B28).")
    safe_dwell = max(2.0, min(15.0, float(dwell)))
    print(f"Varrendo bandas 4G LTE: {', '.join(f'B{b}' for b in bands)} (dwell={safe_dwell}s por banda)...")
    print("Aviso: a conexão celular será interrompida brevemente durante o scan e restaurada ao final.\n")
    found = modem.scan_lte_bands(bands=bands, dwell=safe_dwell)
    print("\n================ RESULTADO DO SCAN 4G ================")
    for b, cells in found.items():
        print(f"\n[Banda B{b}] ({len(cells)} célula(s)):")
        print_cells_table(cells)
    print("======================================================")


def cmd_monitor(api: Optional[TPLinkGDPRClient], modem: RG500LModem, interval: float) -> None:
    safe_iv = max(1.0, min(60.0, float(interval)))
    print(f"Monitorando sinal via SSH (CA + células, sem polling HTTP) a cada {safe_iv:.1f}s (Ctrl+C para sair)...")
    try:
        while True:
            print("\033[2J\033[H", end="", flush=True)
            print(f"Atualizado em: {time.strftime('%Y-%m-%d %H:%M:%S')}")
            cmd_status(None, modem)
            time.sleep(safe_iv)
    except KeyboardInterrupt:
        print("\nMonitor encerrado.")


VALID_160_CHANNELS = (36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128)


def cmd_wifi_160(
    modem: RG500LModem,
    channel: int = 36,
    reprime: bool = False,
    revert: bool = False,
    status_only: bool = False,
) -> None:
    """Aplica, consulta ou reverte a receita BASE 2 (100% RAM) para Wi-Fi 5 GHz 160 MHz (<1% PER)."""
    if status_only:
        out = modem.run_shell(
            [
                'mount | grep "/var/run/misc/misc_ro"',
                '[ -f /tmp/nx620v_160_t4_primed ] && echo "T4_PRIMED=1" || echo "T4_PRIMED=0"',
                '[ -f /tmp/nx620v_160_t4_primed_cen50 ] && echo "T4_PRIMED_CEN50=1" || echo "T4_PRIMED_CEN50=0"',
                '[ -f /tmp/nx620v_160_t4_primed_cen114 ] && echo "T4_PRIMED_CEN114=1" || echo "T4_PRIMED_CEN114=0"',
                '[ -f /tmp/nx620v_160_e0_primed_cen50 ] && echo "E0_PRIMED_CEN50=1" || echo "E0_PRIMED_CEN50=0"',
                '[ -f /tmp/nx620v_160_e0_primed_cen114 ] && echo "E0_PRIMED_CEN114=1" || echo "E0_PRIMED_CEN114=0"',
                "/usr/sbin/iwpriv rai0 mac 002456ac",
                'grep -E "^(Channel|VHT_BW|TxPower|HT_TxStream|DisableCalFree|ETxBfEnCond|ITxBfEn|SKUenable)=" /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat',
                "/usr/sbin/iwpriv rai0 e2p 52",
                "/usr/sbin/iwpriv rai0 e2p 190",
                "/usr/sbin/iwpriv rai0 e2p 197",
                "/usr/sbin/iwconfig rai0",
                "/usr/sbin/iwpriv rai0 stat | grep -E 'CurrentTemperature|Tx success|Tx fail|Rx with CRC|Last TX Rate'",
            ],
            timeout=18.0,
        )
        print(out.strip())
        return

    if revert:
        print("Desmontando tmpfs de /var/run/misc/misc_ro e agendando restauração 5 GHz stock (80 MHz, seguro via Wi-Fi)...")
        script = """#!/bin/sh
trap '' HUP
PATH=/usr/sbin:/sbin:/usr/bin:/bin
export PATH
if mount | grep -q "tmpfs on /var/run/misc/misc_ro"; then umount /var/run/misc/misc_ro 2>/dev/null || true; fi
rm -rf /tmp/nx620v_misc_ro_orig /tmp/nx620v_160_t4_primed /tmp/nx620v_160_t4_primed_cen50 /tmp/nx620v_160_t4_primed_cen114 /tmp/nx620v_160_e0_primed_cen50 /tmp/nx620v_160_e0_primed_cen114 /tmp/nx_precal_bridge.ko /tmp/nx_dpd_identity.bin /tmp/nx620v_b1.dat.base /tmp/nx620v_160.status
DLM0=$(/usr/sbin/iwpriv rai0 mac 00245698 2>/dev/null | awk -F: '{gsub(/[^0-9A-Fa-f]/,"",$NF); print tolower($NF)}' | tail -n 1)
if [ "$DLM0" = "00000302" ]; then /usr/sbin/iwpriv rai0 mac 002456ac=00000020 >/dev/null 2>&1 || true; fi
DAT_FILE="/var/Wireless/RT2860AP/mt7915.dbdc.b1.dat"
sed -i 's/^VHT_BW=.*/VHT_BW=1;1;1;1;1;1;1/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^HT_TxStream=.*/HT_TxStream=4/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^HT_RxStream=.*/HT_RxStream=4/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^HT_MpduDensity=.*/HT_MpduDensity=5/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^MuOfdmaDlEnable=.*/MuOfdmaDlEnable=1/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^MuMimoDlEnable=.*/MuMimoDlEnable=1/' "$DAT_FILE" 2>/dev/null || true
sed -i 's/^TxBurst=.*/TxBurst=0/' "$DAT_FILE" 2>/dev/null || true
if grep -q '^DisableCalFree=' "$DAT_FILE" 2>/dev/null; then sed -i 's/^DisableCalFree=.*/DisableCalFree=0/' "$DAT_FILE"; fi
UP_IFACES=$(/sbin/ifconfig 2>/dev/null | awk '/^(rai|apclii|wdsi|meshi)[0-9]+[ \\t]/ {print $1}')
for ifc in $UP_IFACES; do [ "$ifc" = "rai0" ] && continue; /sbin/ifconfig "$ifc" down 2>/dev/null || true; done
/sbin/ifconfig rai0 down 2>/dev/null || true
sleep 2
/sbin/ifconfig rai0 up 2>/dev/null || true
for ifc in $UP_IFACES; do [ "$ifc" = "rai0" ] && continue; /sbin/ifconfig "$ifc" up 2>/dev/null || true; done
"""
        out = modem.run_shell(
            [
                "cat << 'NXREV_EOF' > /tmp/nx620v_revert_160.sh",
                script,
                "NXREV_EOF",
                "chmod +x /tmp/nx620v_revert_160.sh",
                "(/bin/sh /tmp/nx620v_revert_160.sh </dev/null >/tmp/nx620v_revert_160.log 2>&1 &)",
                "sleep 1; echo REVERT_DISPATCHED",
            ],
            timeout=15.0,
        )
        print("OK! Restauração disparada no roteador (aguarde ~10 s)." if "REVERT_DISPATCHED" in out else out.strip())
        return

    if channel not in VALID_160_CHANNELS:
        raise ValueError(f"Canal {channel} não suporta 160 MHz contíguo (use 36..64 ou 100..128).")

    fp = "1" if reprime else "0"
    cen160 = 114 if channel >= 100 else 50
    cen80 = 42 if channel <= 48 else (58 if channel <= 64 else (106 if channel <= 112 else 122))
    ext_cha = 1 if channel in (36, 44, 52, 60, 100, 108, 116, 124) else 3
    script = f"""#!/bin/sh
trap '' HUP
PATH=/usr/sbin:/sbin:/usr/bin:/bin
export PATH
TARGET_CH={channel}
CEN160={cen160}
CEN80={cen80}
EXT_CHA={ext_cha}
FORCE_REPRIME={fp}
MISC_DIR="/var/run/misc/misc_ro"
MISC_BAK="/tmp/nx620v_misc_ro_orig"
E2P_FILE="$MISC_DIR/0x01A40000"
E2P_ORIG="$MISC_BAK/0x01A40000"
DAT_FILE="/var/Wireless/RT2860AP/mt7915.dbdc.b1.dat"
DAT_BASE="/tmp/nx620v_b1.dat.base"
PRIMED_FLAG="/tmp/nx620v_160_t4_primed"
PRIMED_BLK_FLAG="/tmp/nx620v_160_t4_primed_cen{cen160}"
STATUS_FILE="/tmp/nx620v_160.status"
LOCK_DIR="/tmp/nx620v_160.lockdir"
if [ -d "$LOCK_DIR" ]; then
    OLD_PID=$(cat "$LOCK_DIR/pid" 2>/dev/null || echo "")
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then exit 0; fi
    rm -rf "$LOCK_DIR"
fi
mkdir -p "$LOCK_DIR" || exit 1
echo $$ > "$LOCK_DIR/pid"
trap 'rm -rf "$LOCK_DIR"' EXIT INT TERM
set_status() {{ echo "STATE=$1" > "$STATUS_FILE"; echo "CHANNEL=$TARGET_CH" >> "$STATUS_FILE"; [ -n "$2" ] && echo "DETAIL=$2" >> "$STATUS_FILE"; }}
set_kv() {{ if grep -q "^$1=" "$DAT_FILE" 2>/dev/null; then sed -i "s/^$1=.*/$1=$2/" "$DAT_FILE"; else echo "$1=$2" >> "$DAT_FILE"; fi; }}
wait_dfs_cac_done() {{
    w=0
    while [ "$w" -lt 95 ]; do
        M="NXCAC_$$_$w"
        echo "$M" > /dev/kmsg 2>/dev/null || true
        /usr/sbin/iwpriv rai0 set ShowDfsRDMode=1 >/dev/null 2>&1 || true
        sleep 1
        RDM=$(dmesg | tail -n 80 | awk -v m="$M" 'index($0,m){{f=1;next}} f{{print}}' | grep -E 'RDMode\\[0\\]=0|RDMode: 0' || true)
        [ -n "$RDM" ] && return 0
        sleep 4; w=$((w + 5))
    done
    return 1
}}
get_5g_up_ifaces() {{ /sbin/ifconfig 2>/dev/null | awk '/^(rai|apclii|wdsi|meshi)[0-9]+[ \\t]/ {{print $1}}'; }}
down_all_5g() {{ for ifc in $1; do [ "$ifc" = "rai0" ] && continue; /sbin/ifconfig "$ifc" down 2>/dev/null || true; done; /sbin/ifconfig rai0 down 2>/dev/null || true; }}
up_all_5g() {{ /sbin/ifconfig rai0 up 2>/dev/null || true; for ifc in $1; do [ "$ifc" = "rai0" ] && continue; /sbin/ifconfig "$ifc" up 2>/dev/null || true; done; }}
if mount | grep -q "tmpfs on $MISC_DIR" && [ ! -f "$E2P_ORIG" ]; then umount "$MISC_DIR" 2>/dev/null || exit 10; fi
if ! mount | grep -q "tmpfs on $MISC_DIR"; then
    rm -rf "$MISC_BAK"; mkdir -p "$MISC_BAK"
    cp -a "$MISC_DIR/." "$MISC_BAK/" || exit 11
    mount -t tmpfs -o size=2M tmpfs "$MISC_DIR" || exit 12
    cp -a "$MISC_BAK/." "$MISC_DIR/" || exit 13
fi
mount | grep -q "tmpfs on $MISC_DIR" && [ -f "$E2P_ORIG" ] || exit 14
UP_IFACES=$(get_5g_up_ifaces)
case " $UP_IFACES " in *" rai0 "*) ;; *) UP_IFACES="rai0 $UP_IFACES" ;; esac
cp "$DAT_FILE" "$DAT_BASE"
if [ "$FORCE_REPRIME" = "1" ] || [ ! -f "$PRIMED_BLK_FLAG" ]; then
    set_status "PRIMING_T4" "calibrando SRAM N9 legalmente pos-CAC DFS (CH $TARGET_CH / cen $CEN160)"
    cp "$E2P_ORIG" "$E2P_FILE"; chmod 644 "$E2P_FILE"
    echo -ne "\\x00" | dd of="$E2P_FILE" bs=1 seek=$((0x196)) conv=notrunc 2>/dev/null
    echo -ne "\\x00" | dd of="$E2P_FILE" bs=1 seek=$((0x197)) conv=notrunc 2>/dev/null
    echo -ne "\\x00" | dd of="$E2P_FILE" bs=1 seek=$((0x198)) conv=notrunc 2>/dev/null
    set_kv AutoChannelSelect 0; set_kv Channel "$TARGET_CH"; set_kv HT_BW 1; set_kv VHT_BW "2;2;2;2;2;2;2"
    set_kv HT_TxStream 2; set_kv HT_RxStream 2; set_kv IEEE80211H 1; set_kv DfsEnable 1; set_kv DisableCalFree 0
    down_all_5g "$UP_IFACES"; sleep 2; /sbin/ifconfig rai0 up 2>/dev/null || true; sleep 2
    wait_dfs_cac_done || true
    sleep 1
    /usr/sbin/iwpriv rai0 set PhyChannel="1-1-1-2-$EXT_CHA-$TARGET_CH-$CEN80-0-2-2-$CEN80-0" >/dev/null 2>&1 || true; sleep 1
    /usr/sbin/iwpriv rai0 set PhyChannel="1-1-2-3-$EXT_CHA-$TARGET_CH-$CEN160-0-2-3-$CEN160-0" >/dev/null 2>&1 || true; sleep 2
    touch "$PRIMED_FLAG" "$PRIMED_BLK_FLAG"
fi
set_status "APPLYING_160" "aplicando 160 MHz CH $TARGET_CH"
cp "$DAT_BASE" "$DAT_FILE"; cp "$E2P_ORIG" "$E2P_FILE"; chmod 644 "$E2P_FILE"
echo -ne "\\x96" | dd of="$E2P_FILE" bs=1 seek=$((0x52)) conv=notrunc 2>/dev/null
echo -ne "\\x00" | dd of="$E2P_FILE" bs=1 seek=$((0x197)) conv=notrunc 2>/dev/null
set_kv AutoChannelSelect 0; set_kv Channel "$TARGET_CH"; set_kv HT_BW 1; set_kv VHT_BW "2;2;2;2;2;2;2"
set_kv HT_TxStream 2; set_kv HT_RxStream 2; set_kv IEEE80211H 1; set_kv DfsEnable 1; set_kv DisableCalFree 1
set_kv HT_MpduDensity 0; set_kv MuOfdmaDlEnable 0; set_kv MuMimoDlEnable 0; set_kv TxBurst 1
down_all_5g "$UP_IFACES"; sleep 2; up_all_5g "$UP_IFACES"; sleep 3
MARK="NX160CHK_$$"
echo "$MARK" > /dev/kmsg 2>/dev/null || true
/usr/sbin/iwpriv rai0 show devinfo >/dev/null 2>&1 || true
WDEV0=$(dmesg | tail -n 450 | awk -v m="$MARK" 'index($0,m){{f=1;next}} f{{print}}' | awk '/wdev\\(0\\)/{{p=1;next}} /wdev\\([1-9]\\)/{{p=0}} p{{print}}')
if ! echo "$WDEV0" | grep -q "160C" || ! echo "$WDEV0" | grep -qE "channel[[:space:]]*:[[:space:]]*$TARGET_CH$"; then
    /usr/sbin/iwpriv rai0 set HtBw=1 >/dev/null 2>&1 || true
    /usr/sbin/iwpriv rai0 set VhtBw=2 >/dev/null 2>&1 || true
    /usr/sbin/iwpriv rai0 set Channel="$TARGET_CH" >/dev/null 2>&1 || true
fi
set_status "DONE" "ch=$TARGET_CH"
"""
    out = modem.run_shell(
        [
            "cat << 'NX160_EOF' > /tmp/nx620v_apply_160.sh",
            script,
            "NX160_EOF",
            "chmod +x /tmp/nx620v_apply_160.sh",
            "(/bin/sh /tmp/nx620v_apply_160.sh </dev/null >/tmp/nx620v_160.log 2>&1 &)",
            "sleep 1; echo APPLY_160_DISPATCHED",
        ],
        timeout=15.0,
    )
    if "APPLY_160_DISPATCHED" not in out:
        raise RuntimeError(f"Falha ao disparar calibração 160 MHz: {out.strip()}")
    cen = 114 if channel >= 100 else 50
    print(f"OK! Calibração 160 MHz disparada em background no roteador (CH {channel}, centro {cen}).")
    print("Aguarde ~85 s (calibração em RAM + CAC DFS 65 s) — seguro mesmo conectado via Wi-Fi.")
    print("Use `python cli/nx620v_suite.py wifi-160 --status` após a reconexão para confirmar.")


_DIAG_SECRET_RE = re.compile(r"(psk|pass|key\d*str|secret|pin|token|radius|pmk|wep|defaultkey)", re.I)
_DIAG_MAC_RE = re.compile(r"\b([0-9a-fA-F]{2}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}):[0-9a-fA-F]{2}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\b")


def _diag_mask_mac(s: str) -> str:
    return _DIAG_MAC_RE.sub(r"\1:**:**:**", s or "")


def _diag_mask_ssid(s: str) -> str:
    t = (s or "").strip()
    return "***" if len(t) <= 2 else f"{t[:2]}***({len(t)})"


def _diag_sanitize_dat(raw: str, redact_ssid: bool = False) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for ln in (raw or "").splitlines():
        line = ln.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = [p.strip() for p in line.split("=", 1)]
        if _DIAG_SECRET_RE.search(k):
            out[k] = "***REDACTED***" if v else ""
        elif redact_ssid and re.match(r"^SSID\d*$", k, re.I):
            out[k] = _diag_mask_ssid(v) if v else ""
        else:
            out[k] = v
    return out


def _diag_parse_e2p(raw: str) -> Dict[str, str]:
    return {m.group(1).lower(): m.group(2).lower() for m in re.finditer(r"\[(0x[0-9a-fA-F]+)\]\s*:\s*(0x[0-9a-fA-F]+)", raw or "")}


def _diag_parse_stat(raw: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for ln in (raw or "").splitlines():
        if "CurrentTemperature" in ln:
            m = re.search(r"=\s*(-?\d+)", ln)
            if m:
                out["temp_c"] = int(m.group(1))
        elif "Tx success" in ln:
            m = re.search(r"=\s*(\d+)", ln)
            if m:
                out["tx_success"] = int(m.group(1))
        elif "Tx fail count" in ln:
            m = re.search(r"=\s*(\d+)(?:.*?PER=([0-9.]+)%)?", ln)
            if m:
                out["tx_fail"] = int(m.group(1))
                if m.group(2) is not None:
                    out["tx_per_pct"] = float(m.group(2))
        elif "Rx success" in ln:
            m = re.search(r"=\s*(\d+)", ln)
            if m:
                out["rx_success"] = int(m.group(1))
        elif "Rx with CRC" in ln:
            m = re.search(r"=\s*(\d+)(?:.*?PER=([0-9.]+)%)?", ln)
            if m:
                out["rx_crc"] = int(m.group(1))
                if m.group(2) is not None:
                    out["rx_per_pct"] = float(m.group(2))
        elif "Channel Utilization" in ln:
            m = re.search(r"=\s*(\d+)", ln)
            if m:
                out["channel_util_pct"] = int(m.group(1))
    return out


def _diag_parse_devinfo(raw: str) -> Dict[str, Any]:
    lines = (raw or "").splitlines()
    start_idx = -1
    for i, ln in enumerate(lines):
        if "wdev(0)" in ln or ("5GHz band" in ln and "wdev(" not in ln):
            start_idx = i
    out: Dict[str, Any] = {"bw": None, "bw_raw": None, "channel": None, "cen_ch": None, "vht_bw": None, "is_160mhz": False}
    if start_idx < 0:
        return out
    for ln in lines[start_idx + 1 :]:
        if re.search(r"\bwdev\([1-9]\)", ln):
            break
        m = re.search(r"\b(?:ch|channel)\s*:\s*(\d+)", ln)
        if m and out["channel"] is None:
            out["channel"] = int(m.group(1))
        m = re.search(r"\bcen_ch1?\s*:\s*(\d+)", ln)
        if m and out["cen_ch"] is None:
            out["cen_ch"] = int(m.group(1))
        m = re.search(r"\bvht_bw\s*:\s*\((\d+)", ln)
        if m:
            out["vht_bw"] = int(m.group(1))
        m = re.search(r"\bbw\s*:\s*([0-9/A-Za-z+]+)", ln)
        if m:
            bwr = m.group(1).strip()
            out["bw_raw"] = bwr
            for tag in ("160", "80", "40", "20"):
                if tag in bwr:
                    out["bw"] = f"{tag}MHz"
                    out["is_160mhz"] = tag == "160"
                    break
    return out


def _diag_parse_stainfo(raw: str, redact_mac: bool = False) -> List[Dict[str, Any]]:
    clients: List[Dict[str, Any]] = []
    pat = re.compile(
        r"([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})\s+\S+\s+(\d+)\s+(\d+)\s+\d+\s+\d+\s+\d+\s+\d+\s+"
        r"(-?\d+/-?\d+(?:/-?\d+)*)\s+(\S+)\s+(\d+M/\d+M)\s*(\S+)\s+(\S+)\s+\S+\s+\d+\s+(\d+/\d+)"
    )
    for ln in (raw or "").splitlines():
        m = pat.search(ln)
        if not m:
            continue
        mac = _diag_mask_mac(m.group(1).lower()) if redact_mac else m.group(1).lower()
        bw_tx, bw_rx = m.group(6).split("/", 1)
        mcs = m.group(7).split("/", 1)
        gi = m.group(8).split("/", 1)
        rates = m.group(9).split("/", 1)
        clients.append({
            "mac": mac,
            "aid": int(m.group(2)),
            "wcid": int(m.group(3)),
            "rssi_chains": m.group(4),
            "phy_mode": m.group(5),
            "tx_bw": bw_tx,
            "rx_bw": bw_rx,
            "tx_mcs": mcs[0],
            "rx_mcs": mcs[1] if len(mcs) > 1 else "",
            "tx_gi": gi[0],
            "rx_gi": gi[1] if len(gi) > 1 else "",
            "tx_phy_mbps": int(rates[0]) if rates[0].isdigit() else None,
            "rx_phy_mbps": int(rates[1]) if len(rates) > 1 and rates[1].isdigit() else None,
        })
    return clients


def _diag_parse_mib(raw: str) -> Dict[str, Any]:
    text = (raw or "").split("Band 1 MIB Status", 1)[0]
    res: Dict[str, Any] = {}
    for k, pat in [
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
    ]:
        m = re.search(pat, text)
        if m:
            res[k] = int(m.group(1), 16)
    if res.get("ampdu_cnt") and res.get("ampdu_mpdu_cnt"):
        res["mpdus_per_ampdu"] = round(res["ampdu_mpdu_cnt"] / res["ampdu_cnt"], 1)
    m_per = re.search(r"AMPDU MPDU PER\s*=\s*([0-9.]+)%", text)
    if m_per:
        res["ampdu_mpdu_per_pct"] = float(m_per.group(1))
    return res


def _diag_parse_wtbl(raw: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, pat in [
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
        m = re.search(pat, raw or "")
        if m:
            val = m.group(1).strip()
            out[k] = int(val) if re.fullmatch(r"-?\d+", val) else val
    rates = re.findall(r"(Rate[1-4]\([^)]+\):[^\r\n]+)", raw or "")
    if rates:
        out["rates_1_4"] = [r.strip() for r in rates[:4]]
    return out


def _diag_parse_survey(raw: str, redact_ssid: bool = False, redact_mac: bool = False) -> Dict[str, Any]:
    pat = re.compile(r"^\s*(\d+)\s+(\d+)\s+(.*?)\s+([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})\s+(\S+)\s+(-?\d+)\s+(\S+)\s+(\S+)")
    nets: List[Dict[str, Any]] = []
    ch_counts: Dict[int, int] = {}
    for ln in (raw or "").splitlines():
        m = pat.match(ln)
        if not m:
            continue
        ch = int(m.group(2))
        ssid = m.group(3).strip()
        bssid = m.group(4).lower()
        nets.append({
            "idx": int(m.group(1)),
            "channel": ch,
            "ssid": _diag_mask_ssid(ssid) if (redact_ssid and ssid) else ssid,
            "bssid": _diag_mask_mac(bssid) if redact_mac else bssid,
            "security": m.group(5),
            "signal": int(m.group(6)),
            "mode": m.group(7),
            "ext_ch": m.group(8),
        })
        ch_counts[ch] = ch_counts.get(ch, 0) + 1
    return {"count": len(nets), "channel_counts": ch_counts, "networks": nets}


def _diag_build_hints(bundle: Dict[str, Any]) -> List[str]:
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
        same_ch = [
            n for n in sv["networks"]
            if n.get("channel") == ch and (int(n.get("signal", 0)) >= 25 if int(n.get("signal", 0)) >= 0 else int(n.get("signal", -100)) > -75)
        ]
        if same_ch:
            hints.append(f"Há {len(same_ch)} rede(s) vizinha(s) forte(s) no canal primário CH {ch} — testar CH 48 ou CH 100 pode ganhar +100 Mbps.")
    if not hints:
        hints.append("Configuração 160 MHz, calibração e telemetria dentro do esperado.")
    return hints


def _load_speedtest_mod():
    mod_path = Path(__file__).resolve().parent.parent / "web" / "backend" / "speedtest_service.py"
    if not mod_path.is_file():
        raise RuntimeError(f"Módulo speedtest_service.py não encontrado em {mod_path}")
    spec = importlib.util.spec_from_file_location("_nx_speedtest_service", str(mod_path))
    if not spec or not spec.loader:
        raise RuntimeError("Não foi possível carregar speedtest_service.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _ModemSSHBridgeAdapter:
    """Adapta RG500LModem (cli/modem_at.py) para a interface de PersistentSSHBridge usada em speedtest_service."""

    def __init__(self, modem: RG500LModem):
        self._modem = modem
        self.host = modem.host

    def ensure_connected(self) -> None:
        return None

    def get_credentials(self) -> tuple[str, str, str, int]:
        return (self._modem.host, self._modem.user, self._modem.password, int(getattr(self._modem, "port", 22) or 22))

    def run_shell(self, command: str, timeout: float = 20.0, retry: bool = False) -> str:
        return self._modem.run_shell([command], timeout=timeout)


def cmd_wan_speedtest(
    modem: RG500LModem,
    *,
    install: bool = False,
    reinstall: bool = False,
    uninstall: bool = False,
    list_servers: bool = False,
    server_id: Optional[int] = None,
    iface: str = "",
    accept_license: bool = False,
    as_json: bool = False,
) -> Dict[str, Any]:
    """Executa Speedtest WAN (Ookla CLI aarch64 em /data/nx620v/) direto pela interface Quectel ccmni*."""
    spd = _load_speedtest_mod()
    bridge = _ModemSSHBridgeAdapter(modem)

    if uninstall:
        st = spd.remove_ookla_from_router(bridge)
        if as_json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            print("Ookla Speedtest CLI removido de /data/nx620v/.")
        return st

    if install or reinstall:
        if not accept_license:
            raise RuntimeError(
                "Para instalar/usar o Ookla Speedtest CLI (proprietário, uso pessoal/não-comercial), "
                "passe --accept-license confirmando aceite da EULA/GDPR (https://www.speedtest.net/about/eula)."
            )
        if not as_json:
            print("Baixando release oficial aarch64 (SHA-256) e instalando em /data/nx620v/...")
        st = spd.install_ookla_on_router(bridge, force=reinstall)
        if as_json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            print(f"Instalado com sucesso em {st['remote_path']} (v{st['version']}, /data livre: {st.get('data_free_mb')} MB).")
        return st

    st = spd.get_ookla_status(bridge, eula_accepted=accept_license)
    if not st["installed"]:
        raise RuntimeError(
            "Ookla Speedtest CLI não está instalado em /data/nx620v/. "
            "Execute: python cli/nx620v_suite.py wan-speedtest --install --accept-license"
        )
    if not accept_license:
        raise RuntimeError(
            "Passe --accept-license para confirmar aceite da EULA/GDPR da Ookla (https://www.speedtest.net/about/eula)."
        )

    if list_servers:
        servers = spd.list_nearby_ookla_servers(bridge, refresh=True, iface=iface)
        if as_json:
            print(json.dumps({"servers": servers}, ensure_ascii=False, indent=2))
        else:
            print(f"Servidores Ookla próximos ({len(servers)}):")
            for s in servers:
                print(f"  [{s['id']:>6}] {s['name']} — {s['location']}, {s['country']} ({s['host']})")
        return {"servers": servers}

    if not as_json:
        print(
            f"Iniciando Speedtest WAN Ookla no NX620v (CPU 2,0 GHz + Fan TURBO, iface={iface or st.get('wan_iface') or 'auto'}"
            + (f", server_id={server_id}" if server_id else ", servidor=auto")
            + ")..."
        )

    last_phase = [""]

    def _on_ev(ev: Dict[str, Any]) -> None:
        if as_json:
            return
        et = ev.get("type")
        if et == "start":
            srv = ev.get("server") or {}
            print(f"  Servidor : {srv.get('name')} — {srv.get('location')} (#{srv.get('id')}) | ISP: {ev.get('isp')} | Iface: {ev.get('interface')}")
        elif et == "ping" and last_phase[0] != "ping":
            last_phase[0] = "ping"
            print(f"  Ping     : {ev.get('latency_ms')} ms (jitter {ev.get('jitter_ms')} ms)...", end="\r", flush=True)
        elif et == "download":
            last_phase[0] = "download"
            print(f"  Download : {ev.get('mbps'):>7.1f} Mbps ({int((ev.get('progress') or 0) * 100):>3}%)   ", end="\r", flush=True)
        elif et == "upload":
            if last_phase[0] == "download":
                print()
            last_phase[0] = "upload"
            print(f"  Upload   : {ev.get('mbps'):>7.1f} Mbps ({int((ev.get('progress') or 0) * 100):>3}%)   ", end="\r", flush=True)

    res = spd.run_wan_speedtest(
        ssh_bridge=bridge,
        server_id=server_id,
        iface=iface,
        use_boost=True,
        on_event=_on_ev,
    )
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return res

    print()
    ping = res.get("ping") or {}
    dl = res.get("download") or {}
    ul = res.get("upload") or {}
    srv = res.get("server") or {}
    print(f"\n=== Speedtest WAN Quectel ({res.get('iface')}) — {res.get('isp')} ===")
    print(f"  Servidor  : {srv.get('name')} — {srv.get('location')}, {srv.get('country')} (#{srv.get('id')})")
    print(
        f"  Ping      : {ping.get('latency_ms')} ms (jitter {ping.get('jitter_ms')} ms, "
        f"min {ping.get('low_ms')} / max {ping.get('high_ms')} ms)"
        + (f" | Perda: {res.get('packet_loss')}%" if res.get("packet_loss") is not None else "")
    )
    print(
        f"  Download  : {dl.get('mbps')} Mbps ({(dl.get('bytes') or 0) / 1e6:.1f} MB) | "
        f"Latência carga: {dl.get('latency_iqm')} ms"
    )
    print(
        f"  Upload    : {ul.get('mbps')} Mbps ({(ul.get('bytes') or 0) / 1e6:.1f} MB) | "
        f"Latência carga: {ul.get('latency_iqm')} ms"
    )
    rf = res.get("rf_snapshot") or {}
    if rf.get("cpu_busy_pct") is not None:
        print(f"  CPU NX620v: {rf['cpu_busy_pct']}% (boost 2,0 GHz + Fan TURBO restaurados)")
    if res.get("result_url"):
        print(f"  Resultado : {res['result_url']}")
    return res


def cmd_wifi_speedtest(
    modem: RG500LModem,
    host: str,
    secs: int = 5,
    streams: int = 4,
    mode: str = "both",
    iface: str = "rai0",
) -> Dict[str, Any]:
    """Executa Speedtest LAN (PC <-> NX620v) subindo nx_speedd sob demanda na RAM."""
    spd = _load_speedtest_mod()
    print(f"Iniciando Speedtest LAN ({mode.upper()}, {secs}s, {streams} fluxos) contra {host} ({iface})...")
    res = spd.run_lan_speedtest(
        host=host,
        run_shell_fn=lambda cmd, timeout=10.0: modem.run_shell([cmd], timeout=timeout),
        duration_secs=secs,
        streams=streams,
        mode=mode,
        iface=iface,
    )
    ping = res.get("ping") or {}
    print(f"\n=== Speedtest LAN PC <-> {host} ({iface}) ===")
    print(f"  Ping LAN  : {ping.get('median_ms', '-')} ms (min {ping.get('min_ms', '-')} / max {ping.get('max_ms', '-')} ms)")
    dl = res.get("download")
    if dl:
        print(
            f"  Download  : {dl['mbps']} Mbps ({dl['bytes'] / 1e6:.1f} MB / {dl['elapsed_sec']}s) | "
            f"TX PER={dl.get('delta_tx_per_pct', '-')}% | {dl.get('bytes_per_mpdu', '-')} B/MPDU | "
            f"CPU={dl.get('cpu_busy_pct', '-')}% | {dl.get('temp_c', '-')}°C"
        )
    ul = res.get("upload")
    if ul:
        print(
            f"  Upload    : {ul['mbps']} Mbps ({ul['bytes'] / 1e6:.1f} MB / {ul['elapsed_sec']}s) | "
            f"RX PER={ul.get('delta_rx_per_pct', '-')}% | CPU={ul.get('cpu_busy_pct', '-')}% | {ul.get('temp_c', '-')}°C"
        )
    for sta in res.get("sta_clients") or []:
        print(
            f"  Cliente   : {sta.get('mac')} | {sta.get('tx_bw')}/{sta.get('rx_bw')} | "
            f"MCS {sta.get('tx_mcs')}/{sta.get('rx_mcs')} | PHY {sta.get('tx_phy_mbps')}/{sta.get('rx_phy_mbps')} Mbps | "
            f"RSSI {sta.get('rssi_chains')}"
        )
    return res


def cmd_wifi_diag(
    modem: RG500LModem,
    output: Optional[str] = None,
    load_secs: int = 0,
    include_survey: bool = True,
    redact_ssid: bool = False,
    redact_mac: bool = False,
    load_url: str = "",
    note: str = "",
    use_lan_speedtest: bool = False,
    host: str = "192.168.1.1",
) -> Path:
    """Coleta pacote JSON sanitizado (sem senhas/PSK) de diagnóstico Wi-Fi 5 GHz / 160 MHz."""
    secs = max(0, min(15, int(load_secs or 0)))
    if use_lan_speedtest and secs <= 0:
        secs = 5
    clean_url = (load_url or "").strip()
    if clean_url and not use_lan_speedtest:
        p_url = urllib.parse.urlparse(clean_url)
        if p_url.scheme not in ("http", "https") or not p_url.netloc:
            raise ValueError("load_url inválida: informe uma URL http:// ou https:// válida.")

    ts_utc = datetime.now(timezone.utc)
    default_name = f"nx620v_wifi_diag_{ts_utc.strftime('%Y%m%d_%H%M%S')}.json"
    out_path = Path(output) if output else Path(default_name)
    errors: Dict[str, str] = {}

    def _dmesg_mark(cmd: str, tail_n: int = 350, wait_s: float = 0.25) -> str:
        mark = f"NXDIAG_{uuid.uuid4().hex[:6]}"
        us = max(100000, int(round(wait_s * 1_000_000)))
        sleep_cmd = f"sleep {int(round(wait_s))}" if wait_s >= 1.0 else f"(usleep {us} 2>/dev/null || sleep 1)"
        raw = modem.run_shell(
            [f'echo "{mark}" > /dev/kmsg 2>/dev/null || true; {cmd}; {sleep_cmd}; dmesg | tail -n {int(tail_n)}'],
            timeout=14.0,
        )
        return raw.rsplit(mark, 1)[-1].strip() if mark in raw else raw.strip()

    def _cpu_jiffies() -> List[int]:
        try:
            parts = modem.run_shell(["head -n 1 /proc/stat 2>/dev/null"], timeout=6.0).strip().split()
            return [int(x) for x in parts[1:8] if x.isdigit()] if parts and parts[0] == "cpu" else []
        except Exception:
            return []

    print("Coletando diagnóstico Wi-Fi 5 GHz / 160 MHz (somente leitura em RAM, senhas/PSK removidas)...")
    sys_cmd = (
        'echo "__D_VER__"; cat /etc/platform_ver 2>/dev/null; '
        'echo "__D_VEND__"; cat /etc/vendor_info 2>/dev/null; '
        'echo "__D_UP__"; cat /proc/uptime 2>/dev/null; '
        'echo "__D_CPU__"; '
        'echo "CUR=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null)"; '
        'echo "GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null)"; '
        'echo "__D_HNAT__"; cat /proc/hnat/disabling_hwnat 2>/dev/null; '
        'echo "__D_MNT__"; mount 2>/dev/null | grep -E "misc_ro|Wireless"; '
        'echo "__D_MD5__"; md5sum /var/run/misc/misc_ro/0x01A40000 /tmp/nx620v_misc_ro_orig/0x01A40000 2>/dev/null || true; '
        'echo "T4_PRIMED=$([ -f /tmp/nx620v_160_t4_primed ] && echo 1 || echo 0)"; '
        'echo "T4_PRIMED_50=$([ -f /tmp/nx620v_160_t4_primed_cen50 ] && echo 1 || echo 0)"; '
        'echo "T4_PRIMED_114=$([ -f /tmp/nx620v_160_t4_primed_cen114 ] && echo 1 || echo 0)"; '
        'echo "__D_STAT160__"; cat /tmp/nx620v_160.status 2>/dev/null || true; '
        'echo "__D_LOG160__"; tail -n 120 /tmp/nx620v_160.log 2>/dev/null || true; '
        'echo "__D_E2P_KEY__"; '
        'for off in 52 62 190 196 197 198; do /usr/sbin/iwpriv rai0 e2p $off 2>/dev/null | grep -i "0x"; done; '
        'echo "__D_E2P_DELTA__"; '
        'for off in 2a0 2a2 2a4 2a6 2a8 2aa 2ac 2ae 2b0 2b2 2b4 2b6 2b8 2ba 2bc 2be '
        '2c0 2c2 2c4 2c6 2c8 2ca 2cc 2ce 2d0 2d2 2d4 2d6 2d8 2da 2dc 2de '
        '2e0 2e2 2e4 2e6 2e8 2ea 2ec 2ee 2f0 2f2 2f4 2f6 2f8 2fa 2fc 2fe 300 302 304 306 308 30a '
        '34a 34c 34e 350 352 354 356 358 35a 35c 35e 360 362 364 366 368 36a 36c 36e 370 372 374 376; do '
        '/usr/sbin/iwpriv rai0 e2p $off 2>/dev/null | grep -i "0x"; done; '
        'echo "__D_DAT__"; cat /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat 2>/dev/null || true; '
        'echo "__D_DMESG__"; '
        'dmesg 2>/dev/null | grep -iE "DfsSwitch|Bypass load DPD|MtCmdChannelSwitch|EDCCAInit|Phy_DectectPkt|T/RX stream|DfsCac|RDMode|FWCmdTimeout|assert|Error BandwWidth" | tail -n 120; '
        'echo "__D_END__"'
    )
    raw_sys = modem.run_shell([sys_cmd], timeout=25.0)

    def _sec(tag: str) -> str:
        m = re.search(rf"__D_{tag}__\s*(.*?)(?=__D_[A-Z0-9_]+__|$)", raw_sys, re.S)
        return m.group(1).strip() if m else ""

    dat_sanitized = _diag_sanitize_dat(_sec("DAT"), redact_ssid=redact_ssid)
    e2p_key = _diag_parse_e2p(_sec("E2P_KEY"))
    e2p_rf = _diag_parse_e2p(_sec("E2P_DELTA"))
    cpu_raw = _sec("CPU")
    m_freq = re.search(r"^CUR=(\d+)", cpu_raw, re.M)
    m_gov = re.search(r"^GOV=(\S+)", cpu_raw, re.M)
    up_parts = _sec("UP").split()
    uptime_sec = int(float(up_parts[0])) if up_parts and re.match(r"^\d+(?:\.\d+)?$", up_parts[0]) else None

    devinfo_raw = _dmesg_mark("/usr/sbin/iwpriv rai0 show devinfo >/dev/null 2>&1", tail_n=450)
    driver_5g = _diag_parse_devinfo(devinfo_raw)
    rdmode_raw = _dmesg_mark("/usr/sbin/iwpriv rai0 set ShowDfsRDMode=1 >/dev/null 2>&1", tail_n=120)
    m_rd = re.search(r"RDMode\[0\]=(\d+)|RDMode:\s*(\d+)", rdmode_raw)
    rd_mode = int(m_rd.group(1) or m_rd.group(2)) if m_rd else None
    mec_raw = _dmesg_mark("/usr/sbin/iwpriv rai0 set mec_ctrl=0-2 >/dev/null 2>&1", tail_n=120)
    mec_lines = [ln for ln in mec_raw.splitlines() if any(k in ln for k in ("MEC Ctrl", "PHY Rate", "BA 64", "BA 256", "Num", "1.7K", "3.3K", "4.8K", "6.3K"))]

    survey_data: Dict[str, Any] = {"skipped": not include_survey}
    if include_survey:
        try:
            sv_raw = modem.run_shell(["/usr/sbin/iwpriv rai0 set SiteSurvey=1 2>&1; sleep 3; /usr/sbin/iwpriv rai0 get_site_survey 2>&1"], timeout=18.0)
            survey_data = _diag_parse_survey(sv_raw, redact_ssid=redact_ssid, redact_mac=redact_mac)
        except Exception as exc:
            errors["site_survey"] = str(exc)
            survey_data = {"error": str(exc)}

    mib_raw = _dmesg_mark("/usr/sbin/iwpriv rai0 show mibinfo >/dev/null 2>&1", tail_n=220)
    mib_parsed = _diag_parse_mib(mib_raw)

    lan_speed_res: Optional[Dict[str, Any]] = None
    http_res: Optional[Dict[str, Any]] = None
    stainfo_raw = ""
    if use_lan_speedtest:
        spd = _load_speedtest_mod()
        print(f"Executando Speedtest LAN integrado ({secs}s, 4 fluxos TCP) contra {host}...")
        _exec = lambda cmd, timeout=10.0: modem.run_shell([cmd], timeout=timeout)
        spd.deploy_speedd(_exec)
        spd.start_speedd(_exec, bind_ip=host, port=spd.DEFAULT_SPEEDD_PORT, idle_secs=max(60, secs * 3 + 30))
        try:
            ping_res = spd.measure_lan_ping(host, port=spd.DEFAULT_SPEEDD_PORT, count=5)
            stat_pre = _diag_parse_stat(modem.run_shell(["/usr/sbin/iwpriv rai0 stat 2>&1"], timeout=8.0))
            cpu_pre = _cpu_jiffies()
            burst = spd.run_tcp_burst(
                host, spd.DEFAULT_SPEEDD_PORT, "dl", secs=secs, streams=4,
                on_midpoint=lambda: _dmesg_mark("/usr/sbin/iwpriv rai0 show stainfo >/dev/null 2>&1", tail_n=160, wait_s=0.2),
            )
            stainfo_raw = burst.get("midpoint") if isinstance(burst.get("midpoint"), str) else ""
            lan_speed_res = {
                "ping": ping_res,
                "streams": burst["streams"],
                "elapsed_sec": burst["elapsed_sec"],
                "bytes": burst["bytes"],
                "mbps": burst["mbps"],
                "errors": burst["errors"],
            }
            stat_post = _diag_parse_stat(modem.run_shell(["/usr/sbin/iwpriv rai0 stat 2>&1"], timeout=8.0))
            cpu_post = _cpu_jiffies()
        finally:
            spd.stop_speedd(_exec)
    else:
        stat_pre = _diag_parse_stat(modem.run_shell(["/usr/sbin/iwpriv rai0 stat 2>&1"], timeout=8.0))
        cpu_pre = _cpu_jiffies()
        if secs > 0 and clean_url:
            print(f"Executando rajada HTTP ({secs}s, 4 fluxos) contra {urllib.parse.urlparse(clean_url).netloc}...")
            stop_at = time.perf_counter() + float(secs)
            t0 = time.perf_counter()

            def _worker() -> tuple[int, str]:
                tot, err = 0, ""
                while time.perf_counter() < stop_at:
                    try:
                        req = urllib.request.Request(clean_url, headers={"User-Agent": "nx620v-suite-diag/1.0"})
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

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                futs = [ex.submit(_worker) for _ in range(4)]
                time.sleep(max(0.5, secs / 2.0))
                stainfo_raw = _dmesg_mark("/usr/sbin/iwpriv rai0 show stainfo >/dev/null 2>&1", tail_n=160, wait_s=0.2)
                results = [f.result() for f in futs]
            elapsed = max(0.01, time.perf_counter() - t0)
            tot_b = sum(r[0] for r in results)
            http_res = {
                "url_host": urllib.parse.urlparse(clean_url).netloc,
                "streams": 4,
                "elapsed_sec": round(elapsed, 2),
                "bytes": tot_b,
                "mbps": round(tot_b * 8.0 / (elapsed * 1e6), 1),
                "errors": [r[1] for r in results if r[1]][:4],
            }
        elif secs > 0:
            print(f"Janela de observação ativa ({secs}s) — rode seu Speedtest/OpenSpeedTest agora...")
            half = max(0.5, secs / 2.0)
            time.sleep(half)
            stainfo_raw = _dmesg_mark("/usr/sbin/iwpriv rai0 show stainfo >/dev/null 2>&1", tail_n=160, wait_s=0.2)
            time.sleep(max(0.5, secs - half))
        else:
            stainfo_raw = _dmesg_mark("/usr/sbin/iwpriv rai0 show stainfo >/dev/null 2>&1", tail_n=160, wait_s=0.2)

        stat_post = _diag_parse_stat(modem.run_shell(["/usr/sbin/iwpriv rai0 stat 2>&1"], timeout=8.0))
        cpu_post = _cpu_jiffies()

    sta_clients = _diag_parse_stainfo(stainfo_raw, redact_mac=redact_mac)
    amsdu_raw = _dmesg_mark("/usr/sbin/iwpriv rai0 show amsduinfo >/dev/null 2>&1", tail_n=120)
    bainfo_raw = _dmesg_mark("/usr/sbin/iwpriv rai0 show bainfo >/dev/null 2>&1", tail_n=160)
    amsdu_parsed = {
        f"msdu_{m.group(1)}": {"count": int(m.group(2), 16), "pct": int(m.group(3))}
        for m in re.finditer(r"AMSDU pack count of (\d+) MSDU in TXD:\s*(0x[0-9a-fA-F]+)\s*\((\d+)%\)", amsdu_raw or "")
    }

    wcids = [c["wcid"] for c in sta_clients if isinstance(c.get("wcid"), int) and c["wcid"] > 0][:3] or [1]
    wtbl_entries: Dict[str, Any] = {}
    for wcid in wcids:
        try:
            wtbl_entries[str(wcid)] = _diag_parse_wtbl(_dmesg_mark(f"/usr/sbin/iwpriv rai0 show wtbl={wcid} >/dev/null 2>&1", tail_n=220))
        except Exception as exc:
            errors[f"wtbl_{wcid}"] = str(exc)

    d_tx_ok = max(0, (stat_post.get("tx_success") or 0) - (stat_pre.get("tx_success") or 0))
    d_tx_fail = max(0, (stat_post.get("tx_fail") or 0) - (stat_pre.get("tx_fail") or 0))
    d_rx_ok = max(0, (stat_post.get("rx_success") or 0) - (stat_pre.get("rx_success") or 0))
    d_rx_crc = max(0, (stat_post.get("rx_crc") or 0) - (stat_pre.get("rx_crc") or 0))
    d_tx_per = round(100.0 * d_tx_fail / (d_tx_ok + d_tx_fail), 2) if (d_tx_ok + d_tx_fail) > 0 else None
    d_rx_per = round(100.0 * d_rx_crc / (d_rx_ok + d_rx_crc), 2) if (d_rx_ok + d_rx_crc) > 0 else None
    cpu_busy = None
    if len(cpu_pre) >= 4 and len(cpu_post) >= 4 and (sum(cpu_post) - sum(cpu_pre)) > 0:
        dt = sum(cpu_post) - sum(cpu_pre)
        cpu_busy = round(100.0 * (dt - (cpu_post[3] - cpu_pre[3])) / dt, 1)

    bundle: Dict[str, Any] = {
        "schema_version": 1,
        "generated_at_utc": ts_utc.isoformat(),
        "filename": out_path.name,
        "privacy": {"secrets_redacted": True, "ssid_redacted": bool(redact_ssid), "mac_redacted": bool(redact_mac)},
        "client_note": (note or "").strip()[:500],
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
            "e2p_rf_tables": e2p_rf,
            "dat_5g_sanitized": dat_sanitized,
        },
        "driver_and_kernel": {
            "driver_5g": driver_5g,
            "rd_mode": rd_mode,
            "mec_amsdu_thresholds": mec_lines,
            "dmesg_filtered": _sec("DMESG").splitlines(),
        },
        "spectrum_and_mib": {"site_survey_5g": survey_data, "mib_band0": mib_parsed},
        "clients_and_load": {
            "stat_post": stat_post,
            "load_window": {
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
                "cpu_busy_pct": cpu_busy,
                "bytes_per_mpdu": (
                    round((lan_speed_res or http_res)["bytes"] / d_tx_ok, 1)
                    if ((lan_speed_res or http_res) and (lan_speed_res or http_res).get("bytes", 0) > 0 and d_tx_ok > 0)
                    else None
                ),
                "lan_speedtest": lan_speed_res,
                "http_load": http_res,
            },
            "sta_clients": sta_clients,
            "amsdu_counters": amsdu_parsed,
            "wtbl": wtbl_entries,
            "bainfo_lines": [
                _diag_mask_mac(ln) if redact_mac else ln
                for ln in bainfo_raw.splitlines()
                if any(k in ln for k in ("Aid =", "BAWinSize", "Originator", "Recipient", "drop("))
            ][:40],
        },
        "errors": errors,
    }
    bundle["auto_hints"] = _diag_build_hints(bundle)

    out_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nDiagnóstico salvo em: {out_path.resolve()}")
    print(
        f"  Rádio 5 GHz : {driver_5g.get('bw') or '-'} · CH {driver_5g.get('channel') or '-'} (cen {driver_5g.get('cen_ch') or '-'}) · "
        f"T4={'SIM' if bundle['system_and_eeprom']['t4_primed'] else 'NÃO'} · "
        f"e2p 0x52={e2p_key.get('0x0052', '-')} 0x190={e2p_key.get('0x0190', '-')} 0x197={e2p_key.get('0x0197', '-')}"
    )
    print(
        f"  Telemetria  : {stat_post.get('temp_c', '-')}°C · TX PER={stat_post.get('tx_per_pct', '-')}% · "
        f"Clientes={len(sta_clients)}"
        + (f" · Speedtest LAN={lan_speed_res['mbps']} Mbps" if lan_speed_res else (f" · Carga={http_res['mbps']} Mbps" if http_res else ""))
    )
    print("  Pistas automáticas:")
    for h in bundle["auto_hints"]:
        print(f"    - {h}")
    return out_path


def interactive_menu(args: argparse.Namespace) -> None:
    host, admin_pass = resolve_creds(args, need_admin=True)
    api, modem = build_clients(host, admin_pass, use_api=True)

    while True:
        print(
            """
================ NX620v Radio Control Suite ================
  1) Status completo (Modem AT + Web API + Células)
  2) Lock 4G por EARFCN SEM travar PCI  [AT+EMMCHLCK=1,7,0,<EARFCN>,,3]
  3) Lock 4G por EARFCN + PCI específico [AT+EMMCHLCK=1,7,0,<EARFCN>,<PCI>,3]
  4) Lock 5G SA (NR-ARFCN + PCI + Banda + SCS) [Web API]
  5) Lock de Bandas 4G/5G/3G por Bitmask [AT+EPBSEH]
  6) Alterar RAT (2G / 3G / 4G / 4G+3G / 5G / 5G+4G / Auto) [AT+ERAT]
  7) Alterar opção 5G SA/NSA [AT+E5GOPT]
  8) Scanner de Bandas 4G (descobrir EARFCNs e PCIs na região)
  9) Monitor de Sinal ao Vivo (loop)
 10) Console AT livre (mobile_cli send_at_cmd)
 11) Calculadora RF (EARFCN / NR-ARFCN -> Banda e MHz)
 12) Destravar TUDO e restaurar bandas de fábrica
 13) Salvar host/senha em nx620v_config.json (opcional)
  0) Sair
============================================================"""
        )
        choice = input("Escolha uma opção: ").strip()
        try:
            if choice == "0":
                break
            elif choice == "1":
                cmd_status(api, modem)
            elif choice == "2":
                earfcn = int(input("EARFCN 4G (ex.: 3425, 1850, 500): ").strip())
                mode_in = input("Modo (3=idle+conectado [padrão], 0=só idle): ").strip() or "3"
                rat_in = input("RAT (4g [padrão], 4g3g, 4g5g, auto): ").strip() or "4g"
                cmd_lock_earfcn(modem, earfcn=earfcn, pci=None, rat=7, mode=int(mode_in), rat_mode=rat_in)
            elif choice == "3":
                earfcn = int(input("EARFCN 4G: ").strip())
                pci = int(input("PCI (0-503): ").strip())
                mode_in = input("Modo (3=idle+conectado [padrão], 0=só idle): ").strip() or "3"
                cmd_lock_earfcn(modem, earfcn=earfcn, pci=pci, rat=7, mode=int(mode_in), rat_mode="4g")
            elif choice == "4":
                nrarfcn = int(input("NR-ARFCN 5G (ex.: 632000): ").strip())
                pci = int(input("PCI 5G (0-1007): ").strip())
                band = int(input("Banda 5G (ex.: 78): ").strip())
                scs = int(input("SCS em kHz (15, 30 [padrão], 60, 120, 240): ").strip() or "30")
                cmd_lock_5g(api, modem, nrarfcn=nrarfcn, pci=pci, band=band, scs=scs)
            elif choice == "5":
                print(f"Bandas 4G suportadas: {', '.join(f'B{b}' for b in SUPPORTED_LTE_BANDS)}")
                print(f"Bandas 5G suportadas: {', '.join(f'N{b}' for b in SUPPORTED_NR_BANDS)}")
                lte_in = input("Bandas 4G (ex.: B3,B7,B28 ou Enter para manter): ").strip()
                nr_in = input("Bandas 5G (ex.: N78 ou Enter para manter): ").strip()
                umts_in = input("Bandas 3G (ex.: W1,W5,W8 ou Enter para manter): ").strip()
                cmd_lock_bands(
                    modem,
                    lte_spec=lte_in if lte_in else None,
                    nr_spec=nr_in if nr_in else None,
                    umts_spec=umts_in if umts_in else None,
                )
            elif choice == "6":
                rat_in = input("RAT (2g, 3g, 4g, 4g3g, 5g, 4g5g, auto): ").strip().lower()
                print("AT+ERAT ->", modem.set_rat(rat_in))
                modem.cycle_radio(wait=1.5)
                time.sleep(4)
                cmd_status(api, modem)
            elif choice == "7":
                opt_in = input("Opção 5G (both=7, sa=3, nsa=5, off=1): ").strip().lower()
                print("AT+E5GOPT ->", modem.set_5g_option(opt_in))
            elif choice == "8":
                b_in = input("Bandas 4G para varrer [padrão B1,B3,B7,B28]: ").strip() or "B1,B3,B7,B28"
                dwell = float(input("Tempo por banda em segundos [padrão 5]: ").strip() or "5")
                cmd_scan_bands(modem, b_in, dwell)
            elif choice == "9":
                iv = float(input("Intervalo em segundos [padrão 3]: ").strip() or "3")
                cmd_monitor(api, modem, iv)
            elif choice == "10":
                print("Digite comandos AT (ex.: AT+ECELL, AT+EMMCHLCK?, AT+EPBSEH?). Vazio para voltar.")
                while True:
                    c = input("AT> ").strip()
                    if not c:
                        break
                    print(modem.at(c))
            elif choice == "11":
                val = int(input("Número do canal (EARFCN ou NR-ARFCN): ").strip())
                print(format_arfcn_summary(val))
            elif choice == "12":
                rat_in = input("RAT após destravar (5g, 4g, 4g5g, auto ou Enter para manter): ").strip().lower() or None
                cmd_unlock(api, modem, target_rat=rat_in)
            elif choice == "13":
                save_config(host, admin_pass)
                print(f"Configuração salva em {CONFIG_PATH}")
            else:
                print("Opção inválida.")
        except Exception as exc:
            print(f"[ERRO] {exc}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Suite Python de controle de rádio, cell/EARFCN/band lock e diagnóstico para TP-Link NX620v (RG500L-EU)."
    )
    p.add_argument("--host", help="IP do roteador (padrão: 192.168.1.1 ou env NX620V_HOST)")
    p.add_argument("--admin-pass", help="Senha admin/SSH (ou env NX620V_ADMIN_PASS)")
    p.add_argument("--no-api", action="store_true", help="Não usar API HTTP /superadmin (somente SSH)")

    sub = p.add_subparsers(dest="command")

    sub.add_parser("status", help="Exibe status completo (Modem AT + Web API + Bandas + Células)")
    sub.add_parser("cells", help="Lista células servidoras e vizinhas (AT+ECELL)")

    p_le = sub.add_parser("lock-earfcn", help="Trava EARFCN 4G (com ou sem PCI) via AT+EMMCHLCK")
    p_le.add_argument("earfcn", type=int, help="Número do EARFCN 4G (ex.: 3425, 1850, 500)")
    p_le.add_argument("--pci", type=int, default=None, help="PCI opcional (0-503). Omitir = SEM travar PCI!")
    p_le.add_argument("--mode", type=int, choices=[0, 3], default=3, help="0=só idle, 3=idle+conectado (padrão: 3)")
    p_le.add_argument("--rat", choices=["4g", "4g3g", "4g5g", "auto"], default="4g", help="Modo RAT antes do lock (padrão: 4g)")
    p_le.add_argument("--no-cycle", action="store_true", help="Não ciclar CFUN 4->1 após aplicar")
    p_le.add_argument("--wait", type=float, default=5.0, help="Segundos para aguardar verificação pós-lock")

    p_l3 = sub.add_parser("lock-3g", help="Trava UARFCN 3G (com ou sem PSC) via AT+EMMCHLCK")
    p_l3.add_argument("uarfcn", type=int, help="UARFCN 3G")
    p_l3.add_argument("--psc", type=int, default=None, help="PSC opcional (0-511)")
    p_l3.add_argument("--mode", type=int, choices=[0, 3], default=3)
    p_l3.add_argument("--no-cycle", action="store_true", help="Não ciclar CFUN 4->1 após aplicar")
    p_l3.add_argument("--wait", type=float, default=5.0, help="Segundos para aguardar verificação pós-lock")

    p_l5 = sub.add_parser("lock-5g", help="Trava célula 5G SA via Web API DEV2_LTE_5G_CELL_LOCK")
    p_l5.add_argument("nrarfcn", type=int, help="NR-ARFCN (ex.: 632000)")
    p_l5.add_argument("--pci", type=int, required=True, help="PCI 5G (0-1007)")
    p_l5.add_argument("--band", type=int, required=True, help="Número da banda 5G (ex.: 78)")
    p_l5.add_argument("--scs", type=int, choices=[15, 30, 60, 120, 240], default=30, help="SCS em kHz (padrão: 30)")

    p_lb = sub.add_parser("lock-bands", help="Trava combinação de bandas 4G/5G/3G via AT+EPBSEH")
    p_lb.add_argument("--lte", help="Bandas 4G separadas por vírgula (ex.: B1,B3,B7,B28)")
    p_lb.add_argument("--nr", help="Bandas 5G separadas por vírgula (ex.: N78 ou N1,N78)")
    p_lb.add_argument("--umts", help="Bandas 3G separadas por vírgula (ex.: W1,W8)")
    p_lb.add_argument("--no-cycle", action="store_true")

    p_rat = sub.add_parser("set-rat", help="Define modo RAT via AT+ERAT (e opcionalmente salva na Web UI)")
    p_rat.add_argument("mode", choices=sorted(RAT_CODES.keys()), help="Modo RAT")
    p_rat.add_argument("--persist-web", action="store_true", help="Também salva o modo na interface web TP-Link")

    p_5g = sub.add_parser("set-5g-opt", help="Define opção 5G SA/NSA via AT+E5GOPT")
    p_5g.add_argument("opt", choices=sorted(E5GOPT_CODES.keys()), help="both(7), sa(3), nsa(5), off(1)")

    p_un = sub.add_parser("unlock", help="Remove todos os locks de célula/EARFCN e restaura bandas de fábrica")
    p_un.add_argument("--rat", choices=sorted(RAT_CODES.keys()), default=None, help="RAT opcional após destravar (ex.: 5g, auto)")
    p_un.add_argument("--keep-bands", action="store_true", help="Mantém o bitmask de bandas atual")

    p_sc = sub.add_parser("scan-bands", help="Varre bandas 4G para descobrir EARFCNs e PCIs ativos na região")
    p_sc.add_argument("--bands", default="B1,B3,B7,B28", help="Lista de bandas 4G (padrão: B1,B3,B7,B28)")
    p_sc.add_argument("--dwell", type=float, default=5.0, help="Tempo de permanência em cada banda (s)")

    p_mon = sub.add_parser("monitor", help="Monitor de sinal e célula em tempo real")
    p_mon.add_argument("--interval", type=float, default=3.0, help="Intervalo de atualização em segundos")

    p_at = sub.add_parser("at", help="Envia comando AT bruto via mobile_cli send_at_cmd")
    p_at.add_argument("at_cmd", help="Comando AT (ex.: AT+ECELL)")

    p_calc = sub.add_parser("calc", help="Calculadora offline de EARFCN / NR-ARFCN -> Banda e MHz")
    p_calc.add_argument("channel", type=int, help="Número do canal (ex.: 3425, 1850, 632000)")

    p_ssh = sub.add_parser("enable-ssh", help="Habilita/renova SSH local via /superadmin")
    p_ssh.add_argument("--lifetime", type=int, default=7200, help="Tempo de vida em segundos (0-7200)")
    p_ssh.add_argument("--restart", action="store_true", help="Reinicia dropbear (0 -> 1)")

    p_w160 = sub.add_parser("wifi-160", help="Ativa/consulta/reverte Wi-Fi 5 GHz 160 MHz (receita BASE 2 em RAM, PER <1%%)")
    p_w160.add_argument("--channel", type=int, default=36, help="Canal primário 160 MHz (36 [padrão] ou 100)")
    p_w160.add_argument("--reprime", action="store_true", help="Força re-execução do primer de calibração T4")
    p_w160.add_argument("--revert", action="store_true", help="Desmonta tmpfs e restaura 5 GHz stock (80 MHz)")
    p_w160.add_argument("--status", action="store_true", help="Exibe estado atual da EEPROM RAM, T4 e PER do rai0")

    p_wd = sub.add_parser("wifi-diag", help="Exporta pacote JSON sanitizado (sem senhas/PSK) de diagnóstico Wi-Fi 5 GHz / 160 MHz")
    p_wd.add_argument("-o", "--output", default=None, help="Arquivo .json de saída (padrão: nx620v_wifi_diag_<timestamp>.json)")
    p_wd.add_argument("--lan-speedtest", action="store_true", help="Roda Speedtest LAN integrado (nx_speedd em RAM, 5s) durante a coleta")
    p_wd.add_argument("--load-secs", type=int, default=0, help="Janela de observação sob carga em segundos (0-15; ex.: 5 durante um Speedtest)")
    p_wd.add_argument("--load-url", default="", help="URL HTTP/HTTPS opcional para gerar tráfego local durante --load-secs (4 fluxos)")
    p_wd.add_argument("--no-survey", action="store_true", help="Pula scanner de espectro 5 GHz (SiteSurvey)")
    p_wd.add_argument("--redact-ssid", action="store_true", help="Mascara nomes de rede (SSID)")
    p_wd.add_argument("--redact-mac", action="store_true", help="Mascara endereços MAC dos clientes e vizinhos")
    p_wd.add_argument("--note", default="", help="Observação opcional (ex.: 'Perto 1m', 'Quarto 8m')")

    p_ws = sub.add_parser("wifi-speedtest", help="Executa Speedtest LAN (PC <-> NX620v) via nx_speedd em RAM")
    p_ws.add_argument("--secs", type=int, default=5, help="Duração por direção em segundos (2-15, padrão: 5)")
    p_ws.add_argument("--streams", type=int, default=4, help="Fluxos TCP paralelos (1-8, padrão: 4)")
    p_ws.add_argument("--mode", choices=["both", "dl", "ul"], default="both", help="Direção do teste (padrão: both)")
    p_ws.add_argument("--iface", choices=["rai0", "ra0"], default="rai0", help="Interface Wi-Fi para métricas PER/MCS (padrão: rai0)")

    p_wan = sub.add_parser("wan-speedtest", help="Executa Speedtest WAN (Ookla CLI aarch64 em /data/nx620v/) direto no modem Quectel")
    p_wan.add_argument("--install", action="store_true", help="Instala o binário oficial Ookla aarch64 + cacert.pem em /data/nx620v/")
    p_wan.add_argument("--reinstall", action="store_true", help="Força reinstalação do binário Ookla em /data/nx620v/")
    p_wan.add_argument("--uninstall", action="store_true", help="Remove /data/nx620v/speedtest e cacert.pem do roteador")
    p_wan.add_argument("--servers", action="store_true", help="Lista os servidores Ookla mais próximos")
    p_wan.add_argument("--server-id", type=int, default=None, help="ID de um servidor Ookla específico (padrão: automático)")
    p_wan.add_argument("--iface", default="", help="Interface WAN celular (padrão: detecta via /proc/net/route, ex.: ccmni2)")
    p_wan.add_argument("--accept-license", action="store_true", help="Confirma aceite da EULA/GDPR da Ookla para uso pessoal/não-comercial")
    p_wan.add_argument("--json", action="store_true", help="Imprime saída estruturada em JSON")

    p_wp = sub.add_parser(
        "wifi-precal",
        help="Protótipo CLI Nível 2 (100%% RAM): Pre-Cal DPD 5 GHz portátil via módulo .ko (check/generate/apply/status/unload)",
    )
    p_wp.add_argument("action", choices=["check", "generate", "apply", "status", "unload"], help="Ação Pre-Cal em RAM")
    p_wp.add_argument("--channel", type=int, default=100, help="Canal primário 160 MHz para `apply` (36..64 ou 100..128, padrão: 100)")
    p_wp.add_argument("--rebuild", action="store_true", help="Força re-extração de ABI de mt_wifi.ko e recompilação do .ko")

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "calc":
        print(format_arfcn_summary(args.channel))
        return 0

    if not args.command:
        interactive_menu(args)
        return 0

    host, admin_pass = resolve_creds(args, need_admin=True)
    api, modem = build_clients(host, admin_pass, use_api=not args.no_api)

    if args.command == "enable-ssh":
        if not api:
            print("Erro: não foi possível autenticar em /superadmin.")
            return 1
        res = api.ensure_ssh_enabled(lifetime=args.lifetime, force_restart=args.restart)
        print("DEV2_SSH_CFG ->", json.dumps(res))
        return 0

    if args.command == "status":
        cmd_status(api, modem)
    elif args.command == "cells":
        outs = modem.at_batch(["AT+ECELL", "AT+EDMFAPP=6,4", "AT+EDMFAPP=6,10"])
        ca = modem.parse_edmfapp_ca(outs[1], outs[2])
        if ca.get("summary"):
            print(f"CA (SSH): {ca['summary']}")
            for c in ca.get("carriers") or []:
                bw = f"{c.get('dl_bw_mhz') or '-'}/{c.get('ul_bw_mhz') or '-'} MHz"
                print(f"  {str(c.get('role')):<7} {str(c.get('tech')):<3} {str(c.get('band')):<5} BW={bw:<13} ARFCN={c.get('arfcn') or '-'} PCI={c.get('pci') or '-'}")
            print()
        print_cells_table(modem.parse_ecell(outs[0]))
    elif args.command == "lock-earfcn":
        cmd_lock_earfcn(
            modem,
            earfcn=args.earfcn,
            pci=args.pci,
            rat=7,
            mode=args.mode,
            rat_mode=args.rat,
            cycle=not args.no_cycle,
            wait_check=args.wait,
        )
    elif args.command == "lock-3g":
        cmd_lock_earfcn(
            modem,
            earfcn=args.uarfcn,
            pci=args.psc,
            rat=2,
            mode=args.mode,
            rat_mode="3g",
            cycle=not args.no_cycle,
            wait_check=args.wait,
        )
    elif args.command == "lock-5g":
        cmd_lock_5g(api, modem, nrarfcn=args.nrarfcn, pci=args.pci, band=args.band, scs=args.scs)
    elif args.command == "lock-bands":
        if not (args.lte or args.nr or args.umts):
            print("Informe ao menos um de --lte, --nr ou --umts.")
            return 2
        cmd_lock_bands(modem, args.lte, args.nr, args.umts, cycle=not args.no_cycle)
    elif args.command == "set-rat":
        print("AT+ERAT ->", modem.set_rat(args.mode))
        if args.persist_web and api:
            web_map = {"3g": "3G Only", "4g": "4G Only", "5g": "5G Only", "4g5g": "5G Preferred", "5g4g": "5G Preferred", "auto": "5G Preferred"}
            if args.mode in web_map:
                print("Web UI DEV2_LTE_WAN_CFG ->", json.dumps(api.set_network_mode(web_map[args.mode])))
        modem.cycle_radio(wait=1.5)
    elif args.command == "set-5g-opt":
        print("AT+E5GOPT ->", modem.set_5g_option(args.opt))
    elif args.command == "unlock":
        cmd_unlock(api, modem, target_rat=args.rat, keep_bands=args.keep_bands)
    elif args.command == "scan-bands":
        cmd_scan_bands(modem, args.bands, args.dwell)
    elif args.command == "monitor":
        cmd_monitor(api, modem, args.interval)
    elif args.command == "at":
        print(modem.at(args.at_cmd))
    elif args.command == "wifi-160":
        cmd_wifi_160(
            modem,
            channel=args.channel,
            reprime=args.reprime,
            revert=args.revert,
            status_only=args.status,
        )
    elif args.command == "wifi-diag":
        cmd_wifi_diag(
            modem,
            output=args.output,
            load_secs=args.load_secs,
            include_survey=not args.no_survey,
            redact_ssid=args.redact_ssid,
            redact_mac=args.redact_mac,
            load_url=args.load_url,
            note=args.note,
            use_lan_speedtest=args.lan_speedtest,
            host=host,
        )
    elif args.command == "wifi-speedtest":
        cmd_wifi_speedtest(
            modem,
            host=host,
            secs=args.secs,
            streams=args.streams,
            mode=args.mode,
            iface=args.iface,
        )
    elif args.command == "wan-speedtest":
        cmd_wan_speedtest(
            modem,
            install=args.install,
            reinstall=args.reinstall,
            uninstall=args.uninstall,
            list_servers=args.servers,
            server_id=args.server_id,
            iface=args.iface,
            accept_license=args.accept_license,
            as_json=args.json,
        )
    elif args.command == "wifi-precal":
        kmod_dir = Path(__file__).resolve().parent.parent / "tools" / "nx_precal_kmod"
        if str(kmod_dir) not in sys.path:
            sys.path.insert(0, str(kmod_dir))
        import precal_manager as pm

        if args.action == "check":
            pm.cmd_precal_check(modem, rebuild=args.rebuild)
        elif args.action == "generate":
            pm.cmd_precal_generate(modem, rebuild=args.rebuild)
        elif args.action == "apply":
            pm.cmd_precal_apply(modem, channel=args.channel, rebuild=args.rebuild)
        elif args.action == "status":
            pm.cmd_precal_status(modem)
        elif args.action == "unload":
            pm.cmd_precal_unload(modem)

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ModemATError, TPLinkAPIError, ValueError, RuntimeError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        sys.exit(1)
