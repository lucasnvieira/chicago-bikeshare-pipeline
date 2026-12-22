# Rebalanceamento de bicicletas em Chicago

**Pergunta:** sem caminhões de reposição, quantas bicicletas cada estação precisa ter de manhã para não esvaziar durante o dia, e onde isso pesa mais?

Pipeline de dados com 12 meses de viagens públicas do sistema de bicicletas compartilhadas de Chicago (novembro de 2025 a outubro de 2026, 6,29 milhões de linhas). Python baixa os arquivos, DuckDB guarda as camadas, dbt transforma e testa, e o GitHub Actions roda tudo a cada alteração.

[Relatório com os resultados](https://lucasnvieira.github.io/chicago-bikeshare-pipeline/) · [Painel no Tableau Public](https://public.tableau.com/app/profile/lucas.vieira7949/viz/chicago_bikeshare_rebalancing/Chicagobikerebalancing) · [English below](#english)

## O que encontrei

- **O saldo do fim do dia engana.** Das 424 estações movimentadas (10 ou mais saídas por dia), 125 (29%) chegam, num dia médio, a 5 ou mais bicicletas abaixo do estoque da manhã, medindo o saldo no fim de cada hora. Em 108 delas o saldo diário fica entre -2 e +2, ou seja, um relatório de saldo diário as marcaria como equilibradas.
- **O pior caso é Indiana Ave & Roosevelt Rd:** termina o dia com 2,68 bicicletas a menos, mas no ponto mais baixo chega a 14,35 abaixo do estoque da manhã.
- **O tamanho da estação importa mais do que o tamanho da queda.** Cruzando com a capacidade de cada estação (feed GBFS), em 2.949 de 153.300 dias-estação (1,9%) a diferença entre o ponto mais alto e o mais baixo do dia chegou ao número de vagas. Nesses dias nenhum estoque inicial evita uma estação vazia ou cheia. Isso se concentra em 16 estações, que chegam ao limite em 10% ou mais dos dias. A pior é Ogden Ave & Chicago Ave, com 7 vagas, em 67,1% dos dias. Para essas, ampliar a estação pode custar menos do que repor com caminhão todo dia.
- **O Loop funciona como um pêndulo.** Em dias úteis, cinco estações da área de escritórios recebem até 39,6 bicicletas por hora a mais do que saem às 7h e perdem até 29,3 por hora a mais do que chegam às 16h. A reposição tem hora certa: retirar bicicletas no fim da manhã e devolver antes das 15h.
- **Contexto:** 71,4% das viagens válidas foram de bicicleta elétrica, 32,5% não têm estação em uma das pontas (bicicleta presa em suporte público) e 64,7% foram de membros.

Todos os números saem de [`analysis/numbers.md`](analysis/numbers.md), gerado pelo próprio pipeline.

## Arquitetura

```
arquivos mensais (S3 público) + feed GBFS de estações → ingest.py → bronze (Parquet, texto como publicado)
    → dbt: staging (tipos) → silver (viagens deduplicadas e marcadas, estações)
    → gold (fluxo por estação e hora, saldo diário, ranking de rebalanceamento)
    → testes de qualidade → relatório (app/) e exportação para BI
```

O painel no Tableau Public usa duas tabelas agregadas geradas por `analysis/export_tableau.py` (uma linha por estação e uma por estação, tipo de dia e hora). Nenhuma viagem individual sai do pipeline, e o download dos dados no painel está desligado.

| Camada | Modelo | O que faz |
|---|---|---|
| bronze | `data/bronze/trips/month=YYYYMM` | Um Parquet por mês, todas as colunas como texto, com arquivo de origem e hora da carga |
| staging | `stg_trips` | Tipos corretos, sem remover linhas |
| silver | `trips` | Uma linha por viagem, deduplicada, dentro da janela, com `quality_flag` em vez de exclusão silenciosa |
| silver | `stations` | Uma linha por estação: nome mais usado e coordenadas medianas |
| gold | `valid_trips` | Uma linha por viagem válida: fonte única para total de viagens, medianas e proporções |
| gold | `station_hourly_flow` | Saídas e chegadas por estação, dia e hora, só nas horas com movimento |
| silver | `station_capacity` | Vagas por estação, do feed GBFS |
| gold | `station_daily_balance` | Saldo do dia, pontos mais baixo e mais alto do saldo acumulado e a variação entre eles |
| gold | `rebalancing_priority` | Uma linha por estação, com o saldo no fim do dia, com que frequência corre risco de esvaziar e o ranking |
| gold | `hourly_profile`, `daily_ridership` | Perfis por hora e série diária para o dashboard |
| métricas | `models/metrics` | Nove métricas oficiais no MetricFlow (viagens, mediana, proporções, saldo), com a regra escrita uma vez só |

## Decisões sobre os dados

- **O ponto mais baixo do dia, não só o saldo final.** Somo chegadas menos saídas hora a hora e guardo o menor valor. É esse número que diz quantas bicicletas precisam estar na estação de manhã.
- **Saldo no fim de cada hora.** Uma queda que se recupera dentro da mesma hora não aparece, então a medida é conservadora. Refazendo a conta viagem a viagem, 143 das 424 estações movimentadas (34%) caem 5 ou mais bicicletas, em vez de 125 (29%).
- **Duplicatas entre arquivos.** Os arquivos mensais se sobrepõem nas bordas: 35 viagens que cruzaram a meia-noite de 30 de abril aparecem nos arquivos de abril e de maio. Fico com uma cópia.
- **Nome de arquivo errado na origem.** O zip de janeiro de 2026 contém um arquivo chamado `202501-divvy-tripdata.csv`, mas as viagens são de janeiro de 2026. A ingestão não confia no nome interno e registra os dois.
- **Mudança de formato do `ride_id`.** Até setembro de 2026 era hexadecimal com 16 caracteres; em outubro passou a ser numérico, com 13 a 19 dígitos. Por isso o campo fica como texto.
- **Aspas dentro de nomes.** Há estações como `Public Rack - Senka "Edward Duke" Park`, então a leitura do CSV define aspas e escape explicitamente.
- **Viagens marcadas, não apagadas.** 159.006 com menos de 60 segundos (falsa partida ou troca de bicicleta), 5.128 com mais de 24 horas, 29 com duração negativa e 13 de uma estação de teste. As 6.130.112 restantes (97,4%) entram nas análises.
- **Estações com mais de um nome.** 55 ids aparecem com 2 ou 3 nomes. Fico com o nome mais usado.

## Testes de qualidade

Cada coluna da camada gold tem descrição, tipo garantido por contrato do dbt e uma regra de agregação (`config.meta.aggregation`), que diz se ela pode ser somada, se só vale como média ou se precisa ser calculada nas viagens.

São 40 testes de dados e 2 testes unitários no `dbt build`. Além deles, `tests/test_validacoes_pegam_erros.py` recoloca onze erros no código, um de cada vez, e exige que o build falhe em todos.

Os testes de dados cobrem unicidade e não nulos nas chaves, valores aceitos, ligação com a tabela de estações e dez regras próprias, entre elas:

- reconciliação entre bronze e silver (nenhuma viagem perdida);
- duração válida para toda viagem marcada como `ok`;
- totais de saídas e de chegadas na tabela de fluxo iguais aos das viagens válidas.

O GitHub Actions roda o pipeline completo com um mês (janeiro de 2026) a cada push e publica o relatório da pasta `app/` no GitHub Pages.

## Teste com um agente de IA

Em [`agent_eval/`](agent_eval/README.md), o mesmo agente responde a 15 perguntas usando a silver, a gold anterior, a gold atual ou as métricas. A gold atual e as métricas acertaram 45 de 45, mas o teste não prova que elas superam a silver: as diferenças vieram de perguntas que permitiam mais de uma leitura. O melhor resultado foi ter achado dois problemas na própria gold: médias arredondadas antes do corte e a falta de aviso sobre o saldo por hora.

## Como rodar

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
./run_pipeline.sh 2025-11 2026-10   # cerca de 250 MB de download
```

Os dados não ficam no repositório: a licença do Divvy permite análise e publicação de estudos, mas não a redistribuição dos dados como conjunto. Fonte: [Divvy System Data](https://divvybikes.com/system-data), sob a [Divvy Data License Agreement](https://divvybikes.com/data-license-agreement). Este projeto não tem vínculo com a Divvy, a Lyft nem a cidade de Chicago.

## Contexto

Em 2026 fiz projetos com estes mesmos dados na nuvem, como parte de cursos da Udacity: um esquema estrela no Azure Synapse e um lakehouse com Delta Lake no Azure Databricks. Também construí um lakehouse com Apache Iceberg, AWS Glue e Athena. Aqui refiz a ideia com uma stack local e aberta, para que qualquer pessoa reproduza o resultado sem conta de nuvem, e com uma pergunta de operação no centro.

## Limitações e próximos passos

- A capacidade vem de um retrato atual do feed GBFS (dezembro de 2026). Se alguma estação mudou de tamanho durante o ano, o resultado dela muda.
- O saldo considera só viagens de clientes. A reposição que a operação já faz não aparece nos dados, então o resultado mostra a demanda de reposição, não o estoque real.
- Um modelo de previsão por estação e hora permitiria planejar a rota do dia seguinte.

## Uso de IA

Usei o Claude Code (Anthropic) como ferramenta neste projeto, para escrever o código e revisar o texto. Eu defini o tema e a pergunta, orientei o trabalho e revisei os resultados.

---

## English

**Question:** without rebalancing trucks, how many bikes does each station need in the morning so it does not run empty during the day, and where does this matter most?

A data pipeline over 12 months of public trips from Chicago's bike-share system (November 2025 to October 2026, 6.29 million rows). Python downloads the files, DuckDB stores the layers, dbt transforms and tests them, and GitHub Actions runs everything on each change.

[Report in English](https://lucasnvieira.github.io/chicago-bikeshare-pipeline/en/)

**Findings**

- **The end-of-day balance is misleading.** Of the 424 busy stations (10 or more departures a day), 125 (29%) fall, on an average day, 5 or more bikes below their morning stock, with the balance measured at the end of each hour. Trip by trip, it would be 143 (34%), because dips that recover within the hour also count. For 108 of them, the daily net stays between -2 and +2, so a daily balance report would call them balanced.
- **The worst case is Indiana Ave & Roosevelt Rd:** it ends the day 2.68 bikes short, but its lowest point is 14.35 below the morning stock.
- **Station size matters more than the size of the dip.** Joined with dock capacity (GBFS feed), on 2,949 of 153,300 station-days (1.9%) the gap between the day's highest and lowest point reached the number of docks, so no starting stock could avoid an empty or full station. This concentrates in 16 stations that reach the limit on 10% or more of days. The worst is Ogden Ave & Chicago Ave, with 7 docks, on 67.1% of days.
- **The Loop works like a pendulum.** On weekdays, five office-area stations gain up to 39.6 more bikes per hour than leave at 7 a.m. and lose up to 29.3 more per hour than arrive at 4 p.m.

**AI agent test:** in [`agent_eval/`](agent_eval/README.md) (in Portuguese), the same agent answers 15 questions from the silver layer, the previous gold, the current gold or MetricFlow metrics. The current gold and the metrics got 45 of 45, but the test does not prove they beat silver: the differences came from questions with more than one valid reading. It did find two flaws in the gold layer itself, both now fixed or documented.

**Stack:** Python, DuckDB, dbt (40 data tests, 2 unit tests, enforced contracts), Parquet, GitHub Actions, HTML/SVG, Tableau. **Interactive dashboard:** [Tableau Public](https://public.tableau.com/app/profile/lucas.vieira7949/viz/chicago_bikeshare_rebalancing/Chicagobikerebalancing). **Data:** [Divvy System Data](https://divvybikes.com/system-data), downloaded at run time and not redistributed, under the [Divvy Data License Agreement](https://divvybikes.com/data-license-agreement). No affiliation with Divvy, Lyft or the City of Chicago.

**AI use:** I used Claude Code (Anthropic) as a tool in this project, to write the code and review the text. I set the topic and the question, guided the work and reviewed the results.
