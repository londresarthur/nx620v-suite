# `tools/nx_precal_kmod` — Módulo Kernel AArch64 Portátil (100% RAM) para Pre-Cal DPD 5 GHz (MT7915E2)

Ferramenta de engenharia de bancada (Nível 2) para gerar, capturar em cache local e reenviar em RAM tabelas de **Pre-Cal DPD + Flatness** (`EXT_CMD 0xac`, `halPhyCalUploadDpdFlatnessResult`) diretamente para o firmware N9 do chip **MediaTek MT7915E2** no TP-Link NX620v — **sem SDK do fabricante, sem headers do kernel e com risco zero de brick (zero escrita em flash/MTD/UBI/eFuse)**.

## Invariantes de segurança
1. **Zero escrita persistente:** todas as operações ocorrem exclusivamente em RAM (`/tmp/`, `tmpfs` sobre `/var/run/misc/misc_ro` e DRAM da N9). Qualquer reboot restaura o roteador 100% ao estado de fábrica.
2. **Guarda de caminhos no `.ko`:** `read_tmp_file()` e `write_tmp_file()` rejeitam (`-EACCES`) qualquer arquivo fora de `/tmp/`.
3. **Validação estrita de chip e ABI:**
   - O módulo aborta se `pAd->ChipID != 0x7915`.
   - `build_kmod.py` extrai dinamicamente `vermagic`, layout de `struct module` (`.gnu.linkonce.this_module`) e todos os CRCs de `__versions` diretamente do `/lib/modules/$(uname -r)/mt_wifi.ko` da **unidade alvo** e verifica o ELF gerado (`ET_REL`, `EM_AARCH64`, `.plt`/`.init.plt` `SHT_NOBITS`, zero relocações GOT/PLT, match 100% de CRCs) antes de aceitar o `.ko`.
   - Qualquer divergência de `vermagic`, CRC ou endereço da máscara de bypass na DLM (`0x002456ac`) aborta de forma *fail-safe* antes de tocar no rádio.

## Arquivos
- `build_kmod.py` — Construtor portátil zero-SDK via `zig cc --target=aarch64-freestanding-none` + `zig ld.lld -r` + verificador ELF/ABI (`--ref-ko`, `--abi-json`, `--dump-abi`, `--verify-only`).
- `nx_precal_probe.c` — Estágio 1: sonda 100% somente leitura (valida `ChipID=0x7915`, `pAd`, `EEPROMImage` e `hdev_ctrl`).
- `nx_precal_bridge.c` — Estágio 2/3: ponte MCU em RAM (`ping_temp`, `ping_extcmd`, `inspect_ts`, `prek_capture`, `upload_dpd`).
- `precal_manager.py` — Orquestrador Python usado pelos subcomandos `wifi-precal` da CLI (`cli/nx620v_suite.py`), com cache local por unidade em `data/precal/<mac_slug>_mt7915_5g.bin` + `.meta.json`.

## Uso rápido pela CLI
```powershell
# 1. Verificar compatibilidade ABI (vermagic, CRCs de mt_wifi.ko e cache local)
python cli/nx620v_suite.py wifi-precal check

# 2. Gerar e salvar cache Pre-Cal 5 GHz (4 sub-bandas: 5200/5280/5540/5600 MHz, 1x por unidade)
python cli/nx620v_suite.py wifi-precal generate

# 3. Aplicar rapidamente em RAM após boot (~5,6 s, substitui o primer T4 sem bounce de rai0)
python cli/nx620v_suite.py wifi-precal apply --channel 100

# 4. Consultar estado atual ou descarregar completamente
python cli/nx620v_suite.py wifi-precal status
python cli/nx620v_suite.py wifi-precal unload
```

## Uso manual do construtor (`build_kmod.py`)
```powershell
# Compilar nx_precal_bridge.ko casado exatamente ao mt_wifi.ko da unidade alvo
python tools/nx_precal_kmod/build_kmod.py --src tools/nx_precal_kmod/nx_precal_bridge.c --ref-ko mt_wifi.ko --out nx_precal_bridge.ko

# Apenas verificar integridade ELF/CRC de um .ko existente
python tools/nx_precal_kmod/build_kmod.py --ref-ko mt_wifi.ko --out nx_precal_bridge.ko --verify-only
```
