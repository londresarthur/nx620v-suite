# Changelog

Registro de todas as alterações relevantes do projeto **nx620v-suite**, organizado por commit (mais recente primeiro).

---

## 2026-12-26 — Isolamento de guards/telemetria e remoção de carga de `fan_speed.ko` durante Speedtest

### Corrigido (`web/backend/fan_service.py`, `speedtest_service.py`, `app.py`)
- **`acquire_turbo_boost()` sem `insmod fan_speed.ko` (`fan_service.py`):** o boost temporário de ventoinha para `TURBO` (100%) durante testes WAN/LAN não carrega mais `fan_speed.ko` nem reconfigura pull-up GPIO 11 em modo `factory`, acionando `/lib/fan_speed set 3` diretamente via `/proc/tp_led`.
- **Isolamento do `_telemetry_loop` durante Speedtest ativo (`app.py`):** pausa `wifi_160_guard`, `boot_reapply`, polling AT (`mobile_cli`) e `iwpriv` enquanto `speedtest_mgr.is_running()` estiver ativo, evitando qualquer contenção no driver `mt_wifi`, sobrescrita de `scaling_governor` ou reinício de `rai0` no meio de um teste.
- **Leitura de `/proc/stat` sem fork (`speedtest_service.py`):** substituído `head -n 1 /proc/stat` por builtin `read -r` do BusyBox `ash` (e `cat /proc/tp_led` por `grep "^FAN" /proc/tp_led` no modo CLI standalone).

---

## 2026-12-26 — Aba Speedtest unificada (WAN Quectel via Ookla CLI em `/data/nx620v/` + LAN Wi-Fi em tempo real)

### Adicionado (`web/backend/speedtest_service.py`, `app.py`, `db.py`, `fan_service.py`, `web/frontend/`, `cli/nx620v_suite.py`)
- **Speedtest WAN direto no modem Quectel (`Ookla Speedtest CLI 1.2.0 aarch64`):**
  - Provisionamento 1× sob demanda (fora do Git, respeitando GPL-3.0 da suíte e EULA/GDPR proprietária da Ookla): baixa o tarball oficial Linux `aarch64` no PC com validação SHA-256 fixa (`ookla-speedtest-1.2.0-linux-aarch64.tgz` e binário extraído), empacota `cacert.pem` (o firmware BBA 3.0 não inclui `/etc/ssl/certs` nem `curl`/`wget`) e grava em `/data/nx620v/` via stream SSH (`openssl base64 -d`) + conferência `md5sum`, persistindo entre reboots na partição UBIFS `/data`.
  - Execução nativa no NX620v presa à interface celular ativa (`ccmni*`, detectada via `/proc/net/route`) em sessão SSH dedicada (`--format=jsonl --progress=yes --progress-update-interval=250 --ca-certificate=/data/nx620v/cacert.pem`), eliminando gargalos de Wi-Fi/Ethernet/PC e retornando Ping (idle + sob carga DL/UL), Jitter, Packet Loss, link oficial `speedtest.net/result/...` e snapshot RF correlacionado (RAT, bandas/CA, PCI, ARFCN, RSRP, RSRQ, SINR, CPU%, pico térmico e RPM).
  - **Autocomplete de servidores Ookla:** combina a consulta ao vivo dos servidores mais próximos (`--servers --format=json`) com busca no catálogo CSV completo (`speedtest-servers.csv`, ~15,4 mil servidores em cache local `web/data/ookla/`), priorizando ID exato, servidores próximos e Brasil (`BR`).
- **Boost automático CPU 2,0 GHz + Ventoinha TURBO com restauração garantida (`speedtest_service.py`, `fan_service.py`):**
  - `performance_boost_guard()` trava todos os núcleos da CPU em `performance` (`2,0 GHz`) e aciona `fan_svc.acquire_turbo_boost()` (marcha `3 / TURBO 100%`, impedindo que o loop térmico de fundo sobrescreva a marcha) durante qualquer teste WAN ou LAN.
  - Em `finally` (sucesso, erro ou cancelamento imediato), restaura o governor anterior da CPU e o modo/marcha anteriores da ventoinha (`factory` / `manual` / `curve`).
- **Nova aba dedicada `Speedtest` (`SpeedtestPage.tsx`, `App.tsx`, `AppShell.tsx`, `WifiPage.tsx`, `pt.ts`, `en.ts`):**
  - **Bloco 1 (WAN — Quectel / Ookla CLI):** painel de instalação/remoção em `/data/nx620v/`, aceite explícito de EULA/GDPR, seletor de servidor com autocomplete, curva DL/UL ao vivo em Chart.js via SSE (`/api/speedtest/stream`), métricas detalhadas e snapshot RF.
  - **Bloco 2 (LAN — Wi-Fi / `nx_speedd`):** promovido do modal de `WifiPage.tsx` para o 2º bloco com o mesmo streaming ao vivo em Chart.js (amostragem de bytes a cada 250 ms nos workers TCP), seletor de interface (`5 GHz rai0` / `2.4 GHz ra0`), boost CPU/Fan, métricas TX/RX PER, B/MPDU e `stainfo`. O botão na aba Wi-Fi agora funciona como atalho direto para a aba Speedtest (preservando o uso interno pelo Diagnóstico Wi-Fi v2).
  - **Bloco 3 (Histórico unificado em SQLite):** tabela `speedtest_runs` em `db.py` gravando automaticamente todos os testes WAN e LAN com snapshot RF/Wi-Fi, nota editável por teste, filtro `Todos / WAN / LAN`, link Ookla e exportação **CSV / JSON**.
- **CLI (`cli/nx620v_suite.py`) e documentação:**
  - Novo subcomando `wan-speedtest` (`--install`, `--reinstall`, `--uninstall`, `--servers`, `--server-id`, `--iface`, `--accept-license`, `--json`) com suporte standalone puro em `speedtest_service.py` (sem dependências externas).
  - Documentados os novos endpoints em `docs/reference/api-http-endpoints.md`, o subcomando em `docs/reference/suites-e-comandos.md` e o resumo em `README.md`.

---

## 2026-12-26 — Correção do estado ON/OFF do Wi-Fi no painel (fallback SSH, `IFF_UP` e sem falso `ON`/`UP`)

### Corrigido (`web/backend/wifi_service.py`, `modem_service.py`, `tplink_api.py`, `app.py`, `web/frontend/`)
- **Aba Wi-Fi não exibe mais `ON` falso quando o rádio está desativado ou TR-181 falha (`wifi_service.py`, `WifiPage.tsx`):**
  - `get_full_state()` agora lê `/sys/class/net/{ra0,rai0}/{operstate,carrier,flags}` e `mt7915.dbdc.b0/b1.dat` na mesma chamada SSH, pulando `iwpriv`/`iwconfig`/`show devinfo` em interfaces desligadas (`IFF_UP=0`).
  - Se a leitura TR-181 falhar (ex.: sessão web ativa em `192.168.1.1`) ou se `DEV2_ADT_WIFI_COMMON` não responder (lembrando que `DEV2_WIFI_RADIO.enable` permanece `1` na TP-Link), o backend monta fallback fiel via SSH e cruza com `DEV2_WIFI_SSID` + `IFF_UP` do kernel.
  - `WifiPage.tsx` não inicializa mais os selects `Estado` com `'1'` (`ON`) hardcoded: inicia com o estado da telemetria ou `--` até concluir `/api/wifi/state`, exibe banner de aviso quando há erro TR-181, bloqueia `Salvar` antes do carregamento e oculta chip `160 MHz` / estatísticas antigas quando o rádio está `OFF`.
- **Visão Geral e telemetria SSH (`OverviewPage.tsx`, `modem_service.py`, `tplink_api.py`, `app.py`):**
  - Cards Wi-Fi 2.4 GHz / 5 GHz em `OverviewPage.tsx` não usam mais `'UP'` como fallback quando os dados ainda não chegaram (exibem `--`), cruzam `sys.ports.{ra0,rai0}.up` e mostram `OFF` também na linha principal do card 2.4 GHz.
  - `modem_service.py` passa a validar `IFF_UP` (`flags & 1`) além de `operstate`/`carrier`, coleta `__B_WPORTS__` quando `include_sys_net=False`, limpa métricas em cache ao detectar rádio `Down` e corrige o parser de `VHT_BW`/`HT_BW` multi-BSSID (`2;2;2;2;2;2;2` → `160MHz`).
  - Endpoints de mutação Wi-Fi (`app.py`) invalidam imediatamente o cache `_last_wifi_ts` e acordam o loop de telemetria (`state.wake()`).

---

## 2026-12-26 — Telemetria estritamente sob demanda e eliminação de acúmulo de lixo em RAM no NX620v (operação 24/7)

### Corrigido — Acúmulo de memória/inodes/dmesg no roteador (`ssh_session.py`, `modem_service.py`, `cli/modem_at.py`, `wifi_service.py`, `fan_service.py`)
- **Limpeza segura de sockets órfãos `/var/tmp/mp_clnt_<pid>{,_resp}`:** cada invocação de `/usr/sbin/mobile_cli send_at_cmd` cria 2 sockets Unix em `/var/tmp` (tmpfs em RAM) e nunca os remove ao encerrar (em uso contínuo acumulava milhares de arquivos — ex.: `3.014` em unidade real). Adicionado `MP_CLNT_CLEANUP_SH` em `ssh_session.py`, `modem_service.py` e `cli/modem_at.py`: remove apenas sockets cujo PID numérico não existe mais em `/proc/<pid>`, em lotes, preservando integralmente os daemons vivos (`thermal_engine`, `mobiledog`, `mobile`). Executado no `_spawn()` do SSH (limpa backlog pré-existente) e ao fim de ciclos que chamam `mobile_cli`.
- **Cooldown de 60 s em `ensure_ssh_enabled(..., force_restart=True)`** (`ssh_session.py`): evita escritas repetidas na flash (`DEV2_SSH_CFG`) durante quedas transitórias de enlace.
- **Tachometer `fan_speed.ko` sob demanda** (`fan_service.py`): `ensure_tachometer()` não carrega mais `insmod /lib/modules/fan_speed.ko` nem escreve em `/proc/mtk_gpio/mt_gpio` automaticamente quando o cooler está em modo `factory`.
- **Guard 160 MHz passivo** (`wifi_service.py`): intervalo periódico elevado de `25 s` → `120 s` (reaplicação em reboot continua imediata) com checagem 100% passiva em `/sys` + `.dat` + flags `/tmp` quando já verificado ativo no canal alvo — eliminando spam periódico de `iwpriv rai0 show devinfo` no `dmesg`.

### Otimizado — Coleta estritamente sob demanda por aba/estado (`app.py`, `modem_service.py`, `AppContext.tsx`, `web/static/`)
- **Presença e aba ativa via WebSocket (`client_state`):** o frontend (`AppContext.tsx`) reporta aba ativa e visibilidade (`document.visibilityState`) em `ws.onopen`, troca de aba e `visibilitychange`, acordando o loop imediatamente (`wake_event`) para resposta instantânea ao alternar abas ou retornar à janela.
- **3 modos de operação no `_telemetry_loop()` (`app.py`):**
  - **Ocioso** (sem aba visível, sem gravação, sem Starlink, cooler em `factory`): executa apenas `read_uptime_only()` (0 forks externos, ~2 ms) a cada 15 s se houver guard pós-boot ativo, ou repouso total (**zero** comandos SSH) sem guards.
  - **Segundo plano (cooler `manual`/`curve`):** coleta apenas sensores térmicos, fan e uptime a cada 5 s (temperatura Wi-Fi a cada 15 s), preservando o último snapshot completo de UI sem sobrescrever campos de rede/sistema.
  - **Ativo (por aba visível):**
    - Removidos **7 comandos AT nunca renderizados** na UI (`AT+E5GOPT?`, `AT+CSQ`, `AT+COPS?`, `AT+QNWCFG="lte_sinr"`, `AT+QNWCFG="nr5g_ssb_sinr"`, `AT+EPRATL?`, `AT+CSCON?`).
    - `extra_rf` dividido por escopo: **`overview`** (4 comandos: AMBR + throughput LTE/NR a cada 60 s só na aba `live`) e **`mimo`** (6 comandos: cadeias RSRP, ERRC NR, MIMO 4G/5G, Fast Dormancy a cada 30 s só na aba `mimo`).
    - `AT+EPBSEH?` (bandas) consultado apenas na aba `radio` (cache 60 s + invalidação imediata ao gravar bandas/locks/RAT).
    - `AT+EDMFAPP` (CA) apenas em `live` ou gravação ativa; `iwpriv stat`/`iwconfig` apenas em `live`/`wifi`/cooler ativo (10 s) e **pulados automaticamente em rádios desligados (`ra0`/`rai0` Down)**; throttling a cada 10 s com cache contínuo para a barra superior; estimativa Anatel com cache por `(lat, lon, operadora, RAT, banda)` apenas em `live`/`anatel`.
    - **`ubus listen` sob demanda:** só inicia quando `starlink_svc.active` ou cliente visível na aba `eng` (encerra após 15 s de carência quando não utilizado).
- **Redução de forks no shell do roteador (`modem_service.py`):** leitura de `/proc/uptime`, `/proc/stat`, `/sys/class/thermal/*`, `/sys/class/net/*` e `cpufreq` convertida para builtins do BusyBox `ash` (`read -r`, `${var##*/}`), pulando interfaces `ccmni*` sem `IFF_UP` (`flags & 1`), mantendo `cat` para `/proc/sys/net/netfilter/nf_conntrack_*` e `/proc/fan-speed/*` (compatibilidade com `proc_dointvec`).

---

## 2026-12-26 — Correção de escala `Channel Utilization` (0–255 → 0–100%) e recuperação automática da UI sem F5

### Corrigido (`web/backend/wifi_service.py`, `modem_service.py`, `ssh_session.py`, `web/frontend/`)
- **Escala `Channel Utilization` (`iwpriv stat`):** corrigido o parser em `parse_iwpriv_stat` (`wifi_service.py`) e `_wquick` (`modem_service.py`). A função `get_channel_utilization` do `mt_wifi.ko` reporta ocupação na escala **0–255** do IEEE 802.11 BSS Load Element (`util = ((tx_pct + rx_pct) * 255) / 100`), o que fazia a UI exibir valores acima de 100% (ex.: `188%` em vez de `74%`). Agora `channel_util_pct` / `util_pct` são normalizados para `0–100%` (preservando `channel_util_raw` / `util_raw` no JSON) e o cabeçalho dos cards Wi-Fi (`WifiPage.tsx`) prioriza os valores ao vivo do WebSocket.
- **Recuperação automática de status (`Erro router` → `Online` sem F5):**
  - `AppContext.tsx` agora restaura `wsStatus` para `'live'` imediatamente ao receber `msg.type === 'telemetry'` (antes ficava travado em `'error'` indefinidamente após qualquer queda do roteador enquanto o WebSocket local permanecesse aberto), recarrega bootstrap pendente e escuta eventos `online` / `visibilitychange`.
  - `WifiPage.tsx` recarrega automaticamente `/api/wifi/state` quando `wsStatus` transita de `'error'`/`'reconnecting'` para `'live'`, e o chip de status na barra superior (`AppShell.tsx`) agora permite clique para forçar reconexão/refresh.
  - `ssh_session.py`: keepalive SSH reduzido de `15s × 3` (45 s) para `5s × 2` (~10 s, `ConnectTimeout=5`) para detectar quedas de enlace mais rápido.

---

## 2026-12-26 — Patch `E0` (boot frio 160 MHz em 1× CAC + CH 36 padrão), `nx_speedd` v3.2, Diagnóstico Wi-Fi v2 e endurecimento do toolkit Pre-Cal

### Melhorado — Patch 160 MHz `E0` Integrado à Suíte (`web/backend/wifi_service.py`, `web/frontend/`, `cli/nx620v_suite.py`)
- **Destravamento `E0` autônomo em RAM como modo padrão (sem primer `T4` nem captura `iPA` por unidade):**
  - Envia `/tmp/nx_precal_bridge.ko` e a LUT sintética **Identidade + Flatness Unitária** (`2048 B`, `build_identity_dpd_blob()`) antes de reiniciar `rai0`, executando 1 único ciclo de CAC DFS legal (~65 s) seguido de ~6,7 s de injeção `EXT_CMD 0xac` (`Sx[0]=0xe0002c10`, `Sx[1]=0xe0002400`) + `0x002456ac=0` + pulso `PhyChannel 80M → 160M` pós-CAC (cortando o tempo total de boot frio de ~160 s para **~75 s** e mantendo 100% de compatibilidade via Wi-Fi).
  - **Guarda composta obrigatória + fallback seguro:** valida as 6 palavras da tabela DLM N9 (`0x00245698..0x002456AC`), a data de build da N9 (`20231012183104`) e o SHA-256 do `mt_wifi.ko` no host (e revalida o prefixo de 5 palavras no roteador antes de escrever `0x002456ac`). Se a guarda falhar ou o ambiente não puder compilar `.ko`, faz fallback automático para o primer legal `T4`.
  - Reversão (`build_revert_160_script` / `wifi-160 --revert`) limpa flags `E0` e restaura `0x002456ac=0x00000020` em RAM.
- **Canal padrão `36` (`cen50`) ao selecionar 160 MHz:**
  - Frontend (`WifiPage.tsx`), backend e CLI padronizam **CH 36 (`cen50`)** ao ativar 160 MHz — canal com melhores resultados comprovados em boot frio (`1.353–1.475 Mbps` em `AUTO`, `0,11–0,14% PER` em `2S-MCS10`, `0,38–0,57%` em `2S-MCS11`), evitando o bypass de calibração TX pós-CAC observado no CH 100 (`[DfsSwitchCheck]: DFS ByPass TX calibration`).
  - Adicionado aviso explícito de **distância mínima (≥ 80 cm)** e **posicionamento físico do modem** na aba Wi-Fi 6 (`WifiPage.tsx`, `pt.ts`/`en.ts`, bundle recompilado em `web/static/`), no `README.md` (marcando a frente como em refinamento) e em `docs/how-to/wifi-160mhz-mt7915.md`.

### Melhorado — Diagnóstico Wi-Fi v2 (`schema_version: 2`) e `nx_speedd` v3.2 (`web/backend/wifi_service.py`, `speedtest_service.py`, `tools/nx_speedd/`)
- **Coletor `Diagnóstico Wi-Fi (.json)` ampliado para depuração completa:**
  - Speedtest LAN integrado agora usa **8 fluxos TCP** (padrão **10 s** na UI) com amostragem periódica de `stainfo` a cada `1,5 s` gerando **`mcs_timeline`** e **`mcs_histogram`** (em vez de 1 única amostra).
  - Inclui **CPU por núcleo (`cpu0..cpu3` busy/sys/sirq%)**, delta de `IRQ 10` (`0000:01:00.0`), `rai0 tx_dropped`, `qdisc`, registradores HW (`0x002456ac`, `TPC0 0x8308e7a0`, `ETBF 0x820ea0f0/f8`), flags `E0`/`T4` e **RSSI do cliente local** (`netsh wlan show interfaces` no Windows, respeitando redação de SSID/MAC).
  - Novas pistas automáticas (`build_wifi_diag_hints`) para saturação por proximidade (`RSSI cliente > -25 dBm`), desbalanceamento MIMO de posicionamento (`>= 8 dB`), canal DFS `>= 100` com PER alto e saturação de `cpu3` (`sirq >= 85%`).
- **`nx_speedd` v3.2 + `nx_speedc`** (`tools/nx_speedd/`, `web/backend/bin/nx_speedd`):
  - Reescrito com `sendfile()` + `memfd` zero-copy (`13,43 Gbps` em loopback MT6890), `MSG_TRUNC` zero-copy em UL, `sendmmsg(64)` + `UDP_SEGMENT` (GSO) multi-worker e detecção dinâmica de IRQ Wi-Fi; corrigido `sleep` fracionário no BusyBox em `speedtest_service.py`.

### Endurecido — Toolkit Pre-Cal, Snapshot RF Somente Leitura e Infraestrutura de Bancada (`tools/nx_precal_kmod/`, `tools/wifi_bench/`, `cli/modem_at.py`)
- **`nx_precal_bridge.c` / `precal_manager.py` / `build_kmod.py`**: buffer de resposta MCU movido da pilha para `.bss` estático com dreno em timeout, contador atômico `g_cap_inflight` no hook de captura, guarda composta de 6 palavras DLM + build N9 + SHA-256 `mt_wifi.ko` e gerador `build_identity_dpd_blob()`.
- **`nx_rf_snapshot.c` + `rf_snapshot.py`**: novo módulo kernel one-shot **estritamente somente leitura** para snapshot em lote de registradores MAC/PHY (`mac_io_read32`), RFIC MT7975 (`EXT_CMD 0x02`) e `EEPROMImage`, com bloqueio estrito contra endereços clear-on-read `WF_MIB` (`0x820EDxxx`/`0x820FDxxx`).
- **`cli/modem_at.py` e `tools/wifi_bench/`**: suporte a `NX620V_SSH_BIND_ADDR` (`ssh -b`) para isolar o plano de controle SSH sobre Ethernet durante testes Wi-Fi, correção de liberação de taxa fixa para `iwpriv rai0 set AutoRate=1` (em vez de `FixedRate=0`) e suíte de testes unitários offline (`tools/wifi_bench/test_suite.py`).

### Documentação Verificada (`README.md`, `docs/how-to/wifi-160mhz-mt7915.md`)
- Documentação pública revisada para manter apenas achados comprovados em bancada (removendo afirmações retratadas como `TxPower=%` efetivo em `5GePA=1` ou ausência física das antenas 2/3) e incluindo aviso claro de posicionamento/distância em 160 MHz.

---

## 2026-12-25 — Pesquisa & Protótipo CLI Nível 2: Módulo Kernel AArch64 Portátil em RAM (`tools/nx_precal_kmod/` + `wifi-precal`) para Pre-Cal DPD 5 GHz (MT7915E2)

### Adicionado — Construtor `.ko` Portátil Zero-SDK e Ponte MCU em RAM (`tools/nx_precal_kmod/`)
- **`build_kmod.py`**: construtor portátil de módulos kernel AArch64 Linux 4.19.x sem dependência de headers/SDK do fabricante (via `zig cc --target=aarch64-freestanding-none` + `zig ld.lld -r`), extraindo dinamicamente `vermagic`, layout exato de `struct module` (`.gnu.linkonce.this_module`) e todos os CRCs `__versions` diretamente do `mt_wifi.ko` da unidade alvo, com verificação estrita de ELF (`ET_REL`, `EM_AARCH64`, `.plt`/`.init.plt` `SHT_NOBITS`, zero relocações GOT/PLT e match 100% de CRCs) e modos `--abi-json`, `--dump-abi` e `--verify-only`.
- **`nx_precal_probe.c` (Estágio 1)** e **`nx_precal_bridge.c` (Estágio 2/3)**: sonda somente leitura e ponte MCU em RAM (`ping_temp`, `ping_extcmd`, `inspect_ts`, `prek_capture` via hook temporário seguro de `mt_op_evt_rf_test_cb` capturando `EXT_EVENT 0x04`, e `upload_dpd` via `EXT_CMD 0xac` nos dois sintetizadores `Sx[0]=0xe0002c10` e `Sx[1]=0xe0002400`), com invariantes rígidos de segurança (`ChipID == 0x7915`, guarda estrita `/tmp/` para arquivos e **zero escrita em flash/MTD/UBI/eFuse**).
- **`precal_manager.py` e subcomandos `wifi-precal` em `cli/nx620v_suite.py`**: `wifi-precal check`, `generate`, `apply --channel <ch>`, `status` e `unload` com cache local por unidade (`data/precal/<mac_slug>_mt7915_5g.bin` + `.meta.json`, ignorado no `.gitignore`) e validação *fail-safe* da assinatura da tabela de bypass na DLM da N9 (`0x00245698 == 0x00000302`).

### Descobertas Científicas Documentadas (`docs/how-to/wifi-160mhz-mt7915.md`)
- **Nível 1 (`ATESTART + ReCal=0:7`)**: descartado em bancada (`1.128,0 → 18,4 Mbps`).
- **Causa raiz no firmware N9 (`MT7915_FirmwareImage_E2`)**: decodificado que `e2p[0x194] BIT(5)` (`0x28` de fábrica, máscara em `0x002456ac`) desabilita explicitamente o 5G ePA DPD porque o front-end `5GePA` externo do NX620v satura a malha de loopback (`30+` clipes `0x0080/0x017e` + flatness `0x0401` = `+6 dB`, elevando a temperatura a `84–86 °C` e derrubando `M9` a `100%` PER), enquanto a captura `5GePA=0` (`iPA`) gera tabelas 100% limpas (`0` clipes, flatness `0x1f3..0x201`) nas 4 sub-bandas (`5200/5280/5540/5600 MHz`).
- **Validação controlada M5 (CH 100 e CH 48)**:
  - **Substituição rápida do primer `T4` em boot frio (`5,6 s`)**: subir o cache `iPA` em RAM + `0x002456ac=0` + `PhyChannel` tirou um boot frio sem `T4` de **`0,0 Mbps` (`PER 51,78%`)** direto para **`1.187,0 Mbps` (`AUTO`) / `1.242,9 Mbps` (`M9`, `PER 2,47%`)** em **5,6 s**, sem bounce de `rai0` e sem um segundo ciclo de CAC DFS.
  - **Teto físico 1024-QAM (`2S-MCS10/11`) comprovado**: mesmo com `Directly apply DPD & Flatness pre-k result !` confirmado em hardware nos dois sintetizadores (`0xe0002c10` + `0xe0002400`) e varredura de curvas sintéticas AM/AM+AM/PM, `Level 2 DPD` melhorou a estabilidade em `AUTO` (`1.226,6 Mbps`, `PER 2,53%` vs `1.153,7 Mbps`, `PER 3,52%`), mas manteve inalterado o piso de EVM em `M10` (`46,4%` vs `45,2%` no CH 100; `96,78%` vs `96,77%` no CH 48) e `M11` (`77,2%` vs `76,0%`), encerrando a investigação de firmware stock com prova definitiva.

---

## 2026-12-25 — Primer `T4` por bloco 160 MHz (`cen50` / `cen114`), correções BusyBox `sleep` e auditoria profunda de `BA 256` / `A-MSDU` / `Pre-Cal DPD`

### Melhorado — Calibração 160 MHz & Diagnóstico (`web/backend/wifi_service.py`, `cli/nx620v_suite.py`)
- **Primer `T4` rastreado por bloco de 160 MHz (`/tmp/nx620v_160_t4_primed_cen50` e `_cen114`)**:
  - Antes, um único arquivo booleano (`/tmp/nx620v_160_t4_primed`) fazia com que trocar entre o bloco baixo (`CH 36–64`, `cen=50`) e o bloco alto (`CH 100–128`, `cen=114`) pulasse o primer `T4` do novo bloco (tanto no caminho rápido de `apply_160mhz_live` quanto no script em shell).
  - Bateria controlada no CH 100 comprovou que executar o primer `T4` dedicado no bloco alvo eleva a mediana `AUTO` em **+74 Mbps** (`1.127,7 → 1.201,9 Mbps`), reduz o `TX PER` de `4,51% → 2,62%` e baixa o PER de `MCS10` (`35,1% → 29,9%`).
  - `read_base2_status()`, `parse_base2_status()`, `apply_160mhz_live()`, `cmd_wifi_160` (`--status`/`--revert`) e o coletor de diagnóstico (`collect_wifi_diagnostic` + `auto_hints` no backend e CLI) agora rastreiam `t4_primed_blocks` (`[50]`, `[114]` ou `[50, 114]`) e disparam o primer legal pós-CAC automaticamente ao trocar de bloco.
- **Correção de `sleep` fracionário no BusyBox do NX620v**:
  - O `sleep` do BusyBox no NX620v aceita apenas inteiros (chamadas `sleep 0.25` / `sleep 0.3` retornavam imediatamente com erro). Substituídas por `sleep 1` em `wait_dfs_cac_done()` e nos despachos de script 160 MHz, e por `(usleep <us> 2>/dev/null || sleep 1)` em `_dmesg_after_mark()` (backend e CLI).
- **Alinhamento de `cooldown_remaining` do `Guard 160M`**: corrigido o valor reportado em `get_guard_status()` de `130 s` para `210 s`, correspondendo exatamente ao cooldown aplicado por `check_and_enforce_160mhz()`.

### Documentado — Engenharia Reversa de `mt_wifi.ko` + Firmware N9 (`docs/how-to/wifi-160mhz-mt7915.md`)
- Documentados os limites físicos comprovados nas duas frentes investigadas (100% em RAM, zero risco de brick):
  - **`DIS_BA256` / `BA 256` / `MEC A-MSDU`**: confirmado que o TX HE 160 MHz já opera nativamente em `BA 256` (`166–201 MPDUs/AMPDU`, `~260 KB/AMPDU`) apesar de `DIS_BA256=1` em `LWTBL DW 3`; zerar o bit gera variação `< 0,7%`, e forçar `2×/4× A-MSDU` (`mec_ctrl=3-1-1-*` ou `HtBaWinSize=64`) dobra/quadruplica o PER (`1,5% → 5–14%`) sem aumentar o tamanho total do A-MPDU.
  - **`Pre-Cal / DPD` & controles runtime da N9**: confirmado via desmontagem ARM64 que `mt_op_dpd_prek`/`mt_op_group_prek` foram compilados com `PRE_CAL` desabilitado (`"PRE_CAL not enable!"`), `ReCal` entra em `RfTest`, `ThermalDbgCmd=3:0` vs `3:1` (H-rate DPD) tem efeito nulo em `M10/M11` (`32%` PER), `1:2` (Thermal Re-Cal) degrada `M10` para `67%` PER, `5GePA=0` reduz RSSI em `-30 dB` e `TxPower=10%` mantém o mesmo piso de `M10/M11` (descartando compressão de PA ou saturação de RX).

---

## 2026-12-25 — Speedtest LAN integrado (`PC ↔ NX620v` em RAM via `nx_speedd`) na aba Wi-Fi 6, Diagnóstico `.json` e CLI

### Adicionado — Servidor embarcado `nx_speedd` (`tools/nx_speedd/nx_speedd.c`, `web/backend/bin/nx_speedd`)
- Adicionado código-fonte C reproduzível (`tools/nx_speedd/nx_speedd.c` + `README.md`) e binário ARM64 estático (`web/backend/bin/nx_speedd`, `51 KB`, validado por SHA-256) com dois reforços de segurança:
  - **Bind exclusivo no IP da LAN** (`bind_ip`, nunca exposto na WAN).
  - **Auto-encerramento por inatividade** (`idle_timeout` via `select()` + contador atômico de conexões ativas), além de `killall` imediato ao final de cada teste e armazenamento somente em `/var/tmp` (100% RAM).

### Adicionado — Backend & Integração (`web/backend/speedtest_service.py`, `web/backend/wifi_service.py`, `web/backend/app.py`)
- Novo módulo `speedtest_service.py` (100% stdlib Python, multiplataforma Windows/Linux/macOS): deploy em RAM com cache MD5 remoto, Ping LAN TCP (`min/median/max ms`), Download e Upload paralelos (1–8 fluxos TCP com `recv_into`/`TCP_NODELAY`/`1 MB` buffers) correlacionados com deltas de `iwpriv rai0 stat` (`TX/RX PER`, `bytes_per_mpdu`), CPU% do roteador e `stainfo` capturado no meio da rajada.
- Novo endpoint **`POST /api/wifi/speedtest`** (`duration_secs`, `streams`, `mode`: `both`/`dl`/`ul`, `iface`).
- Integrado `use_lan_speedtest=true` em `WifiEngineeringService.collect_wifi_diagnostic()` e `POST /api/wifi/diagnostic`: mede o enlace Wi-Fi real sem depender da internet 5G nem de OpenSpeedTest externo, gravando Ping/Mbps/Bytes-por-MPDU/PER no `.json` e gerando pista automática caso o throughput em 160 MHz fique abaixo de 850 Mbps.

### Adicionado — Frontend & CLI (`WifiPage.tsx`, `i18n/pt.ts`, `i18n/en.ts`, `web/static/`, `cli/nx620v_suite.py`)
- Novo botão e diálogo **`Speedtest LAN`** na aba **Wi-Fi 6** exibindo cards de **Ping LAN**, **Download (Mbps + TX PER + B/MPDU + CPU%)**, **Upload (Mbps + RX PER + CPU% + °C)** e **Cliente ativo (BW/MCS/PHY/RSSI)**.
- Diálogo **`Diagnóstico Wi-Fi (.json)`** atualizado com **`Speedtest LAN integrado — 5 s (automático, recomendado)`** como modo padrão.
- Novos comandos na CLI: **`wifi-speedtest`** (`--secs`, `--streams`, `--mode`, `--iface`) e flag **`--lan-speedtest`** no **`wifi-diag`**.
- Documentação atualizada em `docs/how-to/wifi-160mhz-mt7915.md`, `docs/reference/api-http-endpoints.md` e `README.md`.

---

## 2026-12-25 — Coletor de diagnóstico Wi-Fi 5 GHz / 160 MHz em 1 clique (`.json` sanitizado, Web NOC + CLI)

### Adicionado — Backend (`web/backend/wifi_service.py`, `web/backend/app.py`)
- **`WifiEngineeringService.collect_wifi_diagnostic()` e endpoint `POST /api/wifi/diagnostic`**:
  - Coleta 100% somente leitura em RAM (zero escrita em flash ou alteração de estado do roteador), reunindo em um único pacote JSON (`schema_version: 1`) todos os dados necessários para depuração remota de unidades com baixo throughput ou PER alto em 160 MHz:
    1. **Sistema & EEPROM RF**: `platform_ver`, `vendor_info`, `uptime`, CPU/governor, estado do HWNAT, montagens `tmpfs`/`misc_ro`, `md5sum` da EEPROM, flag `T4`, status/log do script 160 MHz, registradores-chave (`0x52`, `0x62`, `0x190`, `0x196..0x198`), tabelas RF de backoff por MCS e potência base (`0x2a0..0x30a` e `0x34a..0x376` via `iwpriv rai0 e2p`, pulando bytes de MAC `0x04..0x09`) e `mt7915.dbdc.b1.dat` sanitizado.
    2. **Driver & Kernel**: `devinfo` real (`channel`, `cen_ch`, `bw`, `vht_bw`), `ShowDfsRDMode` (`RDMode`), thresholds MEC de A-MSDU (`mec_ctrl=0-2`), estado `base2`/`guard_160` e `dmesg` filtrado (eventos `DfsSwitch`, `Bypass load DPD`, `MtCmdChannelSwitch`, `EDCCA`, `T/RX stream`, `DfsCac`, `FWCmdTimeout`, `assert`).
    3. **Espectro & Contadores de Ar**: `SiteSurvey` 5 GHz (opcional via `include_survey`) + `mibinfo` da banda 0 (`ChannelIdleCnt`, `CCA_NAV_Tx_Time`, `Prim/Sec CCA`, `Prim ED`, distribuição `Tx 20/40/80/160MHz`, `MPDUs/AMPDU`, `AMPDU MPDU PER`).
    4. **Clientes & Janela sob Carga (0–15 s)**: suporta 3 modos (`instant_snapshot`, `passive_window` enquanto o usuário roda Speedtest/OpenSpeedTest e `http_burst` opcional com 4 fluxos HTTP paralelos via `load_url`), registrando `iwpriv rai0 stat` pré/pós (deltas de `TX/RX PER`, `cpu_busy_pct`, `bytes_per_mpdu`), `stainfo` no meio da janela (RSSI por cadeia, BW, MCS, GI, taxa PHY), `amsduinfo`, `bainfo` e `wtbl` dos clientes ativos.
  - **Sanitização obrigatória e privacidade**: `sanitize_mt7915_dat()` mascara **sempre** qualquer chave contendo segredos (`PSK`, `Pass`, `Key*Str`, `Secret`, `Pin`, `Token`, `Radius`, `PMK`, `WEP`, `DefaultKey` → `***REDACTED***`), com flags opcionais `redact_ssid` e `redact_mac` para anonimizar SSIDs e MACs em `.dat`, `SiteSurvey`, `stainfo` e `bainfo`.
  - **Triagem automática (`build_wifi_diag_hints`)**: gera pistas imediatas (ex.: 160 MHz inativo, primer `T4` ausente, `eTSSI` ainda ligado, `DisableCalFree!=1`, otimizações MAC ausentes, `RD_SILENCE_MODE`, TX PER > 5%, cliente negociando 80 MHz ou `1S`, vizinho forte no canal primário).

### Adicionado — CLI (`cli/nx620v_suite.py`)
- Novo subcomando **`wifi-diag`** (zero dependências externas, mesmo schema JSON do backend) com flags `-o/--output`, `--load-secs`, `--load-url`, `--no-survey`, `--redact-ssid`, `--redact-mac` e `--note`, salvando o `.json` localmente e imprimindo o resumo RF + pistas automáticas no terminal.

### Adicionado — Frontend React/TS (`web/frontend/`, bundle atualizado em `web/static/`)
- Botão **`Diagnóstico Wi-Fi (.json)`** na barra superior da aba **Wi-Fi 6** (`WifiPage.tsx`, `i18n/pt.ts`, `i18n/en.ts`), abrindo diálogo com aviso de privacidade, seleção de modo (`Snapshot rápido ~6 s`, `Sob carga 5 s`, `Sob carga 10 s`), campo de observação, URL HTTP opcional sob carga, toggles de espectro/SSID/MAC, download automático do `.json` e exibição imediata dos chips de resumo + lista de pistas automáticas.

### Documentação
- Atualizados `docs/how-to/wifi-160mhz-mt7915.md` (seção completa de coleta de diagnóstico via Web NOC e CLI), `docs/reference/api-http-endpoints.md` (`POST /api/wifi/diagnostic` e `master_led` em `POST /api/suites/switch`) e `README.md`.

---

## 2026-12-25 — Wi-Fi 5 GHz 160 MHz: calibração T4 100% legal com DFS (`PhyChannel` pós-CAC), otimizações MAC (+150 Mbps → 1,35 Gbps) e persistência pós-reboot de todos os LEDs

### Melhorado — Wi-Fi 5 GHz 160 MHz (`web/backend/wifi_service.py`, `cli/nx620v_suite.py`, `docs/how-to/wifi-160mhz-mt7915.md`)
- **Primer de calibração `T4` 100% legal com `DfsEnable=1` + `IEEE80211H=1` (zero `DfsEnable=0` em qualquer instante)**:
  - Engenharia reversa de `DfsSwitchCheck`, `AsicSwitchChannel` e `set_phy_channel_proc` em `mt_wifi.ko` mostrou que o comando `iwpriv rai0 set PhyChannel=...` invoca `AsicSwitchChannel` diretamente mantendo `RDMode=0` (sem reiniciar CAC nem desativar detecção de radar).
  - Validado a partir de **reboot a frio real (`uptime = 82,9s`, SRAM da N9 zerada)**: após aguardar o CAC legal silencioso (~65–72 s até `ShowDfsRDMode=1` retornar `RDMode[0]=0`) com `5GePA=0` em `tmpfs`, o pulso `PhyChannel` **80 MHz → 160 MHz** no mesmo bloco DFS já liberado executa **`346 ms` (80M) + `513 ms` (160M)** de calibração real da N9, elevando o enlace de **`15–37 Mbps` (`PER 43–48%`, `1S-M1`, 76–80 °C)** direto para **`1.332–1.371 Mbps` (`PER 0,38%`)** no CH 100 e **`1.195–1.251 Mbps` (`PER 0,42–1,19%`)** no CH 48.
- **Otimizações MAC comprovadas em ablação isolada 1-a-1 (âncoras A/B/A em CH 100, cliente C nativo, 3 repetições cada)**:
  - Adicionados ao perfil 160 MHz (e revertidos automaticamente ao voltar para 80 MHz): **`HT_MpduDensity=0`** (+76 Mbps), **`MuOfdmaDlEnable=0` + `MuMimoDlEnable=0`** (+66 Mbps e fim das quedas de ~300 Mbps) e **`TxBurst=1`** (+45 Mbps) — salto líquido de **+150 Mbps** (`1.206 → 1.370 Mbps` em `2S-M9`, `1.238 → 1.349 Mbps` AUTO) preservando **100% da potência base de fábrica (`22 dBm`)** para manter alcance à distância (`1.348 Mbps` mesmo em `TxPower=10%`, +358 Mbps acima de 80 MHz 4×4).
  - Corrigido `VHT_BW` para `2;2;2;2;2;2;2` (e `1;1;1;1;1;1;1` na reversão) cobrindo todas as 7 interfaces MBSS (`rai0..rai6`), e ajustado cooldown do `Guard 160M` para `210 s` comportando os dois ciclos legais de CAC no primeiro boot.
  - Descartados com prova experimental: forçar `2×/4× A-MSDU` via `mec_ctrl`/`tx_amsdu` (eleva PER mesmo a 0,85% base), `WHNAT=0` (derruba link), `APTxop=94` e `TxCmdMode=0` (neutros ou piores que padrão), `ReCal=0:7..12` (coloca N9 em `RfTest` / timeout) e redução global de potência base (sacrifica alcance).

### Adicionado — Persistência pós-reboot de todos os LEDs (`web/backend/system_suites.py`, `web/backend/app.py`)
- Estendido `set_switch_option()` / `POST /api/suites/switch` com parâmetro opcional `master_led` (`0`/`1`), gravando `/proc/tp_led_switch` (e zerando `/sys/class/leds/*/brightness` quando `0`) e salvando `boot_master_led` no SQLite.
- `apply_saved_boot_profile()` e `get_boot_reapply_status()` agora reaplicam automaticamente **tanto os LEDs Ethernet (`/proc/rtl8367s/hw_led`) quanto o Master LED / LEDs frontais (`/proc/tp_led_switch` + `/sys/class/leds/*`)** após qualquer reboot, e `POST /api/suites/revert-all` restaura ambos para ON.

---

## 2026-12-25 — Carrier Aggregation (CA) via SSH (`AT+EDMFAPP=6,4`/`6,10`), fim do conflito com `192.168.1.1` e correção de `ubus listen` órfãos

### Adicionado & Corrigido
- **Carrier Aggregation (PCC + SCCs 4G/5G e EN-DC) 100% via SSH (`AT+EDMFAPP=6,4` e `AT+EDMFAPP=6,10`)**:
  - Engenharia reversa de `/usr/sbin/mobile` e `/usr/bin/ql_ril_service` revelou que `mobile_cli get_modem_ca_band_info` retorna vazio neste firmware, mas o próprio daemon `mobile` alimenta `DEV2_LTE_SERVING_CELL_INFO` usando `AT+EDMFAPP=6,4` (portadoras `"LTE PCC"`, `"LTE SCC 1..4"`, `"NR PCC"`, `"NR SCC 1..4"` com banda, PCI, ARFCN e índices exatos de largura de banda DL/UL extraídos de `mobile`) e `AT+EDMFAPP=6,10` (RSRP/RSRQ/SINR/CQI/RI/TX Power por portadora), ambos acessíveis de forma segura via `/usr/sbin/mobile_cli send_at_cmd`.
  - Implementados `parse_edmfapp_ca()` e `parse_edmfapp_meas()` em `web/backend/modem_service.py` e `cli/modem_at.py` (coletados a cada 15s no ciclo AT padrão e no Refresh, pulando apenas durante o modo Starlink D2D).
  - **UI (`OverviewPage.tsx`, `types/api.ts`, `i18n/pt.ts`, `i18n/en.ts`)**: card Celular agora exibe o combo agregado (ex.: `B3+B7+B28 · 4G (LTE)` ou `n78 · 5G (NR)`) com chips `CA Ncc` e largura de banda total DL (`MHz DL`); tabela de células ganhou coluna `BW` e exibe linhas `PCC` e `SCC 1..4` junto das vizinhas `NEIGH`; gravações SQLite/CSV passaram a registrar a combinação CA agregada.
- **Fim do bloqueio da GUI web oficial (`http://192.168.1.1`) enquanto a suíte está rodando**:
  - Removido o polling HTTP periódico (`get_snapshot()` a cada 8s em `web/backend/modem_service.py` e `include_web=True` em `/api/telemetry`): uptime (`/proc/uptime`), metadados do dispositivo (`/etc/platform_ver`, `/etc/vendor_info`), resumo dos rádios Wi-Fi (`mt7915.dbdc.b0/b1.dat` + `iwconfig` + `operstate`), células/CA (`AT+EDMFAPP`) e contadores acumulados RX/TX do kernel (`/proc/net/dev`) agora são 100% SSH, sem tocar no `/bin/httpd`.
  - Adicionados `logout()` (`POST /cgi_gdpr?9` -> `/cgi/logout`) e `session()` com auto-logout imediato em `web/backend/tplink_api.py` e `cli/tplink_api.py`, agrupando lotes TR-181 sob demanda em `wifi_service.py`, `system_suites.py`, `modem_service.py` e `cli/nx620v_suite.py` e exibindo mensagem clara caso outro navegador esteja logado como `user` em `192.168.1.1`.
- **Correção do acúmulo de processos `ubus listen` órfãos (`web/backend/ssh_session.py`)**: `UbusListenerThread` agora registra `/tmp/nx620v_ubus_listen.pid` e limpa exclusivamente listeners `ubus listen ril.unsol.nw.signal` antigos verificando `/proc/$p/cmdline` ao iniciar e encerrar (nunca afetando `ubus call modem_pdn`).

---

## 2026-12-25 — Wi-Fi 5 GHz 160 MHz: execução autônoma segura via Wi-Fi e UX simplificada (dropdown + Salvar)

### Corrigido
- **Falha ao ativar 160 MHz conectado via Wi-Fi (`web/backend/wifi_service.py`, `cli/nx620v_suite.py`)**: antes, o patch rodava 4 comandos SSH síncronos enquanto reiniciava `rai0`, derrubando a conexão Wi-Fi no primeiro `ifconfig rai0 down` e deixando o rádio travado no meio do primer `T4` (`5GePA=0`). Agora toda a sequência (`WAIT_COS` → `tmpfs` → primer `T4` → patch 160 MHz → verificação `devinfo`) roda em um **único script autônomo desacoplado no roteador** (`/tmp/nx620v_apply_160.sh` com `trap '' HUP` e lockfile PID), disparado **antes** da chamada TR-181 `DEV2_ADT_WIFI_COMMON`.
- **Race condition com o daemon `cos` (TR-181)**: o script aguarda `md5sum` de `mt7915.dbdc.b1.dat` mudar + 6 s de acomodação do `cos` antes de aplicar o patch, evitando que o firmware sobrescreva `.dat` ou reinicie `rai0` no meio da calibração (também aplicado ao editar SSID/senha com Guard 160M ativo e ao reverter para 80 MHz).
- **Recarga garantida da EEPROM com interfaces auxiliares ativas**: em vez de derrubar apenas `rai6` e `rai0`, o script detecta dinamicamente **todas** as interfaces 5 GHz ativas (`rai0..rai6`, `apclii*`, `wdsi*`, `meshi*` — ex.: rede de convidados/IoT/EasyMesh), derruba todas (`rai0` por último) e sobe de volta, garantindo `VIRTUAL_IF_NUM == 0` para que `mt_wifi.ko` recarregue a EEPROM em `tmpfs`.
- **Correções em roteadores com configuração padrão de fábrica**: força `AutoChannelSelect=0` via helper `set_kv()` (evitando ACS sobrescrever o canal escolhido), normaliza `Channel=0 (Auto)` para `36` e executa troca `Channel=100 → Channel=40` no primer `T4` para garantir `halPhyCalSwChCal` nos dois blocos de 160 MHz independente do canal inicial.
- **Validação fim-a-fim a frio via Wi-Fi**: testado após reboot limpo conectado apenas pelo Wi-Fi 5 GHz chamando diretamente `update_radio_tr181(operatingChannelBandwidth='160MHz', channel='36')`: concluiu `STATE=DONE` (`e2p 0x52=0x0096`, `0x190=0x0064`, `0x197=0x0D00`, `Bit Rate=2.401 Gb/s`, `TBF_HE=1`, `FCAP 160MHz`) com `0,35%–0,63%` PER nas primeiras rodadas em `2161/2401 Mbps`.

### Alterado (UI/UX)
- **Interface simplificada e intuitiva (`web/frontend/src/pages/WifiPage.tsx`, `i18n/pt.ts`, `i18n/en.ts`, `web/static/`)**: removidos os botões redundantes/técnicos `160 MHz (BASE 2)`, `Desmontar RAM`, o badge `BASE 2 · T4+eTSSI OFF` e os chips duplicados de 160 MHz na barra `iwpriv`. O botão `Salvar TR-181` passou a se chamar apenas **`Salvar`** (`Save`), e basta selecionar **`160 MHz (2x2 · 2402 Mbps)`** no dropdown de **Largura (BW)** (que ajusta canal/manual/DFS automaticamente) e clicar em **Salvar** para aplicar todo o patch (ou escolher `80 MHz` e clicar em **Salvar** para reverter automaticamente).

---

## `75129e4` — 2026-12-25 — Wi-Fi 5 GHz 160 MHz (BASE 2): anúncio 802.11 honesto 2×2 / 2402 Mbps mantendo EEPROM 4×4

### Corrigido & Melhorado
- **Beacons 802.11 agora anunciam `MIMO 2×2 / 2402 Mbps` em 160 MHz** (`web/backend/wifi_service.py`, `cli/nx620v_suite.py`): adicionados `HT_TxStream=2` e `HT_RxStream=2` no `mt7915.dbdc.b1.dat` ao aplicar a receita BASE 2 — mantendo **`0x190=0x64` (`4×4`) na EEPROM** para preservar os 4 caminhos RF/PA balanceados de `Sx[0]+Sx[1]`. Elimina o falso anúncio `MIMO 4×4 / PHY 4804 Mbps` em scanners (WiFiman) e sounding `4×2` para clientes 3×3/4×4, com A/B controlado no mesmo ponto (`-37 dBm`) confirmando zero penalidade de PER (**3,08% vs 3,60% PER**; **91,7 vs 83,8 Mbps**). Ao reverter para 80 MHz (`restore_stock_5g_eeprom` / `wifi-160 --revert`), `HT_TxStream=4` e `HT_RxStream=4` são restaurados automaticamente.
- Documentação atualizada em `docs/how-to/wifi-160mhz-mt7915.md` e `docs/explanation/arquitetura-e-engenharia-reversa.md`.

---

## `22350d4` — 2026-12-25 — Wi-Fi 5 GHz 160 MHz (MT7915): diagnóstico de causa raiz e receita BASE 2 em RAM (PER < 1%)

### Descoberta técnica e investigação de bancada
- **Causa raiz da queda de velocidade em 160 MHz no TP-Link NX620v**: com captura de logs internos do firmware N9 (`fwlog=0:2` + `fw_dbg=15`), desmontagem do `mt_wifi.ko` (`cal_free_data_get`, `rtmp_ee_load_from_bin`) e testes A/B controlados após reboot a frio, comprovou-se que a EEPROM 5 GHz de fábrica (`/var/run/misc/misc_ro/0x01A40000`) habilita `5GePA[1]/5GeLNA[1]/TSSI[2]` (`0x196=0x3f`, `0x197=0x15`, `0x198=0x0d`), mas deixa toda a região de Pre-Cal DPD (`0x0e00..0x8000`, `0x0062=0x00`) zerada. Em boot frio em `BW=3` (duplo sintetizador `Sx[0]+Sx[1]`), o N9 imprime `Bypass load DPD !` e encerra `halPhyCalSwChCal` em 14 ms, deixando a SRAM TX/DPD descalibrada (`HE 160M 1S MCS0` com 98,2% PER; downlink travado em 11–46 Mbps / `1S-MCS0/1`, mesmo aplicando o mod `2×2` `0x190=0x52` sozinho).
- **Prova real do primer de calibração `T4` em RAM (10/10 falhas antes vs 17/17 sucessos após em 2 boots independentes)**: montar `tmpfs` (2 MB) sobre `/var/run/misc/misc_ro` (mantendo `ubi1:misc_ro` intocada em `ro`) e zerar `0x196/0x197/0x198=0x00` por ~5 s durante troca de canal em `BW=3` faz o N9 executar ~463 ms de calibração real nos dois sintetizadores e popular a SRAM do silício (que persiste após `ifconfig rai0 down/up`), elevando o downlink a frio de **19,3 Mbps (`1S-MCS1`)** para **~220 Mbps (`2S-MCS8/11`)** mesmo após desmontar o `tmpfs`.
- **Isolamento estatístico para meta PER < 1% (receita `BASE 2`)**:
  - `Stock pós-T4` no CH 36 (`TxPower` 100%→10%): `3,73%–6,93%` PER (potência sozinha não baixou de 3,7%).
  - `Base 1` (`T4` + apenas `eTSSI OFF` `0x197=0x00`, `4×4`, `BF ON`, `SKU=1`, `TxPower=100%`, 5x): média **1,28% PER** (`0,53%–1,65%`) — desligar o loop fechado de TSSI externo eliminou a oscilação de ganho em 160 MHz.
  - **`BASE 2`** (`T4` + `0x197=0x00` + `0x052=0x96` + `DisableCalFree=1`, mantendo `4×4` `0x190=0x64`, `TxPower=100%`, `ETxBf=1`, `ITxBf=1`, `SKUCtrl=1`, `MU-OFDMA/MU-MIMO=1`, `SCS=1`, `A-MSDU=1`, `BAWinSize=256`, 5x): **média de 0,65% PER (`0,53%–0,74%`, 5/5 rodadas abaixo de 1%)**, travado em **`2401/2401 Mbps` (`HE_SU 160M 2S-MCS11`)**, **66–68 °C** e ping **0–1 ms (0% perda)**.
  - Estudo comparativo de `ETxBf`/`ITxBf`/`SKUCtrl` e parâmetros MAC/PHY (`SCSEnable`, `HtRdg`, `MuOfdmaDl/MuMimoDl`, `HtAmsdu`, `HtBaWinSize`) confirmou que, mantendo `4×4` (`0x190=0x64`), preservar Beamforming e `SKUCtrl=1` supera `BF=OFF + SKU=0` (`0,65%` vs `0,77%`).

### Adicionado & Alterado
- **Backend Wi-Fi (`web/backend/wifi_service.py`, `web/backend/app.py`)**:
  - Implementada automação completa e 100% em RAM da receita **BASE 2** (`_ensure_misc_ro_tmpfs`, `_run_t4_calibration_primer`, `_apply_base2_eeprom_and_reload`, `read_base2_status`, `parse_base2_status`, `restore_stock_5g_eeprom`), com trava rígida que aborta caso `tmpfs` não esteja montado sobre `/var/run/misc/misc_ro` (zero risco de escrita na flash), preservação do `.dat` do usuário (SSID/PSK/TxPower/país) e fast-path via `iwpriv` quando o `T4` + `BASE 2` já está ativo no boot atual.
  - `apply_160mhz_live()` e `check_and_enforce_160mhz()` (`Guard 160M`) agora aplicam `T4` + `BASE 2` automaticamente (incluindo detecção de reboot e fallback 80 MHz no `rai6 up`).
  - Adicionado endpoint `POST /api/wifi/revert-160-ram` e parâmetros opcionais `calibrate_base2`/`force_reprime` em `POST /api/wifi/force-160`.
  - `update_radio_tr181()` (ao voltar para 80/40/20 MHz ou desligar 5G) e `POST /api/suites/revert-all` agora desmontam o `tmpfs` e restauram `DisableCalFree=0` + EEPROM de fábrica automaticamente.
- **Frontend React/TS (`web/frontend/`, bundle atualizado em `web/static/`)**:
  - `WifiPage.tsx`, `types/api.ts`, `i18n/pt.ts`, `i18n/en.ts`: exibição de **`TX PER`** no cabeçalho dos rádios, badge **`BASE 2 · T4+eTSSI OFF`** com tooltip dos registradores `e2p`, estado de carregamento no botão `160 MHz (BASE 2)` e botão rápido `Desmontar RAM` quando `tmpfs` estiver ativo.
  - `catalogs.ts`: adicionados `HtBaWinSize`, `HtRdg`, `SCSEnable` e `SKUCtrl` ao catálogo `AC_IWPRIV`.
- **CLI (`cli/nx620v_suite.py`, `cli/modem_at.py`)**:
  - Adicionado subcomando `wifi-160` (`--channel`, `--reprime`, `--revert`, `--status`) e helper `RG500LModem.run_shell()` para aplicar, inspecionar ou reverter a receita BASE 2 diretamente pelo terminal.
- **Documentação**: atualizados `docs/how-to/wifi-160mhz-mt7915.md`, `docs/explanation/arquitetura-e-engenharia-reversa.md`, `docs/reference/api-http-endpoints.md` e `README.md` com causa raiz, explicação física de cada alteração, tabela de bancada e guia completo (automático + manual).

---

## `f8258be` — Gestão de eSIM (eUICC)

### Adicionado
- **Aba eSIM**: leitura do EID, da memória livre e dos perfis; troca de perfil; exclusão de perfil desativado, com confirmação pelos 4 últimos dígitos do ICCID (`web/backend/esim_service.py`, `EsimPage.tsx`).
- **Apelido do perfil**: editar ou remover pela lista de perfis, gravado no chip.
- **Ponte com o lpac 2.2.1** (`web/backend/lpac_bridge.py`): roda no computador do painel, baixado sob demanda para `web/data/lpac/` com SHA-256 fixo. A versão 2.3.0 falha em modo `stdio`.
- **Download de perfil** por código de ativação ou imagem de QR, com prévia e confirmação antes de instalar.
- **Avisos à operadora (SM-DP+)**: lista e envia os pendentes. O resultado de uma instalação é enviado automaticamente; os de troca e exclusão, pelo botão.

---

## `6396822` — 2026-12-24 — Compatibilidade SSH com chave efêmera do Dropbear (NX620v BBA 3.0)

### Corrigido
- **Erro `Host key verification failed` após reboot ou reinício do Dropbear**: o Dropbear do TP-Link NX620v gera uma chave RSA efêmera em RAM a cada boot ou renovação do `DEV2_SSH_CFG`. Alterado o padrão de `NX620V_SSH_STRICT_HOST_KEY` para `0` (opt-in `=1` para pinagem TOFU estrita) em `web/backend/config.py`, `cli/modem_at.py`, `.env.example`, `README.md` e `docs/tutorials/primeiros-passos.md`.
- **Limpeza automática de `known_hosts` no modo estrito**: adicionado `clear_known_host()` em `web/backend/ssh_session.py`, acionado ao forçar restart do Dropbear ou agendar `router_reboot` (`web/backend/system_suites.py`), além de mensagens de diagnóstico claras quando `NX620V_SSH_STRICT_HOST_KEY=1` detectar troca de chave.

---

## `facfc30` — 2026-12-24 — Auditoria completa de bugs e hardening (Backend, CLI, Frontend React/TS e Docs)

### Corrigido — Segurança & Rede
- **Bind padrão local (`127.0.0.1`)**: `web/run.py` e `web/backend/config.py` passam a escutar em `127.0.0.1` por padrão (`NX620V_BIND`), emitindo alerta se `0.0.0.0` for usado sem `NX620V_UI_PIN`.
- **Verificação SSH TOFU (`known_hosts`)**: `PersistentSSHBridge`, `UbusListenerThread`, `terminal_service.py` e `cli/modem_at.py` agora usam `StrictHostKeyChecking=accept-new` / política TOFU com arquivo `known_hosts` persistente (controlável via `NX620V_SSH_STRICT_HOST_KEY=1`).
- **Injeção de argumentos em `capture_pcap` e diagnósticos**: validação estrita do filtro BPF + `shlex.quote` + limite `-c max_packets` em `ssh_session.py`; validação `_DIAG_TARGET_RE` + separador `--` em `system_suites.py`; parsing seguro com `shlex.split` nas suítes CLI.
- **XSS em popups Leaflet**: todos os campos de ERBs e setores Anatel em `AnatelPage.tsx` escapados com `escHtml()`.
- **Autenticação PIN centralizada e timing-safe (`hmac.compare_digest`)**: consistência entre `check_pin`, `/api/auth/check`, `/ws/telemetry`, `/ws/terminal` e proteção adicionada a `/api/rf/calc`.
- **Criptografia TP-Link GDPR (`tplink_api.py` web e CLI)**: chaves/IV AES gerados com `secrets`, suporte a múltiplos headers `Set-Cookie`, validação rigorosa de PKCS#7, serialização correta de `bool` (`"1"`/`"0"`) e bloqueio de retry automático em escritas `so` após falha de rede.

### Corrigido — Modem, Rádio, Cooler, Wi-Fi, Starlink, Anatel & SQLite
- **Parser `AT+ECELL` e RATs (`modem_service.py`, `cli/modem_at.py`)**: separação de `ACTIVE_RAT_NAMES` (incluindo `13: 5G NSA (EN-DC)`) e `ERAT_PREF_NAMES` (`21: 5G+4G+2G`), filtragem de sentinelas CA inativas `(0,0,0)` e `RSRP >= 0`, preservação de `SINR == 0.0`, `is_serving` estrito para vizinhas NR e fallback TR-181 sem mascarar células vizinhas.
- **Comandos `mobile_cli`, `AT+CRSM` e `AT+EFD`**: corrigidos os 9 subcomandos `sim`/`sms`/`voice` sem prefixo de módulo; substituído `AT+CRLA` por `AT+CRSM`; `set_apn_ia` com fallback seguro via `mobile_cli send_at_cmd`; `fast_trigger_pdn` sem `mipc_wan_cli`; default de Fast Dormancy corrigido para sintaxe 2 parâmetros (`2,1`).
- **Segurança térmica do cooler (`fan_service.py`, `app.py`)**: override de emergência em `>= 92 °C`, devolução automática do controle ao `thermal_engine` no shutdown do servidor, validação de curva térmica e reset de tacômetro após reboot.
- **Wi-Fi 6 (`wifi_service.py`, `WifiPage.tsx`)**: marcação não-destrutiva no `dmesg` (`/dev/kmsg`), mascaramento de `primaryPSK` na API (`has_password`), validação UTF-8 de SSID/senha, detecção de 5 GHz por banda e preservação de `channel` no Guard 160M.
- **Starlink D2D (`starlink_service.py`)**: banda LTE derivada do EARFCN alvo (sem forçar B7), restauração de `AT+CEMODE`, preservação de `got_ip`/`ipv4`/`attach_ms` (calculado uma única vez) ao encerrar passagem, persistência de `starlink_active` no SQLite e disparo de Fast PDN em thread separada sem bloquear `UbusListenerThread`.
- **Anatel (`anatel_service.py`, `db.py`)**: validação de UF antes da thread/wipe, limites de tamanho e bounds-checking no parser binário `ANATEL1`, regex `\bOI\b`/`\bTIM\b`, busca multi-banda (`n77/n78`), proteção contra `OverflowError` em buscas numéricas > 64-bit e ordenação SQL por proximidade em `estimate_serving_tower`.
- **SQLite & API (`db.py`, `app.py`)**: fechamento explícito de conexões (`@contextmanager`), `PRAGMA foreign_keys=ON`, `delete_preset`/`delete_session` com retorno `404`, `dl_kbps`/`ul_kbps` gravados e exportados no CSV, `clean_ubus` sem `killall ubus` e handlers globais de exceção (`400`/`502`/`504`/`500` JSON).

### Corrigido — Frontend React/TypeScript (MUI M3) & Build
- **Restaurado `web/frontend/src/data/catalogs.ts` e corrigido `.gitignore`**: padrão `data/` ancorado para `/data/` (antes ocultava `web/frontend/src/data/` e quebrava `npm run build`); corrigidos PLMNs `72439` (Nextel/Claro), `72454` (Brisanet) e `72499` (Unifique); adicionados avisos `[RISCO 5G]` em `mipc_wan_cli --at_cmd`.
- **Ciclo de vida WebSocket e closures React (`AppContext.tsx`, `AppShell.tsx`, `AnatelPage.tsx`, `HardwarePage.tsx`)**: eliminado reconexão em cascata ao trocar idioma PT/EN, vazamento de timers ao desmontar, tratamento de fechamento `4401`, backoff exponencial, correção de Quick Jump para Engenharia, debounce/`AbortController` e ref de filtros no `moveend` do Leaflet, e inputs da curva do cooler não são mais sobrescritos a cada 2s.
- **Correções de UI/UX**: botão DTMF adicionado em `CommsPage`, opções `75%`/CH `0`/RTS em `WifiPage`, opções `2g`/`4g3g` e `120`/`240` SCS em `RadioPage`, validação estrita de `isApiSuccess`/`isModemError`, confirmação em ações destrutivas (`runSuite`, `airplane_on`, `MIPC Act/Deact`, AT expandido) e documentação sincronizada.

---

## `2bb82c1` — 2026-12-24
**`fix(modem): substituir mipc_wan_cli --at_cmd por mobile_cli send_at_cmd e corrigir reconexao pos-reboot`**

### Corrigido
- **Estabilidade do 5G SA (`ccmni2_Close` / `ccmni3_Close`)**: substituído `mipc_wan_cli --at_cmd` por `/usr/sbin/mobile_cli send_at_cmd` em toda a suíte web e CLI (`web/backend/modem_service.py`, `web/backend/ssh_session.py`, `web/backend/system_suites.py`, `cli/modem_at.py`, `cli/nx620v_suite.py`). Invocações repetidas de `mipc_wan_cli --at_cmd` abriam e fechavam `/dev/ttyCMIPC6`, interferindo no `mtk_netagent` e derrubando a sessão de dados 5G.
- **Remoção de `killall ubus`**: o `UbusListenerThread` (`web/backend/ssh_session.py`) passou a usar `exec ubus listen` e aguardar a conexão SSH principal estar ativa, evitando encerrar chamadas `ubus call modem_pdn` em andamento do firmware.
- **Reconexão automática pós-reboot (Wi-Fi e Ethernet)**: `TPLinkGDPRClient` (`web/backend/tplink_api.py`) passou a enviar `Connection: close`, limpar `cookie`/`token` e refazer login automaticamente ao receber `RemoteDisconnected`, `URLError` ou `OSError` após reinício do roteador; `ensure_ssh_enabled()` agora só altera `DEV2_SSH_CFG` se `localEnabled != 1`.
- **Leitura não-destrutiva do `dmesg`**: removido `dmesg -c` em `web/backend/wifi_service.py` (substituído por `dmesg | tail -n 65`), preservando os logs do kernel para diagnóstico.
- **Detecção dinâmica de interfaces `ccmni0..ccmni5`**: leitura de IPv4/IPv6 e tráfego WAN em `web/backend/modem_service.py` deixou de ficar presa a `ccmni2` (suportando 5G SA em `ccmni3`) e ganhou fallback passivo de célula servidora via TR-181.

### Alterado
- **Poller passivo por padrão (`web/backend/app.py`, `web/backend/modem_service.py`)**: sem aba da UI aberta, o servidor faz apenas leitura passiva (`/proc`, `/sys`, TR-181) com zero comandos AT; com UI aberta, AT leve a cada 15s (ou 2s em Modo Starlink) e RF extra a cada 60s (ou sob demanda com `fresh=true`).

---

## `aeaa3c9` — 2026-12-24
**`feat(ui): toggle mestre aplicar no boot e reversao completa de mods`**

### Adicionado
- **Toggle mestre "Aplicar no Boot" na barra superior (`Boot: ON (3/3)` / `Boot: X/3` / `Boot: OFF (0/3)`)**: ativa ou desativa simultaneamente os três controles pós-boot via `GET/POST /api/suites/boot-all`:
  - Sistema/Hardware (`boot_reapply_enabled`: CPU Governor, HWNAT, LEDs ETH, pausa de telemetria)
  - Wi-Fi 5 GHz 160 MHz (`wifi_160_enforce` / Guard 160M)
  - Cooler pós-boot (`fan_boot_reapply`, com checkbox individual no card da ventoinha e endpoint `POST /api/fan/boot-reapply`)
- **Reversão completa dos mods (`POST /api/suites/revert-all`)**: botões `Reverter Mods` (barra superior) e `Reverter Todos os Mods` (aba Hardware), com modal de confirmação, que desfazem locks RF/bandas/PLMN/EPRATL, restauram `5G Preferred`, MIMO 4×4, `CEMODE=2`, `mobiledog`, Wi-Fi 5G em 80 MHz (preservando SSID e senha), cooler no `thermal_engine` de fábrica, CPU `schedutil`, HWNAT ON, switch ETH e telemetria/daemons originais.
- Documentação dos novos endpoints adicionada em `docs/reference/api-http-endpoints.md`.

---

## `8cbded7` — 2026-12-24
**`fix(wifi): usar DEV2_ADT_WIFI_COMMON para ligar/desligar radios 2.4G e 5G`**

### Corrigido
- **Ligar/desligar rádios 2.4 GHz (`ra0`) e 5 GHz (`rai0`)**: `web/backend/wifi_service.py` migrado de `DEV2_WIFI_RADIO` para o objeto agregador `DEV2_ADT_WIFI_COMMON` (`primaryEnable`, `channel`, `bandwidth`, `transmitPower`, `standard`, `beaconInterval`, `DTIMPeriod`, `RTSThreshold`, `primaryATFEnable`), alinhado ao comportamento real da página `wirelessBasic.htm` do firmware BBA 3.0.
- Ao desligar um rádio (`enable=0`), garante `DEV2_WIFI_BANDSTEERING.enable=0` e desativa o Guard 160M caso o 5 GHz seja desligado.
- `TPLinkGDPRClient.get_snapshot()` (`web/backend/tplink_api.py`) sincronizado com `DEV2_ADT_WIFI_COMMON` para refletir `OFF`/`Down` nos cards principais do NOC.

---

## `1f12131` — 2026-12-24
**`Add Wi-Fi SSID, password, and security controls to Web NOC`**

### Adicionado
- Controles na aba Wi-Fi da interface web para editar **SSID**, **senha (PSK)**, **modo de segurança** (`None`, `WPA2-Personal`, `WPA-WPA2-Personal`, `WPA2-WPA3-Personal`, `WPA3-Personal`), **ocultar SSID** e **isolamento de clientes (AP Isolation)** em 2.4 GHz e 5 GHz.
- Endpoint `POST /api/wifi/ssid` em `web/backend/app.py` e método `update_ssid_security()` em `web/backend/wifi_service.py`, preservando o bypass de 160 MHz quando o Guard 160M está ativo.
- Endpoint documentado em `docs/reference/api-http-endpoints.md`.

---

## `92afb57` — 2026-12-24
**`Remove firmware spec references and add post-reboot auto-reapply toggle`**

### Adicionado
- **Auto-reaplicação pós-reboot para ajustes voláteis** (`GET/POST /api/suites/boot-reapply` e `POST /api/suites/boot-reapply/run` em `web/backend/system_suites.py`, `web/backend/db.py` e UI na aba Hardware): detecta queda de `upTime` do roteador e reaplica automaticamente CPU Governor, HWNAT, LEDs do switch ETH e pausa (`SIGSTOP`) dos daemons de telemetria.

### Removido / Sanitizado
- Removidas referências diretas de identificador regional específico de firmware no código e na documentação, mantendo o comportamento idêntico.

---

## `517f009` — 2026-12-24
**`Initial release: nx620v-suite (Web NOC, Root Terminal, CLI, Diataxis docs, Disclaimer)`**

### Adicionado
- **CLI Python sem dependências externas (`cli/`)**: cliente `/cgi_gdpr?9` (AES-128-CBC + RSA-512), ponte SSH/AT, calculadora EARFCN/NR-ARFCN/EPBSEH e comandos de lock 4G sem PCI, 3G, 5G SA, bandas e telemetria.
- **Web NOC local offline (`web/`)**: FastAPI + WebSocket `/ws/telemetry` + `Chart.js`, `Leaflet` e `xterm.js` servidos localmente em `web/static/vendor/`.
- **Modo Starlink Direct-to-Cell (EARFCN 3425 / PLMN 72435)**: Turbo Attach (pausa `mobiledog`, IA APN IPv4-only, `AT+CEMODE=0`, trigger reativo `ubus` -> `modem_pdn start`) e histórico de passagens em SQLite.
- **Wi-Fi 6 Engenharia (2× MT7915)**: controles TR-181 + `iwpriv set` ao vivo, scanner de espectro (`get_site_survey`), ativação de **160 MHz em 5 GHz (`VhtBw=2`)** e **Guard 160M** com cooldown para CAC DFS.
- **Controle da Ventoinha (Cooler)**: 4 marchas reais (`/lib/fan_speed` / `/proc/tp_led`), leitura de tacômetro RPM (`/lib/modules/fan_speed.ko`), curva térmica customizada com histerese e modo fábrica (`thermal_engine`).
- **Privacidade e bloqueio de auto-updates**: desativação e reversão com backup no SQLite para `DEV2_MANAGEMENT_SERVER`, `FW_CHECK`, `FW_AUTO_UPGRADE`, `FW_FORCE_UPGRADE`, `DEV2_BULKDATA` e pausa (`SIGSTOP`) dos 6 daemons externos.
- **Terminal Root (`/ws/terminal`) e Catálogo Exaustivo de Engenharia (`web/static/catalogs.js`)**: console interativo via Paramiko (sem `pty-req`) e autocompletar para todos os comandos AT (`AT+CLAC` + `ql_ril_service` + `atcid`), `mipc_wan_cli`, `mobile_cli`, `ubus`, `iwpriv`, `hwnat`, `ethtool`, `tc`, `iptables`, `thermal_intf`, `nvram_test`, TR-181 e `shell`.
- **Mapa Anatel Licenciamento**: sincronização por UF em SQLite, filtros de ERBs e estimativa de torre servidora.
- **Documentação Diátaxis (`docs/`)**, `README.md`, `DISCLAIMER.md` e licença `GNU GPL-3.0`.
