# Protocolo TR-181 (`/cgi_gdpr?9`) e pilha do baseband

O `nx620v-suite` combina dois canais complementares para conversar com o roteador: a **API HTTP criptografada** da TP-Link (para configurações persistentes TR-181 e habilitação do SSH) e o **SSH Dropbear** (para acesso direto ao baseband, `ubus`, `iwpriv` e `/proc`).

## 1. Fluxo de controle no roteador

```mermaid
flowchart TD
    SUITE["nx620v-suite (Web NOC / CLI)"]
    HTTP["HTTP /cgi_gdpr?9 (AES-128-CBC + RSA-512)"]
    SSH["SSH Dropbear :22 (UID 0 / BusyBox ash)"]

    SUITE --> HTTP
    SUITE --> SSH

    HTTP --> HTTPD["httpd / cos (TR-181 persistente)"]
    SSH --> MIPC["mipc_wan_cli (baseband direto)"]
    SSH --> MCLI["mobile_cli (daemon mobile)"]
    SSH --> UBUS["ubus (RPC + eventos live)"]
    SSH --> DRV["Kernel: mt_wifi (iwpriv), /proc, /sys"]

    HTTPD --> MOBILE["mobile daemon"]
    MCLI --> MOBILE
    MOBILE --> RIL["ql_ril_service / atcid"]
    UBUS --> RIL
    UBUS --> PDN["modem_pdn / ql_netd"]
    MIPC --> BB["Baseband MediaTek T750"]
    RIL --> BB
```

## 2. Como funciona a API `/cgi_gdpr?9` (TP-Link BBA 3.0)

Toda chamada HTTP à interface web do NX620v precisa obedecer a quatro detalhes:

1. **Header `Referer` obrigatório**: requisições sem `Referer: http://<host>/` (ou `/superadmin`) recebem HTTP `406 Not Acceptable`.
2. **Chaves RSA dinâmicas**: antes do login, o cliente busca o módulo `nn` e o expoente `ee` (RSA-512) mais o número de sequência `seq` via `POST /cgi/getParm`.
3. **Criptografia de carga (`AES-128-CBC` + `PKCS#7`)**: cada corpo JSON é cifrado em AES-128-CBC usando chave e IV de 16 bytes gerados pelo cliente (em base64 no campo `data=`).
4. **Assinatura RSA sem padding (`flag=0`)**: o campo `sign=` leva uma string assinada em RSA-512 modular direto (sem PKCS#1 v1.5) contendo `key=...&iv=...&h=<md5(user+pass)>&s=<seq+len>` no login e `h=<md5>&s=<seq+len>` nas requisições autenticadas seguintes.

O arquivo `web/backend/tplink_api.py` (e sua cópia em `cli/tplink_api.py`) implementa todo esse handshake em Python puro, sem depender de OpenSSL externo.

### Operações TR-181 suportadas

Uma vez autenticado com o `Cookie` de sessão e o `TokenID` retornado pelo login, os objetos do Data Model (597 OIDs `DEV2_*`) aceitam operações como:

- `go` (*get object*): lê uma instância específica (ex.: `DEV2_LTE_WAN_CFG` com `stack: "1,0,0,0,0,0"`).
- `gl` (*get list*): lista todas as instâncias de uma tabela (ex.: `DEV2_WIFI_RADIO`, `DEV2_WIFI_ASSOC_DEV`).
- `so` (*set object*): grava alterações persistentes em flash/configuração.

### Sessão única no `httpd` e política zero-polling HTTP

O `/bin/httpd` da TP-Link permite **apenas uma sessão HTTP ativa por vez** (e bloqueia `/superadmin` enquanto `/` estiver logado). Para que a página oficial `http://192.168.1.1` continue utilizável normalmente enquanto a suíte está rodando:

- **Telemetria contínua 100% SSH:** uptime (`/proc/uptime`), Wi-Fi (`mt7915.dbdc.b0/b1.dat` + `iwconfig`), tráfego (`/proc/net/dev`) e Carrier Aggregation (`AT+EDMFAPP=6,4` + `AT+EDMFAPP=6,10` + `AT+ECELL` via `/usr/sbin/mobile_cli send_at_cmd`) nunca abrem sessão HTTP.
- **Sessão efêmera sob demanda (`with api.session():`):** ações que realmente gravam ou consultam objetos TR-181 (como salvar SSID/Wi-Fi, 5G Cell Lock, privacidade ou habilitar SSH pós-reboot) fazem login, executam o lote e chamam `/cgi/logout` imediatamente ao terminar.

## 3. Por que usamos SSH persistente + Paramiko

- **Telemetria contínua (`PersistentSSHBridge`)**: abrir uma conexão SSH nova a cada comando AT adicionaria centenas de milissegundos por consulta. A ponte mantém uma única sessão shell aberta e agrupa todos os comandos de cada ciclo de telemetria em um único bloco delimitado por marcadores (`__B_*__`), coletando RF, 24 sensores térmicos, CPU/RAM, portas e Wi-Fi em uma única ida e volta.
- **Eventos push (`UbusListenerThread`)**: mantém um stream dedicado com `exec ubus listen ril.unsol.*` para reagir em menos de 200 ms a mudanças de registro de dados ou sinal, encerrando apenas o próprio processo SSH ao reconectar (sem usar `killall ubus`, o que interferiria em chamadas `modem_pdn` do firmware).
- **Terminal interativo (`ParamikoRootShell`)**: o Dropbear do NX620v rejeita `ssh host "cmd"` (canal `exec`) e aciona um wrapper de login/rate-limit quando recebe `pty-req`. Abrir `transport.open_session()` seguido de `invoke_shell()` **sem** `get_pty()` cai direto no BusyBox `ash` com `UID 0`, e o serviço em Python acopla essa sessão ao `xterm.js` no navegador com eco local, histórico, `Ctrl+C`/`Ctrl+L` e normalização CRLF.
