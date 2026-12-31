# Viaweb Protocol

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/Ordine/Viaweb-Protocol?logo=github&style=flat-square)](https://github.com/Ordine/Viaweb-Protocol/stargazers)
[![Latest tag](https://img.shields.io/github/v/tag/Ordine/Viaweb-Protocol?sort=semver&style=flat-square)](https://github.com/Ordine/Viaweb-Protocol/tags)
[![PyPI version](https://img.shields.io/pypi/v/viaweb-protocol?style=flat-square)](https://pypi.org/project/viaweb-protocol/)

Implementação independente, em Python, do protocolo de comunicação utilizado
pelos sistemas VIAWEB. O projeto oferece uma biblioteca para integração e uma
CLI chamada **pyViaweb** para consultar e operar instalações autorizadas.

> Este projeto não é oficial nem afiliado à VIAWEB. Use-o somente em centrais e
> módulos que você administra ou para os quais possui autorização.

## Recursos

- Direct UDP com autenticação `AuthNum` e AES-CBC;
- Bridge HTTPS para encaminhamento de pacotes Direct;
- Cloud HTTPS;
- consulta de recursos, partições e zonas;
- status de partições e zonas;
- eventos locais e eventos Cloud;
- armamento, desarmamento e verificação de senha;
- biblioteca Python e CLI documentada.

## Instalação

Requer Python 3.10 ou superior.

Instale a versão publicada no [PyPI](https://pypi.org/project/viaweb-protocol/):

```powershell
python -m pip install viaweb-protocol
```

As dependências (`cryptography` e `requests`) são instaladas
automaticamente. Para trabalhar no código-fonte, clone o repositório e instale
em modo editável:

```powershell
git clone https://github.com/Ordine/Viaweb-Protocol.git
cd Viaweb-Protocol
python -m pip install -e .
```

> [!TIP]
> **Dica:** depois da instalação, execute `pyViaweb --help` para ver todos os
> comandos disponíveis. Se o executável não estiver no `PATH`, use
> `python -m pyViaweb --help`.

Execute os testes:

```powershell
python -m unittest discover -s tests -v
```

## Publicação no PyPI

O workflow [`publish-pypi.yml`](.github/workflows/publish-pypi.yml) publica
automaticamente no PyPI quando uma nova tag de versão é enviada ao GitHub. A
tag deve seguir o formato `vMAJOR.MINOR.PATCH` e corresponder à versão definida
em `pyproject.toml`.

Antes da primeira publicação automática, configure uma única vez o **Trusted
Publisher** no PyPI:

1. Acesse o projeto [`viaweb-protocol`](https://pypi.org/project/viaweb-protocol/)
   no PyPI e abra
   **Manage → Publishing**;
2. Adicione um publisher do tipo **GitHub**;
3. Informe o proprietário `Ordine`;
4. Informe o repositório `Viaweb-Protocol`;
5. Informe o workflow `publish-pypi.yml`;
6. Informe o ambiente `pypi`.

Depois, para publicar uma nova versão:

```powershell
# Atualize version em pyproject.toml, por exemplo para 1.0.1
python -m unittest discover -s tests -v
git add pyproject.toml
git commit -m "Release 1.0.1"
git push origin main
git tag -a v1.0.1 -m "Release 1.0.1"
git push origin v1.0.1
```

O GitHub Actions executará os testes, validará a versão, criará o wheel e o
source distribution e fará a publicação usando OIDC, sem armazenar token do
PyPI no repositório.

## CLI pyViaweb

Após instalar o pacote, há duas formas equivalentes de executar a CLI:

```powershell
pyViaweb --help
python -m pyViaweb --help
```

O comando `python -m pyViaweb` funciona porque o pacote instalado contém o
módulo `pyViaweb.__main__`. A distribuição Python chama-se `viaweb-protocol`,
o módulo da biblioteca chama-se `viaweb_protocol` e o executável chama-se
`pyViaweb`.

### Comandos disponíveis

| Comando | Função |
|---|---|
| `resources` | Descobre quantidades de usuários, zonas, partições, PGMs e sirenes |
| `partitions` | Lista as partições disponíveis |
| `zones` | Lista as zonas disponíveis |
| `partition-status` | Consulta o estado armado/disparado das partições |
| `status` | Consulta o status geral: recursos/periféricos, partições e zonas |
| `zone-status` | Consulta somente zonas abertas, disparadas e flags auxiliares |
| `events` | Consulta eventos do buffer local do equipamento |
| `cloud-events` | Consulta eventos armazenados no VIAWEB Cloud |
| `verify-password` | Verifica a senha e retorna o usuário reconhecido |
| `arm` | Arma uma ou mais partições |
| `disarm` | Desarma uma ou mais partições |

Exemplos completos, incluindo descrição dos argumentos, estão em
[`docs/commands.md`](docs/commands.md).

## Uso da biblioteca Python

Importe a biblioteca pelo módulo `viaweb_protocol`:

```python
from viaweb_protocol import ViawebClient, ViawebConfig

config = ViawebConfig(
    serial="12345678",
    key="00112233445566778899AABBCCDDEEFF",
    host="192.168.1.50",
    transport="udp",
)

with ViawebClient(config) as client:
    resources = client.resources()
    partitions = client.list_partitions()
    zones = client.list_zones()
    partition_status = client.partition_status()
    zone_status = client.zone_status(first=1, count=resources.zones)
    events = client.recent_events(limit=10)
    general_status = client.status(resources)
```

O exemplo executável em [`examples/basic_usage.py`](examples/basic_usage.py)
mostra como serializar os resultados em JSON e consultar todas essas
informações.

> [!TIP]
> **Dica:** comece a integração consultando `resources()`. A resposta informa
> quantas zonas e partições existem e ajuda a definir os parâmetros das
> consultas seguintes.

`client.status()` executa o status geral do equipamento e retorna um
`AlarmStatus` com `resources`, `partitions` e `zones`. Para consultar somente
as zonas, use `client.zone_status()`; para somente as partições, use
`client.partition_status()`.

### Configurações de transporte

#### UDP local

```python
config = ViawebConfig(
    serial="SERIAL",
    key="CHAVE_AES",
    host="IP_DO_MODULO",
    transport="udp",
)
```

#### Bridge

```python
config = ViawebConfig(
    serial="SERIAL",
    key="CHAVE_AES",
    host="DNS_DO_ALARME",
    transport="bridge",
)
```

#### Cloud

```python
config = ViawebConfig(
    serial="SERIAL",
    installation="IDENTIFICADOR_CLOUD",
    token_fcm="TOKEN_FCM",
    social_payload={"tokenUser": "TOKEN_USER"},
    transport="cloud",
)
```

`token-fcm` e `token-user` pertencem à sessão autorizada do aplicativo. Não
publique tokens, chaves AES ou senhas no código-fonte.

## Protocolo implementado

### Direct UDP

- Porta padrão: UDP `1733`;
- cabeçalho: tipo, versão `0x0101`, serial de 8 bytes e `AuthNum` de 3 bytes;
- criptografia: AES-128-CBC sem padding PKCS#7;
- IV fixo:

```text
3dc5e89ab75fcade1aaa6a4102b1ac4b
```

Serviços principais:

| Serviço | Função |
|---:|---|
| `0x20` | recursos |
| `0x30` | status de zonas |
| `0x32` | status de partições |
| `0x0D` | eventos locais |
| `0x06` | execução de comandos |

Subcomandos de execução:

| Subcomando | Função |
|---:|---|
| `0x09` | verificar senha |
| `0x10` | armar partições |
| `0x20` | desarmar partições |
| `0x11` | inibir zonas |

### Bridge e Cloud

Bridge encaminha pacotes Direct criptografados por HTTPS até o DNS do
equipamento. Cloud usa a instalação cadastrada e a conexão mantida pela
central com o serviço VIAWEB.

## Dados necessários

- **Serial:** etiqueta do equipamento ou configuração autorizada;
- **Chave AES Direct:** função 570 da instalação;
- **Host UDP:** IP do módulo na rede local;
- **Instalação Cloud:** identificador retornado pelo serviço Cloud;
- **Tokens Cloud:** sessão autenticada do aplicativo autorizado.

O projeto não cria nem contorna autenticação social. Para obter acesso Cloud,
use o fluxo oficial de cadastro e autenticação do aplicativo.

> [!WARNING]
> Nunca publique chaves AES, senhas ou tokens Cloud. Use variáveis de ambiente
> ou arquivos locais ignorados pelo Git.

## Estrutura do projeto

```text
src/viaweb_protocol/   Biblioteca Python e arquivo viaweb-protocol.py
src/pyViaweb/          CLI e entrada python -m pyViaweb
examples/              Exemplos de uso da biblioteca
docs/                  Guia de comandos da CLI
tests/                 Testes automatizados
```

## GitHub Topics

Os tópicos abaixo ajudam a localizar o projeto por produto, equipamento,
tecnologia e área de aplicação. No GitHub, os termos foram normalizados para
minúsculas e hífens:

- **Ecossistema VIAWEB:** `viaweb`, `viaweb-protocol`, `viawebservice`,
  `viaweb-direct`, `viaweb-cloud`, `viaweb-mobile`, `viaweb-studio`,
  `viaweb-smart`, `viaweb-comunicacao`, `viaweb-conexao`;
- **Equipamentos:** `modulo-ip-mini`, `vw16z`, `vw8z`, `central-de-alarme`;
- **Aplicação e tecnologia:** `seguranca-eletronica`,
  `monitoramento-de-alarmes`, `automacao-residencial`, `comunicacao-ip`,
  `aes-cbc`, `python`.

## Star History

Acompanhe a evolução de estrelas do projeto:

[![Star History Chart](https://api.star-history.com/svg?repos=Ordine/Viaweb-Protocol&type=Date)](https://star-history.com/#Ordine/Viaweb-Protocol&Date)

## Licença

Copyright 2026 Eduardo Ordine.

Distribuído sob a [Apache License 2.0](LICENSE). Consulte também o arquivo
[`NOTICE`](NOTICE).
