# Referência da API HTTP e WebSockets

O servidor FastAPI (`web/run.py`) escuta por padrão em `http://127.0.0.1:8620` (configurável via `NX620V_BIND` e `NX620V_PORT`). Se `NX620V_UI_PIN` estiver configurado, envie o header `X-UI-Pin: <pin>` nas requisições HTTP e `?pin=<pin>` nas conexões WebSocket.

## WebSockets

| Rota | Protocolo | Descrição |
|---|---|---|
| `WS /ws/telemetry` | JSON (`{"type":"telemetry","data":{...}}` / `{"type":"ubus","event":{...}}`) | Stream contínuo de telemetria (2s em modo Starlink, 2–15s configurável fora dele; passivo a cada 5s sem UI) + eventos `ubus listen`. |
| `WS /ws/terminal?cols=120&rows=30` | JSON (`input`, `resize`, `output`, `ready`, `error`, `closed`) | Terminal root SSH interativo (BusyBox `ash`, sem PTY para contornar wrapper Dropbear) via Paramiko. |

## Core e Configuração

| Método e Rota | Descrição |
|---|---|
| `GET /api/auth/check` | Verifica se PIN está ativo e se o header atual está autorizado. |
| `GET /api/bootstrap` | Estado inicial (settings mascarados, bandas suportadas, UFs, presets, fan, starlink, sessões). |
| `POST /api/settings` | Atualiza host, senha admin/SSH, coordenadas da antena, intervalo de polling e PIN. |
| `GET /api/telemetry?fresh=true` | Snapshot sob demanda de toda a telemetria. |
| `GET /api/rf/calc?channel=3425` | Calculadora offline EARFCN / NR-ARFCN -> banda e MHz. |

## Starlink D2D e Rádio / Locks

| Método e Rota | Descrição |
|---|---|
| `POST /api/starlink/activate` | Ativa Caçador Starlink D2D + Turbo Attach (pausa `mobiledog`, IA APN IPv4, lock 3425 sem PCI, Fast PDN). |
| `POST /api/starlink/restore?target_rat=5g` | Desarma o caçador e restaura rede normal. |
| `GET /api/starlink/status` | Estado atual + histórico de passagens gravadas em SQLite. |
| `POST /api/starlink/trigger-pdn?apn=...` | Dispara `ubus call modem_pdn start` manualmente. |
| `POST /api/radio/lock-earfcn` | Lock 4G/3G via `AT+EMMCHLCK` (PCI opcional). |
| `POST /api/radio/lock-5g` | Lock 5G SA via `DEV2_LTE_5G_CELL_LOCK`. |
| `POST /api/radio/lock-bands` | Lock de bandas via `AT+EPBSEH`. |
| `POST /api/radio/unlock` | Remove todos os locks e restaura bandas. |
| `POST /api/radio/rat` | Altera `AT+ERAT` (com opção `persist_web`). |
| `POST /api/radio/5g-opt` | Altera `AT+E5GOPT`. |
| `POST /api/radio/epratl` | Altera `AT+EPRATL`. |
| `POST /api/radio/mimo` | Alterna 4×4 <-> 2×2 MIMO (`4g` ou `5g`). |
| `POST /api/radio/fast-dormancy` | Ajusta `AT+EFD`. |
| `POST /api/radio/plmn` | Seleção manual/automática de operadora (`AT+COPS`). |
| `POST /api/radio/cycle` | Ciclo `AT+CFUN=4` -> `AT+CFUN=1`. |
| `POST /api/radio/scan-bands` / `GET /api/radio/scan-operators` | Scanner de bandas 4G e varredura de operadoras. |
| `GET/POST /api/radio/apn-ia` | Lê ou grava Initial Attach APN via `mipc_wan_cli`. |

## Wi-Fi 6 e Cooler

| Método e Rota | Descrição |
|---|---|
| `GET /api/wifi/state` | Rádios TR-181 (`ra0`/`rai0`), `iwpriv stat` (temp, util, TX/RX PER), clientes associados, `driver_5g` (`devinfo` real) e `base2` (estado do `tmpfs`, primer `T4`, `e2p 52/190/197` e `DisableCalFree`). |
| `POST /api/wifi/radio` | Salva `DEV2_ADT_WIFI_COMMON` (aplica receita 160 MHz BASE 2 em RAM quando `operatingChannelBandwidth="160MHz"`, e desmonta `tmpfs` ao voltar para 80/40/20 MHz ou desligar 5G). |
| `POST /api/wifi/ssid` | Altera SSID, senha, modo de segurança (`WPA2`/`WPA3`/`None`), ocultar SSID e isolamento de clientes em `ra0`/`rai0` via `DEV2_ADT_WIFI_COMMON`. |
| `POST /api/wifi/iwpriv` | Executa `iwpriv <iface> set <param>=<value>`. |
| `POST /api/wifi/survey?iface=ra0` | Executa `SiteSurvey` e retorna redes + contagem por canal. |
| `POST /api/wifi/force-160` | Ativa 160 MHz no `rai0` com receita **BASE 2** em RAM (`calibrate_base2=true`, `force_reprime=false`: primer `T4` + `0x197=0x00` + `0x52=0x96` + `DisableCalFree=1`) e liga o auto-reenforço (`wifi_160_enforce`). |
| `POST /api/wifi/revert-160-ram` | Desliga o Guard 160M, desmonta o `tmpfs` de `/var/run/misc/misc_ro`, zera `DisableCalFree` e recarrega `rai0` com a EEPROM original da flash. |
| `POST /api/wifi/guard-160` | Liga ou desliga o watchdog de auto-reenforço 160 MHz (`enabled`, `channel`, reaplicando `T4` + `BASE 2` após reboot). |
| `POST /api/wifi/diagnostic` | Coleta pacote JSON sanitizado (100% somente leitura, senhas/PSK sempre mascaradas) com EEPROM RF, `.dat`, `devinfo`, `RDMode`, `SiteSurvey`, `mibinfo`, `stat` pré/pós, `stainfo`, `amsduinfo`, `bainfo`, `wtbl`, `dmesg` filtrado e `auto_hints` (`use_lan_speedtest`, `load_secs` 0–15, `include_survey`, `redact_ssid`, `redact_mac`, `load_url`, `client_note`). |
| `POST /api/wifi/speedtest` | Executa Speedtest LAN direto (`PC <-> NX620v`) subindo `nx_speedd` sob demanda em `/var/tmp` (vinculado apenas ao IP da LAN, encerrado ao final), retornando Ping (ms), Download/Upload (Mbps), deltas `TX/RX PER`, `bytes_per_mpdu`, `cpu_busy_pct` e `sta_clients` (`duration_secs` 2–15, `streams` 1–8, `mode`: `both`/`dl`/`ul`, `iface`). |
| `GET /api/speedtest/status` / `POST /api/speedtest/eula` | Estado do Ookla Speedtest CLI em `/data/nx620v/`, espaço livre em `/data`, interface WAN (`ccmni*`), aceite explícito de EULA/GDPR e execução ativa. |
| `POST /api/speedtest/install` / `DELETE /api/speedtest/install` | Baixa o binário oficial Ookla Linux `aarch64` (SHA-256 verificado) + `cacert.pem` e grava 1× em `/data/nx620v/` (persistente a reboots), ou remove do roteador. |
| `GET /api/speedtest/servers` / `POST /api/speedtest/servers/sync` | Lista servidores Ookla mais próximos ao vivo (`--servers`) e busca no catálogo CSV completo (`speedtest-servers.csv`, ~15 mil servidores) com autocomplete. |
| `POST /api/speedtest/wan/start` / `POST /api/speedtest/lan/start` / `POST /api/speedtest/cancel` | Inicia teste WAN (Ookla direto na interface `ccmni*` do modem Quectel) ou LAN (`nx_speedd`), travando CPU em `performance` (2,0 GHz) + Fan em `TURBO` (100%) e restaurando ambos ao finalizar ou cancelar. |
| `GET /api/speedtest/stream` | Stream SSE (`text/event-stream`) em tempo real de progresso, curva DL/UL e resultado final (suporta `?pin=`). |
| `GET /api/speedtest/history` / `PATCH /api/speedtest/history/{id}` / `DELETE /api/speedtest/history` / `GET /api/speedtest/history/export` | Histórico unificado WAN/LAN em SQLite (com snapshot RF/Wi-Fi e nota editável) e exportação CSV/JSON. |
| `GET /api/fan/status` / `POST /api/fan/config` | Estado atual e troca de modo (`manual` 0–3, `curve` com histerese, `factory`). |

## Suítes de Sistema, Rede, Hardware, Comms e Engenharia

| Método e Rota | Descrição |
|---|---|
| `GET /api/suites/overview` | CPUFreq, Conntrack, Antena GPIOs, WAN cfg, Ethernet speeds, RTL8367S, HWNAT, Storage, MTD A/B, ARP/DHCP, rotas e daemons. |
| `POST /api/suites/cpu-governor` | Troca governor da CPU (`performance`, `schedutil`, `ondemand`, `powersave`). |
| `POST /api/suites/hwnat` | Habilita/desabilita Hardware NAT (`/proc/hnat/disabling_hwnat`). |
| `POST /api/suites/switch` | Controla `hw_led`, `port_mirror` (RTL8367S) e `master_led` (`/proc/tp_led_switch` + `/sys/class/leds/*`, persistido no boot). |
| `POST /api/suites/wan-cfg` | Atualiza `DEV2_LTE_WAN_CFG` (`antennaType`, `dataSwitchStatus`, `roamingEnabled`, `imsSwitch`, `NATEnabled`, `bridgeModeSwitch`). |
| `GET/POST /api/suites/pdn` / `POST /api/suites/cemode` | Status RRC/PDN (`+CSCON`, `+CEMODE`, `+CGDCONT`, `+CGACT`, `+CGPADDR`) e start/stop PDN. |
| `POST /api/suites/cli` | Launcher de engenharia para `mipc_wan_cli`, `mobile_cli`, `ubus`, `iwpriv`, `hwnat`, `ethtool`, `tc`, `iptables`, `thermal_intf`, `nvram_test` e `shell` (sem bloqueios artificiais). |
| `GET /api/suites/privacy` | Lê estado TR-181 (`DEV2_MANAGEMENT_SERVER`, `FW_CHECK`, `FW_AUTO_UPGRADE`, `FW_FORCE_UPGRADE`, `DEV2_BULKDATA`) e dos 6 daemons de telemetria/cloud. |
| `POST /api/suites/privacy/disable` | Salva backup no SQLite, desliga telemetria/auto-upgrade no TR-181 e pausa (`SIGSTOP`) os 6 daemons externos. |
| `POST /api/suites/privacy/revert` | Restaura o backup TR-181 salvo e retoma (`SIGCONT`) os daemons externos. |
| `GET/POST /api/suites/boot-reapply` | Lê ou liga/desliga o auto-reenforço pós-reboot (CPU Governor, HWNAT, LEDs ETH, pausa de telemetria). |
| `POST /api/suites/boot-reapply/run` | Reaplica imediatamente todos os ajustes runtime salvos no SQLite. |
| `POST /api/fan/boot-reapply` | Liga ou desliga a reaplicação pós-reboot do modo de cooler (`manual` / `curve`). |
| `GET/POST /api/suites/boot-all` | Toggle mestre simultâneo para todos os controles de reaplicação pós-boot (Sistema/Hardware, Guard 160 MHz e Cooler). |
| `POST /api/suites/revert-all` | Reverte todos os mods aplicados (RF/locks/bandas/MIMO 4x4/5G Preferred, Wi-Fi 80 MHz + desmontagem do `tmpfs` EEPROM 5 GHz, cooler `factory`, CPU `schedutil`, HWNAT, switch e telemetria) preservando SSID e senha Wi-Fi. |
| `POST /api/suites/diag` | Executa `ping`, `traceroute` ou `nslookup` sob demanda direto do roteador. |
| `GET /api/suites/logs` | Lê `dmesg`, `logread` ou `ubus log` com filtro regex opcional. |
| `POST /api/suites/power` | `rf_cycle`, `airplane_on`, `airplane_off`, `clean_ubus`, `modem_reboot`, `router_reboot`. |
| `GET/POST /api/hw/leds` | Lê e altera brilho/trigger dos 10 LEDs. |
| `POST /api/hw/mobiledog` | `pause`, `resume`, `stop`, `start`. |
| `GET /api/hw/wifi` | Resumo rápido dos rádios Wi-Fi (`DEV2_WIFI_RADIO` sincronizado com `DEV2_ADT_WIFI_COMMON`). |
| `POST /api/hw/ssh-renew?restart=false` | Renova/habilita Dropbear SSH via `DEV2_SSH_CFG` (`sessionLifeTime=7200`). |
| `GET /api/hw/hwnat` / `GET /api/hw/interfaces` / `GET /api/hw/pcap` | Entradas FOE HWNAT, `ifconfig` e captura `tcpdump` (`.pcap`, com validação BPF e `-c max_packets`). |
| `GET /api/sim/info` / `GET /api/sim/ef` / `GET/POST /api/sms/*` / `POST /api/ussd/send` / `POST /api/voice` / `GET /api/gnss/test` | SIM/EF (`AT+CRSM`), SMS, USSD, IMS/Voz (incl. DTMF) e teste GNSS. |
| `GET /api/esim/info` / `POST /api/esim/enable` / `POST /api/esim/nickname` / `POST /api/esim/delete` | eSIM (eUICC) por `AT+CCHO`/`AT+CGLA`: EID, memória livre e perfis; troca de perfil; apelido (até 64 bytes, vazio remove); exclusão definitiva de perfil desativado (`confirm` = 4 últimos dígitos do ICCID). |
| `GET /api/esim/lpac` / `POST /api/esim/lpac/install` / `GET /api/esim/notifications` | [lpac](https://github.com/estkme-group/lpac) no computador do painel: estado, download da versão oficial (SHA-256 fixo) e leitura dos avisos pendentes à operadora. |
| `POST /api/esim/download` / `POST /api/esim/download/decision` / `POST /api/esim/notifications/send` / `GET /api/esim/job` | Tarefa em segundo plano: baixar perfil (`code`, `confirm`, `send_imei`), aceitar ou recusar a prévia (`accept`), enviar avisos (`seqs`) e acompanhar o andamento. |
| `POST /api/eng/at` / `POST /api/eng/esbp` / `POST /api/eng/tr181` / `GET /api/eng/ubus` | Console AT livre (`mobile_cli send_at_cmd`), `AT+ESBP`, explorador TR-181 e buffer `ubus`. |
| `GET/POST/DELETE /api/presets/*` / `GET/POST/DELETE /api/sessions/*` / `/api/anatel/*` | Presets salvos, gravação/exclusão/exportação CSV/JSONL (incl. `dl_kbps`/`ul_kbps`) e mapa Anatel SQLite. |
