# `nx_speedd` — Servidor LAN Speedtest ARM64 (100% RAM)

Daemon C estático (~50 KB, sem dependências externas) executado temporariamente em `/var/tmp/nx_speedd` no TP-Link NX620v (MediaTek MT6890 / ARMv8 `aarch64`) para medir o throughput máximo real do enlace Wi-Fi (PC ↔ Roteador) sem interferência do 5G ou da internet.

## Segurança
- Vincula-se **exclusivamente ao IP da LAN** do roteador (`bind_ip`, ex. `192.168.1.1`) — nunca fica exposto na WAN.
- Encerra automaticamente após o término do teste e possui `idle_timeout` interno (padrão `120–180 s`) para nunca permanecer rodando órfão na RAM.
- Nenhum dado é gravado na flash: o binário reside apenas em `/var/tmp` (RAM) durante a sessão.

## Recompilação reproduzível

```powershell
uvx --from ziglang python-zig cc -target aarch64-linux-musl -O2 -s -static `
  -o web/backend/bin/nx_speedd tools/nx_speedd/nx_speedd.c -lpthread
```

Ou com Zig instalado no sistema:

```sh
zig cc -target aarch64-linux-musl -O2 -s -static \
  -o web/backend/bin/nx_speedd tools/nx_speedd/nx_speedd.c -lpthread
```
