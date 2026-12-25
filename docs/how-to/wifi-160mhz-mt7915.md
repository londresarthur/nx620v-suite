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

1. **Primer de calibração `T4` pós-boot (~5 s em RAM):**
   Monta `tmpfs` em `/var/run/misc/misc_ro`, zera temporariamente `0x196/0x197/0x198 = 0x00` (`5GePA=0`, `5GeLNA=0`, `TSSI=0`), sobe `rai0` em `BW=3` (com `IEEE80211H=0, DfsEnable=0` para evitar espera de CAC durante o primer) e dispara troca de canal (`Channel=40`, e `100` se o bloco alvo for 100–128). O N9 para de dar *bypass* e executa **~463 ms de calibração real** na SRAM do MT7915.
2. **EEPROM BASE 2 em RAM + `DisableCalFree=1`:**
   Restaura a EEPROM original no `tmpfs` (religando `5GePA=0x3f` e `5GeLNA=0x0d` e **mantendo `4×4` `0x190=0x64`**) e aplica apenas **2 bytes**:
   - `0x052 = 0x96` (junto com `DisableCalFree=1` em `/var/Wireless/RT2860AP/mt7915.dbdc.b1.dat`)
   - `0x197 = 0x00` (`eTSSI OFF` — transmissão em malha aberta estável)
3. **Anúncio 802.11 honesto (`2×2 / 2402 Mbps`) + preservação dos recursos Wi-Fi 6:**
   Define `HT_TxStream=2` e `HT_RxStream=2` no `.dat` enquanto **mantém `0x190=0x64` (`4×4`) na EEPROM** — assim os 4 caminhos RF/PA de `Sx[0]+Sx[1]` continuam ativos e balanceados no hardware, mas os beacons anunciam corretamente **MIMO 2×2 / PHY 2402 Mbps** (evitando falso anúncio `4×4 / 4804 Mbps` em apps como WiFiman ou sounding `4×2` para clientes 3×3/4×4). Em A/B controlado no mesmo ponto (`-37 dBm`), `HT_TxStream=2` foi inclusive ligeiramente melhor que `HT_TxStream=4` (**3,08% vs 3,60% PER**; **91,7 vs 83,8 Mbps**). Ao voltar para 80 MHz, `HT_TxStream=4 / HT_RxStream=4` é restaurado automaticamente.
   Mantém intactos **`TxPower=100%`**, **Explicit & Implicit Beamforming ON** (`ETxBfEnCond=1`, `ITxBfEn=1`, `TBF_HE=1`), **`SKUCtrl=1`**, `MU-OFDMA/MU-MIMO=1`, `SCS=1`, `A-MSDU=1` e `HtBaWinSize=256`.

### Resultados reais medidos em bancada (Canal 36 vs controle)

| Condição | Largura / Canal | Velocidade DL (4x) | TX PER | Taxa TX negociada | Temp |
|---|---|---:|---:|---|---:|
| **Stock 80 MHz (referência)** | 80 MHz · CH 48 | 319,6 Mbps | **0,26%** | `HE_SU 80M 2S-MCS11 (1201)` | 74 °C |
| **Stock 160 MHz a frio (antes do T4)** | 160 MHz · CH 36 | **19,3 Mbps** | 15,3–44,7% | `HE_SU 40M 1S-MCS1 (34)` | 78 °C |
| **Apenas `2×2` (`0x190=0x52`, sem T4)** | 160 MHz · CH 36 | **53,6 Mbps** | 21,66% | `HE_SU 80M 1S-MCS2 (108)` | 78 °C |
| **Pós-T4 → 100% Stock (`tmpfs` desmontado)** | 160 MHz · CH 36 | 204–223 Mbps | 4,00–6,93% | `HE_SU 160M 2S-MCS8/10 (1729–2161)` | 76–80 °C |
| **Base 1: `T4` + só `eTSSI OFF` (`4×4, BF ON, 100%`)** | 160 MHz · CH 36 | 155,6 Mbps* | 1,28% (`0,53–1,65%`) | `HE_SU 160M 2S-MCS10/11` | 68 °C |
| **BASE 2: `T4` + `eTSSI OFF` + `0x52=96` + `DCF=1` (`4×4, BF ON, SKU=1, 100%`)** | **160 MHz · CH 36** | **100% da banda*** | **0,65%** (`0,53–0,74%`, 5/5) | **`HE_SU 160M 2S-MCS11 (2401/2401)`** | **66–68 °C** |

*\*Nos testes finais multi-mirror, o cabo Ethernet no mesmo servidor marcou 116–159 Mbps; o Wi-Fi em 160 MHz BASE 2 saturou 100% da banda com ping `0–1 ms` (0% perda). Desligar `Beamforming` ou `SKUCtrl` em `4×4` piorou ligeiramente (`0,76–0,95%`) frente ao `BASE 2` com `BF=ON` (`0,65%`).*

> **Nota sobre Canal 36 vs Canal 100:** o **Canal 36 (`5,25 GHz`, centro `50`)** é o bloco recomendado — entrega ~5–6 dB mais margem linear no FEM externo e mantém PER consistente abaixo de **0,75%**. O Canal 100 (`5,57 GHz`, centro `114`) também funciona em 2401 Mbps pós-T4, mas apresenta PER mais elevado (~7–17%) por atenuação de frequência e menor margem linear do ePA em UNII-2C.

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
