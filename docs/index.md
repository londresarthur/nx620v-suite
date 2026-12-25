# Documentação — nx620v-suite

A documentação deste repositório segue a divisão **Diátaxis**: cada seção responde a um tipo diferente de necessidade, sem misturar receita prática com referência seca ou análise de firmware.

## Tutoriais (aprender fazendo)

- [Primeiros passos](tutorials/primeiros-passos.md) — preparar o ambiente, conectar no NX620v, subir o painel web, abrir o terminal root e validar a telemetria básica.

## Guias práticos / How-to (resolver tarefas específicas)

- [Travar EARFCN 4G sem PCI](how-to/earfcn-lock-sem-pci.md)
- [Capturar passagens Starlink Direct-to-Cell (Turbo Attach)](how-to/starlink-d2d-turbo-attach.md)
- [Ativar 160 MHz no Wi-Fi 5 GHz (MT7915)](how-to/wifi-160mhz-mt7915.md)
- [Controlar a ventoinha (marchas manuais e curva térmica)](how-to/controle-ventoinha.md)
- [Desativar telemetria externa e atualizações automáticas](how-to/desativar-telemetria-e-updates.md)
- [Usar acesso root via SSH e terminal PTY no navegador](how-to/acesso-root-ssh-terminal.md)

## Referência (consulta direta)

- [Catálogo de suítes e comandos do NX620v](reference/suites-e-comandos.md)
- [API HTTP e WebSockets da Web NOC](reference/api-http-endpoints.md)
- [Mapa de hardware, `/proc`, `/sys`, sensores térmicos, LEDs e MTD](reference/hardware-proc-sysfs.md)
- [Combos LTE CA, EN-DC e 5G NR SA (RG500L-EU / MT6890)](combos/combos-lte-endc-nr-sa.md) — catálogo completo + exports para `uecapabilityparser` em `docs/combos/`
- [Como extrair combos da `md1drdi`](combos/como-extrair-combos.md) — guia passo a passo e script reprodutível (`extract_mtk_drdi_combos.py`)

## Explicação (entender o porquê)

- [Arquitetura do NX620v e descobertas de engenharia reversa](explanation/arquitetura-e-engenharia-reversa.md)
- [Protocolo TR-181 (`/cgi_gdpr?9`) e pilha do baseband](explanation/protocolo-tr181-e-baseband.md)
- [Gestão de eSIM (eUICC) no NX620v](explanation/gestao-esim-euicc.md) — funcionamento interno da aba eSIM (`AT+CCHO`/`AT+CGLA`), limites do RG500L-EU e ponte local com o `lpac`.

## Aviso legal

- [Aviso Legal e Isenção de Responsabilidade](../DISCLAIMER.md) — riscos físicos/térmicos/RF, conformidade regulatória (Anatel/DFS) e limitação total de responsabilidade.
