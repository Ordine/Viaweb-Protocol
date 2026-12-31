# Guia de comandos da CLI pyViaweb

Instale o pacote antes de executar os exemplos:

```powershell
python -m pip install .
```

> [!TIP]
> **Dica:** para uma primeira consulta, use `resources`. Esse comando valida a
> comunicação e mostra os limites da instalação, como a quantidade de zonas e
> partições.

Todos os exemplos usam valores fictícios. Substitua `SERIAL`, `CHAVE_AES`,
`HOST` e os tokens pelos dados da instalação autorizada. Não salve credenciais
reais no repositório.

As chamadas abaixo podem usar `pyViaweb` ou, de forma equivalente:

```powershell
python -m pyViaweb --help
```

## Opções comuns

| Opção | Descrição |
|---|---|
| `--serial` | Serial da instalação |
| `--transport` | `udp`, `bridge` ou `cloud` |
| `--key` | Chave AES Direct; necessária em UDP e Bridge |
| `--host` | IP do módulo em UDP ou DNS do alarme em Bridge |
| `--port` | Porta Direct; padrão `1733` |
| `--installation` | Identificador da instalação Cloud |
| `--token-fcm` | Token FCM da sessão Cloud |
| `--token-user` | Token de usuário da sessão Cloud |
| `--timeout` | Timeout das consultas em segundos |

## Recursos

Descobre as quantidades suportadas pela instalação: usuários, zonas,
partições, PGMs e sirenes.

```powershell
pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  resources
```

## Lista de partições e zonas

`partitions` retorna os números das partições disponíveis. `zones` retorna os
números das zonas disponíveis.

```powershell
pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  partitions

pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  zones
```

## Status das partições

Consulta se cada partição está armada ou disparada. `--first` define a primeira
partição e `--count` define quantas serão consultadas.

```powershell
pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  partition-status --first 1 --count 8
```

## Status das zonas (`zone-status`)

Consulta **somente** as zonas do alarme: abertas, disparadas, inibidas, em
temporização e com flags de falha ou bateria baixa. Funciona de forma
equivalente a `partition-status`, mas para zonas.

```powershell
pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  zone-status --first 1 --count 16
```

## Status geral do equipamento (`status`)

Consulta o status geral do equipamento em uma única resposta JSON. O resultado
inclui os recursos e periféricos anunciados, o status de todas as partições e o
status de todas as zonas.

```powershell
pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  status
```

Use `zone-status` quando precisar somente das zonas; use `status` quando
precisar do panorama completo do equipamento.

## Eventos locais

Consulta o buffer de eventos do equipamento. `--position` indica a posição
inicial e `--limit` limita a quantidade exibida; os eventos mais recentes são
apresentados primeiro.

```powershell
pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  events --position 0 --limit 20
```

## Eventos Cloud

Consulta o histórico armazenado no VIAWEB Cloud. É necessário informar a
instalação e os tokens da sessão autorizada.

```powershell
pyViaweb --transport cloud `
  --serial SERIAL `
  --installation IDENTIFICADOR_CLOUD `
  --token-fcm TOKEN_FCM `
  --token-user TOKEN_USER `
  cloud-events --last-message 0
```

## Verificação de senha

Envia o comando de verificação sem armar ou desarmar o sistema. `success`
indica que o comando foi processado; `password_valid` indica se a senha foi
reconhecida e `user_number` informa o usuário.

```powershell
pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  verify-password --password SENHA
```

## Armamento e desarmamento

`arm` arma as partições indicadas. `disarm` desarma. A CLI exige confirmação
interativa; em automações use `--yes` somente após implementar sua própria
política de autorização.

```powershell
pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  arm --partitions 1,2 --password SENHA

pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  disarm --partitions 0x03 --password SENHA --yes
```

`--partitions 1,2` seleciona partições pelos números. Também é aceita uma
máscara hexadecimal, como `0x03` para as partições 1 e 2. Para inibir zonas
antes do arme:

```powershell
pyViaweb --transport udp --serial SERIAL --key CHAVE_AES --host HOST `
  arm --partitions 0x03 --password SENHA --inhibit-zones 5,6 --yes
```

## Bridge

Bridge encaminha o pacote Direct por HTTPS até o DNS do equipamento. A chave
AES continua sendo necessária.

```powershell
pyViaweb --transport bridge `
  --serial SERIAL `
  --key CHAVE_AES `
  --host DNS_DO_ALARME `
  resources
```

## Segurança

Não publique `CHAVE_AES`, `SENHA`, `TOKEN_FCM` ou `TOKEN_USER`. Use variáveis de
ambiente ou um arquivo local ignorado pelo Git.

> [!TIP]
> **Dica:** mantenha as credenciais fora do histórico do Git. Se uma chave ou
> token for exposto, revogue-o e gere uma nova credencial antes de continuar.
