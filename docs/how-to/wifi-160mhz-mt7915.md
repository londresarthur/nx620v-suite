# Como ativar 160 MHz no Wi-Fi 5 GHz (MT7915) — Receita BASE 2 (PER < 1%)

No firmware original do NX620v, a página web e o modelo TR-181 (`DEV2_WIFI_RADIO`) só oferecem `20MHz`, `40MHz` e `80MHz` em 5 GHz porque o build foi compilado com `# INCLUDE_WIFI_160MHZ is not set` em `config.bba`.

Apesar disso, o hardware tem um chip **MediaTek MT7915E2** dedicado exclusivamente para `rai0` (5 GHz) com `DBDC_MODE=0` e amplificadores/LNAs externos (`5GePA` / `5GeLNA`), e o driver `mt_wifi.ko` compilado no kernel já inclui suporte completo a `VHT_BW_160`, `HE_BW_160` (Wi-Fi 6) e tabelas SKU `BW160` / `RU996X2`.

---

## Por que ativar 160 MHz "puro" derrubava a velocidade (causa raiz comprovada)

Em bancada (confirmado em múltiplas unidades do NX620v, com logs internos do firmware N9 via `iwpriv rai0 set fwlog=0:2` + `fw_dbg=15` e desmontagem de `mt_wifi.ko`), ativar apenas `VhtBw=2` após um boot frio faz o **downlink (TX do AP) despencar para 11–46 Mbps** (com 32–45% de PER e AutoRate travado em `1S-MCS0/1`, enquanto o uplink RX continua normal em 2401 Mbps).

O motivo físico está na combinação de **três fatores**:

1. **Pre-Cal de fábrica zerada + `Bypass load DPD !` no firmware N9:**
   A EEPROM 5 GHz de fábrica (`/var/run/misc/misc_ro/0x01A40000`, 32 KB) ativa `5GePA[1], 5GeLNA[1], TSSI[2]` (`0x196=0x3f`, `0x197=0x15`, `0x198=0x0d`), mas toda a região de Pre-Cal (`0x0e00..0x8000`) está **zerada** (`0x0062=0x00`). Ao entrar em `BW=3` (160 MHz com dois sintetizadores simultâneos `Sx[0]` + `Sx[1]`), o firmware N9 imprime `Bypass load DPD !` e encerra `halPhyCalSwChCal` em apenas **14 ms**, deixando a SRAM de calibração TX/DPD do MT7915 sem coeficientes válidos para 160 MHz.
   - *Por que apenas forçar `2×2` (`0x190=0x52`) na EEPROM não resolve:* remove o aviso `T/RX stream (4)` no driver, mas mantém `5GePA[1]` → o N9 continua imprimindo `Bypass load DPD !` em 14 ms e o link segue degradado (~53 Mbps, 21,7% PER).
2. **Oscilação do loop fechado `eTSSI` (`0x197=0x15`) em 160 MHz:**
   Com a SRAM calibrada, o link já salta para ~220 Mbps, mas ainda fica com **~4,0–4,7% de PER** no Canal 36 (e 7–17% no Canal 100) porque o sensor de potência externo em malha fechada (`TSSI[2]`) foi calibrado apenas para 20/40/80 MHz e fica oscilando o ganho digital entre rajadas `1024-QAM` nos dois sintetizadores. Passar para malha aberta (`0x197=0x00`) corta o PER em ~4×.
3. **Flag de calibração `0x052` sobrescrito pelo `CalFree` do eFuse:**
   O driver copia o bloco `CalFree` do eFuse interno do chip por cima da EEPROM em RAM (`0x052=0x92`) quando `DisableCalFree=0`. Desabilitar essa sobrescrita (`DisableCalFree=1`) e aplicar `0x052=0x96` (valor presente no template `/etc/e2p-5g` do próprio roteador) corta o PER restante pela metade e trava 5/5 rodadas em `2401/2401 Mbps`.

---

## A receita **BASE 2** (100% em RAM, zero escrita na flash, zero risco de brick)

Toda a operação roda em um `tmpfs` de 2 MB montado sobre `/var/run/misc/misc_ro`, deixando a partição UBI de fábrica (`ubi1:misc_ro`, montada em `ro`) **completamente intacta**. Qualquer reboot ou reversão restaura o roteador 100% ao estado original de fábrica.

1. **Primer de calibração `T4` pós-boot por bloco 160 MHz (`cen50` / `cen114`), 100% legal com DFS ativo (`DfsEnable=1, IEEE80211H=1`):**
   Monta `tmpfs` em `/var/run/misc/misc_ro`, zera temporariamente `0x196/0x197/0x198 = 0x00` (`5GePA=0`, `5GeLNA=0`, `TSSI=0`), sobe `rai0` em `BW=3` **com `IEEE80211H=1` e `DfsEnable=1`** (zero transmissão ilegal durante o CAC), aguarda o término do CAC silencioso de ~65 s (`ShowDfsRDMode=1` → `RDMode[0]=0`) e dispara o pulso `PhyChannel` **80 MHz → 160 MHz** no mesmo bloco DFS já liberado. Como `DfsSwitchCheck == 0` (`RDMode == 0`) e `5GePA == 0`, o N9 executa **~346 ms (80M) + ~513 ms (160M) de calibração real** na SRAM do MT7915. A suíte rastreia o primer **por bloco de 160 MHz** (`/tmp/nx620v_160_t4_primed_cen50` para CH 36–64 e `/tmp/nx620v_160_t4_primed_cen114` para CH 100–128): trocar de bloco dispara automaticamente o primer dedicado no novo bloco (comprovado em bancada: **+74 Mbps** e corte de quase 2× no TX PER ao calibrar diretamente o CH 100 após boot no CH 36).
2. **EEPROM calibrada em RAM + `DisableCalFree=1` (preservando 100% da potência base 22 dBm para alcance à distância):**
   Restaura a EEPROM original no `tmpfs` (religando `5GePA=0x3f` e `5GeLNA=0x0d` e **mantendo `4×4` `0x190=0x64` e base `0x34B..0x376=0x2c` = 22 dBm intacta**) e aplica apenas **2 bytes**:
   - `0x052 = 0x96` (junto com `DisableCalFree=1` em `/var/Wireless/RT2860AP/mt7915.dbdc.b1.dat`)
   - `0x197 = 0x00` (`eTSSI OFF` — malha aberta estável mesmo a 70–76 °C, sem deriva térmica do loop TSSI)
3. **Otimizações MAC comprovadas em ablação A/B/A (+150 Mbps) + anúncio 802.11 honesto (`2×2 / 2402 Mbps`):**
   - `HT_MpduDensity=0` (**+76 Mbps** — elimina delimitadores *dummy* obrigatórios entre MPDUs no A-MPDU)
   - `MuOfdmaDlEnable=0` e `MuMimoDlEnable=0` (**+66 Mbps** e elimina quedas de jitter de ~300 Mbps do agendador MU)
   - `TxBurst=1` (**+45 Mbps** — reduz *backoff* entre rajadas)
   - `VHT_BW=2;2;2;2;2;2;2` (configura corretamente todas as 7 interfaces MBSS virtuais `rai0..rai6`)
   - `HT_TxStream=2` e `HT_RxStream=2` no `.dat` mantendo **`0x190=0x64` (`4×4`)** na EEPROM — os 4 caminhos RF/PA de `Sx[0]+Sx[1]` continuam balanceados no hardware, enquanto os beacons anunciam corretamente **MIMO 2×2 / PHY 2402 Mbps**.
   - Mantém intactos **`TxPower=100%`**, **Explicit & Implicit Beamforming ON** (`ETxBfEnCond=1`, `ITxBfEn=1`, `TBF_HE=1`), **`SKUCtrl=1`**, `APTxop` e `TxCmdMode=1` de fábrica, `SCS=1`, `A-MSDU=1` (MEC padrão — forçar `2× A-MSDU` em 160 MHz piora o PER) e `HtBaWinSize=256`.
   - Ao voltar para 80 MHz, todos os parâmetros (`VHT_BW=1;1;1;1;1;1;1`, `HT_TxStream=4`, `HT_RxStream=4`, `HT_MpduDensity=5`, `MuOfdmaDlEnable=1`, `MuMimoDlEnable=1`, `TxBurst=0`, `DisableCalFree=0`) e o `tmpfs` são revertidos automaticamente.

### Resultados reais medidos em bancada local (cliente C nativo `nx_speedc` ↔ `nx_speedd` em 100% tráfego Wi-Fi, mediana de 3 rodadas)

| Condição | Largura / Canal | DL Mediana (máx) | TX PER | Taxa TX / B/MPDU |
|---|---|---:|---:|---|
| **Stock 80 MHz 4×4 (referência)** | 80 MHz · CH 100 | 974–994 Mbps (999) | **0,00–0,12%** | `2S-M11 (1201)` · `2918 B/MPDU` |
| **Stock 160 MHz a frio (sem T4)** | 160 MHz · CH 100 | **15–37 Mbps** | **43–48%** | `40M/80M 1S-M1` · 76–80 °C |
| **160 MHz calibrado + MAC stock** | 160 MHz · CH 100 | 1.238 Mbps (1.248) | 1,18% | `2S-M9 (1921)` · `1460 B/MPDU` |
| **160 MHz calibrado + 3 MAC tweaks (DFS legal a frio)** | **160 MHz · CH 100** | **1.332–1.349 Mbps (1.371)** | **0,38–1,60%** | **`2S-M9/M10 (1921–2161)` · 66–76 °C** |
| **160 MHz calibrado + 3 MAC tweaks (DFS legal a frio)** | **160 MHz · CH 48** | **1.195–1.251 Mbps (1.273)** | **0,42–1,19%** | **`2S-M8/M9 (1729–1921)`** |
| **160 MHz distância simulada (`TxPower=10%`)** | 160 MHz · CH 100 | **1.348 Mbps** (vs 990 em 80M) | 2,14% | `2S-M9` (+358 Mbps vs 80 MHz!) |

> **Recomendação de canal (atualizada com bancada LAN 1,35 Gbps):**
> - **Canal 100 (`5500–5660 MHz`, centro `114`):** entrega o **maior throughput absoluto (`1.330–1.370 Mbps`, `PER 0,38–1,6%`)** em espectro limpo (UNII-2C).
> - **Canal 48 (`5180–5340 MHz`, centro `50`):** melhor escolha no bloco baixo (**`1.200–1.251 Mbps`, `PER 0,42–1,19%`**), +113 Mbps acima do `CH 36` quando há redes vizinhas no canal primário 36.

---

## Limites físicos comprovados (engenharia reversa de `mt_wifi.ko` + firmware N9)

Para investigar se era possível ultrapassar com segurança (100% em RAM, risco zero de brick) o teto de ~1,35 Gbps em `2S-MCS9` e destravar `2S-MCS10/11` (`2161–2402 Mbps`), foram auditadas duas frentes completas por desmontagem ARM64 de `mt_wifi.ko` + firmware N9 (`MT7915_FirmwareImage_E2`) e bateria controlada A/B/A no CH 100:

1. **Frente 1 — `DIS_BA256` / `BA 256` & `MEC` (`2×/4× A-MSDU`):**
   - **O TX HE em 160 MHz JÁ opera nativamente em `BA 256`**: `bainfo` confirma `BAWinSize=256`, `LWTBL DW 5` confirma `BA_WIN_SIZE: 14` (`256`) e `mibinfo` sob carga mede **`166–201 MPDUs/AMPDU`** (`~242–290 KB/AMPDU`) mesmo com o bit legado `DIS_BA256: 1` em `LWTBL DW 3`.
   - Zerar manualmente o bit 6 (`0x40`) de `LWTBL DW 3` (`DIS_BA256=0`) produziu variação dentro do ruído (`1.184,9` vs `1.176,5 Mbps`, `< 0,7%`).
   - A sintaxe do MEC (`mec_ctrl=3-[0=BA64|1=BA256]-[1..3=AMSDU 2..4]-[Mbps]`) define o limiar de `2× A-MSDU` em `2219 Mbps` para `BA 256` (só aciona em `2S-M11`). Forçar `2× A-MSDU` (`mec_ctrl=3-1-1-400` ou `1500`) dobrou `B/MPDU` (`1460 → 2916`), **mas cortou `MPDUs/AMPDU` pela metade (`179 → 98`, mantendo o mesmo teto de ~260 KB/AMPDU)** e **dobrou o TX PER (`1,5–3,0% → 4,8–6,2%`)**, reduzindo o throughput (`1.185 → 1.114–1.139 Mbps`). Reduzir para `HtBaWinSize=64` (4× A-MSDU, `5824 B/MPDU`) elevou o PER para `13,99%` e caiu para `1.039 Mbps`.
2. **Frente 2 — `Pre-Cal / DPD` em RAM & controles runtime da N9:**
   - **Pre-Cal desabilitado na compilação de `mt_wifi.ko`**: a desmontagem de `mt_op_dpd_prek` e `mt_op_group_prek` prova que ambos são *stubs* fixos que imprimem `"PRE_CAL not enable!"` e retornam erro `1` (sem *hooks* de geração ou upload de tabela Pre-Cal DPD no driver do kernel). Já `ReCal` (`MtCmdDoCalibration`) força o chip para modo `RfTest`, derrubando o AP.
   - **Comandos runtime da N9 (`ThermalDbgCmd` `EXT_CMD 0x79`, `ThermoCompCtrl`, `BFBackoffCtrl`)**:
     - Alternar **`H-rate DPD OFF` (`3:0`) vs `ON` (`3:1`)** não alterou o PER de `M10/M11` (`32,9%` vs `32,0%` em `M10`, `68,8%` vs `69,7%` em `M11`), comprovando empiricamente que sem dados de Pre-Cal DPD na EEPROM (`0x0e00..0x8000` zerados de fábrica) não há tabela DPD 160 MHz ativa na N9.
     - **`Thermal Re-Cal` (`1:2`)** piorou severamente `M10/M11` (`32% → 67,2%` PER em `M10`, `69% → 85,7%` em `M11`), e `Dynamic G0` (`2:2`), `NTLT` (`4:1`), `ThermoCompCtrl=1` e `BFBackoffCtrl=1` ficaram neutros em `M10/M11`.
     - Manter **`5GePA=0 + 5GeLNA=1`** (`0x196=0x00, 0x198=0x0d`) derrubou o RSSI em `-30 dB` (`-23 → -55 dBm`, `4,3 Mbps`), provando que `0x196=0x00` desliga o amplificador externo (útil somente durante o primer `T4`).
     - Tanto reduzir **`TxPower` até `10%`** quanto aplicar **backoff por MCS em EEPROM/SKU até `11 dBm`** mantiveram exatamente o mesmo piso de `M10` (`~30–33%` PER) e `M11` (`~68–71%` PER), descartando compressão de PA ou saturação de RX; o cooler em `TURBO` (`/lib/fan_speed set 3`, `-6 °C` sob carga) trouxe ganho térmico leve (`-2,5 pp` em `M10`, `UL 260 → 316 Mbps`).
   - **Ganho real encontrado e integrado**: executar o **primer `T4` por bloco de 160 MHz** (`cen50` vs `cen114`) rendeu **+74 Mbps** (`1.127,7 → 1.201,9 Mbps`), reduziu o TX PER de `4,51% → 2,62%` e reduziu `M10 PER` de `35,1% → 29,9%`.
3. **Frente 3 — Auditoria Profunda de Pre-Cal DPD 5 GHz (Nível 1 ATE + Nível 2 `.ko` Portátil em RAM):**
   - **Nível 1 (`ATESTART` + `ReCal=0:7` / `TX_DPD_LINK` via `iwpriv`)**: validado em bancada no CH 100 — degradou severamente o link de **`1.128,0 Mbps → 18,4 Mbps`** (entrando em estado `RfTest`), confirmado como beco sem saída.
   - **Causa raiz decodificada no código de máquina NDS32 do firmware N9 (`MT7915_FirmwareImage_E2`)**:
     - Em `0xe006273c..0xe006291a`, a função `0xe007faf8` consulta **`e2p[0x194]`** (e não `0x196`, que liga `5GePA/5GeLNA`) usando a tabela de máscaras na DLM `0x00245698..0x002456ac`, onde **`BIT(5)` (`0x20`, endereço `0x002456ac`) = Bypass 5G ePA DPD** (e `BIT(3)` = Bypass 2G ePA DPD). De fábrica, o NX620v vem com `e2p[0x194] = 0x28` (DPD de ePA explicitamente desativado pela TP-Link).
     - Em `BW[3]` (160 MHz dual-synthesizer), a N9 pula a calibração DPD online e só aplica DPD via `Directly apply DPD & Flatness pre-k result !` se `e2p[0x194] BIT(5) == 0` **e** a flag `Pre-Cal Valid` (`0xe00621dc`) estiver ativa após upload via `EXT_CMD 0xac` (`halPhyCalUploadDpdFlatnessResult`), usando dois endereços fixos na SRAM da N9: **`0xe0002c10`** (`Sx[0]`, metade inferior de 80 MHz, Ant 0..3) e **`0xe0002400`** (`Sx[1]`, metade superior de 80 MHz, Ant 2..3).
   - **Por que a TP-Link desativou o 5G ePA DPD de fábrica (`e2p[0x194]=0x28`) — provado em hardware**:
     - Capturar `prek_capture` (`cal_item=0x10000000`) com `5GePA=1` produziu **`30+` pontos saturados no limite** (`0x0080`/`0x017e`) nos estágios `G1..G4` e explosão do filtro de flatness da Antena 3 (`0x00000401` = `+6 dB`, elevando RSSI `-22 → -19 dBm`, temperatura `72 → 84–86 °C` e levando `M9` a `100%` PER), além de `0x194=0x08` no boot de `rai0` causar `BcnCheck: nobcn` / `SER_RESET` mesmo em 80 MHz — comprovando que o front-end `5GePA` externo do NX620v não possui malha de loopback DPD calibrada.
     - Em contraste, capturar com **`5GePA=0` (`iPA`)** em 20 MHz produziu tabelas **100% limpas (`0` clipes nas 4 antenas, flatness `0x1f3..0x201`)** nas 4 sub-bandas (`5200/5280/5540/5600 MHz`).
   - **Aplicação ao vivo em RAM via módulo `.ko` portátil (`tools/nx_precal_kmod/`) — resultados M5 (A/B/A no CH 100 e CH 48)**:
     - **Descoberta operacional (boot frio em 5,6 s sem primer `T4`)**: subindo os 4 KB de cache `iPA` local via `EXT_CMD 0xac` + destravando apenas a máscara `0x002456ac=0` na DLM da N9 (sem bounce de `rai0` nem `BcnCheck: nobcn`) + pulso `PhyChannel 80M → 160M`, um boot frio que ficava travado em **`0,0 Mbps` (`PER 51,78%`)** saltou em **5,6 s** direto para **`1.187,0 Mbps` (`AUTO`) / `1.242,9 Mbps` (`M9`, `PER 2,47%`)** — substituindo integralmente o primer `T4` sem precisar desligar `5GePA` nem aguardar um segundo CAC DFS de 65 s.
     - **Comparação com `BASE 2` já calibrado com `T4`**: no CH 100, `Level 2 Dual-Sx DPD` atingiu **`1.226,6 Mbps` (`min=1222,3, max=1243,2`, `PER 2,53%`, `UL 491,6 Mbps`)** vs `BASE 2` **`1.153,7 Mbps` (`PER 3,52%`, `UL 486,0 Mbps`)** — melhor estabilidade em `AUTO`, porém mantendo **exatamente o mesmo piso de EVM em 1024-QAM** (`M10 46,4%` vs `45,2%` no CH 100; `96,78%` vs `96,77%` no CH 48; `M11 77,2%` vs `76,0%`), inclusive com curvas sintéticas AM/AM e AM/PM (`±32`/`±24`) e com `eTSSI=0x15` (`7,06%` PER, pior que `0x00`). Isso fecha cientificamente o diagnóstico: o teto `2S-MCS9` (~1,23–1,35 Gbps) é o limite físico do silício/front-end MT7915E2 dual-synthesizer 80+80 MHz do NX620v em firmware stock.

### Protótipo CLI Nível 2 — Pre-Cal DPD em RAM (`wifi-precal`)
> Ferramenta avançada de bancada (100% RAM, zero escrita em flash). Extrai automaticamente `vermagic` e CRCs `__versions` do `mt_wifi.ko` da unidade alvo via `tools/nx_precal_kmod/build_kmod.py` e aborta em *fail-safe* se houver qualquer divergência de ABI ou endereço N9 DLM.

```powershell
# 1. Validar ABI/CRCs da unidade alvo e compatibilidade da N9 DLM
python cli/nx620v_suite.py wifi-precal check

# 2. Gerar cache Pre-Cal 5 GHz exclusivo da unidade (data/precal/<mac>_mt7915_5g.bin, 1x por roteador)
python cli/nx620v_suite.py wifi-precal generate

# 3. Reaplicar rapidamente em RAM após boot (~5,6 s, CH 100 ou CH 48/36)
python cli/nx620v_suite.py wifi-precal apply --channel 100

# 4. Consultar status ou descarregar completamente
python cli/nx620v_suite.py wifi-precal status
python cli/nx620v_suite.py wifi-precal unload
```

---

## O que muda na prática (80 MHz 4×4 vs 160 MHz 2×2)

O MT7915 possui 4 cadeias RF físicas:

- Em **80 MHz**, usa 1 sintetizador nas 4 cadeias → **4×4 MIMO @ 80 MHz** (2402 Mbps agregados, **1201 Mbps** por cliente 2×2).
- Em **160 MHz**, divide o chip em 2 sintetizadores (`Sx[0]` + `Sx[1]`) → **2×2 MIMO @ 160 MHz** (`bw160_max_nss = 2`), entregando **2402 Mbps** em notebooks e smartphones Wi-Fi 6 (quase todos 2×2).

---

## Ativando automaticamente (Web NOC ou CLI)

### 1. Pela interface web (`nx620v-suite`)

1. Abra a aba **Wi-Fi 6 Engenharia**.
2. No card **Rádio 5 GHz (`rai0`)**:
   - Selecione **`160 MHz (2x2 · 2402 Mbps)`** no menu **Largura (BW)** (se o canal atual estiver em `Auto` ou fora dos blocos `36–64` / `100–128`, a interface ajusta automaticamente para **Canal `36`**, modo **Manual** e **DFS 11h = On**).
   - Clique em **Salvar**.
3. **100% seguro mesmo conectado via Wi-Fi 5 GHz:** o backend dispara um script autônomo em background no próprio roteador antes da gravação TR-181. O roteador aguarda o daemon `cos` concluir o salvamento, executa o primer de calibração `T4` (uma vez por boot, varrendo Ch 100 → Ch 40), aplica o patch calibrado em `tmpfs` (`0x52=0x96`, `0x197=0x00`, `DisableCalFree=1`, `AutoChannelSelect=0`, `HT_TxStream=2`, `HT_RxStream=2`), derruba e sobe **todas** as interfaces 5 GHz ativas (`rai0..rai6`, `apclii0`) para garantir recarga real da EEPROM e ativa o **Guard 160M**.
4. Aguarde **~85–90 segundos** (calibração em RAM + CAC DFS de 65 s) — o Wi-Fi 5 GHz reconecta automaticamente já em **160 MHz (`2402 Mbps`)**, exibindo o badge `160 MHz · CH 36` e o **`TX PER`** ao vivo no card.

Para voltar ao padrão de fábrica (80 MHz e desmontar o `tmpfs`), basta selecionar `80 MHz (4x4)` (ou `40/20/Auto`) no mesmo menu **Largura (BW)** e clicar em **Salvar** (ou usar **Reverter Todos os Mods**).

### 2. Pela CLI (`cli/nx620v_suite.py`)

```powershell
# Ativar 160 MHz com receita BASE 2 completa em RAM (padrão CH 36)
python cli/nx620v_suite.py wifi-160 --channel 36

# Consultar estado atual (tmpfs, T4 primed, e2p 52/190/197, TX PER, temperatura)
python cli/nx620v_suite.py wifi-160 --status

# Forçar nova calibração T4
python cli/nx620v_suite.py wifi-160 --channel 36 --reprime

# Desmontar tmpfs e restaurar 5 GHz stock (80 MHz)
python cli/nx620v_suite.py wifi-160 --revert
```

---

## Coletando Diagnóstico Wi-Fi 5 GHz / 160 MHz (1 clique, pronto para envio)

Se o desempenho em 160 MHz ficar abaixo do esperado em outra unidade ou ambiente (ex.: travado em 500–700 Mbps, PER elevado ou queda para 1 stream), a suíte possui um **coletor somente leitura em RAM** que gera um único arquivo `nx620v_wifi_diag_<timestamp>.json` contendo tudo o que é necessário para diagnóstico remoto profundo:

- **Sistema & EEPROM RF**: versão de firmware, `uptime`, CPU/governor, HWNAT, estado do `tmpfs`, MD5 da EEPROM, flag `T4`, log/status do script 160 MHz, registradores-chave (`0x52`, `0x62`, `0x190`, `0x196..0x198`), tabelas de backoff/potência base (`0x2a0..0x30a`, `0x34a..0x376` — pulando MACs `0x04..0x09`) e `mt7915.dbdc.b1.dat` **sanitizado**.
- **Driver & Kernel**: largura/canal real (`devinfo`), estado DFS (`RDMode`), thresholds MEC de A-MSDU e `dmesg` filtrado (eventos `DfsSwitch`, `Bypass load DPD`, `MtCmdChannelSwitch`, `EDCCA`, `T/RX stream`, `FWCmdTimeout`).
- **Espectro & Ar**: `SiteSurvey` 5 GHz (redes vizinhas por canal) + contadores `mibinfo` (`ChannelIdleCnt`, `Prim/Sec CCA`, `Prim ED`, `Tx 20/40/80/160MHz Cnt`, `MPDUs/AMPDU`).
- **Clientes & Carga**: `iwpriv stat` pré/pós (deltas de `TX PER`, `RX PER` e CPU%), `stainfo` (RSSI por cadeia, BW, MCS, GI, taxa PHY), `amsduinfo`, `bainfo` e `wtbl` dos clientes ativos — com **pistas automáticas (`auto_hints`)** já calculadas.
- **Privacidade garantida**: todas as chaves de senha/PSK (`WPAPSK*`, `Key*Str`, `Radius*`, `PMK*`, `Pass*`, `Secret*`, `Pin*`) são **sempre removidas (`***REDACTED***`) automaticamente**. Há também opções para mascarar SSIDs e endereços MAC.

### Pela interface Web NOC
1. Abra a aba **Wi-Fi 6** e clique em **`Diagnóstico Wi-Fi (.json)`** no topo da página.
2. O modo padrão já é **`Speedtest LAN integrado — 5 s (automático, recomendado)`**, que sobe temporariamente o servidor leve `nx_speedd` em RAM (vinculado apenas à LAN), mede Ping + Download TCP (4 fluxos) direto entre o PC e o roteador e captura toda a telemetria sob carga sem depender da internet 5G nem do OpenSpeedTest. Também há opções de **Snapshot rápido (~6 s)** ou **Speedtest manual externo (5 s / 10 s)**.
3. Clique em **`Coletar e Baixar .json`**: o navegador baixa o arquivo pronto para envio e exibe os chips de resumo (Mbps, Ping, PER, T4) + **pistas automáticas** diretamente no diálogo.

### Speedtest LAN dedicado (`PC ↔ NX620v`, 100% em RAM)
- **Web NOC**: na barra superior da aba **Wi-Fi 6**, clique em **`Speedtest LAN`** para medir **Ping LAN (ms)**, **Download (Mbps)** e **Upload (Mbps)** direto contra o roteador (1/4/8 fluxos TCP, 5 s ou 10 s), com **TX/RX PER**, **Bytes/MPDU**, **CPU%** e **MCS/RSSI** do cliente sob carga. O binário ARM64 `nx_speedd` (~51 KB, código-fonte aberto em `tools/nx_speedd/nx_speedd.c`, SHA-256 verificado) roda apenas em `/var/tmp` vinculado ao IP da LAN e encerra imediatamente ao fim do teste.

### Pela CLI (`cli/nx620v_suite.py`)
```powershell
# Speedtest LAN direto (Ping + Download + Upload, 4 fluxos TCP)
python cli/nx620v_suite.py wifi-speedtest --secs 5 --streams 4

# Diagnóstico completo com Speedtest LAN integrado (recomendado para análise remota)
python cli/nx620v_suite.py wifi-diag --lan-speedtest --note "160MHz - 2m"

# Snapshot rápido (~6 s) sem tráfego
python cli/nx620v_suite.py wifi-diag

# Captura sob carga durante Speedtest externo + ocultando SSID e MAC
python cli/nx620v_suite.py wifi-diag --load-secs 5 --redact-ssid --redact-mac
```

---

## Aplicando manualmente pelo terminal root (100% RAM)

```sh
# 1. Montar tmpfs (2 MB) sobre /var/run/misc/misc_ro preservando a flash ro intacta
mkdir -p /tmp/nx620v_misc_ro_orig
cp -a /var/run/misc/misc_ro/. /tmp/nx620v_misc_ro_orig/
mount -t tmpfs -o size=2M tmpfs /var/run/misc/misc_ro
cp -a /tmp/nx620v_misc_ro_orig/. /var/run/misc/misc_ro/
cp /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat /tmp/nx620v_b1.dat.pre_t4

# 2. Primer T4 (~5 s, sem espera de CAC DFS): 5GePA=0 -> força 463 ms de calibração N9 na SRAM
chmod 644 /var/run/misc/misc_ro/0x01A40000
echo -ne "\x00" | dd of=/var/run/misc/misc_ro/0x01A40000 bs=1 seek=$((0x196)) conv=notrunc 2>/dev/null
echo -ne "\x00" | dd of=/var/run/misc/misc_ro/0x01A40000 bs=1 seek=$((0x197)) conv=notrunc 2>/dev/null
echo -ne "\x00" | dd of=/var/run/misc/misc_ro/0x01A40000 bs=1 seek=$((0x198)) conv=notrunc 2>/dev/null
sed -i 's/^Channel=.*/Channel=36/; s/^VHT_BW=.*/VHT_BW=2/; s/^HT_BW=.*/HT_BW=1/; s/^IEEE80211H=.*/IEEE80211H=0/; s/^DfsEnable=.*/DfsEnable=0/' /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat
ifconfig rai6 down; ifconfig rai0 down; sleep 2; ifconfig rai0 up; ifconfig rai6 up; sleep 2
iwpriv rai0 set Channel=40; sleep 2
touch /tmp/nx620v_160_t4_primed

# 3. Receita BASE 2 final: 0x52=0x96 + eTSSI OFF (0x197=0x00) + DisableCalFree=1 (mantendo 4x4, ePA/eLNA, BF ON, SKU=1, TxP=100%)
cp /tmp/nx620v_b1.dat.pre_t4 /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat
cp /tmp/nx620v_misc_ro_orig/0x01A40000 /var/run/misc/misc_ro/0x01A40000
chmod 644 /var/run/misc/misc_ro/0x01A40000
echo -ne "\x96" | dd of=/var/run/misc/misc_ro/0x01A40000 bs=1 seek=$((0x52)) conv=notrunc 2>/dev/null
echo -ne "\x00" | dd of=/var/run/misc/misc_ro/0x01A40000 bs=1 seek=$((0x197)) conv=notrunc 2>/dev/null
sed -i 's/^Channel=.*/Channel=36/; s/^VHT_BW=.*/VHT_BW=2/; s/^HT_BW=.*/HT_BW=1/; s/^HT_TxStream=.*/HT_TxStream=2/; s/^HT_RxStream=.*/HT_RxStream=2/; s/^IEEE80211H=.*/IEEE80211H=1/; s/^DfsEnable=.*/DfsEnable=1/' /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat
grep -q '^DisableCalFree=' /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat && sed -i 's/^DisableCalFree=.*/DisableCalFree=1/' /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat || echo 'DisableCalFree=1' >> /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat
ifconfig rai6 down; ifconfig rai0 down; sleep 2; ifconfig rai0 up; ifconfig rai6 up; sleep 3
iwpriv rai0 set HtBw=1; iwpriv rai0 set VhtBw=2; iwpriv rai0 set Channel=36
```

Para confirmar no driver:

```sh
iwpriv rai0 e2p 52    # esperado: [0x0052]:0x0096
iwpriv rai0 e2p 190   # esperado: [0x0190]:0x0064 (4x4 mantido)
iwpriv rai0 e2p 197   # esperado: [0x0197]:0x0D00 (eTSSI OFF)
iwpriv rai0 show devinfo >/dev/null 2>&1; dmesg | tail -n 120 | grep -E 'channel|cen_ch|vht_bw|bw\t' | tail -n 12
```

Para reverter manualmente sem reboot:

```sh
umount /var/run/misc/misc_ro
rm -rf /tmp/nx620v_misc_ro_orig /tmp/nx620v_160_t4_primed /tmp/nx620v_b1.dat.pre_t4
sed -i 's/^VHT_BW=.*/VHT_BW=1/; s/^HT_TxStream=.*/HT_TxStream=4/; s/^HT_RxStream=.*/HT_RxStream=4/; s/^DisableCalFree=.*/DisableCalFree=0/' /var/Wireless/RT2860AP/mt7915.dbdc.b1.dat
ifconfig rai6 down; ifconfig rai0 down; sleep 2; ifconfig rai0 up; ifconfig rai6 up
```

---

## Pontos de atenção

- **Espera de CAC DFS (65 segundos)**: os dois blocos de 160 MHz atravessam canais DFS (`52–64` ou `100–128`). Após o reload final da receita BASE 2, o rádio permanece em `RD_SILENCE_MODE` por ~65 s antes de subir o beacon.
- **Aviso `T/RX stream (4) should not be larger than 2 when BW160 is set`**: é esperado ao manter `0x190=0x64` (`4×4`) — o driver faz o ajuste interno para 2 streams em `BW160` e entrega o melhor PER (`0,65%`) mantendo Beamforming completo (`TBF_HE=1`).
- **Auto-Reenforço pós-reboot (`Guard 160M`)**: quando ativado, o watchdog do `nx620v-suite` detecta queda de `uptime` após reboot (ou perda do estado calibrado / queda para 80 MHz) e reexecuta automaticamente o script autônomo de calibração em RAM, respeitando cooldown de 130 s e lockfile interno para nunca interromper o CAC DFS.
