# Pacotes de dados de mercado

O Cotinga distribui os arquivos de referência em ZIPs versionados no
[GitHub Releases](https://github.com/brdsio/cotinga/releases/tag/dados-1.0.0).
O manifesto `backend/public-data.lock.json` fixa a versão e o SHA-256 de
cada pacote. A instalação descompacta os arquivos em `backend/public_data`,
uma pasta local ignorada pelo Git. A imagem Docker instala a mesma versão
durante a montagem.

| Pacote | Fonte e conteúdo da primeira versão |
|---|---|
| `cotinga-b3_history.zip` | B3, fechamentos COTAHIST de 1995 a 2025 |
| `cotinga-cvm.zip` | CVM, formulários cadastrais e documentos de companhias de 2022 a 2025 e informes mensais de FIIs de 2017 a 2025 |
| `cotinga-cvm_funds.zip` | CVM, cotas diárias de 2015 a out/2025 |
| `cotinga-bcb_ifdata.zip` | Banco Central, instituições e conglomerados de mar/2000 a jun/2026 |
| `cotinga-corporate_debt.zip` | CVM, CRIs e CRAs de 2019 a 2025. ANBIMA, preços indicativos de 2026. SND, cadastro de debêntures |

Cada pacote inclui um `FONTES.txt` com a atribuição. As bases da CVM e do
Banco Central são distribuídas sob a [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
Os dados históricos da B3 e da ANBIMA/SND são distribuídos com autorização.

## Instalar

Na pasta `backend`:

```sh
uv run python -m app.sources.data_packages install
```

Na partida, com a sincronização ligada, o Cotinga copia para o cache só os
arquivos que estão faltando. A aplicação atualiza o cache a partir das
[fontes de mercado](dados-de-mercado.md). A cópia em
`backend/public_data` serve de ponto de partida, inclusive para
reinstalações. Sem os pacotes, o Cotinga consulta as fontes na primeira
rodada. A ANBIMA disponibiliza preços indicativos por poucos dias, por isso
vale manter uma cópia do histórico já baixado.

## Atualizar e publicar

Na pasta `backend`, instale a versão anterior e exporte os arquivos novos
ou diferentes do cache. Sem argumento, a exportação usa a pasta `data`.

```sh
uv run python -m app.sources.data_packages install
uv run python -m app.sources.public_data export
uv run python -m app.sources.data_packages pack 1.1.0 /tmp/cotinga-dados-1.1.0
```

A exportação lê somente os arquivos de mercado reconhecidos. COTAHIST vai
para o pacote quando o ano termina e o arquivo foi montado depois disso;
CVM, CRI e CRA têm de ser de anos encerrados. Cotas anuais até 2020 entram
sempre; cotas mensais devem ter mais de doze meses na montagem e na
exportação. O IF.data entra se foi montado mais de 183 dias após o fim do
trimestre. Os indicativos da ANBIMA e o cadastro do SND entram também no
ano corrente. COTAHIST, cotas e IF.data precisam estar no formato aceito
pelo código.

Publique os ZIPs com a tag `dados-1.1.0`, como pré-release, e atualize
`backend/public-data.lock.json` com o manifesto gerado. A pré-release
mantém as versões de dados fora do aviso de atualização do aplicativo.

```sh
gh release create dados-1.1.0 /tmp/cotinga-dados-1.1.0/*.zip \
  --repo brdsio/cotinga --prerelease --latest=false \
  --title 'Dados de mercado 1.1.0' --notes 'Atualização dos pacotes de dados.'
cp /tmp/cotinga-dados-1.1.0/public-data.lock.json public-data.lock.json
```
