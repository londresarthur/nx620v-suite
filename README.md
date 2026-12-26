# nx620v-suite

Ferramentas em Python e interface web local para controle de rádio, telemetria, Wi-Fi 6, refrigeração e acesso root no roteador **TP-Link NX620v** (plataforma MediaTek MT6890/T750 + módulo Quectel RG500L-EU + dois rádios MediaTek MT7915).

O firmware original (BBA 3.0) esconde ou limita boa parte do que o hardware entrega: o cell lock 4G pela interface web exige PCI obrigatório, o Wi-Fi 5 GHz fica travado em 80 MHz apesar do MT7915 suportar 160 MHz, a ventoinha interna só dispara em temperaturas altas e o baseband não expõe telemetria fina de cadeias RX, CA, AMBR ou eventos `ubus`. Este projeto junta o que foi levantado na bancada em duas frentes: uma **CLI sem dependências externas** (`cli/`) e um **painel web local** (`web/`) com terminal root embutido.

## O que funciona hoje

- **Lock 4G por EARFCN sem PCI**: trava a portadora direto no baseband via `AT+EMMCHLCK=1,7,0,<EARFCN>,,3`, contornando a validação da Web UI (`DEV2_LTE_4G_CELL_LOCK`). Também suporta lock 3G por UARFCN, 5G SA via TR-181 e máscaras de banda `AT+EPBSEH`.
- **Starlink Direct-to-Cell (EARFCN 3425 / PLMN 72435)**: fluxo pensado para passagens curtas de satélite — pausa o `mobiledog`, ajusta o Initial Attach APN para IPv4-only, monitora `ubus` (`ril.unsol.nw.data`) para acionar `modem_pdn start` imediatamente no registro e registra cada passagem em SQLite.
- **Wi-Fi 6 (dois MT7915 dedicados)**: leitura via `DEV2_WIFI_RADIO` e gravação persistente via `DEV2_ADT_WIFI_COMMON` (SSID, senha, segurança, canal, largura, potência, país), ajustes ao vivo via `iwpriv set` (OFDMA, beamforming, TWT, BSS color, país), scanner de espectro (`get_site_survey`), **ativação de 160 MHz em 5 GHz 100% em RAM com DFS legal (padrão Canal 36 / `cen50`)** usando o novo **destravamento `E0`** (1 único ciclo de CAC DFS legal ~65 s + ~6,7 s de injeção de LUT DPD Identidade e Flatness Unitária sintéticas via módulo `.ko` em RAM com guarda composta de 6 palavras DLM + build N9 + SHA-256 do `mt_wifi.ko`, **zero escrita na flash**, fallback automático para primer `T4`, entregando **`~1,35–1,47 Gbps`** em LAN com `0,11–0,57% PER` em `2S-MCS10/11`), **watchdog pós-reboot** (`Guard 160M`), **Speedtest LAN integrado (`PC ↔ NX620v`)** em RAM (`nx_speedd` v3.2 ARM64 `sendfile`/GSO + cliente TCP 8 fluxos) e **exportação de diagnóstico Wi-Fi v2 em 1 clique** (`.json` sanitizado com timeline de MCS, CPU por núcleo, registradores HW e RSSI dos dois lados).
- **Controle da ventoinha (cooler)**: controle manual nas 4 marchas reais (`/lib/fan_speed` / `/proc/tp_led`), curva térmica automática com histerese baseada no pico dos 24 sensores (SoC, modems 4G/5G, PAs, Wi-Fi 2.4/5G), override térmico de emergência (≥ 92 °C) e retorno automático ao `thermal_engine` de fábrica no shutdown.
- **Privacidade e bloqueio de atualizações automáticas**: desativa em um clique TR-069/CWMP (`DEV2_MANAGEMENT_SERVER`), checagem e upgrade forçado (`FW_CHECK`, `FW_AUTO_UPGRADE`, `FW_FORCE_UPGRADE`), `DEV2_BULKDATA` e pausa (`SIGSTOP`) os daemons `cwmp`, `obuspa`, `cloud-brd`, `cloud_client`, `cloud_https` e `qoeStatisticsHandler` — salvando snapshot local para reverter tudo com um botão ao lado.
- **Acesso root e menu completo de engenharia**: terminal root embutido (`xterm.js` + Paramiko, BusyBox `ash` sem PTY), governor de CPU (`500–2000 MHz`), switch Realtek RTL8367S, HWNAT offload, chaveamento de antena interna/externa (`/proc/tp_lte_ant_switch`), sessões PDN/RRC, captura `.pcap` (`tcpdump`), e **autocompletar exaustivo** cobrindo todos os 300+ comandos `AT+CLAC` + `ql_ril_service` + `atcid`, todos os 44 comandos `mipc_wan_cli`, todos os 74 comandos `mobile_cli`, `ubus`, `iwpriv`, `hwnat`, `ethtool`, `tc`, `iptables`, `nvram_test` e `shell` SoC/root (incluindo comandos destrutivos/NVRAM marcados com `[PERIGO]`).
- **Mapa Anatel Licenciamento**: sincronização local em SQLite das ERBs oficiais por UF ou Brasil inteiro (usando o dataset publicado pelo projeto `amorim/efira`), filtros por operadora/tecnologia/banda/Massive MIMO e estimativa da estação servidora.
- **Speedtest integrado (aba dedicada com 2 blocos + histórico SQLite)**:
  - **WAN — Modem Quectel (Ookla Speedtest CLI `aarch64` em `/data/nx620v/`)**: instala sob demanda (SHA-256 verificado + aceite explícito EULA/GDPR + `cacert.pem`, fora do Git) e roda direto dentro do NX620v preso à interface celular ativa (`ccmni*`), eliminando gargalos de Wi-Fi/PC, com streaming ao vivo, autocomplete de servidores próximos + catálogo CSV completo, link oficial `speedtest.net/result/...` e snapshot RF correlacionado.
  - **LAN — Wi-Fi (`nx_speedd` em RAM `PC ↔ NX620v`)**: rajada TCP multi-fluxo com curva ao vivo, seletor `5 GHz (rai0)` / `2.4 GHz (ra0)`, TX/RX PER, B/MPDU e MCS/RSSI.
  - **Boost automático**: trava CPU em **2,0 GHz (`performance`)** e ventoinha em **TURBO (100%)** durante qualquer teste WAN ou LAN, restaurando o estado anterior ao finalizar ou cancelar, com histórico persistente e exportação CSV/JSON.
- **Gestão de eSIM (eUICC removível)**: leitura de EID, memória livre e lista de perfis, troca de perfil ativo, edição de apelido e exclusão de perfis desativados direto via `AT+CCHO`/`AT+CGLA`, além de download de perfis (código de ativação ou QR) e envio de avisos à operadora via ponte local com o `lpac` (requer cartão eUICC removível na bandeja do SIM; detalhes em [`docs/explanation/gestao-esim-euicc.md`](docs/explanation/gestao-esim-euicc.md)).

> **Aviso importante sobre Wi-Fi 160 MHz e posicionamento físico do modem (em desenvolvimento):**
> O modo **160 MHz (2×2)** no NX620v já atinge `~1,35–1,47 Gbps` (`< 1% PER` em `2S-MCS10/11`) no **Canal 36 (`cen50`)**, mas **essa frente ainda precisa ser trabalhada e refinada**:
> - **Distância mínima:** evite deixar o notebook/cliente colado ao roteador (`< 80 cm`, RSSI do cliente `> -25 dBm`), pois a saturação do receptor derruba `1024-QAM (MCS10/11)`.
> - **Orientação física:** em 160 MHz 2×2 (dois sintetizadores de 80 MHz sobre 2 pares de antenas), a orientação física do modem e o ângulo da tampa/antena do cliente alteram diretamente o condicionamento do canal MIMO e podem fazer o PER de `MCS10/11` variar de `< 0,5%` a `> 80%` no mesmo RSSI. Se notar instabilidade, gire o roteador ou afaste para `~1–2 m`, ou mantenha `80 MHz (4×4)`.
> - **O que ainda falta trabalhar:** revalidação fora da saturação (`RSSI <= -35 dBm`, incluindo `eTSSI`/TPC regulatório), grade multi-posição/multi-cliente (chipsets além de Intel AX210) e investigação do comportamento pós-CAC no bloco alto (`CH 100 / cen114`). Veja detalhes comprovados em [`docs/how-to/wifi-160mhz-mt7915.md`](docs/how-to/wifi-160mhz-mt7915.md).

## Hardware de referência

- **Roteador**: TP-Link NX620v v1.0 (firmware de fábrica série `1.3.0`)
- **SoC / Linux**: MediaTek MT6890 (T750), ARMv8 4-core até 2.0 GHz, kernel `4.19.205 aarch64`, 642 MB RAM
- **Modem**: Quectel RG500L-EU (baseband MTK T750)
- **Wi-Fi**: 2× MediaTek MT7915 dedicados em PCIe (`ra0` 2.4 GHz + `rai0` 5 GHz, `DBDC_MODE=0`)
- **Ethernet**: Switch Realtek RTL8367S + PHY 2.5G RTL8221

## Estrutura do repositório

```text
nx620v-suite/
├── cli/                # Suíte CLI Python (stdlib pura, sem dependências externas)
├── web/                # Backend FastAPI + frontend React/TypeScript/MUI M3 (bundle estático em web/static/)
├── docs/               # Documentação organizada em Diátaxis
├── iniciar-suite.bat   # Atalho Windows para subir o servidor e abrir o navegador
├── CHANGELOG.md        # Histórico detalhado de alterações por commit
├── .env.example        # Modelo de configuração local (credenciais nunca vão pro Git)
└── LICENSE             # GNU GPL-3.0
```

## Instalação rápida

### 1. Configurar credenciais locais

Copie `.env.example` para `.env` na raiz do repositório e preencha o IP e a senha de administrador (`/superadmin` / SSH) do seu roteador:

```powershell
Copy-Item .env.example .env
```

```env
NX620V_HOST=192.168.1.1
NX620V_ADMIN_PASS=sua_senha_admin
NX620V_PORT=8620
NX620V_BIND=127.0.0.1
NX620V_UI_PIN=
NX620V_SSH_STRICT_HOST_KEY=0
```

Nenhuma senha fica gravada no código-fonte. O arquivo `.env` e a pasta `web/data/` (SQLite local e `known_hosts` opcional) estão no `.gitignore`. Por segurança, o servidor escuta apenas em `127.0.0.1` por padrão; para acessar pela LAN, defina `NX620V_BIND=0.0.0.0` **junto com** `NX620V_UI_PIN`. `NX620V_SSH_STRICT_HOST_KEY` fica em `0` por padrão porque o Dropbear do NX620v gera uma chave RSA efêmera em RAM a cada reboot ou reinício do serviço SSH (defina `1` se quiser pinagem TOFU estrita).

### 2. Subir a interface Web NOC

```powershell
uv venv .venv --python 3.12
uv pip install --python .\.venv\Scripts\python.exe -r web\requirements.txt
.\.venv\Scripts\python.exe web\run.py
```

Ou no Windows execute diretamente `iniciar-suite.bat`. Abra `http://127.0.0.1:8620` no navegador. A interface compilada em `web/static/` funciona 100% offline (apenas o mapa Leaflet baixa tiles do OpenStreetMap e o sync Anatel baixa o catálogo sob demanda). Para desenvolver o frontend (`web/frontend/`), execute `npm install && npm run build`.

### 3. Usar a CLI direto no terminal

A CLI usa apenas a biblioteca padrão do Python 3.10+:

```powershell
python cli/nx620v_suite.py status
python cli/nx620v_suite.py lock-earfcn 3425
python cli/nx620v_suite.py unlock --rat 5g
python cli/nx620v_suite.py wifi-160 --channel 36
python cli/nx620v_suite.py wifi-160 --status
python cli/nx620v_suite.py wifi-speedtest --secs 5
python cli/nx620v_suite.py wan-speedtest --install --accept-license
python cli/nx620v_suite.py wan-speedtest --accept-license
python cli/nx620v_suite.py wifi-diag --lan-speedtest
```

## Documentação

A documentação completa fica em [`docs/`](docs/index.md), dividida no modelo **Diátaxis**:

- **Tutoriais**: [Primeiros passos](docs/tutorials/primeiros-passos.md)
- **Guias práticos (How-to)**:
  - [Travar EARFCN 4G sem PCI](docs/how-to/earfcn-lock-sem-pci.md)
  - [Configurar Starlink D2D com Turbo Attach](docs/how-to/starlink-d2d-turbo-attach.md)
  - [Ativar 160 MHz no Wi-Fi 5 GHz (MT7915)](docs/how-to/wifi-160mhz-mt7915.md)
  - [Controlar a ventoinha e criar curva térmica](docs/how-to/controle-ventoinha.md)
  - [Desativar telemetria externa e atualizações automáticas](docs/how-to/desativar-telemetria-e-updates.md)
  - [Acesso root via SSH e terminal web](docs/how-to/acesso-root-ssh-terminal.md)
- **Referência**:
  - [Catálogo de suítes e comandos embarcados](docs/reference/suites-e-comandos.md)
  - [Endpoints HTTP e WebSocket da Web NOC](docs/reference/api-http-endpoints.md)
  - [Mapa de hardware, `/proc`, `/sys`, sensores e MTD](docs/reference/hardware-proc-sysfs.md)
- **Explicação técnica**:
  - [Arquitetura do NX620v e descobertas de engenharia reversa](docs/explanation/arquitetura-e-engenharia-reversa.md)
  - [Protocolo TR-181 (`/cgi_gdpr?9`) e caminho até o baseband](docs/explanation/protocolo-tr181-e-baseband.md)
  - [Gestão de eSIM (eUICC) no NX620v](docs/explanation/gestao-esim-euicc.md)
- **Histórico**: [CHANGELOG.md](CHANGELOG.md)

## Aviso legal e isenção de responsabilidade

Este projeto é distribuído para fins de estudo, pesquisa técnica e uso em bancada sob responsabilidade integral de quem o executa. Por expor comandos de baixo nível — incluindo escrita em NVRAM (`AT+EMMCHLCK`, `AT+EPBSEH`, `AT+ESBP`, `AT+ECFGSET`, `nvram_test`), acesso root direto (`devmem`, controle manual de ventoinha/CPU), bypass de 160 MHz em faixas DFS e modos de diagnóstico RF (`AT+ERFTX`, `ATE`) — o uso incorreto pode causar **dano físico permanente ao hardware (como queima do PA sem carga de 50 Ohm ou sobreaquecimento), *brick* irreversível, perda de garantia, interferência prejudicial em terceiros ou infrações regulatórias** perante a Anatel ou autoridades equivalentes.

O software é fornecido **"no estado em que se encontra" (AS IS)**, sem garantias de qualquer natureza. O autor não se responsabiliza por danos ao equipamento, efeitos de exposição a radiofrequência, interferências, multas, fiscalizações ou quaisquer consequências diretas ou indiretas decorrentes do uso desta ferramenta. Não há vínculo com TP-Link, MediaTek, Quectel, Realtek, Anatel, SpaceX/Starlink ou operadoras.

Leia o termo completo em **[DISCLAIMER.md](DISCLAIMER.md)** antes de utilizar o projeto.

> **Lembrete técnico crítico**: nunca leia `/proc/rtl8367s/reset` pelo terminal root — um simples `cat` nesse nó reinicia o switch Ethernet e pode derrubar ou reiniciar o roteador.

## Licença

Distribuído sob licença **GNU GPL-3.0**. Veja [LICENSE](LICENSE).
