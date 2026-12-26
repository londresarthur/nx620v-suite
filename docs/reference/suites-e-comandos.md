# Catálogo de suítes e comandos embarcados

Referência dos utilitários presentes no NX620v (firmware BBA 3.0 / Linux 4.19 aarch64) usados pelo `nx620v-suite` ou disponíveis no terminal root.

## 1. `mipc_wan_cli` (`/usr/bin/mipc_wan_cli`)

Fala direto com o baseband MediaTek T750 via MIPC (44 opções):

- **AT direto**: `--at_cmd "<AT>"`, `--at_cmd_old`, `--help`
- **Rádio e RAT**: `--nw_radio_state_get`, `--nw_radio_state_set`, `--nw_change_hw_radio`, `--ql_set_radio_on`, `--nw_get_rat`, `--nw_set_rat`, `--check_nw_status`, `--show_register_status`, `--modem_poweroff`
- **Identificação**: `--get_imei`, `--get_imeisv`
- **Dados / PDN / APN**: `--data_call_get`, `--data_call_act`, `--data_call_deact`, `--data_call_deact_apn`, `--apn_ia_get`, `--apn_ia_set`, `--check_ia`, `--apn_profile_get`, `--apn_profile_set`, `--apn_provision_by_sim`
- **SIM**: `--sim_mapping`, `--sim_pin_info_get`, `--sim_verify_pin`, `--sim_get_state`, `--show_sim_status`
- **IMS / VoLTE**: `--ims_get_config`, `--ims_set_config`, `--ims_get_status`
- **Voz / DTMF**: `--get_call_status`, `--dial_request`, `--answer_ringing`, `--answer_waiting`, `--hangup_foreground`, `--hangup_all`, `--merge_request`, `--swap_request`, `--set_speech`, `--play_tone`, `--dtmf_detect`, `--detect_and_dial`

## 2. `mobile_cli` (`/usr/sbin/mobile_cli`)

CLI do daemon `mobile` da TP-Link (4 módulos: `comm`, `sim`, `sms`, `voice`):

- **Status / RF / CA**: `get_all_stat`, `get_cell`, `get_sig_lvl`, `get_modem_sig_lvl`, `get_modem_rf_band_info`, `get_modem_ca_band_info`, `get_rt_param`, `get_pkt_stat`, `get_net_type`, `get_opr_name`, `get_conn_stat`, `get_reg_stat`, `get_fail_reason`, `get_modem_version`
- **Controle**: `send_at_cmd`, `set_mode`, `set_data_switch`, `get_data_switch`, `set_pref_net`, `get_pref_net`, `set_roam_switch`, `get_roam_switch`, `get_roam_stat`, `get_ims_switch`, `set_ims_switch`
- **Bandas e varredura**: `get_band_select`, `set_band_select`, `scan_band`, `get_band_scan_ret`, `abort_band_scan`, `scan_net`, `get_net_scan_ret`, `set_net_sel`, `get_net_sel_mode`
- **Perfis**: `add_prof`, `edit_prof`, `del_prof`, `set_prof`, `get_prof_list`, `reload_isp`
- **SIM**: `sim get_sim_stat`, `sim get_imsi`, `sim get_card_type`, `sim get_pin_times`, `sim enter_pin`, `sim enter_puk`
- **SMS**: `sms read_sms <0|1|2>`, `sms send_sms`, `sms delete_sms`, `sms new_sms_count`
- **Voz**: `voice voice_call`, `voice end_call`, `voice start_dtmf`, `voice stop_dtmf`

## 3. Comandos AT principais (baseband T750 + `ql_ril_service`)

| Comando | Função |
|---|---|
| `AT+EMMCHLCK=1,<rat>,0,<arfcn>[,<pci>],<mode>` | Lock de EARFCN 4G (`rat=7`), 3G (`2`) ou 2G (`0`), com ou sem PCI. `AT+EMMCHLCK=0` desativa. |
| `AT+EPBSEH?` / `AT+EPBSEH="gsm","umts","lte","nr"` | Leitura e lock de máscaras hexadecimais de bandas. |
| `AT+ERAT=<c>` | RAT: `0`=2G, `1`=3G, `3`=4G, `5`=4G+3G, `15`=5G Only, `19`=4G+5G, `22`=Auto. |
| `AT+E5GOPT=<o>` | Opção 5G: `1`=Off, `3`=SA, `5`=NSA, `7`=SA+NSA. |
| `AT+ECELL` | Célula servidora e vizinhas com RSRP, RSRQ, SINR, PCI, ARFCN e PLMN. |
| `AT+CSCON?` | Estado RRC (`0`=IDLE, `1`=CONNECTED). |
| `AT+CEMODE=<0\|1\|2>` | Modo EPS (`0`=PS-only, `1`=CS/PS voice, `2`=CS/PS data). |
| `AT+EFD?` / `AT+EFD=2,<0\|1>` | Fast Dormancy (MTK 2 parâmetros: `2,0`=Off, `2,1`=On). |
| `AT+EGMC=0,"rx_mimo_set"` | Controle 4×4 vs 2×2 RX MIMO em 4G LTE. |
| `AT+ESBP=8\|6,"SBP_NR_SA_RX_DOWNGRADE"[,0\|3]` | Controle 4×4 (`0`) vs 2×2 (`3`) RX MIMO em 5G SA. |
| `AT+QNWCFG="lte_rsrp"` / `"lte_sinr"` | RSRP/SINR LTE por cadeia RX0..RX3. |
| `AT+QNWCFG="nr5g_ssb_rsrp"` / `"nr5g_ssb_sinr"` | RSRP/SINR 5G NR por cadeia RX0..RX3. |
| `AT+QNWCFG="lte_ambr"` / `"nr5g_ambr"` | Limite AMBR negociado pela operadora. |
| `AT+QNWCFG="errc_nr_meas"` | Medições 5G feitas durante sessão 4G (EN-DC / NSA). |
| `AT+CRSM=176,<ef_dec>,0,0,<len>` | Leitura de arquivos EF do SIM (ex.: `28539` = `0x6F7B` FPLMN). |
| `AT+CLAC` | Lista todos os 300+ comandos AT aceitos pelo baseband. |

Camada `atcid` (`libquectel_atcmd.so`): expõe comandos adicionais como `AT+QNWLOCK`, `AT+QGGNSSCN`, `AT+QTEMP`, `AT+QADC`, `AT+QGDCNT`, `AT%OSVER` e `AT%NAND`.

## 4. Barramento `ubus`

Objetos RPC (`ubus -v list`):
- `modem_pdn`: `start(apn, pincode, user, password, auth_type, ip_type)`, `stop(apn)`, `status(apn)`, `add_route`, `del_route`
- `ril`: `ril_request(id, data, len)`
- `ql-netd`: `datacall(id, data, len)`
- `log`: `read(lines, stream, oneshot)`, `write(event)`

Tópicos de eventos live (`ubus listen`): `ril.unsol.nw.signal`, `ril.unsol.nw.ltethroughput`, `ril.unsol.nw.nrthroughput`, `ril.unsol.nw.data`, `ril.unsol.nw.voice`, `ril.unsol.nw.nitz`, `ril.unsol.sim.signal`, `ril.unsol.sim.phb`, `ril.unsol.sms.pdu`, `ril.unsol.sms.report`, `ril.unsol.sms.ussd`.

## 5. Wi-Fi 6 MediaTek (`iwpriv <ra0|rai0>`)

Parâmetros `iwpriv set` verificados em `ap_cfg.c` do driver `mt_wifi`:

- **Canal e largura**: `Channel`, `HtBw` (`0`=20, `1`=20/40), `VhtBw` (`0`=20/40, `1`=80, `2`=160, `3`=80+80), `QuickChannelSwitch`, `AutoChannelSel`, `AutoChannelSkipList`
- **Potência e região**: `TxPower` (`1..100`), `CountryCode` (`BR`, `US`, `DE`...), `CountryRegion`, `CountryRegionABand`
- **802.11ax / MIMO / Beamforming**: `WirelessMode` (`9`/`14`/`16`/`17`), `MuOfdma`, `twtsupport`, `bsscolor`, `ETxBfEnCond`, `ITxBfEn`, `HtTxStream`, `HtRxStream`, `HtMcs`, `HtGi`, `HtLdpc`, `VhtLdpc`, `HtStbc`, `VhtStbc`, `HtAmsdu`, `HtBssCoex`
- **MAC / DFS / AP**: `IEEE80211H`, `DfsZeroWaitEnable`, `DfsNOPClean`, `TxBurst`, `BeaconPeriod`, `DtimPeriod`, `RTSThreshold`, `FragThreshold`, `ShortSlot`, `WmmCapable`, `HideSSID`, `NoForwarding`
- **Telemetria / varredura**: `iwpriv <iface> stat`, `iwpriv <iface> get_mac_table`, `iwpriv <iface> set SiteSurvey=1 && sleep 2 && iwpriv <iface> get_site_survey`, `iwpriv rai0 show devinfo` (saída no `dmesg`).

## 6. CLI Python local (`cli/nx620v_suite.py`)

| Subcomando | Ação |
|---|---|
| `(sem argumentos)` | Abre menu interativo |
| `status` | Resumo unificado (API web + AT + bandas + locks + células) |
| `cells` | Tabela formatada de `AT+ECELL` |
| `lock-earfcn <earfcn> [--pci N] [--mode 0\|3] [--rat ...]` | Lock 4G por EARFCN sem ou com PCI |
| `lock-3g <uarfcn> [--psc N]` | Lock 3G WCDMA |
| `lock-5g <nrarfcn> --pci N --band N [--scs 30]` | Lock 5G SA via TR-181 |
| `lock-bands [--lte ...] [--nr ...] [--umts ...]` | Máscara de bandas `AT+EPBSEH` |
| `set-rat <2g\|3g\|4g\|4g3g\|5g\|4g5g\|auto> [--persist-web]` | Altera `AT+ERAT` |
| `set-5g-opt <both\|sa\|nsa\|off>` | Altera `AT+E5GOPT` |
| `unlock [--rat ...] [--keep-bands]` | Limpa locks em NVRAM e Web UI |
| `scan-bands [--bands B1,B3,B7,B28] [--dwell 5]` | Varredura de EARFCNs por banda |
| `monitor [--interval 3]` | Monitor contínuo no terminal |
| `at "<COMANDO>"` | Envia comando AT bruto |
| `calc <canal>` | Converte EARFCN / NR-ARFCN para banda e MHz (offline) |
| `enable-ssh [--lifetime 7200] [--restart]` | Habilita/renova Dropbear via `/superadmin` |
| `wifi-speedtest [--secs 5] [--streams 4] [--mode both\|dl\|ul] [--iface rai0\|ra0]` | Speedtest LAN (`PC <-> NX620v`) via `nx_speedd` em RAM com boost CPU 2 GHz + Fan TURBO |
| `wan-speedtest [--install] [--servers] [--server-id ID] [--accept-license] [--json]` | Speedtest WAN (Ookla CLI `aarch64` em `/data/nx620v/`) direto na interface Quectel `ccmni*` com boost CPU 2 GHz + Fan TURBO |
