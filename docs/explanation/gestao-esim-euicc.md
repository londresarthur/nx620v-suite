# Gestão de eSIM (eUICC) no NX620v

Este documento explica como a aba **eSIM** funciona por dentro: o que o modem aceita, o que ele recusa, por que o código foi escrito desse jeito e o que ainda não foi testado. Ele acompanha o código aceito no [PR 4](https://github.com/londresarthur/nx620v-suite/pull/4).

## Requisito: um cartão eSIM removível

**O NX620v não tem eSIM integrado.** Para usar esta aba, é preciso comprar um cartão eUICC removível: um cartão com formato de chip comum, que guarda vários perfis de eSIM. Ele vai na bandeja do SIM, no lugar do chip da operadora.

- **O que procurar:** um eUICC para consumidor, compatível com a especificação GSMA SGP.22, que permita gerenciar os perfis por programas de terceiros, como o lpac. Exemplos desse tipo de produto são 5ber, eSIM.me e sysmoEUICC. Confirme a compatibilidade com o vendedor, porque alguns cartões dependem do aplicativo próprio ou limitam o número de perfis.
- **O plano é separado:** o cartão normalmente vem sem linha. Cada perfil é contratado com uma operadora, que fornece o código de ativação ou o QR.
- **Um chip comum não serve:** ele continua funcionando para a internet, mas a aba eSIM informa que nenhum gerenciador de eSIM respondeu.
- **Um perfil ativo por vez:** o cartão guarda vários, conforme a memória, e o painel troca entre eles.

## Resumo

- O roteador não tem eSIM próprio: a função depende de um cartão eUICC removível, comprado à parte.
- O RG500L-EU dá acesso ao gerenciador de perfis do cartão (ISD-R) por `AT+CCHO` e `AT+CGLA`. O caminho por `AT+CSIM`, comum em outros modems, é recusado.
- Ler, ativar, renomear e apagar perfis é feito direto em Python, sem programa externo.
- Baixar perfis e enviar avisos à operadora usa o [lpac](https://github.com/estkme-group/lpac), que roda no computador do painel. Nada é instalado no roteador.
- Três limites do modem definiram o código: linhas AT perto de 256 caracteres falham, `CFUN=4` não faz o modem reler o SIM, e uma resposta longa já chegou com um bloco a menos.

## Arquitetura

```text
Página eSIM (React)
   │  HTTP /api/esim/*
   ▼
esim_service.py ──── ler, ativar, renomear, apagar
   │        │
   │        └── lpac_bridge.py ── lpac (processo local, modo stdio)
   │                  │
   │                  └── HTTPS ── SM-DP+ da operadora
   ▼
SSH ── mobile_cli send_at_cmd ── AT+CCHO / AT+CGLA / AT+CCHC ── eUICC
```

| Arquivo | Papel |
|---|---|
| [`web/backend/esim_service.py`](https://github.com/londresarthur/nx620v-suite/blob/main/web/backend/esim_service.py) | canal com o chip, comandos ES10, tarefas em segundo plano |
| [`web/backend/lpac_bridge.py`](https://github.com/londresarthur/nx620v-suite/blob/main/web/backend/lpac_bridge.py) | instala e executa o lpac, filtra o que ele pode fazer |
| [`web/frontend/src/pages/EsimPage.tsx`](https://github.com/londresarthur/nx620v-suite/blob/main/web/frontend/src/pages/EsimPage.tsx) | lista de perfis, ativar, apelido, apagar |
| [`web/frontend/src/components/EsimLpacCard.tsx`](https://github.com/londresarthur/nx620v-suite/blob/main/web/frontend/src/components/EsimLpacCard.tsx) | download de perfil, leitura de QR e avisos |

## Falar com o chip por AT

Toda operação abre um canal lógico, envia os APDUs e fecha o canal:

```text
AT+CCHO="A0000005591010FFFFFFFF8900000100"     → número do canal (nos testes, 1)
AT+CGLA=1,<tamanho>,"<APDU em hexadecimal>"    → +CGLA: <tamanho>,"<resposta + SW>"
AT+CCHC=1
```

- `<tamanho>` é a quantidade de caracteres hexadecimais, não de bytes.
- O byte CLA leva o número do canal: `0x80 | canal`, ou seja, `81` no canal 1.
- SW `61xx` indica que há mais dados: o código busca o resto com `GET RESPONSE` (`81C00000xx`). SW `6Cxx` pede para repetir com o tamanho indicado.
- Além do AID padrão da GSMA, o código tenta duas variações usadas por alguns cartões. Só o AID padrão foi confirmado em cartão real.

O envio usa sempre `mobile_cli send_at_cmd`. O `mipc_wan_cli --at_cmd` fica de fora porque, repetido, derruba o 5G, como o changelog do projeto já registra.

### Comandos usados

Exemplos para o canal 1. `<ICCID>` são os 10 bytes em BCD com os nibbles trocados, como vêm na lista de perfis.

| Operação | Tag | APDU |
|---|---|---|
| Ler EID | `BF3E` | `81E2910006BF3E035C015A` |
| Memória livre | `BF22` | `81E2910003BF2200` |
| Listar perfis | `BF2D` | `81E2910003BF2D00` |
| Ativar | `BF31` | `81E2910014BF3111A00C5A0A<ICCID>810100` |
| Apagar | `BF33` | `81E291000FBF330C5A0A<ICCID>` |
| Apelido | `BF29` | `5A` (ICCID) + `90` (texto UTF-8, até 64 bytes; vazio remove) |

Dois detalhes custaram tempo:

- **Ativar exige um invólucro `A0` em volta do ICCID; apagar não.** Sem o `A0`, o chip responde `7F` (erro indefinido), que não indica a causa.
- **A memória livre está na tag `84` → `82` do `BF22`.** As tags `81` a `83` se repetem em outros níveis, então a busca precisa ser só no nível certo. O chip não informa a capacidade total.

## O que o RG500L-EU tem de particular

| Comportamento observado | Como o código trata |
|---|---|
| `AT+CSIM` recusa a seleção de aplicações, até a do USIM | usa só `AT+CCHO` e `AT+CGLA` |
| Linhas AT perto de 256 caracteres retornam `+CME ERROR: 100`: um APDU de 115 bytes passou e um de 120 falhou | blocos de no máximo 100 bytes de dados (`MAX_BLOCK`) |
| `CFUN=4` seguido de `CFUN=1` mantém o modem no perfil antigo | troca usa `CFUN=0`, espera 10 s e `CFUN=1` |
| Uma leitura da lista perdeu um bloco e um perfil sumiu da tela | confere o tamanho declarado, relê até 3 vezes e recusa a lista incompleta |

O último item importa porque a exclusão e o download usam a lista do chip para decidir se deram certo.

## Operações

### Ativar um perfil

O chip desativa o perfil atual e ativa o novo. Em seguida o painel reinicia o rádio e lê `AT+ICCID` até o modem mostrar o ICCID novo, por até 10 tentativas. Nos testes, isso levou de 20 a 37 segundos. A internet do chip cai nesse intervalo, mas o painel continua acessível, porque usa a rede local.

A resposta traz `verified: false` se o chip aceitou a troca e o modem ainda não confirmou.

### Apagar um perfil

A exclusão é definitiva, e muitas operadoras não deixam baixar o mesmo perfil de novo. Por isso:

- só perfis desativados podem ser apagados;
- o ICCID precisa ser completo e exato;
- é preciso confirmar com os 4 últimos dígitos;
- depois do comando, o painel relê a lista, e ela decide o resultado.

A exclusão não avisa a operadora sozinha. O aviso fica pendente no chip e pode ser enviado pela própria aba.

### Baixar um perfil

1. O usuário cola o código `LPA:1$servidor$código` ou lê um QR. A imagem é processada no navegador.
2. O lpac autentica o servidor e o chip.
3. O painel mostra operadora, nome do perfil e memória livre, e espera a resposta por até 5 minutos. Sem confirmação, cancela.
4. O pacote é gravado no chip em blocos. O último bloco de cada segmento pode esperar até 180 s.
5. O painel relê a lista, confirma o perfil novo e envia à operadora os avisos gerados.

O perfil entra desativado. O IMEI só vai para a operadora se o usuário marcar a opção.

**Nenhum bloco é reenviado sem resposta.** Ele pode ter chegado ao chip, e repetir corromperia a instalação. Se a resposta final se perder, a lista do chip mostra se o perfil entrou.

### Avisos à operadora

Instalar, ativar, desativar e apagar geram avisos que ficam guardados no chip. O lpac só remove um aviso depois que o servidor o aceita.

## Integração com o lpac

O lpac roda em modo `stdio`: escreve cada pedido como uma linha JSON e espera a resposta. A ponte encaminha os APDUs ao chip e faz as chamadas HTTPS.

- **Instalação:** o binário não está no repositório. O usuário clica em um botão, o painel baixa a release oficial, confere o SHA-256 e grava em `web/data/lpac/`, que o Git ignora.
- **Versão 2.2.1, de propósito:** a 2.3.0 falha em modo `stdio` com `euicc_init`, porque trata um envio bem-sucedido como erro. Confira isso antes de atualizar.
- **Origem dos hashes:** a release 2.2.1 não publica SHA-256. Os valores no código foram calculados dos arquivos oficiais baixados em 24/12/2026. Eles detectam uma troca posterior, mas não provam a origem daquele primeiro download.
- **Blocos redivididos:** o lpac usa blocos fixos de 120 bytes, grandes demais para este modem. A ponte os divide e renumera; para o chip, o conteúdo é o mesmo.
- **Licença:** o lpac é AGPLv3 e roda como processo separado.

### Limites impostos ao lpac

Cada execução tem um modo, e a ponte recusa o que estiver fora dele:

| Modo | Comandos ao chip | Rede |
|---|---|---|
| `read` | só leitura | nenhuma |
| `notify` | ler e remover um aviso | só `handleNotification`, no servidor indicado pelo aviso |
| `download` | autenticação, preparo, gravação e cancelamento | só os 4 endereços de download, no servidor do código |

Ativar, desativar, apagar, renomear e zerar o chip ficam bloqueados em todos os modos.

## API

Todas as rotas exigem o PIN, quando configurado.

| Rota | Corpo | Função |
|---|---|---|
| `GET /api/esim/info` | | EID, perfis e memória livre |
| `POST /api/esim/enable` | `iccid`, `reset` | ativa um perfil |
| `POST /api/esim/nickname` | `iccid`, `nickname` | grava ou remove o apelido |
| `POST /api/esim/delete` | `iccid`, `confirm` | apaga um perfil desativado |
| `GET /api/esim/lpac` | | versão, suporte e instalação do lpac |
| `POST /api/esim/lpac/install` | | baixa o lpac |
| `GET /api/esim/notifications` | | avisos pendentes e comparação entre lpac e painel |
| `POST /api/esim/notifications/send` | `seqs` | envia os avisos escolhidos |
| `POST /api/esim/download` | `code`, `confirm`, `send_imei` | inicia o download |
| `POST /api/esim/download/decision` | `accept` | aceita ou recusa a prévia |
| `GET /api/esim/job` | | andamento da tarefa |

Download e envio de avisos rodam em segundo plano, uma tarefa por vez. Enquanto qualquer operação de eSIM está ativa, a telemetria do painel para de enviar comandos AT.

## Segurança e privacidade

- O código de ativação e o de confirmação não aparecem no registro nem são salvos pelo painel. Durante o download, eles são argumentos do processo do lpac e podem ser vistos por outros programas da mesma máquina.
- Muitos servidores de eSIM usam certificados da GSMA, que o sistema operacional não reconhece. Nesse caso a conexão continua sem essa verificação, e o registro informa.
  - No download, o próprio chip autentica o servidor.
  - No envio de avisos, ninguém confere a identidade do servidor. O endereço vem do chip e o aviso não contém código de ativação.
- O EID e os ICCIDs identificam o chip. Oculte-os ao publicar capturas de tela.

## O que foi testado

Ambiente: um NX620v com firmware 1.3.0, um cartão eUICC e o painel no Windows.

| Função | Aparelho real | Simulação |
|---|---|---|
| Ler EID, perfis e memória | sim | sim |
| Ativar perfil, nos dois sentidos | sim | sim |
| Apagar perfil | sim, uma vez | sim |
| Apelido | só regravando o valor existente | criar, trocar e remover |
| Enviar aviso | sim | sim |
| Baixar e instalar | sim, um perfil de cerca de 28 KB, com uns 95 s de gravação | sim |
| Cancelar, memória cheia, código recusado, resposta perdida | não | sim |

As simulações usaram o lpac real contra um chip e um servidor falsos. Elas não estão no repositório.

## Limitações conhecidas

- Linux e macOS não foram testados.
- Não há binário do lpac 2.2.1 para Linux ARM64. Lá, baixar perfis e tratar avisos ficam indisponíveis; o resto não depende dele.
- Só um cartão e um aparelho foram usados. Outros cartões, inclusive os citados como exemplo, podem responder de forma diferente.
- O console AT e outras telas do painel não são bloqueados durante um download. Evite usá-los até terminar.
- Fechar o painel no meio de uma instalação não foi testado.

## Próximos passos sugeridos

1. Levar as simulações para o repositório como testes automatizados.
2. Bloquear os outros comandos AT do painel enquanto houver um download em andamento.
3. Compilar o lpac para Linux ARM64, para uso em Raspberry Pi.
