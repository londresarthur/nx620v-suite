# Como ativar 160 MHz no Wi-Fi 5 GHz (MT7915) — Patch `E0` em RAM (Canal padrão 36)

No firmware original do NX620v (BBA 3.0), a interface web e o modelo TR-181 (`DEV2_WIFI_RADIO`) limitam o rádio 5 GHz a `20/40/80 MHz` (`# INCLUDE_WIFI_160MHZ is not set`). O hardware, porém, possui um chip **MediaTek MT7915E2** dedicado em PCIe para `rai0` (`DBDC_MODE=0`, 4 cadeias físicas com `5GePA`/`5GeLNA` externos), e o driver `mt_wifi.ko` compilado já suporta `VHT_BW_160` / `HE_BW_160` (2×2 MIMO · PHY até `2402 Mbps`).

> **Aviso de posicionamento físico e maturidade (trabalho ainda em andamento):**
> - **Não cole o cliente no roteador:** mantenha **≥ 80 cm** de distância (RSSI do cliente `<= -26 / -30 dBm`). Sinais acima de `-25 dBm` saturam o receptor do cliente em `1024-QAM (MCS10/11)`.
> - **Orientação física importa muito em 160 MHz (2×2):** em bancada controlada a ~1 m (mesmo RSSI de `-26/-27 dBm`), girar o roteador ou alterar o ângulo da tela do notebook mudou o PER de `2S-MCS11` de **`0,38%`** (traseira do roteador voltada para a tampa vertical) para **`84–97%`** (enquanto `1S-MCS11` permanecia em `0,39%`), comprovando sensibilidade direta ao condicionamento espacial do canal MIMO 2×2.
> - **Funcionalidade ainda em refinamento:** embora o destravamento `E0` no **Canal 36 (`cen50`)** esteja reproduzido 3×/3× em reboots a frio, ainda faltam rodadas fora da saturação (`<= -35 dBm`) para revalidar parâmetros secundários (`eTSSI`/TPC regulatório, grade multi-posição e outros chipsets de clientes além do Intel AX210). Se precisar de estabilidade máxima em qualquer orientação, use **80 MHz (4×4)**.

---

## O que foi comprovado em bancada (fatos verificados)

### 1. Por que 160 MHz "puro" em boot frio trava em `0–17 Mbps` (`1S-MCS1`)
- A EEPROM 5 GHz de fábrica (`/var/run/misc/misc_ro/0x01A40000`) ativa `5GePA[1]` / `5GeLNA[1]` / `TSSI[2]` (`0x196=0x3f`, `0x197=0x15`, `0x198=0x0d`), desabilita 5G ePA DPD (`e2p[0x194]=0x28`, máscara `0x002456ac = 0x20` na DLM da N9) e mantém a região de Pre-Cal (`0x0e00..0x8000`) zerada (`0x0062=0x00`).
- Ao subir direto em `BW=3` (160 MHz) após um boot frio, o firmware N9 imprime `Bypass load DPD !`, deixa o banco HW de TX Flatness/filtro digital do `WF_PHY` sem inicialização (gerando TX saturado/descalibrado e RSSI anormalmente elevado em `-19/-21 dBm`) e o enlace trava em **`0–17 Mbps` (`1S-M1`, 22–100% PER)**.
- Escrever apenas registradores do RFIC MT7975 (`iwpriv rai0 set rf=<wf>-<reg>-<val>`, verificando readback no silício) **não** destrava o boot frio (sobe apenas para `~53 Mbps` em `1S-M1`, `100% PER` em `2S-M10`), confirmando que o carregamento HW pela N9 (`Directly apply DPD & Flatness pre-k result !`) é indispensável.

### 2. A solução `E0` (padrão na suíte): LUT Identidade + Flatness Unitária sintéticas em RAM
- **Descoberta validada em 3 reboots a frio consecutivos:** o controle positivo com LUT DPD destrutiva (`E4`) não degradou o enlace com `5GePA=1` (indicando que a LUT DPD não está engajada no datapath com ePA externo), e injetar **apenas uma LUT DPD Identidade + Flatness Unitária 100% sintéticas (`2048 B`, sem captura `iPA` por unidade e sem primer `T4`)** via `EXT_CMD 0xac` (`Sx[0]=0xe0002c10`, `Sx[1]=0xe0002400`) + limpar `0x002456ac=0` + pulso `PhyChannel 80M → 160M` pós-CAC destrava o boot frio em **~6,7 segundos** após o CAC DFS legal!
- **Vantagens comprovadas do `E0` sobre o `T4` antigo:**
  - **Metade do tempo de boot frio (~75 s vs ~160 s):** exige apenas **1 único CAC DFS legal (~65 s)** em vez de dois ciclos de CAC + toggle `5GePA=0`.
  - **Zero dependência de cache por unidade:** não precisa rodar `wifi-precal generate` nem capturar dados `iPA` específicos de cada roteador.
  - **100% seguro via Wi-Fi e em RAM:** a suíte envia `/tmp/nx_precal_bridge.ko` e `/tmp/nx_dpd_identity.bin` **antes** de reiniciar `rai0`, e o script autônomo no roteador conclui o CAC + `E0` mesmo se o Wi-Fi cair. Um simples reboot reverte tudo.
  - **Guarda composta obrigatória + fallback automático:** antes de escrever `0x002456ac`, valida as **6 palavras da tabela DLM N9 (`0x00245698..0x002456AC`)**, a **data de build da N9 (`20231012183104`)** e o **SHA-256 do `mt_wifi.ko`**. Se o firmware diferir ou o construtor `.ko` não estiver disponível, faz **fallback automático** para o primer legal `T4`.

### 3. Por que o **Canal 36 (`cen50`)** é o padrão recomendado (e o cuidado com o Canal 100)
- No **CH 36 (`cen50`, `5180–5340 MHz`)** sem vizinho forte no primário, o patch `E0` a frio entregou em bancada (Intel AX210, ~1 m, pose otimizada):
  - **`AUTO` limpo (sem `FixedRate` prévio, 8 fluxos TCP):** **`1.353–1.475 Mbps`** (`PER 0,65–1,04%`, travando nativamente em `2S-MCS10/11`).
  - **`2S-MCS10` fixo:** **`1.400–1.472 Mbps`** (`PER 0,11–0,14%`).
  - **`2S-MCS11` fixo:** **`1.392–1.440 Mbps`** (`PER 0,38–0,57%`, `2× A-MSDU` automático = `2917 B/MPDU`).
- No **CH 100 (`cen114`, `5500–5660 MHz`)**, ao subir direto em canal DFS, o driver imprime **`[DfsSwitchCheck]: DFS ByPass TX calibration`** durante o CAC de 65 s e **não re-executa a calibração de TX após o CAC** (deixando registradores RFIC de calibração TX em `0x40404040` nas 4 cadeias e elevando o PER mesmo em `1S-MCS11` para `~75%`). Por isso, **CH 36 (`cen50`) é o padrão automático ao selecionar 160 MHz na suíte**.

### 4. Outros fatos verificados no hardware/driver
- **4 antenas físicas conectadas:** em 80 MHz todas as 4 cadeias recebem sinal (`-33..-48 dBm`); em 160 MHz, WF0/WF1 atendem os 80 MHz inferiores (`Sx[0]`) e WF2/WF3 os 80 MHz superiores (`Sx[1]`), por isso o `stainfo` mostra as cadeias 2/3 no piso de ruído (mede apenas o segmento primário).
- **Downlink já usa `BAWinSize = 256` e `ETBF` ativo em 160 MHz:** `show bainfo` confirma `[Originator] BAWinSize=256`, e os registradores HW `0x820ea0f0` (`ETBF_TX_APP_CNT`) / `0x820ea0f8` (`ETBF_RX_FB_CNT`) confirmam aplicação de Beamforming explícito HE no CH 36 em 160 MHz.
- **Teto local de `~1,40–1,47 Gbps` no Speedtest LAN (`nx_speedd`):** perfilagem por núcleo (`/proc/stat`, `/proc/softirqs`, WMI Windows) comprovou que o cliente Windows (DPC `0–1%`) e a agregação (`BA 256`) não são o gargalo — o limite no tráfego **originado no próprio roteador** é a CPU host ARM Cortex-A55 do MT6890 (`cpu0..2` em `~90%` em UDP / `cpu3` em `74–92% sirq` na IRQ 10 em TCP). Já o tráfego **encaminhado** (WAN/LAN ↔ Wi-Fi) dispõe de **WED + WO (`mtk_warp`, `15010000.wed`)** e PHY **Realtek RTL822x 2.5GbE** no kernel.
- **Liberar `FixedRate` corretamente em testes manuais:** `iwpriv rai0 set FixedRate=0` não reativa o Rate Adaptation numa STA associada; o comando real do driver é **`iwpriv rai0 set AutoRate=1`** (ou `AutoRatePerBSS=1`).
- **`iwpriv rai0 set TxPower=%` não altera a potência TX com `5GePA=1`:** medido com RSSI do cliente e `TPC0` (`0x8308e7a0`), `TxPower=100→10%` gera `0 dB` de variação (o controle real de teto TX passa por `mt7915-sku.dat` + `SKUCtrl`).

---

## Como ativar na Suíte (Web NOC ou CLI)

### 1. Pela interface web (`nx620v-suite`)
1. Abra a aba **Wi-Fi 6 Engenharia**.
2. No card **Rádio 5 GHz (`rai0`)**, mude **Largura (BW)** para **`160 MHz (2x2 · 2402 Mbps)`**.
   - A interface seleciona automaticamente o padrão recomendado **Canal `36` (`cen50`)**, modo **Manual** e **DFS 11h = On**, e exibe o aviso de distância/posicionamento.
3. Clique em **Salvar** e aguarde **~75 segundos** (1 único CAC DFS legal + ~6,7 s de destravamento `E0` autônomo no roteador).
4. O Wi-Fi reconecta automaticamente em **160 MHz (`2402 Mbps`)** com o **Guard 160M** ativo para reaplicação automática pós-reboot.

Para reverter tudo sem reboot (restaurar 80 MHz 4×4, desmontar `tmpfs` e restaurar `0x002456ac=0x20`), basta selecionar `80 MHz (4x4)` e clicar em **Salvar** (ou usar **Reverter Todos os Mods**).

### 2. Pela CLI (`cli/nx620v_suite.py`)
```powershell
# Ativar 160 MHz (padrão CH 36)
python cli/nx620v_suite.py wifi-160 --channel 36

# Consultar estado atual (tmpfs, E0/T4, 0x002456ac, e2p 52/190/197, TX PER)
python cli/nx620v_suite.py wifi-160 --status

# Reverter para 80 MHz de fábrica em RAM (sem reboot)
python cli/nx620v_suite.py wifi-160 --revert
```

### 3. Ferramentas avançadas de Pre-Cal em RAM (`wifi-precal`)
```powershell
python cli/nx620v_suite.py wifi-precal check
python cli/nx620v_suite.py wifi-precal apply --channel 36
python cli/nx620v_suite.py wifi-precal status
python cli/nx620v_suite.py wifi-precal unload
```

---

## Diagnóstico Wi-Fi v2 (1 clique) e Speedtest LAN (`nx_speedd` v3.2)

- **Botão `Diagnóstico Wi-Fi (.json)` (Web NOC) / `wifi-diag --lan-speedtest` (CLI):**
  - Coleta 100% somente leitura em RAM (`schema_version: 2`, todas as senhas/PSK sempre removidas) com modo padrão **`Speedtest LAN integrado — 10 s (8 fluxos TCP)`**.
  - Registra: modo de calibração (`E0`/`T4`), registradores HW (`0x002456ac`, `TPC0 0x8308e7a0`, `ETBF 0x820ea0f0/f8`), **CPU por núcleo (`cpu0..cpu3` busy/sys/sirq%)**, delta de `IRQ 10`, `rai0 tx_dropped`, `qdisc`, **timeline e histograma de MCS amostrados a cada 1,5 s**, **RSSI dos dois lados** (AP `stainfo` + cliente Windows `netsh` local), `bainfo`, `amsduinfo`, `wtbl`, espectro 5 GHz (`SiteSurvey`) e **pistas automáticas** (incluindo alertas de saturação por proximidade `> -25 dBm`, desbalanceamento MIMO de posicionamento `>= 8 dB`, canal DFS `>= 100` e saturação de CPU host).
- **Botão `Speedtest LAN` / `wifi-speedtest`:**
  - Usa o binário ARM64 `nx_speedd` v3.2 (`sendfile` zero-copy + `MSG_TRUNC` + UDP GSO, validado por SHA-256, vinculado exclusivamente ao IP da LAN em `/var/tmp` e encerrado imediatamente após o teste).
