Suíte 100% embarcada em Go no TP-Link NX620v — controle completo de 5G/4G, 464XLAT/CLAT nativo, Beamforming 5G NR, Telefone (VoLTE/VoWiFi), Wi-Fi 6 160 MHz (E0), Suspensão Profunda S3 & Eco Conectado, Diagnóstico Rápido, WireGuard VPN (Servidor, Cliente multi-perfil e Cloudflare WARP), DDNS dinâmico, bot do Telegram, cooler, eSIM, Speedtest, Mapa Anatel, Starlink D2D, telemetria de hardware e Boot Automático.

## Novidades da v2.3.1

- **Correção crítica da ventoinha na suspensão S3:** desliga fisicamente o cooler (`gear 0` / 0 RPM) e pausa `thermal_engine` + curva do painel antes de entrar em S3 em qualquer modo (`factory`, `curve`, `manual` ou `boost`), restaurando automaticamente ao acordar.
- **Isolamento de subsistemas durante o sono:** pausa a guarda Wi-Fi 160 MHz durante `Eco Conectado` e `S3`, congela coletas do loop de telemetria durante a transição S3, pausa/retoma `diag-stream` (`emdlogger1`) automaticamente, apaga/restaura o LED `PHN` e reconcilia o `464XLAT/CLAT` ao voltar o PDN (com checagem dual-stack IPv4/IPv6).
- **Polimento Web & Android:** corrige flash inicial do badge WPS enquanto o card carrega na Web e atualiza as descrições dos níveis S3.

## Instalação rápida

- **PC (Windows / macOS / Linux):** baixe `NX620v-Suite-*` abaixo e execute conectado à rede do NX620v.
- **Android:** baixe `nx620v-suite-v2.3.1-release.apk` e toque em **Acordar pela LAN**.
- **Uso diário:** acesse `http://192.168.1.1:8620` no navegador *(com Boot Automático ativo, os apps deixam de ser necessários após a 1ª instalação)*.

> **Aviso:** software experimental, uso por sua conta e risco (GNU GPL-3.0). Não exponha a porta `8620` à internet. Base derivada de [`diogosilvan/nx620v-suite`](https://github.com/diogosilvan/nx620v-suite).
