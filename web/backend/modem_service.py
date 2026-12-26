"""
Serviço completo de controle e telemetria do modem Quectel RG500L-EU (MediaTek T750)
e do sistema Linux BBA 3.0 no TP-Link NX620v.
Usa `mobile_cli send_at_cmd` (evitando `mipc_wan_cli --at_cmd` que derruba 5G SA),
`ubus`, sysfs/procfs, `hwnat` e API TR-181.
"""

from __future__ import annotations

import logging
import re
import shlex
import threading
import time
from typing import Any, Dict, List, Optional, Sequence

from .rf_calc import (
    DEFAULT_EPBSEH_GSM,
    DEFAULT_EPBSEH_LTE,
    DEFAULT_EPBSEH_NR,
    DEFAULT_EPBSEH_UMTS,
    decode_epbseh_response,
    earfcn_to_info,
    encode_epbseh_words,
    format_plmn,
    nrarfcn_to_bands,
    parse_cell_id_to_enb,
    plmn_to_operator,
)
from .ssh_session import MP_CLNT_CLEANUP_SH, PersistentSSHBridge
from .tplink_api import TPLinkGDPRClient

logger = logging.getLogger(__name__)

RAT_CODES: Dict[str, int] = {
    "2g": 0,
    "3g": 1,
    "4g": 3,
    "4g3g": 5,
    "5g": 15,
    "5g4g": 19,
    "4g5g": 19,
    "auto": 22,
}

# Códigos 3GPP AcT / RAT ativo reportados em +ECELL e no 1º campo de +ERAT
ACTIVE_RAT_NAMES: Dict[int, str] = {
    0: "2G (GSM)",
    1: "2G (GSM Compact)",
    2: "3G (WCDMA)",
    3: "2G (EDGE)",
    4: "3G (HSDPA)",
    5: "3G (HSUPA)",
    6: "3G (HSPA+)",
    7: "4G (LTE)",
    8: "5G (NR)",
    9: "4G (LTE-M)",
    10: "5G (NR-5GC)",
    11: "5G (NR)",
    12: "5G (NG-RAN)",
    13: "5G NSA (EN-DC)",
    14: "4G (LTE-A)",
    255: "Sem serviço",
}

# Códigos de preferência de RAT usados no 3º campo de +ERAT? e em AT+ERAT=<c>
ERAT_PREF_NAMES: Dict[int, str] = {
    0: "2G Only (GSM)",
    1: "3G Only (WCDMA)",
    2: "3G+2G",
    3: "4G Only (LTE)",
    4: "4G+2G",
    5: "4G+3G",
    6: "4G+3G+2G",
    15: "5G Only (NR)",
    16: "5G+2G",
    17: "5G+3G",
    18: "5G+3G+2G",
    19: "5G+4G (NR+LTE)",
    20: "5G+4G+2G",
    21: "5G+4G+3G (Auto 21)",
    22: "5G+4G+3G (Auto)",
    255: "Sem serviço",
}

# Compatibilidade retroativa
RAT_NAMES: Dict[int, str] = {**ERAT_PREF_NAMES, **ACTIVE_RAT_NAMES}

E5GOPT_CODES: Dict[str, int] = {"off": 1, "sa": 3, "nsa": 5, "both": 7}
E5GOPT_NAMES: Dict[int, str] = {1: "Off (1)", 3: "SA Only (3)", 5: "NSA Only (5)", 7: "SA + NSA (7)"}

_SENTINEL_INTS = {255, 32767, -32768, 65535, -32767}

# Tabelas de largura de banda (kHz) extraídas de /usr/sbin/mobile (MediaTek T750 / Quectel RG500L-EU)
LTE_BW_KHZ: Dict[int, int] = {
    0: 1400,
    1: 3000,
    2: 5000,
    3: 10000,
    4: 15000,
    5: 20000,
}

NR_BW_KHZ: Dict[int, int] = {
    0: 5000,
    1: 10000,
    2: 15000,
    3: 20000,
    4: 25000,
    5: 30000,
    6: 40000,
    7: 50000,
    8: 60000,
    9: 80000,
    10: 90000,
    11: 100000,
    12: 200000,
    13: 400000,
    14: 70000,
}

EDMFAPP_MOD_NAMES: Dict[int, str] = {
    0: "BPSK",
    1: "QPSK",
    2: "16QAM",
    3: "64QAM",
    4: "256QAM",
}


def _parse_int(tok: str) -> Optional[int]:
    s = (tok or "").strip()
    if s.lstrip("-").isdigit():
        return int(s)
    return None


def _is_valid_raw_metric(val: Optional[int]) -> bool:
    return val is not None and val not in _SENTINEL_INTS


def _parse_float_metric(raw: Any) -> Optional[float]:
    s = str(raw if raw is not None else "").strip()
    if not s or not s.lstrip("-").replace(".", "", 1).isdigit():
        return None
    v = float(s)
    if v in (255.0, 32767.0, -32768.0):
        return None
    return v


def parse_ecell(raw: str) -> List[Dict[str, Any]]:
    m = re.search(r"\+ECELL:\s*(.+)", raw)
    if not m:
        return []
    tokens = [t.strip() for t in m.group(1).split(",")]
    if not tokens or not tokens[0].isdigit():
        return []
    count = int(tokens[0])
    if count <= 0:
        return []
    fields = tokens[1:]
    # Valida que o payload possui blocos compatíveis com o stride de 15 colunas do T750
    max_chunks = len(fields) // 15
    if max_chunks <= 0:
        return []
    n_cells = min(count, max_chunks)
    out: List[Dict[str, Any]] = []
    first_rat: Optional[int] = None

    for i in range(n_cells):
        ch = fields[i * 15 : (i + 1) * 15]
        if len(ch) < 15:
            break
        rat = _parse_int(ch[0])
        if rat is None:
            rat = -1
        if i == 0:
            first_rat = rat
        cid = ch[1].strip('"')
        tac = ch[2].strip('"')
        mcc = ch[3].strip('"')
        mnc = ch[4].strip('"')
        pci = _parse_int(ch[5])
        if pci is not None and (pci < 0 or pci > 1007):
            pci = None
        arfcn = _parse_int(ch[14])
        if arfcn is not None and arfcn < 0:
            arfcn = None

        cid_valid = cid not in ("", "00FFFFFFF", "FFFFFFF", "FFFFFFFFF", "0")
        tac_valid = tac not in ("", "FFFF", "FFFFFF", "FFFFFFF", "0")
        # Evita promover vizinhas NR intra-freq que carregam CID como servidoras:
        # i == 0 é sempre servidora; i > 0 só é servidora se for outra tecnologia ativa (ex.: SCG em EN-DC) com CID e TAC válidos.
        is_serving = (i == 0) or (
            first_rat is not None and rat != first_rat and cid_valid and tac_valid
        )

        rsrp: Optional[float] = None
        rsrq: Optional[float] = None
        sinr: Optional[float] = None
        band = "-"
        freq_mhz: Optional[float] = None

        # Decide se o layout de RF da célula é LTE ou NR (cobre RAT 7, RAT 11, RAT 8/10/12 e RAT 13 EN-DC)
        is_endc_nr = rat == 13 and arfcn is not None and arfcn >= 100000 and earfcn_to_info(arfcn) is None
        is_lte_layout = rat in (7, 9, 14) or (rat == 13 and not is_endc_nr)
        is_nr_layout = rat in (8, 10, 11, 12) or is_endc_nr

        if is_lte_layout:
            v8 = _parse_int(ch[8])
            v6 = _parse_int(ch[6])
            v9 = _parse_int(ch[9])
            v11 = _parse_int(ch[11])
            # Portadoras CA secundárias inativas reportam (0, 0, 0): 0 dBm não é RSRP válido em LTE!
            all_zero = (v8 in (0, None)) and (v9 in (0, None)) and (v11 in (0, None))
            if not all_zero:
                if _is_valid_raw_metric(v8) and v8 != 0:
                    cand_rsrp = round(v8 / 4.0, 1)
                    if -145.0 <= cand_rsrp < 0.0:
                        rsrp = cand_rsrp
                elif _is_valid_raw_metric(v6) and v6 != 0:
                    cand_rsrp = float(-140 + v6)
                    if -145.0 <= cand_rsrp < 0.0:
                        rsrp = cand_rsrp
                if _is_valid_raw_metric(v9) and not (v9 == 0 and rsrp is None):
                    cand_rsrq = round(v9 / 4.0, 1)
                    if -40.0 <= cand_rsrq <= 0.0:
                        rsrq = cand_rsrq
                # SINR == 0.0 dB é leitura real de borda de célula quando RSRP é válido!
                if _is_valid_raw_metric(v11) and (v11 != 0 or rsrp is not None):
                    cand_sinr = float(v11)
                    if -30.0 <= cand_sinr <= 60.0:
                        sinr = cand_sinr
            if arfcn is not None:
                info = earfcn_to_info(arfcn)
                if info:
                    band = f"B{info[0].band}"
                    freq_mhz = info[1]
        elif is_nr_layout:
            v6 = _parse_int(ch[6])
            v7 = _parse_int(ch[7])
            v11 = _parse_int(ch[11])
            # Em NR, raw == 0 significa ausência de medição (não -156 dBm / -43 dB / -23 dB)
            if _is_valid_raw_metric(v6) and v6 > 0:
                cand_rsrp = float(-156 + v6)
                if -156.0 <= cand_rsrp <= -25.0:
                    rsrp = cand_rsrp
            if _is_valid_raw_metric(v7) and v7 > 0:
                cand_rsrq = round(-43.0 + v7 * 0.5, 1)
                if -43.0 <= cand_rsrq <= 20.0:
                    rsrq = cand_rsrq
            if _is_valid_raw_metric(v11) and (v11 > 0 or rsrp is not None):
                cand_sinr = round(-23.0 + v11 * 0.5, 1)
                if -23.0 <= cand_sinr <= 45.0:
                    sinr = cand_sinr
            if arfcn is not None:
                freq_mhz, bands = nrarfcn_to_bands(arfcn)
                band = "/".join(b.split()[0] for b in bands) if bands else "NR"
        elif rat in (0, 1, 2, 3, 4, 5, 6):
            # 2G GSM / 3G WCDMA: extrai RSCP/RSSI apenas quando estiver em faixa física negativa plausível
            v6 = _parse_int(ch[6])
            v8 = _parse_int(ch[8])
            if _is_valid_raw_metric(v8) and v8 < 0:
                cand = round(v8 / 4.0, 1)
                if -130.0 <= cand <= -25.0:
                    rsrp = cand
            elif _is_valid_raw_metric(v6) and v6 > 0:
                cand = float(-116 + v6 if rat in (2, 4, 5, 6) else -111 + v6)
                if -125.0 <= cand <= -25.0:
                    rsrp = cand
            band = "3G" if rat in (2, 4, 5, 6) else "2G"

        enb_id, sector_id = parse_cell_id_to_enb(cid, rat)
        plmn = format_plmn(mcc, mnc)
        out.append(
            {
                "is_serving": is_serving,
                "rat": rat,
                "rat_name": ACTIVE_RAT_NAMES.get(rat, f"RAT({rat})"),
                "cell_id": "" if not cid_valid else cid,
                "enb_id": enb_id,
                "sector_id": sector_id,
                "tac": "" if not tac_valid else tac,
                "mcc": mcc if mcc.isdigit() else "",
                "mnc": mnc if mnc.isdigit() else "",
                "plmn": plmn,
                "operator": plmn_to_operator(mcc, mnc),
                "pci": pci,
                "arfcn": arfcn,
                "band": band,
                "freq_mhz": freq_mhz,
                "rsrp": rsrp,
                "rsrq": rsrq,
                "sinr": sinr,
            }
        )
    return out


def _fmt_bw_mhz(bw_khz: Optional[int]) -> Optional[float]:
    if bw_khz is None or bw_khz <= 0:
        return None
    val = bw_khz / 1000.0
    return int(val) if val.is_integer() else round(val, 1)


def parse_edmfapp_meas(raw: str) -> Dict[str, Dict[str, Any]]:
    """Parseia `AT+EDMFAPP=6,10` (medições RF por portadora PCC/SCC LTE e NR)."""
    meas: Dict[str, Dict[str, Any]] = {}
    if not raw:
        return meas
    for line in raw.replace("\r", "").splitlines():
        m = re.match(r'^\+EDMFAPP:\s*6,10,\s*"([^"]+)"\s*,(.*)$', line.strip())
        if not m:
            continue
        label = m.group(1).strip()
        vals = [_parse_int(tok) for tok in m.group(2).split(",")]
        is_nr = label.upper().startswith("NR")
        entry: Dict[str, Any] = {"label": label}
        if is_nr:
            # +EDMFAPP: 6,10,"NR PCC",seq,ant,rssi,ss_rsrp_idx,ss_rsrq_idx,ri,?,trs_rsrp,cqi,?,ss_sinr_idx,tx_pwr
            if len(vals) > 2 and vals[2] is not None and -150 <= vals[2] <= -20:
                entry["rssi"] = float(vals[2])
            if len(vals) > 3 and vals[3] is not None and 0 < vals[3] < 127:
                cand = float(-156 + vals[3])
                if -156.0 <= cand <= -25.0:
                    entry["rsrp"] = cand
            if len(vals) > 4 and vals[4] is not None and 0 < vals[4] < 127:
                cand = round(-43.0 + vals[4] * 0.5, 1)
                if -43.0 <= cand <= 20.0:
                    entry["rsrq"] = cand
            if len(vals) > 5 and vals[5] is not None and 1 <= vals[5] <= 8:
                entry["ri"] = vals[5]
            if len(vals) > 8 and vals[8] is not None and 0 <= vals[8] <= 15:
                entry["cqi"] = vals[8]
            if len(vals) > 10 and vals[10] is not None and 0 <= vals[10] <= 127:
                if vals[10] > 0 or entry.get("rsrp") is not None:
                    cand = round(-23.0 + vals[10] * 0.5, 1)
                    if -23.0 <= cand <= 45.0:
                        entry["sinr"] = cand
            if len(vals) > 11 and vals[11] is not None and -100 <= vals[11] <= 40:
                entry["tx_pwr"] = vals[11]
        else:
            # +EDMFAPP: 6,10,"LTE PCC",seq,ri,rsrp_idx,rsrq_idx,sinr_raw,rssi
            # SCCs desativadas reportam sentinelas (1, -1, 7, -140)
            rssi_v = vals[5] if len(vals) > 5 else None
            rsrp_idx = vals[2] if len(vals) > 2 else None
            rsrq_idx = vals[3] if len(vals) > 3 else None
            ri_v = vals[1] if len(vals) > 1 else None
            if ri_v is not None and 1 <= ri_v <= 4:
                entry["ri"] = ri_v
            is_deactivated_sentinel = (
                rssi_v == -140 and rsrp_idx in (0, 1, None) and rsrq_idx in (-1, 0, None)
            )
            if not is_deactivated_sentinel:
                if rssi_v is not None and -139 <= rssi_v <= -20:
                    entry["rssi"] = float(rssi_v)
                if rsrp_idx is not None and 1 < rsrp_idx < 120:
                    cand = float(-140 + rsrp_idx)
                    if -140.0 < cand <= -25.0:
                        entry["rsrp"] = cand
                if rsrq_idx is not None and 0 <= rsrq_idx <= 40 and entry.get("rsrp") is not None:
                    cand = round(-20.0 + rsrq_idx * 0.5, 1)
                    if -25.0 <= cand <= 0.0:
                        entry["rsrq"] = cand
        meas[label] = entry
    return meas


def parse_edmfapp_ca(raw_ca: str, raw_meas: str = "") -> Dict[str, Any]:
    """Parseia `AT+EDMFAPP=6,4` (CA PCC + SCCs LTE/NR) enriquecido com `AT+EDMFAPP=6,10`."""
    meas_map = parse_edmfapp_meas(raw_meas)
    carriers: List[Dict[str, Any]] = []
    if raw_ca:
        for line in raw_ca.replace("\r", "").splitlines():
            m = re.match(r'^\+EDMFAPP:\s*6,4,\s*"([^"]+)"\s*,(.*)$', line.strip())
            if not m:
                continue
            label = m.group(1).strip()
            up_lbl = label.upper()
            if not (up_lbl.startswith("LTE ") or up_lbl.startswith("NR ")):
                continue
            vals = [_parse_int(tok) for tok in m.group(2).split(",")]
            is_nr = up_lbl.startswith("NR")
            is_pcc = "PCC" in up_lbl
            bw_table = NR_BW_KHZ if is_nr else LTE_BW_KHZ

            dl_state: Optional[int] = None
            ul_state: Optional[int] = None
            if is_pcc:
                if len(vals) < 5:
                    continue
                band_num, pci, arfcn, dl_bw_code, ul_bw_code = vals[0], vals[1], vals[2], vals[3], vals[4]
                dl_state = 2
                ul_state = 2 if (ul_bw_code is not None and ul_bw_code in bw_table) else 0
                scs_khz = vals[11] if (is_nr and len(vals) > 11 and vals[11] in (15, 30, 60, 120, 240)) else None
            else:
                if len(vals) < 7:
                    continue
                dl_state, ul_state = vals[0], vals[1]
                band_num, pci, arfcn, dl_bw_code, ul_bw_code = vals[2], vals[3], vals[4], vals[5], vals[6]
                scs_khz = None
                if (dl_state in (0, None)) and (ul_state in (0, None)):
                    continue

            if band_num is None or band_num <= 0 or band_num >= 255:
                continue
            if pci is not None and (pci < 0 or pci > (1007 if is_nr else 503)):
                pci = None
            if arfcn is not None and arfcn < 0:
                arfcn = None

            dl_bw_khz = bw_table.get(dl_bw_code) if dl_bw_code is not None else None
            ul_bw_khz = bw_table.get(ul_bw_code) if ul_bw_code is not None else None
            dl_bw_mhz = _fmt_bw_mhz(dl_bw_khz)
            ul_bw_mhz = _fmt_bw_mhz(ul_bw_khz)

            freq_mhz: Optional[float] = None
            if arfcn is not None:
                if is_nr:
                    freq_mhz, _ = nrarfcn_to_bands(arfcn)
                else:
                    info = earfcn_to_info(arfcn)
                    if info:
                        freq_mhz = info[1]

            band_str = f"n{band_num}" if is_nr else f"B{band_num}"
            m_info = meas_map.get(label) or {}
            scc_num_m = re.search(r"SCC\s*(\d+)", up_lbl)
            scc_idx = int(scc_num_m.group(1)) if scc_num_m else None

            carriers.append(
                {
                    "label": label,
                    "role": "PCC" if is_pcc else f"SCC {scc_idx}" if scc_idx is not None else "SCC",
                    "tech": "NR" if is_nr else "LTE",
                    "rat": 11 if is_nr else 7,
                    "rat_name": "5G (NR)" if is_nr else "4G (LTE)",
                    "is_pcc": is_pcc,
                    "is_scc": not is_pcc,
                    "dl_state": dl_state,
                    "ul_state": ul_state,
                    "band_num": band_num,
                    "band": band_str,
                    "pci": pci,
                    "arfcn": arfcn,
                    "freq_mhz": freq_mhz,
                    "dl_bw_khz": dl_bw_khz,
                    "ul_bw_khz": ul_bw_khz,
                    "dl_bw_mhz": dl_bw_mhz,
                    "ul_bw_mhz": ul_bw_mhz,
                    "scs_khz": scs_khz,
                    "rsrp": m_info.get("rsrp"),
                    "rsrq": m_info.get("rsrq"),
                    "sinr": m_info.get("sinr"),
                    "rssi": m_info.get("rssi"),
                    "cqi": m_info.get("cqi"),
                    "ri": m_info.get("ri"),
                    "tx_pwr": m_info.get("tx_pwr"),
                }
            )

    lte_c = [c for c in carriers if c["tech"] == "LTE"]
    nr_c = [c for c in carriers if c["tech"] == "NR"]
    lte_combo = "+".join(c["band"] for c in lte_c)
    nr_combo = "+".join(c["band"] for c in nr_c)
    is_endc = bool(lte_c and nr_c)
    if is_endc:
        combo = f"{lte_combo} + {nr_combo}"
    else:
        combo = lte_combo or nr_combo

    dl_sum = sum(float(c["dl_bw_mhz"]) for c in carriers if c.get("dl_bw_mhz") is not None)
    ul_sum = sum(float(c["ul_bw_mhz"]) for c in carriers if c.get("ul_bw_mhz") is not None)
    total_dl_bw_mhz: Optional[float] = (int(dl_sum) if dl_sum.is_integer() else round(dl_sum, 1)) if dl_sum > 0 else None
    total_ul_bw_mhz: Optional[float] = (int(ul_sum) if ul_sum.is_integer() else round(ul_sum, 1)) if ul_sum > 0 else None

    pcc_primary = next((c for c in carriers if c["is_pcc"]), carriers[0] if carriers else None)
    summary_parts = []
    for c in carriers:
        bw_txt = f"({c['dl_bw_mhz']}M)" if c.get("dl_bw_mhz") is not None else ""
        summary_parts.append(f"{c['band']}{bw_txt}")
    summary_text = ""
    if summary_parts:
        bw_total_txt = f" = {total_dl_bw_mhz} MHz" if total_dl_bw_mhz is not None else ""
        cc_txt = f" ({len(carriers)}CC)" if len(carriers) > 1 else ""
        summary_text = " + ".join(summary_parts) + bw_total_txt + cc_txt

    return {
        "active": bool(carriers),
        "is_ca": len(carriers) > 1,
        "carrier_count": len(carriers),
        "lte_count": len(lte_c),
        "nr_count": len(nr_c),
        "is_endc": is_endc,
        "combo": combo,
        "lte_combo": lte_combo,
        "nr_combo": nr_combo,
        "total_dl_bw_mhz": total_dl_bw_mhz,
        "total_ul_bw_mhz": total_ul_bw_mhz,
        "summary": summary_text,
        "cqi": pcc_primary.get("cqi") if pcc_primary else None,
        "ri": pcc_primary.get("ri") if pcc_primary else None,
        "tx_pwr": pcc_primary.get("tx_pwr") if pcc_primary else None,
        "scs_khz": pcc_primary.get("scs_khz") if pcc_primary else None,
        "carriers": carriers,
        "source": "edmfapp" if carriers else "none",
    }


def _is_net_port_up(operstate: str, carrier: str, flags_str: str = "") -> bool:
    """Retorna True somente quando a interface está administrativamente UP (IFF_UP) e com enlace ativo."""
    st = (operstate or "").strip().lower()
    car = (carrier or "").strip()
    fl = (flags_str or "").strip()
    if fl:
        try:
            if not (int(fl, 0) & 1):
                return False
        except ValueError:
            pass
    if st == "down":
        return False
    return st == "up" or car == "1"


def _parse_wifi_dat_radio(
    iface: str,
    dat_raw: str,
    iwcfg_raw: str,
    port_info: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Monta resumo do rádio Wi-Fi (ra0 / rai0) 100% via SSH sem consultar HTTP TR-181."""
    kv: Dict[str, str] = {}
    for ln in (dat_raw or "").splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()

    is_up = bool((port_info or {}).get("up"))
    chan = kv.get("Channel", "")
    m_ch = re.search(r"Channel=(\d+)", iwcfg_raw or "")
    if m_ch and m_ch.group(1) != "0":
        chan = m_ch.group(1)
    elif chan == "0":
        chan = "Auto"

    ht_bw = kv.get("HT_BW", "").split(";", 1)[0].strip()
    vht_bw = kv.get("VHT_BW", "").split(";", 1)[0].strip()
    if iface == "rai0":
        if vht_bw == "2":
            bw = "160MHz"
        elif vht_bw == "1":
            bw = "80MHz"
        elif ht_bw == "1":
            bw = "40MHz"
        else:
            bw = "20MHz"
    else:
        bw = "40MHz" if ht_bw == "1" else "20MHz"

    return {
        "name": iface,
        "operatingFrequencyBand": "5GHz" if iface == "rai0" else "2.4GHz",
        "enable": "1" if is_up else "0",
        "status": "Up" if is_up else "Down",
        "channel": chan or "--",
        "operatingChannelBandwidth": bw,
        "currentOperatingChannelBandwidth": bw,
        "transmitPower": kv.get("TxPower", ""),
        "ssid": kv.get("SSID1", ""),
        "source": "ssh",
    }


def _map_tr181_network_type(wc: Dict[str, Any]) -> tuple[int, str, bool]:
    nt = str(wc.get("networkType", "")).strip().upper()
    has_ss = str(wc.get("SSRSRP") or "0").strip() not in ("0", "", "-", "None")
    if nt in ("7", "8", "NR", "5G", "5G_SA", "NR5G") or has_ss:
        if nt in ("7", "NSA", "EN-DC", "ENDC"):
            return 13, "5G NSA (EN-DC)", True
        return 11, "5G (NR)", True
    if nt in ("1", "2", "GSM", "2G", "GPRS", "EDGE"):
        return 0, "2G (GSM)", False
    if nt in ("3", "4", "WCDMA", "UMTS", "3G", "HSPA", "HSPA+"):
        return 2, "3G (WCDMA)", False
    return 7, "4G (LTE)", False


def _build_cell_from_tr181(wc: Dict[str, Any]) -> Dict[str, Any]:
    rat_code, rat_name, is_nr = _map_tr181_network_type(wc)
    rsrp_raw = wc.get("SSRSRP") if is_nr else wc.get("RSRP")
    rsrq_raw = wc.get("SSRSRQ") if is_nr else wc.get("RSRQ")
    sinr_raw = wc.get("SSSINR") if is_nr else wc.get("SNR")
    rsrp_v = _parse_float_metric(rsrp_raw)
    if rsrp_v is not None and rsrp_v >= 0.0:
        rsrp_v = None
    rsrq_v = _parse_float_metric(rsrq_raw)
    if rsrq_v == 0.0 and rsrp_v is None:
        rsrq_v = None
    sinr_v = _parse_float_metric(sinr_raw)
    if sinr_v == 0.0 and rsrp_v is None:
        sinr_v = None

    arfcn_v = _parse_int(str(wc.get("ARFCN", "")))
    pci_v = _parse_int(str(wc.get("PCI", "")))
    if pci_v is not None and pci_v < 0:
        pci_v = None
    m_plmn = re.search(r"PLMN:(\d{5,6})", str(wc.get("ENCGI", "")))
    plmn_s = m_plmn.group(1) if m_plmn else ""
    mcc_s, mnc_s = (plmn_s[:3], plmn_s[3:]) if len(plmn_s) >= 5 else ("", "")
    band_raw = str(wc.get("band") or "").strip()
    band_s = f"n{band_raw}" if is_nr and band_raw else (f"B{band_raw}" if band_raw else "-")

    cid_s = str(wc.get("cid") or "").strip()
    enb_id: Optional[int] = None
    sector_id: Optional[int] = None
    node_b = str(wc.get("nodeBId") or "").strip()
    if node_b.isdigit():
        enb_id = int(node_b)
    if cid_s:
        e2, s2 = parse_cell_id_to_enb(cid_s, rat_code)
        if enb_id is None:
            enb_id = e2
        sector_id = s2

    return {
        "is_serving": True,
        "rat": rat_code,
        "rat_name": rat_name,
        "cell_id": cid_s,
        "enb_id": enb_id,
        "sector_id": sector_id,
        "tac": str(wc.get("TAC") or ""),
        "mcc": mcc_s,
        "mnc": mnc_s,
        "plmn": plmn_s,
        "operator": plmn_to_operator(mcc_s, mnc_s),
        "pci": pci_v,
        "arfcn": arfcn_v,
        "band": band_s,
        "freq_mhz": _parse_float_metric(wc.get("downFreq")),
        "rsrp": rsrp_v,
        "rsrq": rsrq_v,
        "sinr": sinr_v,
        "signal_source": "tr181",
    }


class ModemService:
    def __init__(self, ssh: PersistentSSHBridge, api: TPLinkGDPRClient):
        self.ssh = ssh
        self.api = api
        self._lock = threading.RLock()
        self._last_web_ts = 0.0
        self._last_at_ts = 0.0
        self._last_bands_ts = 0.0
        self._last_extra_overview_ts = 0.0
        self._last_extra_mimo_ts = 0.0
        self._last_extra_ts = 0.0
        self._last_wifi_ts = 0.0
        self._last_throt_ts = 0.0
        self._at_updated_at = 0.0
        self._cached_web: Dict[str, Any] = {}
        self._cached_wifi_live: Dict[str, Dict[str, Any]] = {
            "ra0": {"temp_c": None, "util_pct": None, "util_raw": None, "tx_per": None, "rx_per": None},
            "rai0": {"temp_c": None, "util_pct": None, "util_raw": None, "tx_per": None, "rx_per": None},
        }
        self._cached_wifi_radios: List[Dict[str, Any]] = []
        self._cached_throttling: Dict[str, Any] = {
            "state": "unknown",
            "active": False,
            "active_count": 0,
            "total_devices": 0,
            "active_labels": [],
            "trm_warnings": [],
            "cpu_hw_max_mhz": None,
            "cpu_scaling_max_mhz": None,
            "cpu_capped": False,
            "devices": [],
        }
        self._cached_thermals: Dict[str, Optional[float]] = {}
        self._cached_at: Dict[str, Any] = {
            "rat_active": None,
            "rat_pref": None,
            "e5g_opt": None,
            "reg_4g": None,
            "reg_5g": None,
            "cereg_raw": "",
            "c5greg_raw": "",
            "csq_raw": "",
            "cops_raw": "",
            "lock": {"enabled": False, "raw": ""},
            "bands": {},
            "cells": [],
            "ca": parse_edmfapp_ca("", ""),
            "edmfapp_ca_raw": "",
            "edmfapp_meas_raw": "",
        }
        self._cached_extra_rf: Dict[str, Any] = {}
        self._cached_device_ssh: Dict[str, Any] = {}
        self._prev_cpu: Optional[tuple[int, int]] = None
        self._prev_net: Optional[tuple[float, int, int]] = None

    # --- Telemetria sob demanda (100% SSH, zero forks extras e limpeza de /var/tmp/mp_clnt_*) ---

    def has_cached_bands(self) -> bool:
        with self._lock:
            return bool(self._cached_at.get("bands"))

    def read_uptime_only(self) -> Optional[int]:
        """Leitura ultraleve (0 forks externos) usada no modo ocioso apenas para detectar reboot."""
        with self._lock:
            raw = self.ssh.run_shell("read -r _u _ < /proc/uptime 2>/dev/null; echo $_u", timeout=8.0, retry=True)
            tok = (raw or "").strip().split()
            if tok:
                try:
                    return int(float(tok[0]))
                except ValueError:
                    return None
            return None

    def collect_telemetry(
        self,
        include_web: bool = False,
        include_extra_rf: bool = False,
        include_at: bool = True,
        include_ca: bool = True,
        *,
        include_bands: Optional[bool] = None,
        extra_scope: Optional[str] = None,
        include_wifi: bool = True,
        include_thermals: bool = True,
        include_throttling: bool = True,
        include_sys_net: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            ts = time.time()
            # Compatibilidade retroativa: `extra_scope` sobrepõe `include_extra_rf` quando informado
            if extra_scope is None:
                eff_extra_scope = "all" if include_extra_rf else "none"
            else:
                eff_extra_scope = extra_scope
            eff_include_bands = include_at if include_bands is None else bool(include_bands)

            # Leitura passiva otimizada usando builtins do BusyBox `ash` (`read -r`, `${var##*/}`)
            # para evitar ~130 forks externos por tick no roteador.
            shell_parts: List[str] = [
                'echo "__B_UP__"; _u=""; read -r _u _ < /proc/uptime 2>/dev/null; echo "$_u"',
                'echo "__B_FAN__"; grep "^FAN" /proc/tp_led 2>/dev/null || true',
                'echo "__B_FANRPM__"; for _f in /proc/fan-speed/*/speed; do [ -r "$_f" ] || break; _v=$(cat "$_f" 2>/dev/null); [ -n "$_v" ] && echo "$_v"; done',
            ]
            if include_sys_net:
                shell_parts.extend(
                    [
                        'echo "__B_WANIF__"; awk \'$2=="00000000" {print $1; exit}\' /proc/net/route 2>/dev/null || true',
                        'echo "__B_IP__"; for _c in /sys/class/net/ccmni*; do [ -d "$_c" ] || continue; _fl=""; read -r _fl < "$_c/flags" 2>/dev/null; [ $(( ${_fl:-0} & 1 )) -eq 0 ] && continue; _n="${_c##*/}"; _out=$(/sbin/ifconfig "$_n" 2>/dev/null | grep -E "inet |inet6 "); [ -n "$_out" ] && echo "IF=$_n" && echo "$_out"; done',
                        'echo "__B_MDOG__"; _p=$(pidof mobiledog 2>/dev/null | awk \'{print $1}\'); if [ -n "$_p" ]; then _st=$(awk \'{print $3}\' /proc/$_p/stat 2>/dev/null || echo "?"); echo "$_p:$_st"; fi',
                        'echo "__B_SYS__"; _cpu=""; read -r _cpu < /proc/stat 2>/dev/null; echo "$_cpu"; grep -E "^(MemTotal|MemFree|MemAvailable|Buffers|Cached):" /proc/meminfo; grep -E "ccmni[0-9]+:" /proc/net/dev 2>/dev/null || true; _ck=""; _cg=""; read -r _ck < /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null; read -r _cg < /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null; echo "CPU_KHZ:$_ck"; echo "CPU_GOV:$_cg"; echo "CT_CNT:$(cat /proc/sys/net/netfilter/nf_conntrack_count 2>/dev/null)"; echo "CT_MAX:$(cat /proc/sys/net/netfilter/nf_conntrack_max 2>/dev/null)"',
                        'echo "__B_PORTS__"; for _p in eth0 eth1 ra0 rai0 ccmni2 ccmni3; do _o=""; _c=""; _f=""; read -r _o < "/sys/class/net/$_p/operstate" 2>/dev/null; read -r _c < "/sys/class/net/$_p/carrier" 2>/dev/null; read -r _f < "/sys/class/net/$_p/flags" 2>/dev/null; echo "$_p:$_o:$_c:$_f"; done',
                    ]
                )
            if include_thermals:
                shell_parts.append(
                    'echo "__B_THERM__"; for _z in /sys/class/thermal/thermal_zone*; do [ -d "$_z" ] || continue; _t=""; _v=""; read -r _t < "$_z/type" 2>/dev/null; read -r _v < "$_z/temp" 2>/dev/null; echo "${_z##*/}:$_t:$_v"; done'
                )
            if include_throttling:
                shell_parts.append(
                    'echo "__B_THROT__"; for _c in /sys/class/thermal/cooling_device*; do [ -d "$_c" ] || continue; _t=""; _cs=""; _ms=""; read -r _t < "$_c/type" 2>/dev/null; read -r _cs < "$_c/cur_state" 2>/dev/null; read -r _ms < "$_c/max_state" 2>/dev/null; echo "${_c##*/}:$_t:$_cs:$_ms"; done; _hw=""; _cm=""; read -r _hw < /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq 2>/dev/null; read -r _cm < /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq 2>/dev/null; echo "CPU_MAX_HW:$_hw"; echo "CPU_MAX_CUR:$_cm"'
                )
            if include_wifi:
                # Só executa `iwpriv stat` / `iwconfig` nos rádios que estiverem efetivamente UP
                # (se o Wi-Fi estiver desligado, ZERO ioctls/consultas à MCU N9!)
                shell_parts.extend(
                    [
                        'echo "__B_WPORTS__"; _o0=""; _c0=""; _f0=""; read -r _o0 < /sys/class/net/ra0/operstate 2>/dev/null; read -r _c0 < /sys/class/net/ra0/carrier 2>/dev/null; read -r _f0 < /sys/class/net/ra0/flags 2>/dev/null; _o1=""; _c1=""; _f1=""; read -r _o1 < /sys/class/net/rai0/operstate 2>/dev/null; read -r _c1 < /sys/class/net/rai0/carrier 2>/dev/null; read -r _f1 < /sys/class/net/rai0/flags 2>/dev/null; echo "ra0:$_o0:$_c0:$_f0"; echo "rai0:$_o1:$_c1:$_f1"',
                        'echo "__B_WSTAT0__"; if [ $(( ${_f0:-0} & 1 )) -eq 1 ] && [ "$_o0" != "down" ] && { [ "$_o0" = "up" ] || [ "$_c0" = "1" ]; }; then /usr/sbin/iwpriv ra0 stat 2>/dev/null | grep -E "CurrentTemperature|Channel Utilization|PER=" || true; fi',
                        'echo "__B_WSTAT1__"; if [ $(( ${_f1:-0} & 1 )) -eq 1 ] && [ "$_o1" != "down" ] && { [ "$_o1" = "up" ] || [ "$_c1" = "1" ]; }; then /usr/sbin/iwpriv rai0 stat 2>/dev/null | grep -E "CurrentTemperature|Channel Utilization|PER=" || true; fi',
                        'echo "__B_WDAT0__"; grep -E "^(Channel|HT_BW|VHT_BW|TxPower|SSID1)=" /var/Wireless/RT2860AP/mt7915.dbdc.b0.dat 2>/dev/null || true',
                        'echo "__B_WDAT1__"; grep -E "^(Channel|HT_BW|VHT_BW|TxPower|SSID1)=" /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat 2>/dev/null || true',
                        'echo "__B_IWCFG0__"; if [ $(( ${_f0:-0} & 1 )) -eq 1 ] && [ "$_o0" != "down" ] && { [ "$_o0" = "up" ] || [ "$_c0" = "1" ]; }; then /usr/sbin/iwconfig ra0 2>/dev/null | grep -E "ESSID:|Channel=" || true; fi',
                        'echo "__B_IWCFG1__"; if [ $(( ${_f1:-0} & 1 )) -eq 1 ] && [ "$_o1" != "down" ] && { [ "$_o1" = "up" ] || [ "$_c1" = "1" ]; }; then /usr/sbin/iwconfig rai0 2>/dev/null | grep -E "ESSID:|Channel=" || true; fi',
                    ]
                )
            if not self._cached_device_ssh:
                shell_parts.append(
                    'echo "__B_DEVINFO__"; cat /etc/platform_ver 2>/dev/null || true; echo "---"; cat /etc/vendor_info 2>/dev/null || true'
                )

            ran_mobile_cli = False
            # Consultas AT sob demanda via mobile_cli send_at_cmd (NUNCA usar mipc_wan_cli --at_cmd!)
            if include_at:
                ran_mobile_cli = True
                shell_parts.extend(
                    [
                        'echo "__B_ERAT__"; /usr/sbin/mobile_cli send_at_cmd "AT+ERAT?"',
                        'echo "__B_LCK__"; /usr/sbin/mobile_cli send_at_cmd "AT+EMMCHLCK?"',
                        'echo "__B_CEREG__"; /usr/sbin/mobile_cli send_at_cmd "AT+CEREG?"',
                        'echo "__B_C5G__"; /usr/sbin/mobile_cli send_at_cmd "AT+C5GREG?"',
                        'echo "__B_ECELL__"; /usr/sbin/mobile_cli send_at_cmd "AT+ECELL"',
                    ]
                )
                if include_ca:
                    shell_parts.extend(
                        [
                            'echo "__B_EDMFCA__"; /usr/sbin/mobile_cli send_at_cmd "AT+EDMFAPP=6,4"',
                            'echo "__B_EDMFMEAS__"; /usr/sbin/mobile_cli send_at_cmd "AT+EDMFAPP=6,10"',
                        ]
                    )
            if eff_include_bands:
                ran_mobile_cli = True
                shell_parts.append('echo "__B_EPBSEH__"; /usr/sbin/mobile_cli send_at_cmd "AT+EPBSEH?"')

            if eff_extra_scope in ("overview", "all"):
                ran_mobile_cli = True
                shell_parts.extend(
                    [
                        'echo "__B_LAMBR__"; /usr/sbin/mobile_cli send_at_cmd \'AT+QNWCFG="lte_ambr"\'',
                        'echo "__B_NAMBR__"; /usr/sbin/mobile_cli send_at_cmd \'AT+QNWCFG="nr5g_ambr"\'',
                        'echo "__B_LTPUT__"; /usr/sbin/mobile_cli send_at_cmd \'AT+QNWCFG="lte_throughput_info"\'',
                        'echo "__B_NTPUT__"; /usr/sbin/mobile_cli send_at_cmd \'AT+QNWCFG="nr5g_throughput_info"\'',
                    ]
                )
            if eff_extra_scope in ("mimo", "all"):
                ran_mobile_cli = True
                shell_parts.extend(
                    [
                        'echo "__B_LRSRP__"; /usr/sbin/mobile_cli send_at_cmd \'AT+QNWCFG="lte_rsrp"\'',
                        'echo "__B_NRSRP__"; /usr/sbin/mobile_cli send_at_cmd \'AT+QNWCFG="nr5g_ssb_rsrp"\'',
                        'echo "__B_ERRC__"; /usr/sbin/mobile_cli send_at_cmd \'AT+QNWCFG="errc_nr_meas"\'',
                        'echo "__B_MIMO4__"; /usr/sbin/mobile_cli send_at_cmd \'AT+EGMC=0,"rx_mimo_set"\'',
                        'echo "__B_MIMO5__"; /usr/sbin/mobile_cli send_at_cmd \'AT+ESBP=8,"SBP_NR_SA_RX_DOWNGRADE"\'',
                        'echo "__B_EFD__"; /usr/sbin/mobile_cli send_at_cmd "AT+EFD?"',
                    ]
                )
            if ran_mobile_cli:
                # Limpa sockets Unix órfãos (/var/tmp/mp_clnt_<pid>{,_resp}) deixados pelo mobile_cli em RAM
                shell_parts.append(MP_CLNT_CLEANUP_SH)
            shell_parts.append('echo "__B_END__"')
            # Telemetria é 100% somente leitura: retry=True é seguro
            raw = self.ssh.run_shell("\n".join(shell_parts), timeout=25.0, retry=True)

            def sec(name: str, clean_at: bool = True) -> str:
                m = re.search(rf"__B_{name}__\s*(.*?)(?=__B_[A-Z0-9_]+__|$)", raw, re.S)
                val = m.group(1) if m else ""
                return self.ssh.clean_at(val) if clean_at else val.strip()

            up_raw = sec("UP", clean_at=False)
            wan_route_if = sec("WANIF", clean_at=False).splitlines()[0].strip() if include_sys_net and sec("WANIF", clean_at=False) else ""
            ip_raw = sec("IP", clean_at=False) if include_sys_net else ""
            mdog_raw = sec("MDOG", clean_at=False) if include_sys_net else ""
            therm_raw = sec("THERM", clean_at=False) if include_thermals else ""

            if include_at:
                self._last_at_ts = ts
                at_got_any = False
                erat_raw = sec("ERAT")
                m_rat = re.search(r"\+ERAT:\s*(\d+)(?:,\s*(\d+))?(?:,\s*(\d+))?", erat_raw)
                if m_rat:
                    at_got_any = True
                    self._cached_at["rat_active"] = int(m_rat.group(1))
                    if m_rat.group(3) is not None:
                        self._cached_at["rat_pref"] = int(m_rat.group(3))

                cereg_raw = sec("CEREG")
                c5g_raw = sec("C5G")
                lck_raw = sec("LCK")
                ecell_raw = sec("ECELL")

                if cereg_raw:
                    self._cached_at["cereg_raw"] = cereg_raw
                if c5g_raw:
                    self._cached_at["c5greg_raw"] = c5g_raw
                m_r4 = re.search(r"\+CEREG:\s*(?:\d+,)?(\d+)", cereg_raw)
                if m_r4:
                    at_got_any = True
                    self._cached_at["reg_4g"] = int(m_r4.group(1))
                m_r5 = re.search(r"\+C5GREG:\s*(?:\d+,)?(\d+)", c5g_raw)
                if m_r5:
                    at_got_any = True
                    self._cached_at["reg_5g"] = int(m_r5.group(1))

                if lck_raw:
                    at_got_any = True
                    lock_state: Dict[str, Any] = {"enabled": False, "raw": lck_raw.splitlines()[0]}
                    m_lck = re.search(r"\+EMMCHLCK:\s*1,(\d+),(\d+),(\d+),(\d*)(?:,(\d+))?", lck_raw)
                    if m_lck:
                        lock_state = {
                            "enabled": True,
                            "rat": int(m_lck.group(1)),
                            "gsm1900": int(m_lck.group(2)),
                            "earfcn": int(m_lck.group(3)),
                            "pci": int(m_lck.group(4)) if m_lck.group(4).isdigit() else None,
                            "mode": int(m_lck.group(5)) if (m_lck.group(5) or "").isdigit() else 3,
                            "raw": m_lck.group(0),
                        }
                    self._cached_at["lock"] = lock_state
                parsed_cells = parse_ecell(ecell_raw)
                if parsed_cells or "+ECELL:" in ecell_raw:
                    at_got_any = True
                    self._cached_at["cells"] = parsed_cells
                if include_ca:
                    edmf_ca_raw = sec("EDMFCA")
                    edmf_meas_raw = sec("EDMFMEAS")
                    if "+EDMFAPP:" in edmf_ca_raw:
                        at_got_any = True
                        self._cached_at["edmfapp_ca_raw"] = edmf_ca_raw
                        if "+EDMFAPP:" in edmf_meas_raw:
                            self._cached_at["edmfapp_meas_raw"] = edmf_meas_raw
                        else:
                            self._cached_at["edmfapp_meas_raw"] = ""
                        self._cached_at["ca"] = parse_edmfapp_ca(edmf_ca_raw, self._cached_at["edmfapp_meas_raw"])
                if at_got_any:
                    self._at_updated_at = ts

            if eff_include_bands:
                self._last_bands_ts = ts
                epbseh_raw = sec("EPBSEH")
                parsed_bands = decode_epbseh_response(epbseh_raw)
                if parsed_bands:
                    self._cached_at["bands"] = parsed_bands

            if eff_extra_scope in ("overview", "all"):
                self._last_extra_overview_ts = ts
                self._last_extra_ts = ts
                self._cached_extra_rf["lte_ambr"] = sec("LAMBR")
                self._cached_extra_rf["nr_ambr"] = sec("NAMBR")
                self._cached_extra_rf["lte_throughput"] = sec("LTPUT")
                self._cached_extra_rf["nr_throughput"] = sec("NTPUT")

            if eff_extra_scope in ("mimo", "all"):
                self._last_extra_mimo_ts = ts
                self._last_extra_ts = ts
                self._cached_extra_rf["lte_rsrp_chains"] = sec("LRSRP")
                self._cached_extra_rf["nr_ssb_rsrp_chains"] = sec("NRSRP")
                self._cached_extra_rf["errc_nr_meas"] = sec("ERRC")
                self._cached_extra_rf["lte_mimo"] = sec("MIMO4")
                self._cached_extra_rf["nr_mimo_downgrade"] = sec("MIMO5")
                self._cached_extra_rf["fast_dormancy"] = sec("EFD")

            rat_active = self._cached_at["rat_active"]
            rat_pref = self._cached_at["rat_pref"]
            e5g_opt = self._cached_at["e5g_opt"]
            reg_4g = self._cached_at["reg_4g"]
            reg_5g = self._cached_at["reg_5g"]
            cereg_raw = self._cached_at["cereg_raw"]
            c5g_raw = self._cached_at["c5greg_raw"]
            csq_raw = self._cached_at["csq_raw"]
            cops_raw = self._cached_at["cops_raw"]
            lock_state = dict(self._cached_at["lock"])
            bands = dict(self._cached_at["bands"])
            cells = [dict(c) for c in self._cached_at["cells"]]
            ca_info = dict(self._cached_at["ca"])
            ca_info["carriers"] = [dict(c) for c in ca_info.get("carriers") or []]

            # Parse IPv4/IPv6 priorizando a interface da rota padrão (ccmni*) para evitar pegar IP de interface IMS
            if_ips: Dict[str, Dict[str, str]] = {}
            cur_if = ""
            for ln in ip_raw.splitlines():
                if ln.startswith("IF="):
                    cur_if = ln.split("=", 1)[1].strip()
                    if_ips.setdefault(cur_if, {"ipv4": "", "ipv6": ""})
                elif cur_if:
                    m_v4 = re.search(r"inet addr:([0-9.]+)", ln)
                    if m_v4 and not if_ips[cur_if]["ipv4"]:
                        if_ips[cur_if]["ipv4"] = m_v4.group(1)
                    m_v6 = re.search(r"inet6 addr:\s*([0-9a-fA-F:]+)/", ln)
                    if m_v6:
                        addr6 = m_v6.group(1)
                        if not if_ips[cur_if]["ipv6"] or (
                            if_ips[cur_if]["ipv6"].lower().startswith("fe80") and not addr6.lower().startswith("fe80")
                        ):
                            if_ips[cur_if]["ipv6"] = addr6

            wan_iface = ""
            if wan_route_if and wan_route_if in if_ips:
                wan_iface = wan_route_if
            elif wan_route_if.startswith("ccmni"):
                wan_iface = wan_route_if
            else:
                wan_iface = next((k for k, v in if_ips.items() if v["ipv4"]), "")
                if not wan_iface:
                    wan_iface = next(iter(if_ips.keys()), "ccmni2")

            ipv4 = (if_ips.get(wan_iface) or {}).get("ipv4", "")
            ipv6 = (if_ips.get(wan_iface) or {}).get("ipv6", "")
            if not ipv4:
                ipv4 = next((v["ipv4"] for v in if_ips.values() if v["ipv4"]), "")
            if not ipv6:
                ipv6 = next((v["ipv6"] for v in if_ips.values() if v["ipv6"]), "")

            # Parse mobiledog state (distingue running, paused [SIGSTOP] e stopped)
            mdog_pid = ""
            mdog_state = "stopped"
            if mdog_raw:
                p_parts = mdog_raw.splitlines()[0].split(":", 1)
                if p_parts[0].strip().isdigit():
                    mdog_pid = p_parts[0].strip()
                    st_ch = (p_parts[1].strip() if len(p_parts) > 1 else "").upper()
                    mdog_state = "paused" if st_ch.startswith("T") else "running"

            # Parse sensores térmicos sem colisão de nomes duplicados (reaproveita cache se não coletado neste tick)
            thermals: Dict[str, Optional[float]] = dict(self._cached_thermals) if not include_thermals else {}
            if include_thermals:
                for ln in therm_raw.splitlines():
                    parts = ln.split(":")
                    if len(parts) >= 3:
                        zname = parts[0].strip()
                        ztype = parts[1].strip() or zname
                        tval = parts[2].strip()
                        if tval.lstrip("-").isdigit():
                            c_val = round(int(tval) / 1000.0, 1)
                            key = ztype if ztype not in thermals else f"{ztype}_{zname}"
                            thermals[key] = None if c_val < -50 else c_val
                # Preserva última leitura Wi-Fi quando include_wifi=False neste tick
                if not include_wifi:
                    for wk in ("wifi_2g", "wifi_5g"):
                        if wk in self._cached_thermals:
                            thermals[wk] = self._cached_thermals[wk]

            # Parse CPU %, RAM %, uptime e Mbps WAN somando todas interfaces ccmni*
            sys_raw = sec("SYS", clean_at=False) if include_sys_net else ""
            cpu_pct: Optional[float] = None
            cpu_mhz: Optional[int] = None
            cpu_gov: str = ""
            ct_count: Optional[int] = None
            ct_max: Optional[int] = None
            uptime_sec: Optional[int] = None
            if up_raw:
                toks_u = up_raw.split()
                if toks_u:
                    try:
                        uptime_sec = int(float(toks_u[0]))
                    except ValueError:
                        pass
            mem_total_kb = mem_avail_kb = mem_free_kb = mem_buf_kb = mem_cache_kb = 0
            rx_bytes = tx_bytes = 0
            for ln in sys_raw.splitlines():
                if ln.startswith("cpu "):
                    nums = [int(x) for x in ln.split()[1:] if x.isdigit()]
                    # Linux /proc/stat inclui guest/guest_nice dentro de user/nice; somar apenas os 8 primeiros campos evita double-count
                    base_nums = nums[:8]
                    if len(base_nums) >= 4:
                        total = sum(base_nums)
                        idle = base_nums[3] + (base_nums[4] if len(base_nums) > 4 else 0)
                        if self._prev_cpu is not None:
                            dt = total - self._prev_cpu[0]
                            di = idle - self._prev_cpu[1]
                            if dt > 0:
                                cpu_pct = round(max(0.0, min(100.0, 100.0 * (dt - di) / dt)), 1)
                        self._prev_cpu = (total, idle)
                elif ln.startswith("UPTIME:"):
                    toks = ln.split(":", 1)[1].strip().split()
                    if toks:
                        try:
                            uptime_sec = int(float(toks[0]))
                        except ValueError:
                            pass
                elif ln.startswith("CPU_KHZ:"):
                    v = ln.split(":", 1)[1].strip()
                    if v.isdigit():
                        cpu_mhz = round(int(v) / 1000)
                elif ln.startswith("CPU_GOV:"):
                    cpu_gov = ln.split(":", 1)[1].strip()
                elif ln.startswith("CT_CNT:"):
                    v = ln.split(":", 1)[1].strip()
                    if v.isdigit():
                        ct_count = int(v)
                elif ln.startswith("CT_MAX:"):
                    v = ln.split(":", 1)[1].strip()
                    if v.isdigit():
                        ct_max = int(v)
                elif ln.startswith("MemTotal:"):
                    toks = ln.split()
                    if len(toks) >= 2 and toks[1].isdigit():
                        mem_total_kb = int(toks[1])
                elif ln.startswith("MemAvailable:"):
                    toks = ln.split()
                    if len(toks) >= 2 and toks[1].isdigit():
                        mem_avail_kb = int(toks[1])
                elif ln.startswith("MemFree:"):
                    toks = ln.split()
                    if len(toks) >= 2 and toks[1].isdigit():
                        mem_free_kb = int(toks[1])
                elif ln.startswith("Buffers:"):
                    toks = ln.split()
                    if len(toks) >= 2 and toks[1].isdigit():
                        mem_buf_kb = int(toks[1])
                elif ln.startswith("Cached:"):
                    toks = ln.split()
                    if len(toks) >= 2 and toks[1].isdigit():
                        mem_cache_kb = int(toks[1])
                elif re.search(r"ccmni\d+:", ln):
                    after = ln.split(":", 1)[1].split()
                    if len(after) >= 9 and after[0].isdigit() and after[8].isdigit():
                        rx_bytes += int(after[0])
                        tx_bytes += int(after[8])

            avail = mem_avail_kb if mem_avail_kb > 0 else (mem_free_kb + mem_buf_kb + mem_cache_kb)
            mem_used_kb = max(0, mem_total_kb - avail)
            mem_pct = round(100.0 * mem_used_kb / mem_total_kb, 1) if mem_total_kb > 0 else None

            dl_mbps = ul_mbps = 0.0
            if self._prev_net is not None and (rx_bytes or tx_bytes):
                dt = ts - self._prev_net[0]
                if rx_bytes < self._prev_net[1] or tx_bytes < self._prev_net[2]:
                    # Contador zerou após queda/reconexão da interface: reinicia baseline sem pico espúrio
                    self._prev_net = (ts, rx_bytes, tx_bytes)
                elif dt > 0.2:
                    drx = max(0, rx_bytes - self._prev_net[1])
                    dtx = max(0, tx_bytes - self._prev_net[2])
                    dl_mbps = round((drx * 8.0) / (dt * 1_000_000.0), 2)
                    ul_mbps = round((dtx * 8.0) / (dt * 1_000_000.0), 2)
            if rx_bytes or tx_bytes:
                self._prev_net = (ts, rx_bytes, tx_bytes)
            else:
                self._prev_net = None

            # Parse portas físicas
            ports_raw = sec("PORTS", clean_at=False) if include_sys_net else ""
            ports: Dict[str, Dict[str, Any]] = {}
            for ln in ports_raw.splitlines():
                p = ln.split(":")
                if len(p) >= 3:
                    st_p = p[1].strip()
                    car_p = p[2].strip()
                    fl_p = p[3].strip() if len(p) >= 4 else ""
                    ports[p[0].strip()] = {"state": st_p, "up": _is_net_port_up(st_p, car_p, fl_p)}

            wports: Dict[str, Dict[str, Any]] = {}
            if include_wifi:
                for ln in sec("WPORTS", clean_at=False).splitlines():
                    p = ln.split(":")
                    if len(p) >= 3:
                        st_p = p[1].strip()
                        car_p = p[2].strip()
                        fl_p = p[3].strip() if len(p) >= 4 else ""
                        info_p = {"state": st_p, "up": _is_net_port_up(st_p, car_p, fl_p)}
                        wports[p[0].strip()] = info_p
                        if p[0].strip() not in ports:
                            ports[p[0].strip()] = info_p

            # Parse resumo Wi-Fi (sob demanda + cache entre ciclos; ZERO iwpriv em rádios desligados)
            def _wquick(raw_w: str) -> Dict[str, Any]:
                d: Dict[str, Any] = {"temp_c": None, "util_pct": None, "util_raw": None, "tx_per": None, "rx_per": None}
                for ln in raw_w.splitlines():
                    if "CurrentTemperature" in ln:
                        m = re.search(r"=\s*(-?\d+)", ln)
                        if m:
                            d["temp_c"] = int(m.group(1))
                    elif "Channel Utilization" in ln:
                        m = re.search(r"=\s*(\d+)", ln)
                        if m:
                            # mt_wifi get_channel_utilization() usa escala 0..255 (IEEE 802.11 BSS Load)
                            raw_u = int(m.group(1))
                            d["util_raw"] = raw_u
                            d["util_pct"] = round(min(255, max(0, raw_u)) * 100.0 / 255.0)
                    elif "Tx fail" in ln:
                        m = re.search(r"PER=([0-9.]+)%", ln)
                        if m:
                            d["tx_per"] = float(m.group(1))
                    elif "Rx with CRC" in ln:
                        m = re.search(r"PER=([0-9.]+)%", ln)
                        if m:
                            d["rx_per"] = float(m.group(1))
                return d

            if include_wifi:
                self._last_wifi_ts = ts
                w2 = _wquick(sec("WSTAT0", clean_at=False))
                w5 = _wquick(sec("WSTAT1", clean_at=False))
                self._cached_wifi_live = {"ra0": w2, "rai0": w5}
                if w2["temp_c"] is not None:
                    thermals["wifi_2g"] = float(w2["temp_c"])
                else:
                    thermals.pop("wifi_2g", None)
                if w5["temp_c"] is not None:
                    thermals["wifi_5g"] = float(w5["temp_c"])
                else:
                    thermals.pop("wifi_5g", None)
                ssh_wifi_radios = [
                    _parse_wifi_dat_radio("ra0", sec("WDAT0", clean_at=False), sec("IWCFG0", clean_at=False), wports.get("ra0") or ports.get("ra0")),
                    _parse_wifi_dat_radio("rai0", sec("WDAT1", clean_at=False), sec("IWCFG1", clean_at=False), wports.get("rai0") or ports.get("rai0")),
                ]
                self._cached_wifi_radios = ssh_wifi_radios
            else:
                w2 = dict(self._cached_wifi_live.get("ra0") or {})
                w5 = dict(self._cached_wifi_live.get("rai0") or {})
                ssh_wifi_radios = [dict(r) for r in self._cached_wifi_radios]
                # Atualiza operstate up/down no cache caso ports tenha sido coletado
                if ports and ssh_wifi_radios:
                    for rad in ssh_wifi_radios:
                        p_info = ports.get(rad.get("name", ""))
                        if p_info is not None:
                            is_up = bool(p_info.get("up"))
                            rad["enable"] = "1" if is_up else "0"
                            rad["status"] = "Up" if is_up else "Down"
                            if not is_up:
                                if rad["name"] == "ra0":
                                    w2 = {"temp_c": None, "util_pct": None, "util_raw": None, "tx_per": None, "rx_per": None}
                                    thermals.pop("wifi_2g", None)
                                elif rad["name"] == "rai0":
                                    w5 = {"temp_c": None, "util_pct": None, "util_raw": None, "tx_per": None, "rx_per": None}
                                    thermals.pop("wifi_5g", None)

            if include_thermals or include_wifi:
                self._cached_thermals = dict(thermals)

            if not self._cached_device_ssh:
                dev_raw = sec("DEVINFO", clean_at=False)
                if dev_raw:
                    bba_ver = ""
                    m_bba = re.search(r"BBA Platform version:\s*(\S+)", dev_raw)
                    if m_bba:
                        bba_ver = f"BBA {m_bba.group(1)}"
                    self._cached_device_ssh = {
                        "X_TP_DeviceModel": "NX620v",
                        "softwareVersion": bba_ver or "RG500L-EU",
                    }

            fan_tpled_raw = sec("FAN", clean_at=False)
            fan_rpm_raw = sec("FANRPM", clean_at=False)

            # Parse indicadores nativos de thermal throttling (sob demanda + cache entre ciclos)
            if include_throttling:
                self._last_throt_ts = ts
                cdev_meta = {
                    "thermal-cpufreq-0": ("CPU Freq", "soc_max >= 95°C"),
                    "thermal-devfreq-0": ("DRAM / Bus", "soc_max >= 95°C"),
                    "tx-pwr-pa1": ("TX Power PA 4G", "ltepa_ntc >= 97°C"),
                    "tx-pwr-pa2": ("TX Power PA 5G", "nrpa_ntc >= 97°C"),
                    "mutt-pa1": ("Modem MUTT 5G", "md_5g >= 110°C"),
                    "mutt-pa2": ("Modem MUTT 4G", "md_4g >= 117°C"),
                    "mutt-pa1-no-ims": ("PA1 Corte Dados", "emergencia"),
                    "mutt-pa2-no-ims": ("PA2 Corte Dados", "emergencia"),
                    "scg-off-pa2": ("5G SCG Off", "EN-DC termico"),
                }
                throt_raw = sec("THROT", clean_at=False)
                cdevs: List[Dict[str, Any]] = []
                cpu_hw_max_khz: Optional[int] = None
                cpu_cur_max_khz: Optional[int] = None
                for ln in throt_raw.splitlines():
                    ln = ln.strip()
                    if ln.startswith("CPU_MAX_HW:"):
                        v = ln.split(":", 1)[1].strip()
                        if v.isdigit():
                            cpu_hw_max_khz = int(v)
                    elif ln.startswith("CPU_MAX_CUR:"):
                        v = ln.split(":", 1)[1].strip()
                        if v.isdigit():
                            cpu_cur_max_khz = int(v)
                    elif ln.startswith("cooling_device"):
                        parts = ln.split(":")
                        if len(parts) >= 4:
                            cid, ctype = parts[0].strip(), parts[1].strip()
                            cur_tok = parts[2].strip()
                            max_tok = parts[3].strip()
                            cur_s: Optional[int] = int(cur_tok) if cur_tok.isdigit() else None
                            max_s: Optional[int] = int(max_tok) if max_tok.isdigit() else None
                            lbl, trip = cdev_meta.get(ctype, (ctype, ""))
                            pct = (
                                round(100.0 * cur_s / max_s, 1)
                                if (cur_s is not None and max_s is not None and max_s > 0)
                                else None
                            )
                            cdevs.append(
                                {
                                    "id": cid,
                                    "type": ctype,
                                    "label": lbl,
                                    "trip": trip,
                                    "cur_state": cur_s,
                                    "max_state": max_s,
                                    "pct": pct,
                                    "active": bool(cur_s is not None and cur_s > 0),
                                }
                            )
                cpu_hw_max_mhz = round(cpu_hw_max_khz / 1000) if cpu_hw_max_khz else None
                cpu_scaling_max_mhz = round(cpu_cur_max_khz / 1000) if cpu_cur_max_khz else None
                cpu_capped = bool(cpu_hw_max_khz and cpu_cur_max_khz and cpu_cur_max_khz < cpu_hw_max_khz)
                active_devs = [f"{d['label']} ({d['cur_state']}/{d['max_state']})" for d in cdevs if d["active"]]
                if cpu_capped and not any(d["type"] == "thermal-cpufreq-0" and d["active"] for d in cdevs):
                    active_devs.append(f"CPU Cap ({cpu_scaling_max_mhz}/{cpu_hw_max_mhz} MHz)")

                trm_warnings: List[str] = []
                for sensor_key, label_txt, limit_c in (
                    ("soc_dram_ntc", "soc_dram", 75.0),
                    ("ltepa_ntc", "ltepa", 77.0),
                    ("nrpa_ntc", "nrpa", 77.0),
                    ("soc_max", "soc_max", 85.0),
                ):
                    s_val = thermals.get(sensor_key)
                    if s_val is not None and s_val >= limit_c:
                        trm_warnings.append(f"{label_txt} {s_val}°C >= {int(limit_c)}°C")

                if not cdevs and not active_devs and not trm_warnings:
                    throt_state = "unknown"
                elif active_devs:
                    throt_state = "throttling"
                elif trm_warnings:
                    throt_state = "warning"
                else:
                    throt_state = "normal"

                throttling = {
                    "state": throt_state,
                    "active": bool(active_devs),
                    "active_count": sum(1 for d in cdevs if d["active"]),
                    "total_devices": len(cdevs),
                    "active_labels": active_devs,
                    "trm_warnings": trm_warnings,
                    "cpu_hw_max_mhz": cpu_hw_max_mhz,
                    "cpu_scaling_max_mhz": cpu_scaling_max_mhz,
                    "cpu_capped": cpu_capped,
                    "devices": cdevs,
                }
                self._cached_throttling = throttling
            else:
                throttling = dict(self._cached_throttling)

            extra_rf = dict(self._cached_extra_rf)
            if ca_info.get("summary"):
                extra_rf["ca_band_info"] = ca_info["summary"]
            else:
                extra_rf.setdefault("ca_band_info", "")

            # ZERO polling HTTP periódico! Só consulta /cgi_gdpr?9 se include_web=True for explicitamente pedido
            # (evita roubar a sessão única de 192.168.1.1 do navegador do usuário).
            if include_web:
                try:
                    snap = self.api.get_snapshot()
                    snap["error"] = None
                    self._cached_web = snap
                    self._last_web_ts = ts
                except Exception as exc:
                    if self._cached_web:
                        self._cached_web = {**self._cached_web, "error": str(exc)}
                    else:
                        self._cached_web = {"error": str(exc)}

            # Fallback passivo de IPv4/IPv6 e célula servidora via TR-181 (se houver cache prévio)
            web_link = self._cached_web.get("link") or {}
            if not ipv4 and web_link.get("ipv4"):
                ipv4 = str(web_link.get("ipv4"))
            if not ipv6 and web_link.get("ipv6"):
                ipv6 = str(web_link.get("ipv6"))

            web_cells = self._cached_web.get("serving_cells")
            if not cells and isinstance(web_cells, list):
                for wc in web_cells:
                    cells.append(_build_cell_from_tr181(wc))
                if cells and rat_active is None:
                    rat_active = cells[0]["rat"]

            # Mescla portadoras CA (AT+EDMFAPP=6,4 + 6,10) com células AT+ECELL:
            # - Enriquece a(s) PCell(s) com papel PCC, largura de banda DL/UL, CQI, RI e SCS
            # - Insere todas as SCCs (e NR PCC em EN-DC) logo após a PCell, antes das vizinhas NEIGH
            ca_carriers = ca_info.get("carriers") or []
            if ca_carriers:
                primary_ecell = next((c for c in cells if c.get("is_serving")), cells[0] if cells else None)
                base_operator = primary_ecell.get("operator", "") if primary_ecell else ""
                base_plmn = primary_ecell.get("plmn", "") if primary_ecell else ""
                base_mcc = primary_ecell.get("mcc", "") if primary_ecell else ""
                base_mnc = primary_ecell.get("mnc", "") if primary_ecell else ""

                extra_ca_rows: List[Dict[str, Any]] = []
                for car in ca_carriers:
                    car_is_nr = car["tech"] == "NR"
                    matched_ecell = None
                    if car["is_pcc"]:
                        for ec in cells:
                            ec_is_nr = ec.get("rat") in (8, 10, 11, 12) or (
                                ec.get("rat") == 13 and (ec.get("arfcn") or 0) >= 100000
                            )
                            if ec.get("is_serving") and ec_is_nr == car_is_nr:
                                if (
                                    (car.get("pci") is not None and ec.get("pci") == car.get("pci"))
                                    or (car.get("arfcn") is not None and ec.get("arfcn") == car.get("arfcn"))
                                    or True
                                ):
                                    matched_ecell = ec
                                    break
                    if matched_ecell is not None:
                        matched_ecell["ca_role"] = "NR PCC" if (ca_info.get("is_endc") and car_is_nr) else "PCC"
                        matched_ecell["is_scc"] = False
                        matched_ecell["dl_bw_mhz"] = car.get("dl_bw_mhz")
                        matched_ecell["ul_bw_mhz"] = car.get("ul_bw_mhz")
                        matched_ecell["cqi"] = car.get("cqi")
                        matched_ecell["ri"] = car.get("ri")
                        matched_ecell["tx_pwr"] = car.get("tx_pwr")
                        matched_ecell["scs_khz"] = car.get("scs_khz")
                        if matched_ecell.get("band") in ("-", "", None, "NR") or "/" in str(matched_ecell.get("band") or ""):
                            matched_ecell["band"] = car["band"]
                        if matched_ecell.get("rsrp") is None and car.get("rsrp") is not None:
                            matched_ecell["rsrp"] = car["rsrp"]
                        if matched_ecell.get("rsrq") is None and car.get("rsrq") is not None:
                            matched_ecell["rsrq"] = car["rsrq"]
                        if matched_ecell.get("sinr") is None and car.get("sinr") is not None:
                            matched_ecell["sinr"] = car["sinr"]
                    else:
                        role_lbl = (
                            "NR PCC"
                            if (car["is_pcc"] and car_is_nr and ca_info.get("is_endc"))
                            else (f"NR {car['role']}" if (car_is_nr and ca_info.get("is_endc")) else car["role"])
                        )
                        extra_ca_rows.append(
                            {
                                "is_serving": True,
                                "is_scc": car["is_scc"],
                                "ca_role": role_lbl,
                                "ca_state": car.get("dl_state"),
                                "rat": car["rat"],
                                "rat_name": car["rat_name"],
                                "cell_id": "",
                                "enb_id": None,
                                "sector_id": None,
                                "tac": "",
                                "mcc": base_mcc,
                                "mnc": base_mnc,
                                "plmn": base_plmn,
                                "operator": base_operator,
                                "pci": car.get("pci"),
                                "arfcn": car.get("arfcn"),
                                "band": car["band"],
                                "freq_mhz": car.get("freq_mhz"),
                                "dl_bw_mhz": car.get("dl_bw_mhz"),
                                "ul_bw_mhz": car.get("ul_bw_mhz"),
                                "scs_khz": car.get("scs_khz"),
                                "rsrp": car.get("rsrp"),
                                "rsrq": car.get("rsrq"),
                                "sinr": car.get("sinr"),
                                "cqi": car.get("cqi"),
                                "ri": car.get("ri"),
                                "tx_pwr": car.get("tx_pwr"),
                                "signal_source": "edmfapp",
                            }
                        )
                if extra_ca_rows:
                    # Insere SCCs / NR PCC logo após as servidoras do ECELL e antes das vizinhas NEIGH
                    insert_idx = 0
                    while insert_idx < len(cells) and cells[insert_idx].get("is_serving"):
                        insert_idx += 1
                    cells[insert_idx:insert_idx] = extra_ca_rows

            serving = next((c for c in cells if c.get("is_serving") and not c.get("is_scc")), cells[0] if cells else None)
            if serving is not None and ca_info.get("active"):
                serving["ca_combo"] = ca_info["combo"]
                serving["ca_count"] = ca_info["carrier_count"]
                serving["total_dl_bw_mhz"] = ca_info.get("total_dl_bw_mhz")
                serving["total_ul_bw_mhz"] = ca_info.get("total_ul_bw_mhz")

            # Se AT+ECELL trouxe uma servidora sem métricas de sinal (ex.: RAT 13 transitório),
            # tenta completar RSRP/RSRQ/SINR/banda a partir do snapshot TR-181 (sem mascarar vizinha!)
            if (
                serving is not None
                and serving.get("rsrp") is None
                and serving.get("rsrq") is None
                and serving.get("sinr") is None
                and isinstance(web_cells, list)
                and web_cells
            ):
                tr_cells = [_build_cell_from_tr181(wc) for wc in web_cells]
                matched = next(
                    (
                        tc
                        for tc in tr_cells
                        if (serving.get("pci") is not None and tc.get("pci") == serving.get("pci"))
                        or (serving.get("arfcn") is not None and tc.get("arfcn") == serving.get("arfcn"))
                    ),
                    tr_cells[0],
                )
                if matched.get("rsrp") is not None or matched.get("sinr") is not None:
                    serving["rsrp"] = matched.get("rsrp")
                    serving["rsrq"] = matched.get("rsrq")
                    serving["sinr"] = matched.get("sinr")
                    if serving.get("band") in ("-", "", None) and matched.get("band") not in ("-", "", None):
                        serving["band"] = matched["band"]
                    if serving.get("freq_mhz") is None and matched.get("freq_mhz") is not None:
                        serving["freq_mhz"] = matched["freq_mhz"]
                    serving["signal_source"] = "tr181_fallback"

            at_stale = bool(self._at_updated_at > 0 and (ts - self._at_updated_at) > 45.0)

            # Monta payload `web` compatível usando dados SSH quando não há snapshot HTTP (zero login em 192.168.1.1!)
            web_compat: Dict[str, Any] = dict(self._cached_web)
            dev_compat = dict(web_compat.get("device") or self._cached_device_ssh or {})
            if uptime_sec is not None:
                dev_compat["upTime"] = uptime_sec
            if dev_compat:
                web_compat["device"] = dev_compat
            if not web_compat.get("wifi_radios"):
                web_compat["wifi_radios"] = ssh_wifi_radios
            else:
                # Atualiza operstate/canal/BW/TxPower ao vivo do SSH mesmo se existir snapshot antigo
                web_compat["wifi_radios"] = ssh_wifi_radios

            return {
                "ts": ts,
                "connected_ssh": self.ssh.connected,
                "at_updated_at": self._at_updated_at or None,
                "at_stale": at_stale,
                "rat_active": rat_active,
                "rat_active_name": ACTIVE_RAT_NAMES.get(rat_active, f"RAT({rat_active})") if rat_active is not None else "?",
                "rat_pref": rat_pref,
                "rat_pref_name": ERAT_PREF_NAMES.get(rat_pref, str(rat_pref)) if rat_pref is not None else "?",
                "e5g_opt": e5g_opt,
                "e5g_opt_name": E5GOPT_NAMES.get(e5g_opt, str(e5g_opt)) if e5g_opt is not None else "?",
                "reg_4g": reg_4g,
                "reg_5g": reg_5g,
                "cereg_raw": cereg_raw,
                "c5greg_raw": c5g_raw,
                "csq_raw": csq_raw,
                "cops_raw": cops_raw,
                "lock": lock_state,
                "bands": bands,
                "ca": ca_info,
                "serving": serving,
                "cells": cells,
                "wan_iface": wan_iface,
                "ipv4": ipv4,
                "ipv6": ipv6,
                "mobiledog_running": mdog_state == "running",
                "mobiledog_state": mdog_state,
                "mobiledog_pid": mdog_pid,
                "thermals": thermals,
                "throttling": throttling,
                "system": {
                    "uptime_sec": uptime_sec,
                    "cpu_pct": cpu_pct,
                    "cpu_mhz": cpu_mhz,
                    "cpu_gov": cpu_gov,
                    "conntrack_count": ct_count,
                    "conntrack_max": ct_max,
                    "mem_pct": mem_pct,
                    "mem_used_mb": round(mem_used_kb / 1024.0, 1),
                    "mem_total_mb": round(mem_total_kb / 1024.0, 1),
                    "dl_mbps": dl_mbps,
                    "ul_mbps": ul_mbps,
                    "rx_bytes": rx_bytes,
                    "tx_bytes": tx_bytes,
                    "ports": ports,
                },
                "wifi_live": {"ra0": w2, "rai0": w5},
                "wifi_radios": ssh_wifi_radios,
                "_fan_tpled_raw": fan_tpled_raw,
                "_fan_rpm_raw": fan_rpm_raw,
                "extra_rf": extra_rf,
                "web": web_compat,
            }

    # --- Controles de Rádio e Locks ---

    def lock_earfcn(
        self,
        earfcn: int,
        pci: Optional[int] = None,
        rat: int = 7,
        mode: int = 3,
        rat_mode: Optional[str] = "4g",
        cycle: bool = True,
    ) -> Dict[str, Any]:
        if int(rat) not in (0, 2, 7):
            raise ValueError(f"RAT inválido para AT+EMMCHLCK: {rat} (use 0=2G, 2=3G ou 7=4G).")
        if int(mode) not in (0, 3):
            raise ValueError(f"Modo inválido para AT+EMMCHLCK: {mode} (use 0 ou 3).")
        if int(earfcn) < 0 or int(earfcn) > 262143:
            raise ValueError(f"EARFCN/ARFCN fora de faixa: {earfcn}.")
        if pci is not None and not (0 <= int(pci) <= 1007):
            raise ValueError(f"PCI/PSC inválido: {pci}.")
        if rat_mode is not None and rat_mode != "":
            if rat_mode.lower() not in RAT_CODES:
                raise ValueError(f"rat_mode inválido: {rat_mode}. Opções: {', '.join(sorted(RAT_CODES))}.")

        cmd = (
            f"AT+EMMCHLCK=1,{int(rat)},0,{int(earfcn)},,{int(mode)}"
            if pci is None
            else f"AT+EMMCHLCK=1,{int(rat)},0,{int(earfcn)},{int(pci)},{int(mode)}"
        )
        cmds: List[str] = []
        sleeps: Dict[int, float] = {}
        if rat_mode:
            cmds.append(f"AT+ERAT={RAT_CODES[rat_mode.lower()]}")
            sleeps[len(cmds) - 1] = 0.4
        cmd_idx = len(cmds)
        cmds.append(cmd)
        if cycle:
            cmds.extend(["AT+CFUN=4", "AT+CFUN=1"])
            sleeps[len(cmds) - 2] = 1.5
        cmds.append("AT+EMMCHLCK?")
        outs = self.ssh.at_batch(cmds, sleep_after=sleeps)
        self._last_at_ts = 0.0
        return {"cmd": cmd, "resp": outs[cmd_idx] if cmd_idx < len(outs) else "", "verify": outs[-1] if outs else ""}

    def lock_bands(
        self,
        lte: Optional[List[int]] = None,
        nr: Optional[List[int]] = None,
        umts: Optional[List[int]] = None,
        cycle: bool = True,
    ) -> Dict[str, Any]:
        cur = decode_epbseh_response(self.ssh.at("AT+EPBSEH?", retry=True))
        if not cur and (lte is None or nr is None or umts is None):
            raise RuntimeError("Falha ao ler bandas atuais via AT+EPBSEH?; abortando para não sobrescrever NVRAM.")
        g_hex = cur.get("gsm_hex") or DEFAULT_EPBSEH_GSM
        u_hex = encode_epbseh_words(umts, 1) if umts is not None else cur["umts_hex"]
        l_hex = encode_epbseh_words(lte, 2) if lte is not None else cur["lte_hex"]
        n_hex = encode_epbseh_words(nr, 3) if nr is not None else cur["nr_hex"]
        set_cmd = f'AT+EPBSEH="{g_hex}","{u_hex}","{l_hex}","{n_hex}"'
        cmds = [set_cmd]
        sleeps: Dict[int, float] = {}
        if cycle:
            cmds.extend(["AT+CFUN=4", "AT+CFUN=1"])
            sleeps[1] = 1.5
        cmds.append("AT+EPBSEH?")
        outs = self.ssh.at_batch(cmds, sleep_after=sleeps)
        parsed = decode_epbseh_response(outs[-1])
        if parsed:
            self._cached_at["bands"] = parsed
            self._last_bands_ts = time.time()
        self._last_at_ts = 0.0
        return {"cmd": set_cmd, "resp": outs[0], "bands": parsed}

    def unlock_all(self, target_rat: Optional[str] = None, restore_bands: bool = True, cycle: bool = True) -> Dict[str, Any]:
        if target_rat and target_rat.lower() not in RAT_CODES:
            raise ValueError(f"RAT alvo inválido: {target_rat}")
        cmds = ["AT+EMMCHLCK=0", "AT+EPRATL=0", "AT+COPS=0"]
        if restore_bands:
            cmds.append(
                f'AT+EPBSEH="{DEFAULT_EPBSEH_GSM}","{DEFAULT_EPBSEH_UMTS}","{DEFAULT_EPBSEH_LTE}","{DEFAULT_EPBSEH_NR}"'
            )
        if target_rat:
            cmds.append(f"AT+ERAT={RAT_CODES[target_rat.lower()]}")
        sleeps: Dict[int, float] = {}
        if cycle:
            cmds.extend(["AT+CFUN=4", "AT+CFUN=1"])
            sleeps[len(cmds) - 2] = 1.5
        outs = self.ssh.at_batch(cmds, sleep_after=sleeps)
        web_res: Dict[str, Any] = {}
        try:
            with self.api.session():
                web_res["4g"] = self.api.set_4g_cell_lock(False)
                web_res["5g"] = self.api.set_5g_cell_lock(False)
        except Exception as exc:
            web_res["error"] = str(exc)
        self._last_at_ts = 0.0
        self._last_bands_ts = 0.0
        return {"at_outputs": outs, "web": web_res}

    def set_rat(self, mode: str, persist_web: bool = False, cycle: bool = True) -> Dict[str, Any]:
        key = (mode or "").strip().lower()
        if key not in RAT_CODES:
            raise ValueError(f"Modo RAT inválido: {mode}. Opções: {', '.join(sorted(RAT_CODES))}.")
        code = RAT_CODES[key]
        cmds = [f"AT+ERAT={code}"]
        sleeps: Dict[int, float] = {}
        if cycle:
            cmds.extend(["AT+CFUN=4", "AT+CFUN=1"])
            sleeps[1] = 1.5
        outs = self.ssh.at_batch(cmds, sleep_after=sleeps)
        web_out = None
        if persist_web:
            m = {
                "3g": "3G Only",
                "4g": "4G Only",
                "5g": "5G Only",
                "4g5g": "5G Preferred",
                "5g4g": "5G Preferred",
                "auto": "5G Preferred",
            }
            if key in m:
                web_out = self.api.set_network_mode(m[key])
        self._last_at_ts = 0.0
        return {"at": outs, "web": web_out}

    def set_5g_opt(self, opt: str) -> str:
        key = (opt or "").strip().lower()
        if key not in E5GOPT_CODES:
            raise ValueError(f"Opção 5G inválida: {opt}. Use: off, sa, nsa ou both.")
        return self.ssh.at(f"AT+E5GOPT={E5GOPT_CODES[key]}")

    def set_epratl(self, enable: bool, rat: Optional[int] = None) -> str:
        if enable and rat is not None:
            if int(rat) not in (0, 1, 2, 3, 5, 7, 11, 15, 19, 22):
                raise ValueError(f"RAT inválido para AT+EPRATL: {rat}")
            return self.ssh.at(f"AT+EPRATL=1,{int(rat)}")
        return self.ssh.at("AT+EPRATL=0")

    def set_mimo(self, tech: str, mode: str) -> Dict[str, str]:
        t_clean = (tech or "").strip().lower()
        m_clean = (mode or "").strip().lower()
        if t_clean not in ("4g", "5g"):
            raise ValueError(f"Tecnologia MIMO inválida: {tech} (use '4g' ou '5g').")
        if m_clean not in ("4x4", "2x2"):
            raise ValueError(f"Modo MIMO inválido: {mode} (use '4x4' ou '2x2').")
        if t_clean == "4g":
            cmd = 'AT+EGMC=1,"rx_mimo_set",1,1,1,1,1,1' if m_clean == "4x4" else 'AT+EGMC=1,"rx_mimo_set",1,0,0,1,1,1'
            r = self.ssh.at_batch([cmd, 'AT+EGMC=0,"rx_mimo_set"'])
            self._cached_extra_rf["lte_mimo"] = r[1]
            self._last_extra_mimo_ts = time.time()
            return {"cmd": cmd, "resp": r[0], "verify": r[1]}
        val = 0 if m_clean == "4x4" else 3
        cmd = f'AT+ESBP=6,"SBP_NR_SA_RX_DOWNGRADE",{val}'
        r = self.ssh.at_batch([cmd, 'AT+ESBP=8,"SBP_NR_SA_RX_DOWNGRADE"'])
        self._cached_extra_rf["nr_mimo_downgrade"] = r[1]
        self._last_extra_mimo_ts = time.time()
        return {"cmd": cmd, "resp": r[0], "verify": r[1]}

    def set_fast_dormancy(self, param: str) -> Dict[str, str]:
        clean = (param or "").strip()
        if not re.fullmatch(r"\d+(?:,\d+){0,2}", clean):
            raise ValueError(f"Parâmetro AT+EFD inválido: '{param}' (ex.: '2,1' ou '0,0').")
        r = self.ssh.at_batch([f"AT+EFD={clean}", "AT+EFD?"])
        self._cached_extra_rf["fast_dormancy"] = r[1]
        self._last_extra_mimo_ts = time.time()
        return {"resp": r[0], "verify": r[1]}

    def set_esbp(self, action: str, name: str, value: Optional[str] = None) -> str:
        act = (action or "").strip().lower()
        if act not in ("get", "set"):
            raise ValueError("Ação ESBP inválida (use 'get' ou 'set').")
        safe_name = re.sub(r"[^A-Za-z0-9_]", "", name or "")
        if not safe_name:
            raise ValueError("Nome de flag SBP inválido.")
        if act == "get":
            return self.ssh.at(f'AT+ESBP=8,"{safe_name}"', retry=True)
        val_str = "" if value is None else str(value).strip()
        if not re.fullmatch(r"-?\d+", val_str):
            raise ValueError(f"Valor ESBP inválido (esperado inteiro): '{value}'.")
        return self.ssh.at(f'AT+ESBP=6,"{safe_name}",{val_str}')

    def set_plmn_selection(self, mode: str, plmn: str = "", rat: int = 7) -> str:
        m_clean = (mode or "").strip().lower()
        if m_clean == "auto":
            return self.ssh.at("AT+COPS=0")
        if m_clean != "manual":
            raise ValueError(f"Modo PLMN inválido: {mode} (use 'auto' ou 'manual').")
        safe_plmn = (plmn or "").strip()
        if not re.fullmatch(r"\d{5,6}", safe_plmn):
            raise ValueError(f"PLMN inválido: '{plmn}' (esperado 5 ou 6 dígitos, ex.: 72435).")
        if int(rat) not in (0, 2, 7, 11, 12, 13):
            raise ValueError(f"RAT inválido para AT+COPS: {rat}.")
        return self.ssh.at(f'AT+COPS=1,2,"{safe_plmn}",{int(rat)}')

    def scan_lte_bands(self, bands: Sequence[int], dwell: float = 4.5) -> Dict[int, List[Dict[str, Any]]]:
        clean_bands = [int(b) for b in bands if 1 <= int(b) <= 64]
        if not clean_bands:
            raise ValueError("Informe ao menos uma banda LTE válida (1..64) para varrer.")
        orig_epbseh = decode_epbseh_response(self.ssh.at("AT+EPBSEH?", retry=True))
        orig_lock = self.ssh.at("AT+EMMCHLCK?", retry=True)
        orig_rat = self.ssh.at("AT+ERAT?", retry=True)
        results: Dict[int, List[Dict[str, Any]]] = {}
        try:
            self.ssh.at_batch(["AT+EMMCHLCK=0", "AT+ERAT=3"])
            g = orig_epbseh.get("gsm_hex") or DEFAULT_EPBSEH_GSM
            u = orig_epbseh.get("umts_hex") or DEFAULT_EPBSEH_UMTS
            n = orig_epbseh.get("nr_hex") or DEFAULT_EPBSEH_NR
            for b in clean_bands:
                lh = encode_epbseh_words([b], 2)
                outs = self.ssh.at_batch(
                    [f'AT+EPBSEH="{g}","{u}","{lh}","{n}"', "AT+CFUN=4", "AT+CFUN=1", "AT+ECELL"],
                    sleep_after={1: 0.8, 2: dwell},
                    timeout=dwell + 15.0,
                )
                results[b] = parse_ecell(outs[3])
        finally:
            try:
                g = orig_epbseh.get("gsm_hex") or DEFAULT_EPBSEH_GSM
                u = orig_epbseh.get("umts_hex") or DEFAULT_EPBSEH_UMTS
                l_hex = orig_epbseh.get("lte_hex") or DEFAULT_EPBSEH_LTE
                n = orig_epbseh.get("nr_hex") or DEFAULT_EPBSEH_NR
                restore = [f'AT+EPBSEH="{g}","{u}","{l_hex}","{n}"']
                m_rat = re.search(r"\+ERAT:\s*\d+,\d+,(\d+)", orig_rat)
                if m_rat:
                    restore.append(f"AT+ERAT={m_rat.group(1)}")
                else:
                    restore.append("AT+ERAT=22")
                m_lck = re.search(r"\+EMMCHLCK:\s*(1,[^\r\n]+)", orig_lock)
                if m_lck:
                    restore.append(f"AT+EMMCHLCK={m_lck.group(1).strip()}")
                restore.extend(["AT+CFUN=4", "AT+CFUN=1"])
                self.ssh.at_batch(restore, sleep_after={len(restore) - 2: 1.0})
            except Exception as exc:
                logger.error("Falha ao restaurar configuração de bandas após scan_lte_bands: %s", exc)
        return results

    def scan_operators(self) -> str:
        return self.ssh.at("AT+COPS=?", timeout=60.0)

    # --- Hardware: LEDs, mobiledog, hwnat, Wi-Fi, GNSS, SIM, SMS, USSD, Voz ---

    def get_leds(self) -> List[Dict[str, Any]]:
        raw = self.ssh.run_shell(
            'for l in /sys/class/leds/*; do [ -d "$l" ] && printf "%s\\t%s\\t%s\\t%s\\n" "$(basename $l)" "$(cat $l/brightness 2>/dev/null)" "$(cat $l/max_brightness 2>/dev/null)" "$(cat $l/trigger 2>/dev/null | tr "\\n" " ")"; done',
            retry=True,
        )
        out = []
        for ln in raw.splitlines():
            parts = ln.split("\t")
            if len(parts) >= 4:
                trig_raw = parts[3].strip()
                m_cur = re.search(r"\[([^\]]+)\]", trig_raw)
                out.append(
                    {
                        "name": parts[0].strip(),
                        "brightness": int(parts[1]) if parts[1].strip().isdigit() else 0,
                        "max_brightness": int(parts[2]) if parts[2].strip().isdigit() else 255,
                        "trigger": m_cur.group(1) if m_cur else "none",
                        "triggers": [t.strip("[]") for t in trig_raw.split() if t.strip()],
                    }
                )
        return out

    def set_led(self, name: str, brightness: Optional[int] = None, trigger: Optional[str] = None) -> Dict[str, Any]:
        if not re.fullmatch(r"[a-zA-Z0-9:_-]+", name or ""):
            raise ValueError("Nome de LED inválido")
        if trigger is None and brightness is None:
            raise ValueError("Informe brightness e/ou trigger.")
        cmds = []
        if trigger is not None:
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", trigger):
                raise ValueError("Trigger inválido")
            cmds.append(f"echo {trigger} > /sys/class/leds/{name}/trigger")
        if brightness is not None:
            b = max(0, min(255, int(brightness)))
            cmds.append(
                f'maxb=$(cat /sys/class/leds/{name}/max_brightness 2>/dev/null || echo 255); '
                f'val={b}; [ "$val" -gt "$maxb" ] 2>/dev/null && val="$maxb"; '
                f'echo "$val" > /sys/class/leds/{name}/brightness'
            )
        shell_cmd = "(" + " && ".join(cmds) + ") 2>&1 && echo __LED_OK__ || echo __LED_ERR__"
        out = self.ssh.run_shell(shell_cmd, timeout=8.0)
        ok = "__LED_OK__" in out
        clean_out = out.replace("__LED_OK__", "").replace("__LED_ERR__", "").strip()
        return {"ok": ok, "output": clean_out or ("OK" if ok else "Falha ao gravar LED")}

    def control_mobiledog(self, action: str) -> Dict[str, Any]:
        act = (action or "").strip().lower()
        if act == "pause":
            out = self.ssh.run_shell("killall -STOP mobiledog 2>&1 || true; pidof mobiledog || true")
            return {"action": "pause", "output": out.strip()}
        if act == "resume":
            out = self.ssh.run_shell("killall -CONT mobiledog 2>&1 || true; pidof mobiledog || true")
            return {"action": "resume", "output": out.strip()}
        if act == "stop":
            # Retoma antes de enviar SIGTERM para que processo em SIGSTOP realmente encerre
            out = self.ssh.run_shell("killall -CONT mobiledog 2>/dev/null || true; killall mobiledog 2>&1 || true; sleep 0.2; pidof mobiledog || true")
            return {"action": "stop", "output": out.strip()}
        if act == "start":
            # Se já existe mas está pausado (SIGSTOP), retoma; senão inicia novo processo
            out = self.ssh.run_shell(
                "if pidof mobiledog >/dev/null; then killall -CONT mobiledog 2>/dev/null || true; "
                "else /usr/sbin/mobiledog >/dev/null 2>&1 & fi; sleep 0.3; pidof mobiledog || true"
            )
            return {"action": "start", "output": out.strip()}
        if act == "status":
            return {"action": "status", "pid": self.ssh.run_shell("pidof mobiledog || true", retry=True).strip()}
        raise ValueError(f"Ação mobiledog inválida: {action}")

    def get_hwnat(self, view: str = "binded") -> str:
        flags = {"binded": "-g", "unbinded": "-f", "invalid": "-e"}
        if view not in flags:
            raise ValueError(f"Visão HWNAT inválida: {view} (use binded, unbinded ou invalid).")
        flag = flags[view]
        return self.ssh.run_shell(
            f'export PATH=/sbin:/usr/sbin:/bin:/usr/bin; H=$(command -v hwnat || echo /usr/bin/hwnat); "$H" {flag} 2>&1 | head -n 120',
            retry=True,
        )

    def get_network_interfaces(self) -> str:
        return self.ssh.run_shell("/sbin/ifconfig -a 2>&1", retry=True)

    def get_sim_info(self) -> Dict[str, Any]:
        outs = self.ssh.at_batch(["AT+CPIN?", "AT+ICCID", "AT+CIMI", "AT+CGSN", "AT+ESIMS?", "AT+ESIMINFO"], retry=True)
        mc = self.ssh.run_shell(
            "/usr/sbin/mobile_cli sim get_sim_stat 2>&1; "
            "/usr/sbin/mobile_cli sim get_imsi 2>&1; "
            "/usr/sbin/mobile_cli sim get_pin_times 2>&1",
            retry=True,
        )
        return {
            "cpin": outs[0],
            "iccid": outs[1],
            "imsi": outs[2],
            "imei": outs[3],
            "esims": outs[4],
            "esiminfo": outs[5],
            "mobile_cli": mc.strip(),
        }

    def read_sim_ef(self, file_id_hex: str, length: int = 0) -> str:
        clean_hex = (file_id_hex or "").strip().upper().removeprefix("0X")
        if not re.fullmatch(r"[0-9A-F]{4}", clean_hex):
            raise ValueError(f"EF ID inválido: '{file_id_hex}' (esperado 4 dígitos hex, ex.: 6F7B).")
        fid = int(clean_hex, 16)
        safe_len = max(0, min(255, int(length)))
        # AT+CRSM (Restricted SIM Access) não exige abertura prévia de canal lógico como AT+CRLA
        return self.ssh.at(f"AT+CRSM=176,{fid},0,0,{safe_len}", retry=True)

    def sms_list(self, box: int = 0) -> str:
        box_i = int(box)
        if box_i not in (0, 1, 2):
            raise ValueError("Caixa SMS inválida (use 0=inbox, 1=outbox, 2=draft).")
        return self.ssh.run_shell(f"/usr/sbin/mobile_cli sms read_sms {box_i} 2>&1", retry=True)

    def sms_send(self, number: str, text: str) -> str:
        safe_num = re.sub(r"[^0-9+*#]", "", number or "")
        if not safe_num:
            raise ValueError("Número de destino SMS inválido ou vazio.")
        clean_txt = (text or "").replace("\r", " ").replace("\n", " ").strip()
        if not clean_txt:
            raise ValueError("Texto do SMS não pode ser vazio.")
        return self.ssh.run_shell(
            f"/usr/sbin/mobile_cli sms send_sms {shlex.quote(safe_num)} {shlex.quote(clean_txt)} 2>&1"
        )

    def send_ussd(self, code: str) -> str:
        safe = re.sub(r"[^0-9*#]", "", code or "")
        if not safe:
            raise ValueError("Código USSD inválido ou vazio.")
        return self.ssh.at(f'AT+CUSD=1,"{safe}",15', timeout=20.0)

    def voice_action(self, action: str, param: str = "") -> str:
        act = (action or "").strip().lower()
        if act == "status":
            return self.ssh.run_shell(
                "mipc_wan_cli --ims_get_config 2>&1; mipc_wan_cli --ims_get_status 2>&1; mipc_wan_cli --get_call_status 2>&1",
                retry=True,
            )
        if act == "ims_on":
            return self.ssh.run_shell("/usr/sbin/mobile_cli set_ims_switch 1 2>&1")
        if act == "ims_off":
            return self.ssh.run_shell("/usr/sbin/mobile_cli set_ims_switch 0 2>&1")
        if act == "dial":
            num = re.sub(r"[^0-9+*#]", "", param or "")
            if not num:
                raise ValueError("Número para discagem inválido ou vazio.")
            return self.ssh.run_shell(f"/usr/sbin/mobile_cli voice voice_call {shlex.quote(num)} 2>&1")
        if act == "hangup":
            return self.ssh.run_shell("/usr/sbin/mobile_cli voice end_call 2>&1; mipc_wan_cli --hangup_all 2>&1")
        if act == "dtmf":
            d = re.sub(r"[^0-9A-D*#]", "", (param or "")[:1].upper())
            if not d:
                raise ValueError("Tom DTMF inválido (use 0-9, A-D, * ou #).")
            return self.ssh.run_shell(
                f"/usr/sbin/mobile_cli voice start_dtmf {shlex.quote(d)} 2>&1; sleep 0.2; "
                "/usr/sbin/mobile_cli voice stop_dtmf 2>&1"
            )
        raise ValueError(f"Ação de voz desconhecida: {action}")

    def test_gnss(self) -> str:
        return self.ssh.run_shell(
            'cat /sys/class/thermal/thermal_zone21/type /sys/class/thermal/thermal_zone21/temp 2>/dev/null; '
            '/usr/sbin/mobile_cli send_at_cmd "AT+QGGNSSCN?" 2>&1',
            retry=True,
        )

    def send_at_via_atcid(self, at_cmd: str) -> str:
        """Envia comando AT via mobile_cli send_at_cmd (transporte seguro que não derruba 5G SA)."""
        clean = self.ssh._validate_at_cmd(at_cmd)
        return self.ssh.run_shell(f"/usr/sbin/mobile_cli send_at_cmd {shlex.quote(clean)} 2>&1")

    def get_apn_ia(self) -> str:
        return self.ssh.run_shell(
            "mipc_wan_cli --apn_ia_get 2>&1; mipc_wan_cli --apn_profile_get 2>&1; mipc_wan_cli --data_call_get 2>&1",
            retry=True,
        )

    def set_apn_ia(self, apn: str, pdp_type: int = 1, roaming_type: int = 1) -> str:
        safe_apn = re.sub(r"[^a-zA-Z0-9._-]", "", apn or "").strip()
        if not safe_apn:
            raise ValueError("APN inválida ou vazia.")
        pdp_i = int(pdp_type)
        roam_i = int(roaming_type)
        if pdp_i not in (1, 2, 3) or roam_i not in (1, 2, 3):
            raise ValueError("pdp_type e roaming_type devem ser 1 (IPv4), 2 (IPv6) ou 3 (IPv4v6).")
        pdp_str = {1: "IP", 2: "IPV6", 3: "IPV4V6"}[pdp_i]
        # Fallback usa mobile_cli send_at_cmd em vez de mipc_wan_cli --at_cmd (seguro para 5G SA)
        at_fb = f'AT+CGDCONT=1,"{pdp_str}","{safe_apn}"'
        return self.ssh.run_shell(
            f"mipc_wan_cli --apn_ia_set {shlex.quote(safe_apn)} {pdp_i} {roam_i} 2>&1 || "
            f"/usr/sbin/mobile_cli send_at_cmd {shlex.quote(at_fb)} 2>&1"
        )

    def fast_trigger_pdn(self, apn: str = "zap.vivo.com.br", ip_type: int = 1) -> str:
        safe_apn = re.sub(r"[^a-zA-Z0-9._-]", "", apn or "").strip()
        if not safe_apn:
            raise ValueError("APN inválida ou vazia.")
        ipt = int(ip_type)
        if ipt not in (1, 2, 3):
            raise ValueError("ip_type deve ser 1 (IPv4), 2 (IPv6) ou 3 (IPv4v6).")
        payload = f'{{"apn":"{safe_apn}","pincode":"","user":"","password":"","auth_type":0,"ip_type":{ipt}}}'
        return self.ssh.run_shell(f"/bin/ubus call modem_pdn start {shlex.quote(payload)} 2>&1")
