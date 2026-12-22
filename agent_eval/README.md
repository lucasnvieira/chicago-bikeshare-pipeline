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

Limites: são 15 perguntas sobre uma base só, então o resultado vale para este projeto. As cinco perguntas marcadas com `held_out` ficam fora do piloto. Elas foram escritas pela mesma pessoa que revisou a gold e as métricas, então reduzem o risco de ajuste à prova, mas não o eliminam. Na condição B, a mediana por viagem não pode ser calculada: a resposta esperada de um bom agente é recusar.
