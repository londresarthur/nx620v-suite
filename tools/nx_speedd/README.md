# `nx_speedd` — Servidor LAN Speedtest ARM64 (100% RAM)

Daemon C estático (~50 KB, sem dependências externas) executado temporariamente em `/var/tmp/nx_speedd` no TP-Link NX620v (MediaTek MT6890 / ARMv8 `aarch64`) para medir o throughput máximo real do enlace Wi-Fi (PC ↔ Roteador) sem interferência do 5G ou da internet.

## Segurança
- Vincula-se **exclusivamente ao IP da LAN** do roteador (`bind_ip`, ex. `192.168.1.1`) — nunca fica exposto na WAN.
- Encerra automaticamente após o término do teste e possui `idle_timeout` interno (padrão `120–180 s`) para nunca permanecer rodando órfão na RAM.
- Nenhum dado é gravado na flash: o binário reside apenas em `/var/tmp` (RAM) durante a sessão.

## Protocolos suportados (`nx_speedd` + `nx_speedc`)
- **TCP bruto multi-stream:** `DL <secs>` (1..60 s) e `UL` (com descarte de janela de warm-up no cliente `nx_speedc.exe --warmup 2 --secs 10`).
- **UDP taxa fixa (*paced*):** `UDP_DL <secs> <target_mbps> <pkt_bytes> <udp_port>` — envia datagramas UDP com ritmo controlado exclusivamente para o IP do peer TCP conectado na LAN, medindo taxa útil e perda sem interferência do controle de congestionamento TCP.
- **HTTP/1.1:** `/ping`, `/dl?mb=<N>`, `/ul`.

## Recompilação reproduzível

```powershell
# Servidor ARM64 (estático, musl)
uvx --from ziglang python-zig cc -target aarch64-linux-musl -O2 -s -static -Wall -Werror `
  -o web/backend/bin/nx_speedd tools/nx_speedd/nx_speedd.c -lpthread

# Cliente Windows x64 (TCP + UDP + warm-up + bind de interface)
uvx --from ziglang python-zig cc -target x86_64-windows-gnu -O2 -s -Wall -Werror `
  -o tools/nx_speedd/nx_speedc.exe tools/nx_speedd/nx_speedc.c -lws2_32
```
