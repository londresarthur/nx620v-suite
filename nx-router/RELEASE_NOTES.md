Suíte 100% embarcada em Go no TP-Link NX620v — controle completo de 5G/4G, 464XLAT/CLAT nativo, Beamforming 5G NR, Telefone (VoLTE/VoWiFi), Wi-Fi 6 160 MHz (E0), Suspensão Profunda S3 & Eco Conectado, Diagnóstico Rápido, WireGuard VPN (Servidor, Cliente multi-perfil e Cloudflare WARP), DDNS dinâmico, bot do Telegram, cooler, eSIM, Speedtest, Mapa Anatel, Starlink D2D, telemetria de hardware e Boot Automático.

## Novidades da v2.3.0

- **Suspensão Profunda (S3) & Eco Conectado (Web, Android e Telegram):**
  - 3 níveis em dropdown com guia de ajuda e tempo esperado até o PDN voltar: **Eco Conectado** (PDN `0 s`, Wi-Fi/LEDs off, acorda via WPS, Telegram `/acordar`, SMS `ACORDAR`/`WAKE` ou timer), **S3 Rápido `CFUN=4`** (PDN `~16 s`, CPUs + Wi-Fi PCIe + Ethernet 2.5G + RF 4G/5G off, SIM mantido, acorda via botão físico **WPS** ou **Timer RTC**) e **S3 Máximo `CFUN=0`** (PDN `~19 s`, corta também energia do SIM).
  - Módulo `wps_wake.ko` carregado apenas em RAM (`/tmp`, zero alteração em partições de sistema), timer regressivo `DD : HH : MM` até 90 dias no RTC de hardware (`mt6330-rtc`), bloqueio de segurança caso outro firmware não suporte WPS Wake sem timer e auto-recuperação total em caso de reboot/crash.
- **Estimador Bayesiano de ERB Servidora — Fase 1 (Web & Android):**
  - Pontuação probabilística contínua (TA assimétrico Huber, direcionalidade 3GPP filtrada por banda, `path_loss_db` L1 real, assinatura CA/EN-DC sem penalidade para BW 4G defasada na Anatel e Massive MIMO via beamforming), exibindo probabilidades (`%`), selo de confiança (`Alta`/`Média`/`Empate`), chips explicativos e linhas secundárias no mapa em caso de empate.
- **Diagnóstico Rápido de Conectividade (Web, Android e Telegram):**
  - Verificação em 1 clique no topo da suíte cobrindo PDN, IPv4/IPv6, DNS, HTTP, WireGuard e CLAT com latências individuais e veredito consolidado.

## Instalação rápida

- **PC (Windows / macOS / Linux):** baixe `NX620v-Suite-*` abaixo e execute conectado à rede do NX620v.
- **Android:** baixe `nx620v-suite-v2.3.0-release.apk` e toque em **Acordar pela LAN**.
- **Uso diário:** acesse `http://192.168.1.1:8620` no navegador *(com Boot Automático ativo, os apps deixam de ser necessários após a 1ª instalação)*.

> **Aviso:** software experimental, uso por sua conta e risco (GNU GPL-3.0). Não exponha a porta `8620` à internet. Base derivada de [`diogosilvan/nx620v-suite`](https://github.com/diogosilvan/nx620v-suite).
