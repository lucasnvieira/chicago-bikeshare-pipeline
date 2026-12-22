# Um agente acerta mais com uma Gold bem feita?

Protótipo de estudo. O mesmo agente (Claude Code) responde às mesmas 15 perguntas em quatro condições, e só muda o que ele enxerga:

| Condição | O que o agente recebe |
|---|---|
| A | Tabelas silver |
| B | Tabelas gold antes da revisão |
| C | Tabelas gold depois da revisão, com contratos e descrições |
| D | Métricas do MetricFlow, sem escrever SQL |

O agente não tem outras ferramentas, memória nem configurações do projeto. A correção é feita por regra, sem IA como juiz: **certa**, **errada sem aviso** ou **recusada**.

```bash
pip install -r agent_eval/requirements.txt
python agent_eval/prepare.py          # dados, as duas versões da gold, os quatro bancos e o gabarito
python agent_eval/run_eval.py --pilot # 10 perguntas abertas x 4 condições = 40 respostas
python agent_eval/run_eval.py --runs 3 # 15 perguntas x 4 condições x 3 vezes = 180 respostas
```

## Resultado (22/12/2026, Claude Sonnet 5.6, esforço médio, 180 respostas)

| Condição | Certas | Fora do gabarito | Recusadas |
|---|---|---|---|
| A. Silver | 38 de 45 | 7 | 0 |
| B. Gold anterior | 39 de 45 | 0 | 6 |
| C. Gold revisada | 45 de 45 | 0 | 0 |
| D. Métricas | 45 de 45 | 0 | 0 |

**O teste não prova que a gold revisada faz o agente errar menos que a silver.** As 7 respostas fora do gabarito vieram das perguntas 7, 10 e 11, que permitiam outra leitura, e são defensáveis. Sem essas três perguntas, A, C e D acertam 36 de 36. As 6 recusas de B eram a atitude certa: aquela versão não permite calcular a mediana por viagem.

O que aparece é outra coisa: com a gold revisada e com as métricas, a definição é sempre a mesma. Com a silver, a mesma pergunta recebeu respostas diferentes de uma rodada para outra.

O teste também achou dois problemas na gold revisada:

- **Médias arredondadas antes do corte.** Duas estações com média de -4,997 contavam como -5. Corrigido antes da rodada completa: são 125 estações, e não 127.
- **Saldo medido no fim de cada hora, sem aviso.** Na pergunta 10, a silver respondeu 143, contando viagem a viagem, e o gabarito é 125. As duas contas estão certas para o que medem. As descrições passaram a dizer isso depois do teste.

## Limites

São 15 perguntas sobre uma base só, então o resultado vale para este projeto. O gabarito usa as definições da gold revisada, o que favorece C e D. As cinco perguntas marcadas com `held_out` ficam fora do piloto. A pergunta 10 foi reescrita depois do piloto, porque permitia duas leituras. As reservadas foram escritas pela mesma pessoa que revisou a gold e as métricas, então reduzem o risco de ajuste à prova, mas não o eliminam.
