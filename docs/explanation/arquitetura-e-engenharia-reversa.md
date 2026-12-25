# Arquitetura do NX620v e descobertas de engenharia reversa

Esta página resume o que foi encontrado analisando o equipamento em bancada e o pacote GPL do firmware de fábrica, explicando **por que** os bloqueios originais existem e como o `nx620v-suite` conversa direto com as camadas de baixo nível.

## 1. Visão geral do hardware

Apesar de ser vendido como um roteador 5G AX3000 de consumo, internamente o NX620v tem uma arquitetura bem robusta:

- **SoC principal**: MediaTek MT6890 (plataforma T750), 4 núcleos ARMv8 até 2.0 GHz, integrando o baseband celular via módulo Quectel RG500L-EU (arquitetura OCPU).
- **Wi-Fi**: **dois chips MediaTek MT7915 independentes no barramento PCIe** (`14c3:7915` × 2), configurados com `DBDC_MODE=0` em `/var/Wireless/RT2860AP/l1profile.dat`. Cada banda tem seu próprio silício 4×4 e acelerador WARP (`warp0` e `warp1`).
- **Switch / PHY**: Realtek RTL8367S (switch Gigabit) + PHY 2.5G RTL8221.
- **Térmica**: ventoinha física ligada a 3 linhas de controle (`FAN0/1/2` em `/proc/tp_led`), gerenciada em espaço de usuário por `/bin/thermal_engine`.

## 2. Por que o firmware bloqueia EARFCN sem PCI

Na API web TR-181 (`/cgi_gdpr?9`), o objeto `DEV2_LTE_4G_CELL_LOCK` valida os parâmetros em C no daemon `cos`/`httpd`. Se `pci` vier vazio ou negativo (`-1`), a validação aborta com `errorcode: 9007` antes de repassar qualquer coisa para o modem.

Desmontando o `ql_ril_service` (aarch64), porém, o handler `hlos_nw_set_cell_arfcn_lock` traduz a requisição exatamente para o comando MediaTek:

```text
AT+EMMCHLCK=1,<rat>,0,<arfcn>,<pci>,<mode>
```

Quando o 5º argumento é deixado vazio (`AT+EMMCHLCK=1,7,0,<earfcn>,,3`), o baseband T750 aceita o comando normalmente e trava toda a portadora sem restringir PCI — contanto que o 4G esteja habilitado no `AT+ERAT`.

## 3. Por que o firmware esconde 160 MHz no 5 GHz

Olhando o `config.bba` do target `NX620v`, a opção de build aparece explicitamente desativada:

```text
# INCLUDE_WIFI_160MHZ is not set
```

Por causa dessa flag, a camada TR-181 (`DEV2_WIFI_RADIO`) restringe `supportedOperatingChannelBandwidths` a `Auto,20MHz,40MHz,80MHz`.

Já o driver de kernel (`mt_wifi.ko`, compilado a partir do SDK MediaTek) não removeu o suporte: em `mt7915.c` (`chip_cap_mcs_nss_init`), o chip declara `max_nss = 4` e `bw160_max_nss = 2`. Além disso, `wlan_config_get_he_bw()` em `config_he.c` mapeia `VHT_BW_160` automaticamente para `HE_BW_160`, e `mt7915-sku.dat` já traz todas as colunas de potência `BW160` e `RU996X2`.

Contudo, análises aprofundadas com logs internos do firmware N9 (`fwlog=0:2` + `fw_dbg=15`) e desmontagem do `mt_wifi.ko` revelaram **por que ativar 160 MHz apenas via `iwpriv` derruba a velocidade de TX para 11–46 Mbps**:

1. **Pre-Cal DPD de fábrica zerada (`0x0e00..0x8000` = `0x00`, `0x0062 = 0x00`)**: a EEPROM 5 GHz em `/var/run/misc/misc_ro/0x01A40000` habilita `5GePA[1]`/`5GeLNA[1]`/`TSSI[2]` (`0x196=0x3f`, `0x197=0x15`, `0x198=0x0d`), mas sem tabelas Pre-Cal de 160 MHz. No boot frio em `BW=3` (duplo sintetizador `Sx[0]+Sx[1]`), o N9 imprime `Bypass load DPD !` e encerra `halPhyCalSwChCal` em 14 ms, deixando a SRAM de calibração TX/DPD descalibrada (98% PER em `HE 160M 1S MCS0`).
2. **Primer `T4` em RAM**: ao montar `tmpfs` em `/var/run/misc/misc_ro` e zerar temporariamente `0x196–0x198` (`5GePA=0`) por ~5 s durante uma troca de canal em `BW=3`, o N9 executa ~463 ms de autocalibração real nos dois sintetizadores e grava coeficientes válidos na SRAM do silício, que sobrevivem a `ifconfig rai0 down/up`.
3. **Refinamento BASE 2 (`0x197=0x00` + `0x052=0x96` + `DisableCalFree=1` + `HT_TxStream/HT_RxStream=2`)**: desligar o loop fechado de `eTSSI` (`0x197=0x00`, que oscila ganho em 160 MHz sem DPD) e impedir o `cal_free_data_get` de sobrescrever `0x052` pelo eFuse (`DisableCalFree=1` + `0x052=0x96` do template `/etc/e2p-5g`) derruba o TX PER de ~4–7% para **0,65% médio** (5/5 rodadas em `2401/2401 Mbps`), mantendo `0x190=0x64` (`4×4` na EEPROM para os 4 caminhos RF/PA de `Sx[0]+Sx[1]`), `TxPower=100%`, Beamforming e `SKUCtrl=1` intactos — enquanto `HT_TxStream=2 / HT_RxStream=2` no `.dat` corrige o anúncio nos beacons para **MIMO 2×2 / 2402 Mbps** reais sem penalidade de PER (e restaura `4×4` ao retornar para 80 MHz). Veja o passo a passo completo em [Como ativar 160 MHz no Wi-Fi 5 GHz](../how-to/wifi-160mhz-mt7915.md).

## 4. Por que a ventoinha quase nunca liga sozinha

O binário `/bin/thermal_engine` mantém um perfil acústico conservador, só subindo a marcha da ventoinha em limiares bem altos. Como o controle efetivo passa pelo script `/lib/fan_speed` escrevendo em `/proc/tp_led`, pausar temporariamente o `thermal_engine` (`SIGSTOP`) libera controle limpo das 4 marchas sem precisar matar o processo nem alterar a partição somente leitura.

## 5. Gargalo em passagens curtas de satélite (Starlink D2D)

Em redes terrestres, levar 8 a 15 segundos entre registrar na célula e receber IP dual-stack IPv4v6 passa despercebido. Em um satélite LEO visível por 1 a 3 minutos (e com variação rápida de Doppler/RSRP), esse atraso desperdiça metade da passagem.

Juntar quatro ajustes — manter o `mobiledog` pausado, configurar o Initial Attach APN como IPv4-only (`pdp_type=1`) para o IP nascer no próprio LTE Attach, escutar o barramento `ubus` (`ril.unsol.nw.data`) e disparar `ubus call modem_pdn start` em milissegundos — reduz drasticamente o tempo até o tráfego útil começar a passar.
