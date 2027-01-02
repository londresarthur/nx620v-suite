# Changelog

Registro de todas as alterações relevantes do projeto **nx620v-suite**, organizado por commit (mais recente primeiro).

---

## v2.3.2 (2027-01-02) — Suspensão S3 Universal (5G SA/NSA, 4G e 3G), Diagnóstico de Suspensão (.md Sanitizado) e Correção de Contraste UL CA

### Suspensão Profunda S3 Universal (`nx-router/`)
- **Fim do despertar instantâneo no Nível 3 (`s3_max`) e da demora/travamento do PDN (`sleep.go`, `clat.go`, `server.go`):**
  - Substitui o envio cru de `AT+CFUN=0` (que disparava `RG500L CFUN 01 !` 5 s depois no daemon `mobile`, acordando o S3 via `R12_CCIF0_EVENT`) pela API oficial `mobile_cli set_mode 1` / `set_mode 0` (com fallback seguro para `AT+CFUN=4` se indisponível, e proteção para nunca chamar `set_mode 0` quando o modem já está em `+CFUN: 1`).
  - Executa desconexão limpa do PDN em 3 fases sem corrida: `clat.PrepareForSleep()` (desmonta `clat0` e rotas backup IPv6 `metric 256`) → aguarda fim de `connecting` se houver → `mobile_cli set_data_switch 0` até `disconnected` (antes de mexer no Wi-Fi, evitando corrida com `radvd`/`npd6`/`cos`) → derruba Wi-Fi em ordem segura (`MBSS` antes de `ra0`/`rai0`) → desliga o rádio celular (`set_mode 1` ou `AT+CFUN=4`) → entra em S3.
  - Desativa temporariamente `11201000.usb/power/wakeup` durante o S3, sempre limpa `/sys/class/rtc/rtc0/wakealarm` mesmo com timer desligado e introduz **loop de guarda contra despertares espúrios** (`R12_CCIF0_EVENT`, `ccci_fsd`, `DPMAIF`, `EBUSY`) com parser de `dmesg` ancorado no timestamp pré-S3 (`readLastDmesgTS`).
  - Recuperação paralela ao acordar: modem + PDN (`waitPDNReady` com folga pós-`AT+CFUN=1` para 3G/WCDMA e auto-cutucão de `set_data_switch 1` aos +15 s) correm em runner independente enquanto o Wi-Fi sobe (`ra0`/`rai0` antes de MBSS). Validado em hardware real em **5G SA**, **5G NSA**, **4G Only** e **3G Only** com 0 despertares espúrios.

### Diagnóstico de Suspensão (`nx-router/`, `web/`, `android/`)
- **Bateria automática sem interferência (`sleep_diag.go`, `routes.go`, `SleepPowerCard.tsx`, `HardwareScreen.kt`):** botão **Diagnóstico** no card **Suspensão & Economia** (paridade 1:1 Web & Android) executa via Timer RTC `Eco Conectado (10 s)` → `S3 Rápido (20 s)` → `S3 Máximo (20 s)` (opcional para quem usa PIN no SIM), com zero polling extra durante o S3.
- **Relatório `.md` estritamente sanitizado (`/tmp/nx_sleep_diag_last.md`):** coleta ambiente inicial, IRQs/dispositivos de wakeup, `wakeup_sources`, deltas de `/proc/interrupts` e `spm_sleep_count`, tempos por fase e recortes filtrados de `dmesg`/`logread`, removendo automaticamente IPs sensíveis, IPv6 globais, MACs/BSSIDs, IMEI/IMSI/ICCID, CellID/TAC/LAC, URLs, PINs e tokens; oferece **Baixar .md** e **Copiar .md** (com fallback `<textarea>` em HTTP LAN).

### Interface & Acessibilidade (`web/`, `android/`)
- **Correção de contraste da badge UL CA e paleta semântica (`OverviewPage.tsx`, `m3Theme.ts`, `OverviewScreen.kt`, `HardwareScreen.kt`):** substitui o fundo verde claro com texto branco fixo na badge **UL CA** ativa (ilegível no tema escuro) pelo par tonal Material 3 `successContainer` / `onSuccessContainer` com borda `success` (WCAG AAA nos temas claro e escuro) e define `contrastText` explícito de alto contraste para todas as cores semânticas da Web.

---

## v2.3.1 (2027-01-02) — Hotfix de Suspensão S3 (Desligamento da Ventoinha, Guarda 160 MHz, Diag Stream, LED Telefone e CLAT)

### Suspensão & Economia de Energia (`nx-router/`, `web/`, `android/`, `telegram/`)
- **Desligamento garantido da ventoinha antes do S3 (`fan.go`, `sleep.go`):** adiciona `SuspendForSleep()` / `ResumeFromSleep()` no controlador do cooler — pausa o `thermal_engine`, congela o loop `fan.evaluate()` e força `/lib/fan_speed set 0` (0 RPM) antes de entrar em S3 em qualquer modo (`factory`, `curve`, `manual` ou `boost`), restaurando automaticamente o modo configurado ao acordar (e na auto-recuperação pós-crash).
- **Isolamento do loop de telemetria e da guarda Wi-Fi 160 MHz (`server.go`, `sleep.go`):**
  - Pausa a guarda de 160 MHz (`s.wifi.pending`) enquanto o roteador está em `Eco Conectado` ou `S3`, evitando que o driver tente religar `rai0` durante o sono.
  - Suspende coletas de telemetria (`s.Loop`) durante a janela de entrada/saída S3, evitando concorrência de `iwpriv`/`mobile_cli` nos 2 s de acomodação antes do `echo mem`.
- **Integração completa de subsistemas em volta do S3:**
  - Pausa `diag-stream` (`emdlogger1`) antes do S3 e retoma automaticamente na mesma porta após acordar (evitando tráfego CCIF acordar o S3 prematuramente).
  - Apaga/restaura também o LED de Telefone (`PHN` em `/proc/tp_led`) junto com os LEDs frontais.
  - Dispara reconciliação imediata do `464XLAT/CLAT` ao voltar o PDN e aceita resposta IPv4 (`1.1.1.1`) ou IPv6 (`2606:4700:4700::1111`) na medição de recuperação do PDN.
- **Refinamentos de UI (Web & Android):** elimina o flash transitório de "WPS indisponível" enquanto `/api/power/sleep` carrega na Web, atualiza descrições dos níveis S3 incluindo a ventoinha e remove o aviso de API depreciada em `menuAnchor` no Android.

---

## v2.3.0 (2027-01-02) — Suspensão Profunda S3 & Eco Conectado (WPS/Timer/Telegram/SMS), Estimador Bayesiano de ERBs (Fase 1) e Diagnóstico Rápido de Conectividade

### Suspensão & Economia de Energia (`nx-router/`, `tools/nx_wps_wake/`, `web/`, `android/`, `telegram/`)
- **Três níveis configuráveis em menu dropdown** com ícone de ajuda explicando o que desliga, como acordar e o tempo esperado até o PDN ficar operacional (100% em RAM `/tmp`, zero alteração em partições de sistema):
  - **Nível 1 · Eco Conectado (PDN: 0 s · Wi-Fi: ~9 s):** desliga Wi-Fi 2.4/5 GHz e LEDs frontais e reduz CPU para `powersave`, mantendo 4G/5G/PDN e Ethernet vivos; acorda via botão físico **WPS**, **Telegram (`/acordar`)**, **SMS novo** (`ACORDAR`/`WAKE`/`DESPERTAR`), painel Web/App ou timer.
  - **Nível 2 · S3 Rápido (`AT+CFUN=4`, PDN: ~16 s · Wi-Fi: ~9 s — recomendado):** suspensão real em RAM (`mem`/`deep`), desligando CPUs, Wi-Fi (PCIe PHY off), Ethernet 2.5G, LEDs e rádio 4G/5G mantendo o SIM pronto; acorda instantaneamente pelo **botão físico WPS** ou **Timer RTC**.
  - **Nível 3 · S3 Máximo (`AT+CFUN=0`, PDN: ~19 s · Wi-Fi: ~9 s):** igual ao S3 Rápido e também corta a alimentação do chip SIM.
- **Módulo kernel `wps_wake.ko` (4 KB, RAM-only):** habilita `IRQ 134` (`WPS_KEY`) como fonte de despertar S3 com checagem de `vermagic` (`4.19.205`); bloqueia S3 sem timer caso outro firmware não suporte o módulo, liberando S3 com Timer RTC mediante aviso explícito.
- **Timer de despertar estilo contagem regressiva (`DD : HH : MM`, até 90 dias)** usando o RTC de hardware (`mt6330-rtc`), além de auto-recuperação pós-reboot/crash via `/tmp/nx_sleep_state.json`, confirmação antes de suspender, resumo do último sono e comandos `/dormir` e `/acordar` no bot do Telegram.

### Estimador Bayesiano de ERB Servidora — Fase 1 (`nx-router/`, `web/`, `android/`)
- **Motor bayesiano com paridade 1:1 Web & Android (`anatelClientStore.ts`, `LocalAnatelStore.kt`):** substitui a pontuação linear anterior por log-verossimilhança contínua (TA assimétrico com perda Huber, atenuação horizontal direcional 3GPP TR 38.901 filtrada pela banda ativa, limites físicos de path loss L1 `path_loss_db` extraído do `diag-stream`, assinatura defensiva multi-portadora CA/EN-DC, suporte a upgrades SEI e portas Massive MIMO) convertida em **probabilidades posteriores (%)** e nível de confiança (`Alta`, `Média`, `Empate`).
- **Proteção contra cadastro 4G defasado:** nenhuma penalidade por divergência de largura de banda 4G LTE (ex.: 10 MHz licenciados na Anatel vs 20 MHz reais no ar).
- **Mapa multi-candidato (`AnatelPage.tsx`, `AnatelMapLayer.kt`, `AnatelScreen.kt`):** quando há empate ou confiança média, exibe links secundários para as candidatas `#2`/`#3` (com `≥ 15%`), badges de confiança/probabilidade e chips explicativos dos critérios determinantes.

### Diagnóstico Rápido de Conectividade (`nx-router/`, `web/`, `android/`, `telegram/`)
- **Botão de Diagnóstico Rápido (`quick_diag.go`, `QuickDiagDialog.tsx`, `AppShell.tsx`, `MainActivity.kt`):** executa bateria paralela de verificações de conectividade (WAN/PDN, IPv4/IPv6, DNS, HTTP, WireGuard/Kill-Switch e 464XLAT/CLAT) em 1 clique no topo da interface Web, no app Android e no bot do Telegram, retornando veredito claro e latência de cada etapa.

---

## v2.2.3 (2027-01-01) — Paridade 1:1 Anatel TA/Torres no Android, Bônus Massive MIMO via Beamforming, Telefone 0.3.4 Unificado e Refinamento 4G UL CA

### Telefone — VoLTE e VoWiFi em um programa só (PR #11, componente 0.3.4)
- **Um download em vez de dois:** o ramal, o VoLTE e o VoWiFi vêm no `mdd-phone` (`router-phone` 0.3.4), com cerca de 15 MB no roteador (antes 17 MB só VoLTE e 39 MB com ambos).
- **Sem instalação separada do VoWiFi** na Web nem no Android; basta escolhê-lo em **Caminho das chamadas**.
- **Atualização segura:** quem já usa o telefone continua com os binários antigos até tocar em **Atualizar**, que baixa, verifica SHA-256, substitui e remove os antigos.
- **SMS:** um erro de leitura do modem só deixa de aparecer na caixa quando a linha usa VoWiFi ou há SMS guardados dele.

### Mapa Anatel, Timing Advance & Beamforming (`android/`, `web/`)
- **Paridade 1:1 no App Android (`LocalAnatelStore.kt`, `AnatelMapLayer.kt`, `AnatelScreen.kt`, `MainViewModel.kt`, `NxRouterJsonMapper.kt`, `NxRouterRemoteGateway.kt`):**
  - Polling automático de Timing Advance (TA) via `diag-stream` com ciclo de vida seguro (`Auto TA`, desligamento com `if_no_clients: true` ao sair do mapa).
  - Ação **Obter TA** com diálogo de confirmação (`POST /api/radio/cycle`, `CFUN 4→1`) para forçar RACH e capturar TA absoluto na hora.
  - Anel geodésico tracejado de distância do TA (`#0EA5E9`) no mapa MapLibre Native e pill de status ao vivo no topo (`TA X · Y m`).
  - Estimativa local de torres servidoras (mesmo algoritmo da Web: busca progressiva `15 km → 40 km`, pontuação por distância, tecnologia, banda, azimute do setor e anel de TA), controles **Estimar** / **Auto estimar**, linha tracejada até a torre mais provável e sheet interativo **Torres Prováveis**.
- **Assinatura de Massive MIMO via Beamforming na busca de torres (Web & Android):** quando o stream CSI-RS em 5G confirma painel de `≥ 16` portas (`4x2`, `4x4`, `8x2`), estações licenciadas com `has_massive_mimo` recebem bônus na pontuação (+20, e +5 extra quando a RRU da banda servidora é Massive MIMO), ajudando a desempatar torres na mesma distância/TA sem penalizar estações SEI/pendentes.

### Rádio (`nx-router/`)
- **Refinamento do indicador 4G UL CA (`parse.go`):** remove a condição `pusch_tx_pwr != nil` da detecção de `LTE SCC` em UL CA, pois o MediaTek T750 mantém o último `pusch_tx_pwr` em cache após voltar para repouso (`dl_state=1, ul_prb=0`). Agora o indicador reflete apenas ativação real (`dl_state == 2` ou `ul_prb > 0`).

---

## v2.2.2 (2027-01-01) — Gestos do Mapa Anatel no Android, UL CA 4G Real, TxP 5G/4G/3G e Fallback Anti-403 do GitHub

### App Android (`android/`)
- **Correção de gestos no Mapa Anatel (`MainActivity.kt`, `AnatelScreen.kt`):** desabilita o gesto de arrasto do `ModalNavigationDrawer` enquanto o Mapa Anatel está aberto (mantendo o botão de menu e o fechamento por arrasto quando aberto) e adiciona `requestDisallowInterceptTouchEvent` no `MapView`, eliminando a interceptação acidental do menu lateral e o arrasto travado.
- **Fallback automático anti-403 na atualização via GitHub (`AppUpdater.kt`, `OfflineBootstrapHelper.kt`):** quando `api.github.com` retorna HTTP `403`/`429` (comum atrás de IPv4 compartilhado em Cloudflare WARP ou CGNAT), resolve a última tag via redirect web (`/releases/latest`) e baixa APK/binário + SHA-256 diretamente de `github.com/releases/download`, preservando verificação de integridade e assinatura.

### Rádio, UL CA 4G & Potência TX 5G/4G/3G (`nx-router/`, `web/`, `android/`)
- **Detecção real de UL CA 4G (`parse.go`):** passa a ler os campos estendidos das `LTE SCC` em `AT+EDMFAPP=6,4` (`ul_prb`, `pusch_tx_pwr`, `pucch_tx_pwr`, MCS/modulação) e reconhece UL CA 4G ativo quando `ul_state == 1` com a SCell ativada (`dl_state == 2`, `ul_prb > 0` ou `pusch_tx_pwr` válido), sem falsos positivos em idle.
- **Potência TX separada por canal em 5G, 4G e 3G (`parse.go`, `beamforming.go`, `server.go`, `telemetry.go`, Web & Android):**
  - Extrai **PUSCH TX** (`idx[16]`) e **PUCCH TX** (`idx[13]`) diretamente de `AT+EDMFAPP=6,4` para todas as portadoras 5G NR e 4G LTE (sempre ativo, 0% CPU extra).
  - Adiciona decodificação ICD Camada 1 para **4G LTE** (`0x7014` `EL1 PUSCH Report` + Path Loss e `0x7012` `EL1 PUCCH Power Control`) e EM `0x13` para **3G WCDMA/UMTS** (`em_info 202` **UE TX Power**, `em_info 201` **DPCCH TX Power** e `em_info 500`), exibindo os rótulos correspondentes (`PUSCH/PUCCH` em 5G/4G e `UE TX/DPCCH` em 3G).
- **Fallback anti-403 no atualizador embarcado (`updater.go`):** mesmo fallback via redirect web em `nx-router` quando `api.github.com` sofre rate limit `403`/`429`.

---

## v2.2.1 (2027-01-01) — Correção de Blackhole IPv6 no WireGuard/WARP, Handover CLAT e Novo Mapa Anatel Vetorial + Timing Advance (TA)

### WireGuard, Cloudflare WARP & CLAT (`nx-router/`, `web/`, `android/`)
- **Proteção contra ausência de NAT66 no kernel do NX620v (`wireguard.go`):** detecta em tempo real se a tabela `ip6tables -t nat` existe no kernel; em kernels sem NAT66, nunca cria `ip -6 rule ... table 51820` (evitando blackhole de todo o IPv6 da LAN, DNS IPv6 do roteador, DuckDNS e CLAT em perfis dual-stack como Cloudflare WARP). Quando o bloqueio de vazamento IPv6 estiver ativo, aplica `NX_WG_V6LEAK` + `NX_WG_V6DNS`; quando desativado, mantém o IPv6 nativo pela WAN. Mesmo em kernels com NAT66, restringe a regra de policy routing a `iif br0` com `NX_WG_FWD6`/`NX_WG_NAT6`.
- **Auto-Fallback (`require_tunnel_internet`) ativado por padrão (`wireguard.go`, `warp.go`, Web & Android):** novos perfis WireGuard Cliente e pareamentos Cloudflare WARP agora iniciam com verificação de saúde do túnel habilitada por padrão, impedindo perda de internet na LAN caso o handshake falhe ou o túnel caia.
- **Re-resolução de endpoint IPv4/IPv6 e rebind automático (`wireguard.go`):** seleciona resolução IPv6 quando a WAN é IPv6-only e reconfigura o endpoint a cada 3 falhas consecutivas do monitor de saúde para recuperar de trocas de interface `ccmni*`.
- **Limpeza de rotas IPv6 obsoletas após handover de PDN (`clat.go`):** detecta interfaces `ccmni*` com endereço global ativo e remove rotas padrão IPv6 órfãs (`metric 256`) deixadas por interfaces antigas durante transições de PDN.

### Mapa Anatel Vetorial, Sincronização no Cliente & Timing Advance (PR #10 — `@amorim`)
- **Mapa Anatel vetorial com MapLibre (Web & Android):** substitui Leaflet por **MapLibre GL JS v6** (Web) e **MapLibre Native** (Android) com estilos vetoriais OpenFreeMap (claro/escuro), satélite e OSM, pins compostos por operadora, sites pendentes/expansão **SEI** (`SEIX1`), pétalas de setor em foco, animações suaves de clusters/pins, busca por cidade/`#station_id`/SEI e cartão flutuante animado (`AnatelSiteCard`).
- **Sincronização e armazenamento 100% no cliente:** move a descompressão XZ, decodificação `ANATEL1`/`SEIX1`, armazenamento (**IndexedDB** na Web e **SQLite** local no Android), clustering e estimativa de torre servidora para os clientes, reduzindo uso de CPU e flash NAND no NX620v (`nx-router` atua apenas como pass-through leve em `/api/anatel/cache/*` e remove as antigas tabelas `anatel_*`).
- **Timing Advance (TA) 5G NR & 4G LTE em tempo real (`beamforming.go`, `diaghub.go`):** decodifica registros/eventos ICD MediaTek T750 (`0x9006`, `0x7006`, `0x9506`, `0x9581`, `0x9584`, `0x7581`) com cálculo de distância consciente de SCS, anel de distância TA no mapa, botão **Obter TA Agora** (`AT+CFUN=4 → 1`), ciclo automático de `diag-stream` na página Anatel e preservação de filtros `kind=0`/`kind=1` no `DiagHub`.
- **UX & correções:** geolocalização com opção para abrir via HTTPS do roteador, toque longo (550 ms) no mobile para definir posição, correção de `Referrer-Policy` (`strict-origin-when-cross-origin`) para tiles OSM e ajuste de `borderRadius` global no tema M3.

---

## v2.2.0 (2027-01-01) — 464XLAT/CLAT Nativo, Beamforming 5G NR + PUSCH/PUCCH, DiagHub Multiplex, Cloudflare WARP, Clientes LAN Unificados e SMS 5G SA

### Rede, CLAT & WireGuard (`nx-router/`, `web/`, `android/`)
- **464XLAT / CLAT nativo (`clat0`, RFC 7915 + RFC 7050):** tradutor stateless IPv4-sobre-IPv6 em Go puro com `IFF_MULTI_QUEUE` e `IFF_VNET_HDR` para operadoras IPv6-only, mantendo IPv6 nativo inalterado, rota IPv6 de retaguarda resistente a RAs com `accept_ra_defrtr=0` e sincronização automática de relógio UTC via HTTP `Date` quando o NTP do firmware ainda não sincronizou.
- **Pareamento direto Cloudflare WARP no WireGuard Cliente:** registra dispositivos direto na API da Cloudflare (WARP gratuito ou chave WARP+ opcional) com escolha de MTU (`1280`/`1360`/`1420`), seleção automática de endpoint IPv6 nativo em WAN IPv6-only, suporte a *Subir no boot* e cópia/download do `.conf`.
- **Acesso administrativo completo via WireGuard:** peers autorizados recebem regras em `NX_WG_ADMIN` / `NX_WG_ADMIN6` (antes do `REJECT :80` original) liberando todas as portas do roteador (`:8620`, `:80`, SSH, etc.).
- **Correção do botão *Copiar .conf* em HTTP/mobile:** usa o container do modal ativo e verifica o retorno real de `document.execCommand('copy')`, além de remover botões duplicados no estado vazio da aba Cliente.
- **Correção automática do IPv6 LAN RA Lifetime (`DEV2_RA_INTFSET`):** corrige automaticamente lifetimes `≤ 30 s` para `180 s` (persistido após reboot) e exibe o valor real lido em Hardware & Rede.
- **Clientes LAN unificados (Cabo + Wi-Fi):** cruza DHCP, ARP (`br0`) e FDB do bridge (`brctl showmacs br0`) exibindo clientes cabeados e Wi-Fi com tags por interface e contadores.

### Rádio 5G NR, Telemetria & SMS (`nx-router/`, `web/`, `android/`, `nx-wake/`)
- **Beamforming 5G NR & Multiplexador `DiagHub` (`:10001`):** grade PMI 2D Type I Single-Panel (até 32 portas) com feixes SSB em tempo real, indicação de 4G indisponível, retenção da última leitura em 5G NSA e multiplexador TCP transparente que permite múltiplos clientes externos simultâneos sem conflito (0% de decodificação interna quando fechado).
- **Potência real PUSCH & PUCCH (Camada 1):** decodificação direta dos registros `0x9011`, `0x900E` e `0x9037`, exibindo **PUSCH TX**, **PUCCH TX** e **Path Loss** na Visão Geral e no Beamforming.
- **SMS confiável em 5G SA:** prioriza VoWiFi/IMS, corrige o parser de ACK do `mobile_cli send_sms` e adiciona fallback temporário 5G SA → 4G LTE como último recurso (restaurando `AT+E5GOPT` imediatamente).
- **Ookla Speedtest IPv6-only:** compatível com sessões WAN sem IPv4 nativo.
- **Tag `UL CA` persistente + Online IPv6-only:** badge cinza apagada quando inativa e verde sólida com combinação de bandas/largura quando ativa; indicador Online passa a considerar `ipv4 || ipv6`.
- **Android & `nx-wake`:** cadeia de atualização `Suite → Telefone → App` no app Android e fix de detecção `WSAECONNREFUSED` no Windows em português.

---

## v2.1.1 (2027-01-01) — Telefone 0.2.2 (VoLTE em mais operadoras) e Ligações Internacionais

- **Opção nos ajustes da aba Telefone,** desligada por padrão e com aviso de custo. Aceita números de outros países discados com `+`; satélite, premium e serviços especiais continuam bloqueados. Exige o componente 0.2.2.
- **Componente do telefone 0.2.2:** corrige ajustes do modem que impediam o VoLTE em algumas operadoras (contribuição do Arthur); a 724-02 passou a registrar e fez uma chamada com áudio nos dois sentidos. Esses ajustes continuam gravados no modem. Onde a operadora nunca aceita a linha, o rádio não reinicia a cada tentativa.

---

## Não lançado — Telefone: VoLTE e VoWiFi (experimental)

### Painel (`nx-router/`, `web/`)
- **Aba Telefone:** registra a linha do chip na operadora e a entrega como ramal SIP na rede local. VoLTE é o caminho recomendado; VoWiFi é uma reserva opcional. Não serve para emergências.
- **Programas à parte (AGPL-3.0):** baixados do [router-phone](https://github.com/diogosilvan/router-phone) só com o aceite do usuário e conferidos por SHA-256.
- **Autorização por perfil:** cada eSIM ou chip precisa ser autorizado antes do primeiro registro.
- **Baixa antes das trocas:** a linha encerra o registro antes de trocar eSIM, rede ou um perfil de configuração que mexa no rádio.
- **SMS em uma caixa só:** modem e VoWiFi juntos na aba Comms, com escolha do caminho de envio e aviso de entrega.
- **Bot do Telegram:** opção de receber o SMS completo no aviso.

---

## Não lançado — Bot do Telegram (pt/en)

### Painel (`nx-router/`, `web/`)
- **Bot do Telegram dentro do `nx-router`**, em português e inglês, com aba própria: token do `@BotFather`, vínculo por QR Code, idioma, avisos, teste e desvínculo.
- **Consultas:** resumo, sinal, temperaturas, consumo, IPs atuais, perfis de eSIM, bandas e SMS (este, só se permitido).
- **Avisos:** queda de internet, reinício, temperatura alta e chegada de SMS. Se atrasarem, dizem a hora do fato.
- **Ajustes:** eSIM, modo, 5G SA/NSA, bandas, ventoinha, LED e reinício. As trocas de rede pedem confirmação e voltam sozinhas se a internet não retornar em 4 minutos. Quando dá certo, a mensagem traz os IPs novos.
- **Segurança:** só conexões de saída, um único dono vinculado por código de uso único, PIN obrigatório para vincular e token que nunca sai pela API.
- **Auto-atualizador:** espera terminar uma troca de rede feita pelo bot.

---

## v2.0.4 (2026-12-29) — Reaplicação Automática Pós-Boot no Boot Automático & Aviso de Rede LAN no Portal de Convite

### Automação no Boot (`nx-router/`, `web/`, `android/`)
- **Reaplicação automática das configurações pessoais ao ligar o NX620v:**
  - Quando o **Boot Automático (`nx-acs`)** está ativo, o `nx-router` agora reaplica automaticamente todas as configurações pessoais salvas em RAM (Wi-Fi 5 GHz 160 MHz, Live TxP, Cooler/Ventoinha, CPU Governor, HWNAT, LEDs, Privacidade, 4G MIMO e blocos `AT+ESBP`) logo após o boot (com nova tentativa automática para itens transitórios), eliminando a necessidade de abrir a página web para confirmar após cada reinício.
  - **Ativo por padrão** tanto para novas ativações quanto para quem já tinha o Boot Automático configurado anteriormente.
  - **Controle dedicado (`POST /api/acs/settings`):** exibido imediatamente após concluir a ativação do convite e também em **Configurações → Boot Automático** (Web) e **Aplicativo → Boot Automático** (Android), permitindo desativar a reaplicação automática caso prefira o diálogo manual pós-reboot.

### Portal de Convite (`pages/enroll/`)
- **Aviso em destaque de rede LAN do NX620v:** o portal de ativação no GitHub Pages agora destaca claramente antes dos botões que o celular ou computador precisa estar conectado ao Wi-Fi ou cabo do NX620v (não funcionando via dados móveis ou outra rede).

---

## v2.0.3 (2026-12-29) — Paridade Visual e Funcional 1:1 no App Android & Tema Claro/Escuro

### App Android (`android/`)
- **Tema Claro e Escuro 1:1 com o Material 3 da Web (`Theme.kt` + topo do menu lateral):**
  - Adicionado botão de alternância **Claro / Escuro** no topo da barra lateral hambúrguer (com persistência local e ajuste automático dos ícones da barra de status/navegação do Android).
  - Paleta Material 3 unificada com a Web (`surfaceContainerLow` + bordas `outlineVariant` nítidas em vez de elevações borradas e cores tonais semânticas consistentes para sucesso/alerta/erro/info).
- **Menu lateral e cabeçalho 1:1 com a Web Mobile:**
  - Chips rápidos de estado logo abaixo do cabeçalho (**Trava**, **Térmico/Throttling** e **Boot X/Y** com alternância em 1 toque).
  - Rodapé do menu com ações rápidas de **Gravar Sessão RF** (iniciar/parar no roteador) e **Reverter modificações**.
- **Nova aba nativa `Mapa Anatel` (`AnatelScreen.kt`):**
  - Sincronização da base Anatel no roteador por UF ou Brasil completo com progresso ao vivo, configuração das coordenadas da antena, filtros (operadora, 5G/4G/3G, banda, Massive MIMO e busca), **radar azimutal nativo em Canvas** com cones de setor por operadora e atalho para abrir cada estação no Maps.
- **Visão Geral completamente reformulada (`OverviewScreen.kt`):**
  - Cartões lado a lado de **Wi-Fi 2.4 GHz e 5 GHz** (canal, largura 160 MHz, TxP, temperatura, utilização e sparkline), barra de qualidade de sinal `0–100%` + sparkline no cartão Celular, grade visual **Portas & WAN (3×2)** com RX/TX desde o boot e histograma de tráfego (corrigindo o mapeamento de `system.eth_ports`), controles rápidos do **Cooler em 1 toque** (`OFF/LOW/MID/TURBO/Curva/Auto`), gráfico alternável **RF ↔ Térmico**, gráfico temporal de **Rank Index & Modulação**, **Torre Estimada (Anatel)** e **Sessões de Gravação RF**.
- **Localização completa em Português (PT-BR)** nos painéis Visão Geral, Rádio, Antena & MIMO, Wi-Fi, Hardware, Mapa Anatel e diálogos do sistema.

---

## v2.0.2 (2026-12-29) — Envio Ultrarrápido (ZIP + SCP Nativo) & Diálogo de Confirmação TLS no Android

### Performance (`nx-wake/`, `android/`)
- **Envio do `nx-router` até ~40× mais rápido na 1ª instalação (PC e Android):**
  - Substituído o envio anterior em texto base64 (79 comandos heredoc no Android / 19,6 MB no PC) por **compressão ZIP em memória (`Deflater.BEST_SPEED` / `flate.BestSpeed`) + streaming binário nativo via `scp -t`** sobre canal SSH *non-PTY* reutilizando a mesma sessão autenticada, seguido de extração em `/tmp` (RAM) → `/data/nx-router/` e validação obrigatória de `SHA-256`.
  - Reduz o tempo de envio real no NX620v de ~1–2 minutos (Android) e ~15–25 s (PC) para **~2,8 s** (~5 MB/s na LAN), com progresso em tempo real (`%` e MB/s) e fallback automático para SCP sem compressão ou OpenSSL base64 caso algum utilitário não esteja presente.

### Segurança & UX (`android/`)
- **Diálogo interativo de alteração de certificado TLS (TOFU):**
  - Quando o certificado HTTPS autoassinado do NX620v muda (por exemplo, após limpar `/data/nx-router/` ou reinstalar a suíte do zero pelo PC), o app Android agora exibe um pop-up **Certificado TLS alterado** mostrando os fingerprints SHA-256 anterior e novo e perguntando se o usuário deseja **Limpar TLS e reconectar** ou **Cancelar** — preservando a proteção TOFU sem exigir navegação manual até as configurações.
  - Em instalações do zero iniciadas pelo próprio app Android, o pin antigo é limpo automaticamente logo após a conclusão da instalação para reconectar imediatamente ao novo certificado.

---

## v2.0.1 (2026-12-29) — Blindagem LAN em 4 Camadas no NX620v, Web Mobile M3 & Convite de Boot Automático

### Segurança (`nx-router/`)
- **Isolamento estrito à LAN em 4 camadas (defesa em profundidade):**
  1. Listener vinculado apenas ao IPv4 de `br0` + `127.0.0.1` (nunca `0.0.0.0` nem WAN IPv6).
  2. **`SO_BINDTODEVICE("br0")` / `SO_BINDTODEVICE("lo")`** (`net_linux.go`), impedindo que o modelo *weak host* do Linux entregue pacotes de interfaces WAN/celular/IPSec ao socket da porta `:8620`.
  3. **Firewall no kernel (`firewall.go` — `iptables NX_ROUTER_GUARD` + `ip6tables NX_ROUTER_GUARD6`):** descarta silenciosamente (`DROP`, 0 bytes) qualquer pacote TCP destinado à porta `:8620` vindo de fora de `br0`/`lo`, removendo as chains automaticamente no shutdown limpo.
  4. **Guarda HTTP de origem + proteção contra DNS Rebinding:** rejeita (`403`) qualquer cliente público ou o IP remoto de gerência IPSec (`acs_mgmt_ip`) e valida o cabeçalho `Host` (bloqueando domínios externos tentando DNS rebinding contra o roteador).

### UX (`web/`, `android/`)
- **Descoberta do Boot Automático + solicitação de convite via Telegram (`@rfsystems`):**
  - Novo diálogo de boas-vindas na Web UI e no app Android quando o Boot Automático ainda não está ativo (com **Lembrar depois** e **Não mostrar novamente**, explicação zero-knowledge HPKE, botão direto para o Telegram com mensagem pré-preenchida, atalho **Já tenho um convite** e link para o guia self-hosted).
  - Botão **Solicitar convite no Telegram (`@rfsystems`)** adicionado também em **Configurações → Boot Automático** (Web) e na aba **Aplicativo → Boot Automático** (Android).

---

## v2.0.0 (2026-12-29) — Arquitetura Embarcada Unificada em Go (`nx-router`), Gatilho Pós-Quântico (`nx-acs`), Android Thin-Client e Aposentadoria do Backend Python

### Adicionado — Backend Único em Go (`nx-router/`)
- **Suíte completa embarcada no NX620v (`/data/nx-router/`):** integração do porte GPL-3.0 `nx-router` (creditando [`diogosilvan/nx620v-suite`](https://github.com/diogosilvan/nx620v-suite)), compilado como binário estático único (`CGO_ENABLED=0`) com frontend React embutido, `euicc-go` nativo e bundle de raízes CA (`golang.org/x/crypto/x509roots/fallback`).
- **Paridade 100% embarcada no roteador (4 módulos portados para Go):**
  - **Calibração E0 Wi-Fi 160 MHz (`nx_precal_bridge.ko`):** guarda fail-safe composta (kernel, SHA-256/MD5 do `mt_wifi.ko`, build N9, palavras DLM, símbolos `/proc/kallsyms`, identidade 2048 B em `/tmp` e fallback automático para T4).
  - **NetLoad em RAM (`nx_netload`):** descompactado em `/var/tmp` (0 B em flash), 63 servidores em 5 regiões + URL personalizada com proteção SSRF.
  - **Speedtest WAN + LAN (`speedtest.go` + `SpeedtestPage.tsx`):** Ookla CLI local (`/data/nx620v/speedtest`, SHA-256 verificado, catálogo CSV de ~15 mil servidores), LAN HTTP multi-stream no navegador (`/api/speedtest/lan/*`) e daemon embarcado `nx_speedd` + histórico SQLite com exportação CSV/JSON.
  - **Mapa Anatel sob demanda (`anatel.go` + `datadb.go`):** decodificação streaming LZMA2/XZ → SQLite em `/data/nx-router/nx-data.db` apenas quando solicitado, com guarda de espaço mínimo (`>= 25 MB` livres em `/data`).
- **Segurança, UX e sincronização na LAN:**
  - **Dual HTTP + HTTPS na mesma porta (`:8620`):** listener restrito à LAN (`br0` + `127.0.0.1`), certificado ECDSA P-256 persistente em `/data/nx-router/tls/` + `/api/tls/info` e `/api/tls/cert.pem`.
  - **PIN opcional (PBKDF2-SHA256):** assistente de primeiro acesso (`pin_setup_pending`) + menu em Configurações com rate-limit contra força bruta.
  - **Interface Web Mobile Responsiva (Material 3):** barra superior compacta de 1 linha, barra de navegação inferior fixa (espelhando o app Android), menu lateral reorganizado com status/toggles rápidos e meta tags de Web App (`viewport-fit=cover`, `theme-color`, suporte a fixar na Tela Inicial no Android e iOS) — tornando o uso diário 100% completo no navegador sem obrigar instalação de app no PC ou celular.
  - **Indicador nativo no LED Phone (`PHN`, GPIO 5):** controle direto via `/proc/tp_led` acendendo enquanto o `nx-router` está em execução (configurável).
  - **Sincronização Web ↔ Android (`state_sync` via WebSocket)** e **Modo Privacidade ciente de `nx-acs`** (preservando `cwmp` quando apontado para túnel privado `10.210.x.x`).
- **Auto-atualização standalone no próprio `nx-router` (`updater.go` + Web UI + Android):**
  - Verificação periódica no GitHub Releases (45 s após o boot + a cada 6 h + verificação manual) com validação obrigatória de **SHA-256** (`asset.digest` ou `SHA256SUMS.txt`), cabeçalho **ELF AArch64**, espaço mínimo em `/data` (`>= 35 MB`) e guarda de operações ativas (eSIM, Speedtest, NetLoad).
  - Toggle **Aplicar atualizações automaticamente** desligado (`OFF`) por padrão, badge de nova versão disponível na barra superior, troca atômica (`nx-router.new install`) com rollback automático em falha e botão manual **Reverter versão anterior** (`POST /api/updater/rollback`).
- **Instalador e Gatilho Offline Universal (`nx-wake/`):** módulo Go dedicado e ultraleve (`~6,8–7,6 MB`, zero Python, zero `ssh` externo, zero servidor rodando no PC) para **Windows (`amd64/arm64`)**, **macOS (`arm64/amd64`)** e **Linux (`amd64/arm64`)**. Auto-detecta o gateway do NX620v na LAN, instala automaticamente o `nx-router` na 1ª execução (online com SHA-256 ou offline via `--file`, upload nativo Go SSH + OpenSSL base64 em ~6,9 s), faz *seed* automático de `admin_pass` quando vazio, acorda `/data/nx-router/nx-router` + watchdog RAM `/tmp/nx-router-wd.sh` (`~4,7 s` frio / `~29 ms` quente) e abre `http://192.168.1.1:8620` por padrão na LAN (`--https` opcional, mantendo HTTPS dual ativo na mesma porta para *pinning* TOFU no Android), com persistência `0600` e modo sentinela `--watch` opcional.
- **Auditoria de dados reais no NX620v:**
  - Estabilização das portas Ethernet (`LAN 1`/`LAN 2`) conciliando `/proc/rtl8367s/phy_status` com `/sys/class/net/eth0.{3,4}/carrier` para eliminar oscilações por corrida MDIO.
  - Remoção de SINR LTE falso derivado da coluna CSQ de `AT+ECELL`, exibindo apenas o SINR real da célula servidora via `AT+EDMFAPP=6,10` (mantendo SS-SINR real em 5G NR).
  - Correção da sintaxe real do `mobile_cli` no NX620v para SIM (`get_sim_stat`, `get_imsi`, `get_pin_times`), SMS (`read_sms <box> <page>`, `send_sms <num> <msg> <YYYY,MM,DD,HH,MM,SS>`) e Voz (`voice_call`, `end_call`, `start_dtmf`, `stop_dtmf`).

### Adicionado — Servidor de Gatilho Pós-Quântico (`nx-acs/`)
- **Arquitetura isolada em 2 instâncias (`nx-edge` DMZ stateless + `nx-core` cofre air-gapped em 2 réplicas):**
  - Perfura **CGNAT 4G/5G** via IPSec NAT-T (`DEV2_IPSEC_CFG` + `xfrm<id>` sem colisão de sub-rede) + TR-069 (`DEV2_MANAGEMENT_SERVER` boot-only), mantendo `DEV2_SSH_CFG` e `DEV2_HTTP_CFG` restritos exclusivamente ao IP privado `/32` do túnel.
  - **Criptografia Pós-Quântica (FIPS 203 / FIPS 204 / RFC 9180):** mTLS 1.3 PQC (`X25519MLKEM768` / `SecP384r1MLKEM1024`), assinaturas `ML-DSA-65` + anti-replay, auto-cadastro HPKE híbrido (`ML-KEM-768 + X25519`) com convites e Kill Switch, cofre KEK/DEK `AES-256-GCM + AAD` (KEK externa RO) e auditoria encadeada `SHA3-256`.
  - **Zero Standing Access + Watchdog local em RAM:** pausa imediata de `cwmp` em RAM (`SIGSTOP`), inicialização de `/tmp/nx-router-wd.sh` para recuperação offline de crashes, encerramento automático da SA pós-boot, HTTP/1.1 Keep-Alive no wake GDPR (`~8 s` de wake nuvem e `~31 KB` de tráfego IPSec por boot) e sufixo FQDN configurável (`NX_CORE_PEER_DOMAIN`).
  - **Painel Web Privado Isolado (`nx-admin`) + Janela de Convite Sob Demanda (*Invite-Gated Black-Hole*) + Enroll 1-Clique:**
    - Binário separado `nx-admin` (serviço `systemd` isolado sob usuário próprio, login com hash PBKDF2-SHA256, cookie `HttpOnly` + `SameSite=Strict`, CSRF header e token Bearer para `nx-core:7558`), escutando exclusivamente no WireGuard privado para gerenciar dispositivos (pausar/reativar sem apagar, renomear, resetar circuit breaker, testar wake, baixar `.nxacs.json`, revogar), auditar a cadeia `SHA3-256`, emitir links universais clicáveis (`https://<owner>.github.io/nx620v-suite/enroll/#t=nxinv1....`, com fallback local e `nx620v://`) e revogar/apagar convites inativos.
    - Porta TLS 1.3 de enrollment no `nx-edge` permanece **100% fechada (0 bytes / Black-Hole)** sem convites ativos, abrindo automaticamente apenas durante a validade de convites pendentes e fechando imediatamente ao expirar/consumir/revogar; Kill Switch (`/v1/revoke`) e **auto-reparo automático de mudança de IP LAN** (`/v1/update-lan-ip`) trafegam pelo próprio túnel IPSec (`:7547`, `xfrm+`) sem abrir nenhuma porta pública extra.
    - Portal estático zero-backend em `pages/enroll/` (GitHub Pages) + *deep links* nativos no Android (`nx620v://enroll` e `/enroll`) e rota `/enroll` no `nx-router`, mantendo o ticket exclusivamente no fragmento `#t=` (nunca enviado a servidores externos).
    - Fluxo nativo no `nx-router` (`enroll.go`), Web UI e Android para abrir o link de convite na LAN, cifrar a senha Superadmin localmente com HPKE pós-quântico (`ML-KEM-768 + X25519`), validar assinatura `ML-DSA-65` + pinagem TLS SHA-256, provisionar IPSec/TR-069 e desvincular via Kill Switch.
  - **CI/CD completo em GitHub Actions:** adicionados [`ci.yml`](.github/workflows/ci.yml) (Web, Go `nx-router`/`nx-wake`/`nx-acs` e testes unitários Android) e [`pages.yml`](.github/workflows/pages.yml), além de compatibilidade Git SHA-256 e publicação idempotente (`--clobber`) sem condição de corrida nas releases `v*` e `nx-acs-v*`.
  - **Releases separadas por público:** trilha principal (`v*`) publica nomes limpos de produto (`NX620v-Suite-Windows/macOS/Linux`, APK Android, `nx-router-linux-arm64` e `SHA256SUMS.txt`); trilha separada (`nx-acs-v*`) publica os binários estáticos self-hosted (`nx-edge`, `nx-core`, `nx-admin`).
  - **Guia self-hosted completo** em [`docs/how-to/servidor-nx-acs-self-hosted.md`](docs/how-to/servidor-nx-acs-self-hosted.md), incluindo hardening opcional de firewall *black-hole stealth* no kernel e configuração do `nx-admin` via WireGuard.

### Alterado — App Android Thin-Client Puro (`android/` — `v2.0.0`)
- Refatoração das 11 telas Jetpack Compose + Material 3 para consumir **exclusivamente** a API HTTPS + WebSocket/SSE do `nx-router:8620` (`NxRouterClient.kt`, `NxRouterJsonMapper.kt`, `NxRouterRemoteGateway.kt`), com **TOFU SHA-256 Certificate Pinning**, `state_sync` em tempo real e Speedtest LAN HTTP.
- Removidos 8 repositórios legados de SSH direto (`~5.259` linhas), `BootProfileDetector.kt` e os binários duplicados em `assets/` (`nx_netload`, `nx_speedd`), mantendo o app ultraleve com R8 + `shrinkResources` + `profileinstaller`.
- Micro-módulo `OfflineBootstrapHelper.kt` com **1ª instalação automática + gatilho offline pela LAN em 1 toque** (baixando e instalando `nx-router-linux-arm64` verificado por SHA-256 caso ausente em `/data/nx-router/`, iniciando também o watchdog RAM `/tmp/nx-router-wd.sh`) e **importador `.nxacs.json` (SAF)** compatível com o modelo BBA 3.0 (`DEV2_IPSEC_CFG`, `DEV2_MANAGEMENT_SERVER`, `DEV2_SSH_CFG`, `DEV2_HTTP_CFG`).
- Novo cartão dedicado **Painel no Roteador (`nx-router`)** na aba **Aplicativo** (`AppInfoScreen.kt`) para verificar, aplicar, ativar atualização automática (`OFF` por padrão) e reverter atualizações standalone do `nx-router`.

### Removido / Migrado
- **Aposentado o backend Python legado (`web/backend/`, `web/run.py`, `web/requirements.txt`, `web/tests/`):** substituído integralmente pelo `nx-router` embarcado no NX620v + gatilho `nx-wake` no PC.
- `iniciar-suite.bat` (agora aciona `nx-wake`), `.github/workflows/nx-router-release.yml` (`nx-router-linux-arm64` + 6 binários `nx-wake` + `SHA256SUMS.txt`), `nx-acs/provision_router.py`, testes e documentação (`docs/`) atualizados para a arquitetura v2.0.0.

---

## v1.2.3 (2026-12-27) — Ampliação de Capacidades Avançadas 5G/4G (7 blocos / 22 flags `AT+ESBP`)

### Adicionado & Melhorado (`web/`, `android/`)
- **Ampliação de Capacidades Avançadas 5G/4G (`modem_service.py`, `ModemRepository.kt`, `RadioPage.tsx`, `Models.kt`):**
  - Agora **7 blocos** (22 flags + salvaguarda silenciosa `PUSCH LBRM = 0`), com suporte misto a flags booleanas (`AT+ESBP=7/5`) e inteiras (`AT+ESBP=8/6`).
  - Adicionado `SBP_SKIP_CA_CUSTOMIZATION = 1` ao bloco **Combos CA / EN-DC / MR-DC**.
  - Novos toggles:
    - **UL CA 4G (Inter/Intra-banda):** `SBP_CONFIG_INTER_INTRA_UL_CA_DISABLE = 0`, `SBP_SKIP_GLOBAL_SKU_CA_BAND_CUSTOMIZATION = 1` (ganho comprovado em A/B: **+61% UL** em `B3+B28` [`37,4 → 60,1 Mbps`] e **+91% UL** em `B7+B28` [`16,5 → 31,4 Mbps`]).
    - **Combos 4G 2DL+1UL Extras:** `SBP_R13_NO_OTHER_2D1U_CA = 0`.
    - **Remover Filtros PLMN & CA:** `SBP_DISABLE_LTE_BAND_BY_PLMN = 0`, `SBP_DISABLE_PARTIAL_BAND_BY_SIM_PLMN = 0`, `SBP_ERRC_CAPABILITY_OFF_BY_PLMN = 0`, `SBP_CA_SELECTION_TABLE_FILTER = 0`, `SBP_WW_SUPPORT_BAND_AND_CA_COMB_FILTER = 0`, `SBP_NR_PLMN_BASED_BAND_41_AMPR = 0` (mantém `SBP_CAPABILITY_SIZE_TABLE_FILTER = 1` intacta).
  - Testes unitários atualizados (`test_v120_backend.py`, `V120FeaturesTest.kt`) cobrindo os 7 blocos, modos mistos `AT+ESBP=7/8` e ausência de toque em `SBP_CAPABILITY_SIZE_TABLE_FILTER`.

---

## v1.2.1 (2026-12-27) — NetLoad em RAM no Speedtest (Web + Android), menu lateral reorganizado, aba Aplicativo & Atualizações, catálogo completo na Engenharia e correções Starlink D2D

### Adicionado & Melhorado (`tools/nx_netload/`, `web/`, `android/`)
- **NetLoad integrado na aba Speedtest rodando 100% em RAM no NX620v (Web + Android, instância única atômica):**
  - Novo binário nativo ARM64 (`tools/nx_netload/nx_netload.c` → 25 KB dinâmico musl com `dlopen("libssl.so.1.1")`, implantado em `/var/tmp/nx_netload_bin`, **0 B escritos em flash**).
  - **Instância única atômica sem conflito entre PC (Web) e Celular (Android):** lock POSIX via `mkdir /var/tmp/nx_netload/lockdir` + estado publicado atomicamente em `/var/tmp/nx_netload/state.json` (com histórico dos últimos 60 s) e comandos ao vivo via `--ctl` (`rename()` atômico). Ao sair da aba/app e voltar, ou abrir a suíte simultaneamente pelo PC e pelo celular, ambos acompanham e controlam exatamente a mesma instância ativa (`run_id` / `PID`) sem duplicar processos.
  - Catálogo completo de **63 servidores DataPacket 10 GB** em 5 regiões (padrão `sao` — São Paulo) + suporte a URL personalizada HTTP/HTTPS, ajuste ao vivo de **threads (1–32)** e **limite de taxa (MAX ou Mbps)**, **Pausar/Retomar**, **+10 min**, limite de volume (MB), ping/jitter/perda sob carga e curva em tempo real.
  - Endpoints REST `GET/POST /api/speedtest/netload/{servers,status,start,control,stop,reset}`, componente `NetloadCard` na aba Speedtest da Web e sub-aba dedicada **NetLoad** em `SpeedtestScreen` no Android.
- **Barra lateral reorganizada + nova aba dedicada `Aplicativo & Atualizações` (`MainActivity.kt`, `AppInfoScreen.kt`):**
  - Drawer agrupado em seções claras com divisores (`Monitoramento`, `Celular & Rádio`, `Rede & Sistema` e `Aplicativo`), com badge `NOVA` quando há atualização disponível.
  - Nova tela dedicada **Aplicativo** exibindo versão/build/commit, cartão clicável com ícone do **GitHub** para o repositório/releases, painel dedicado de **Atualizações do Aplicativo** (verificação, barra de progresso, download automático, notas da versão e instalação rápida OTA) e atalho de conexão do roteador (removida a duplicação de atualização de dentro do modal de conexão SSH).
- **UI limpa em Capacidades Avançadas 5G/4G (`RadioScreen.kt`, `RadioPage.tsx`):**
  - Removida a mensagem/chip desnecessário de `PUSCH LBRM` da interface Web e Android (a proteção permanece ativa internamente no código).
- **Catálogo completo na aba Engenharia do Android (`CommandCatalogs.kt`, `EngineeringScreen.kt`):**
  - Paridade 100% com o catálogo da versão Web: **324 comandos AT** (incluindo lista CLAC completa e flags `AT+ESBP`), **216 comandos SSH** (`mobile_cli`, `mipc_wan_cli`, `ubus`, `hwnat`, todos os `iwpriv` + `PowerDropCtrl`/`TxPowerInfo` e `SoC/Kernel`), **41 OIDs TR-181** e **22 flags `AT+ESBP`** com filtros rápidos por categoria e leitor/gravador `AT+ESBP` dedicado.
- **Correções completas no modo Starlink D2D (`StarlinkRepository.kt`, `StarlinkScreen.kt`, `starlink_service.py`):**
  - **Android:** corrigido `fastPdnDial()` para usar o comando real `/bin/ubus call modem_pdn start` (substituindo `mobile_cli data connect 1`, inexistente no NX620v); adicionados `AT+EIMSCFG=0,0,0,0,0,0` (IMS OFF) + `mobile_cli set_roam_switch 1` (Roaming ON); IA APN IPv4-only agora gravado **antes** do ciclo `CFUN=4→1`; restauração completa de `CEMODE`, IMS ON e IA APN IPv4v6 ao desativar; adicionados Fast PDN automático, Keepalive RRC, sincronização de lock existente, log Turbo Attach e histórico de passagens LEO.
  - **Web:** `restore_normal()` agora também restaura `ims_on` ao sair do modo Starlink.

---

## v1.2.0 (2026-12-27) — Capacidades Avançadas 5G/4G, correção de Live TxP, confirmação pós-reboot, autocompletar e Speedtest completo no Android + OTA in-app

### Adicionado & Melhorado — Web NOC (`web/backend/`, `web/frontend/`) e Android (`android/`)
- **Capacidades Avançadas 5G/4G (`AT+ESBP=5/7`) na aba Rádio (Web + Android):**
  - Novo card dedicado com status em tempo real (`Máximo` / `Parcial` / `Padrão`), botão mestre **Liberar 5G Max.** + **Restaurar Padrão** e 4 switches independentes auditados no baseband MediaTek T750 (`RG500L-EU`):
    1. **SRS TX Port Switching (Beamforming 5G):** `SBP_UE_CAP_SRS_TXPORTSWITCH=1`
    2. **Combos CA / EN-DC / MR-DC:** `SBP_NR_REPORT_FALLBACK_CA=1`, `SBP_NR_CA_FALLBACK_BAND_WIDTH_CLASS=1`, `SBP_NR_CA_WHITE_LIST_FALLBACK=1`, `SBP_LTE_REPORT_FALLBACK_CA=1`, `SBP_UTILIZE_MRDC_CAP_SIZE=1`, `SBP_SET_SIMULTANEOUSRXTXINTERBANDENDC_AS_SUPPORT=1`, `SBP_INTER_BAND_CONTIGUOUS_MRDC_SUPPORT=1`
    3. **Modulação DL 256-QAM & UL 64-QAM:** `SBP_CHECK_DL256QAM_PLMN_TABLE=0`, `SBP_DISABLE_UL64QAM_WHEN_CA_DISABLED=0`
    4. **ROHC TCP 5G SA:** `SBP_5G_SA_ROHC_TCP_PROFILE_SUPPORT=1`, `SBP_5G_SA_UPLINK_ONLY_ROHC_TCP_PROFILE_SUPPORT=1`
  - Salvaguarda permanente: mantém `SBP_NR_CAP_DISABLE_PUSCH_LBRM=0` em toda aplicação (valor `1` degradou UL MCS em 5G SA nos testes A/B) e executa renegociação RRC (`AT+CFUN=4` → 3 s → `AT+CFUN=1`). Também revertido automaticamente em **Reverter Todos Mods**.
  - Novos endpoints `GET /api/radio/rf-perf` e `POST /api/radio/rf-perf`.
- **Correção do Wi-Fi Live TxP no driver MT7915 (Web + Android):**
  - Diagnóstico no `mt_wifi.ko` mostrou que `iwpriv <iface> set TxPower=<pct>` apenas alterava `TxPowerPercentage` em RAM sem invocar `MtCmdTxPowerDropCtrl` no firmware N9.
  - Agora `set_tx_power_live()` / `WifiRepository.setTxPowerLive()` valida `IFF_UP`, executa `PercentageCtrl=1`, `PowerDropCtrl=<pct>` e `TxPower=<pct>`, e lê o `Power Drop: X [dbm]` real via `TxPowerInfo=0` + `dmesg` (ex.: `50% → 3 dBm`, `100% → 0 dBm`), exibindo a atenuação efetiva na UI (endpoint `POST /api/wifi/txpower-live` + slider/chips na aba Wi-Fi do Android e Web).
- **Persistência de perfil volátil + modal de confirmação pós-reboot (Web + Android):**
  - Configurações mantidas apenas em RAM (Wi-Fi 160 MHz + canal, Live TxP 5G/2.4G, Cooler manual/curva, CPU Governor, HWNAT, LEDs Ethernet/Master, Privacidade/daemons pausados e 4G MIMO 2×2) são salvas automaticamente sem reaplicação silenciosa indesejada.
  - Ao detectar reinicialização do NX620v (queda de `uptime` ou deslocamento do epoch de boot > 90 s), exibe um modal listando cada item salvo com checkboxes pré-marcados (**Aplicar selecionadas** / **Ignorar**).
  - Novos endpoints `GET /api/boot-profile/status`, `POST /api/boot-profile/apply`, `POST /api/boot-profile/dismiss` e detector `BootProfileDetector` no Android.
- **Autocompletar completo na aba Engenharia do Android (`CommandCatalogs.kt`, `EngineeringScreen.kt`):**
  - Catálogos portados da versão Web com busca em tempo real sem acentos nas abas **AT** (incluindo novas flags `AT+ESBP`), **SSH** (`iwpriv` + `PowerDropCtrl`/`TxPowerInfo`, `mobile_cli`, `ubus`, `hwnat`, `sysfs`/SoC), **Logs** (presets de regex) e **TR-181** (OIDs), com diálogo de confirmação para comandos críticos e blacklist ampliada contra comandos que travam a fila AT (`mpr_ctrl`, `ue_cap_query`, `drdi_combine_idx`, `AT+EGMC=0,"EndcMaxPwr"`).
- **Seletor completo de servidores Ookla no Speedtest do Android (`SpeedtestRepository.kt`, `SpeedtestScreen.kt`):**
  - Combina servidores próximos ao vivo (`--servers --format=json`) com o catálogo global CSV (`speedtest-servers.csv`, ~15,4 mil servidores em cache local com TTL de 7 dias), busca instantânea por ID exato (ex.: `30306`), operadora, cidade ou país, **Automático** fixo em 1º lugar e persistência do último servidor selecionado.
- **Atualização rápida in-app OTA (Android) + indicador de release (Web) + otimizações de runtime Android:**
  - **Android (`update/AppUpdater.kt`, `DexMetadata.kt`, `UpdateInstallReceiver.kt`, `UpdateUi.kt`):** consulta GitHub Releases (`londresarthur/nx620v-suite/releases/latest`), baixa APK com progresso, valida tamanho + SHA-256 + certificado de assinatura, empacota `base.dm` (ART baseline profile) a partir de `assets/dexopt/baseline.prof{,m}` e pré-carrega `PackageInstaller.Session` (`USER_ACTION_NOT_REQUIRED` no Android 12+), com banner no topo, diálogo de novidades e seção **Versão e Atualizações** (com toggle de download automático) em Configurações.
  - **Otimizações Android (`build.gradle.kts`, `proguard-rules.pro`, `baseline-prof.txt`, `themes.xml`):** versão `1.2.0` (`10200`) + `BuildConfig.GIT_COMMIT`, `androidx.core:core-splashscreen:1.2.0`, `androidx.profileinstaller:1.4.1` + `baseline-prof.txt`, `abiFilters` (`arm64-v8a`, `armeabi-v7a`), `localeFilters` (`pt`, `en`) e remoção de `Log.v/d/i` em release via R8.
  - **Web (`app.py`, `AppContext.tsx`, `AppShell.tsx`):** `SUITE_VERSION = "1.2.0"`, endpoint `GET /api/app/update-check` (cache de 6 h) e badge discreto na barra superior quando há nova release disponível.
- **Testes automatizados (`web/tests/test_v120_backend.py`, `android/.../V120FeaturesTest.kt`):** cobertura unitária para salvaguarda `PUSCH LBRM=0`, blacklist AT, parser `Power Drop`, detecção pós-reboot, busca de catálogos, parser/ranking de servidores CSV, semver OTA e empacotamento `base.dm`.

---

## 2026-12-26 — Speedtest avançado (LAN autodetectada, persistência de servidor, histórico expansível com gráficos) e Rank Index / Modulação estilo Efira/NSG

### Adicionado & Melhorado (`web/backend/modem_service.py`, `speedtest_service.py`, `db.py`, `app.py`, `web/frontend/`)
- **Rank Index (% tempo em R1–R4) e Mudança de Modulação estilo Efira/NSG no Dashboard e no Speedtest WAN:**
  - `modem_service.parse_edmfapp_ca()` agora decodifica integralmente as colunas de modulação e MCS do `AT+EDMFAPP=6,4` (validadas contra a tabela 256QAM da 3GPP TS 38.214): `ri` (DL Rank 1–4), `ul_ri`, `dl_mod`/`dl_mod_name`, `ul_mod`/`ul_mod_name` (`BPSK → QPSK → 16QAM → 64QAM → 256QAM`), `dl_mcs`, `ul_mcs`, `dl_prb` e `cqi`.
  - **Dashboard (`OverviewPage.tsx`, `AppContext.tsx`, `RfModulationWidgets.tsx`):** novo card **Rank Index & Modulação (Efira/NSG)** com barras percentuais acumuladas de tempo em **R1 (1×1), R2 (2×2), R3 (3×3), R4 (4×4)**, chips de distribuição percentual de modulação DL/UL, gráfico em degrau de mudança de modulação + Rank Index ao vivo (com tooltip de MCS) e 3ª opção `RI / Mod.` no gráfico de telemetria ao vivo. Cadência AT ajustada para `5 s` na aba Visão Geral.
  - **Sampler RF/Térmico de 1 s durante Speedtest WAN (`speedtest_service.py`):** coleta `AT+EDMFAPP=6,4`, `AT+EDMFAPP=6,10` e `/sys/class/thermal/thermal_zone*` em paralelo ao teste Ookla, emitindo eventos SSE `rf_sample` ao vivo e gravando `rf_timeline`, `rank_distribution`, `dl_mod_distribution`, `ul_mod_distribution` e `thermal_profile` (SoC/PA início → pico → fim) no SQLite.
- **Autodetecção da interface LAN no Speedtest (`speedtest_service.py`, `app.py`, `SpeedtestPage.tsx`):**
  - Removido o seletor manual de interface (`rai0`/`ra0`) do bloco LAN; `detect_lan_client_interface()` cruza IP local + `/proc/net/arp` + `brctl showmacs br0` + `brctl show` para identificar automaticamente se o cliente está em **Wi-Fi 5 GHz (`rai0`)**, **Wi-Fi 2.4 GHz (`ra0`)** ou **Ethernet (`eth0`/`eth1`)**, exibindo chip informativo e pulando `iwpriv` quando Ethernet.
- **Persistência do último servidor Ookla + "Automático" sempre em 1º (`db.py`, `app.py`, `SpeedtestPage.tsx`):**
  - Nova configuração `speedtest_last_server_json` em SQLite e endpoint `POST /api/speedtest/server-pref`: o último servidor escolhido fica salvo e pré-selecionado automaticamente nos testes seguintes até o usuário trocar ou selecionar **Automático (melhor servidor próximo)** (sempre fixado como 1º item da lista).
- **Histórico expansível com gráficos completos (`SpeedtestPage.tsx`):**
  - Cada linha da tabela de histórico agora possui dropdown expansível exibindo curva de throughput DL/UL, gráfico de perfil térmico + RF (SoC °C, PA/Wi-Fi °C, SINR, RSRP), barras de % Rank Index R1–R4, chips de modulação DL/UL, gráfico de mudança de modulação & Rank (WAN) e métricas Wi-Fi PER / B/MPDU / `stainfo` (LAN).
- **Corte preciso de duração e eliminação de cauda morta no Speedtest LAN (`speedtest_service.py`):**
  - Corrigido o bug em `_dl_worker()` / `_ul_worker()` / `run_tcp_burst()` em que um fluxo TCP com FIN atrasado fazia o teste LAN continuar até `secs + 6 s` com `0,0 Mbps` na cauda (diluindo ex.: `1.210 Mbps` em `8 s` para `710,3 Mbps` em `14,01 s`), além de `time.sleep(0.25)` e `on_midpoint()` síncrono esticarem o `elapsed` em `250–500 ms`.
  - Agora todos os workers compartilham o mesmo `burst_deadline = t0 + secs`, `_dl_worker` solicita `DL (secs + 1)` ao `nx_speedd` e corta exatamente em `t0 + secs` com timeout de `150 ms`, `on_midpoint()` (`stainfo`) roda em thread paralela sem travar a curva, e o `elapsed` final usa o término real dos workers (`8,00 s` exatos no DL em validação ao vivo).

---

## 2026-12-26 — Refinamento `E1` do Wi-Fi 160 MHz (apenas `0x197=0x00`, preservação dos trims eFuse de fábrica e `TxBurst=0`)

### Melhorado (`web/backend/wifi_service.py`, `cli/nx620v_suite.py`, `web/frontend/src/pages/WifiPage.tsx`, `docs/`)
- **Preservação integral dos trims individuais de eFuse (`0x52` intocado + `DisableCalFree=0`):** revalidação fatorial 2×2 fora da saturação na posição desfavorável `P07` comprovou que `e2p[0x197]=0x00` (`eTSSI` OFF) é o único fator decisivo de determinismo em 160 MHz (**5/5 boots independentes limpos** vs **1/4** com `eTSSI=0x15` fechado), enquanto `0x52=0x96 + DisableCalFree=1` não acrescentava ganho (`2S-M10` `3,10%` vs `2,81%`). O patch em RAM agora altera **somente 1 byte da EEPROM (`0x197=0x00`)**, preservando a calibração individual de fábrica de cada unidade NX620v.
- **`TxBurst=0` como padrão em 160 MHz:** na mesma revalidação na `P07`, `TxBurst=1` dobrou o PER de `2S-M10` (`2,45–3,10% → 5,97%` com `eTSSI=0` e `7,05% → 17,98%` com `eTSSI=0x15`) e ativava rajadas TXOP de `3,1–4,1 ms` em `AC_BE`. Manter `TxBurst=0` reduz o PER pela metade e melhora a coexistência co-canal com APs vizinhos, mantendo `HT_MpduDensity=0`, `MuOfdmaDlEnable=0` e `MuMimoDlEnable=0`.
- **Detecção de estado, Guard 160M e pistas do Diagnóstico v2 atualizados:** `parse_base2_status()` não exige mais `e2p 0x52=0x96`, o fast-check passivo do `check_and_enforce_160mhz()` verifica `HT_MpduDensity=0` em vez de `DisableCalFree=1`, e `build_wifi_diag_hints()` (Web + CLI) passa a recomendar `DisableCalFree=0` e `TxBurst=0`.
- **Documentação pública atualizada:** registrados em `docs/how-to/wifi-160mhz-mt7915.md`, `docs/explanation/arquitetura-e-engenharia-reversa.md` e `README.md` a escada proporcional medida `20 → 40 → 80 → 160 MHz` na `P07` (`2S-M9 0,07–0,12%`, `2S-M10 2,45–3,10%`, `AUTO 1.054–1.096 Mbps` / `0,44–0,80%` PER) e a prova de determinismo 5/5.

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
