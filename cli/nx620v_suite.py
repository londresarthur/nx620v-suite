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
import getpass
import json
import os
import sys
import time
from pathlib import Path
from typing import List, Optional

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
rm -rf /tmp/nx620v_misc_ro_orig /tmp/nx620v_160_t4_primed /tmp/nx620v_b1.dat.base /tmp/nx620v_160.status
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
                "sleep 0.3; echo REVERT_DISPATCHED",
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
        sleep 0.25
        RDM=$(dmesg | tail -n 80 | awk -v m="$M" 'index($0,m){{f=1;next}} f{{print}}' | grep -E 'RDMode\\[0\\]=0|RDMode: 0' || true)
        [ -n "$RDM" ] && return 0
        sleep 5; w=$((w + 5))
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
if [ "$FORCE_REPRIME" = "1" ] || [ ! -f "$PRIMED_FLAG" ]; then
    set_status "PRIMING_T4" "calibrando SRAM N9 legalmente pos-CAC DFS (CH $TARGET_CH)"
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
    touch "$PRIMED_FLAG"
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
            "sleep 0.3; echo APPLY_160_DISPATCHED",
        ],
        timeout=15.0,
    )
    if "APPLY_160_DISPATCHED" not in out:
        raise RuntimeError(f"Falha ao disparar calibração 160 MHz: {out.strip()}")
    cen = 114 if channel >= 100 else 50
    print(f"OK! Calibração 160 MHz disparada em background no roteador (CH {channel}, centro {cen}).")
    print("Aguarde ~85 s (calibração em RAM + CAC DFS 65 s) — seguro mesmo conectado via Wi-Fi.")
    print("Use `python cli/nx620v_suite.py wifi-160 --status` após a reconexão para confirmar.")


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

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ModemATError, TPLinkAPIError, ValueError, RuntimeError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        sys.exit(1)
