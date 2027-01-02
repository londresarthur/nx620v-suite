Suíte 100% embarcada em Go no TP-Link NX620v — controle completo de 5G/4G, 464XLAT/CLAT nativo, Beamforming 5G NR, Telefone (VoLTE/VoWiFi), Wi-Fi 6 160 MHz (E0), Suspensão Profunda S3 & Eco Conectado, Diagnóstico Rápido, WireGuard VPN (Servidor, Cliente multi-perfil e Cloudflare WARP), DDNS dinâmico, bot do Telegram, cooler, eSIM, Speedtest, Mapa Anatel, Starlink D2D, telemetria de hardware e Boot Automático.

## Novidades da v2.3.2

- **Suspensão S3 universal (5G SA, 5G NSA, 4G e 3G):** corrige despertares instantâneos no Nível 3 (`S3 Máximo` via API oficial `mobile_cli set_mode 1/0` sem disparar `RG500L CFUN 01 !`), elimina a demora/travamento do PDN ao acordar com desconexão limpa antes do Wi-Fi (`clat.PrepareForSleep` + `set_data_switch 0`), adiciona loop de guarda contra despertares espúrios e recuperação paralela de modem + Wi-Fi (validado ao vivo em 5G SA, 5G NSA, 4G Only e 3G Only).
- **Diagnóstico de suspensão com relatório `.md` sanitizado (Web & Android):** botão **Diagnóstico** em **Hardware → Suspensão & Economia** testa os níveis via Timer RTC sem interferir no S3 e gera um relatório `.md` limpo (sem IPs/MACs/CellIDs/IMEI/tokens) pronto para baixar ou copiar.
- **Contraste da badge UL CA corrigido (Web & Android):** badge **UL CA** ativa agora usa o par tonal Material 3 de alto contraste nos temas claro e escuro, com `contrastText` explícito para todas as cores semânticas.

## Instalação rápida

- **PC (Windows / macOS / Linux):** baixe `NX620v-Suite-*` abaixo e execute conectado à rede do NX620v.
- **Android:** baixe `nx620v-suite-v2.3.2-release.apk` e toque em **Acordar pela LAN**.
- **Uso diário:** acesse `http://192.168.1.1:8620` no navegador *(com Boot Automático ativo, os apps deixam de ser necessários após a 1ª instalação)*.

> **Aviso:** software experimental, uso por sua conta e risco (GNU GPL-3.0). Não exponha a porta `8620` à internet. Base derivada de [`diogosilvan/nx620v-suite`](https://github.com/diogosilvan/nx620v-suite).
