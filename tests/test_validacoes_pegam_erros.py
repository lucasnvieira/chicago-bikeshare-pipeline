"""Prova das validações: recoloca um erro de cada vez no projeto dbt e exige que o `dbt build` falhe.

Um teste que sempre passa não prova nada. Cada caso copia o projeto, troca um trecho do código por uma versão
errada e confere que a validação esperada é a que reclama. Usa a mesma camada bronze sintética de test_dbt_saldo.

Rodar: python -m pytest -q tests/test_validacoes_pegam_erros.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_dbt_saldo import ROOT, dbt_executavel, grava_bronze  # noqa: E402

GOLD = "models/gold/"
# nome: (arquivo, trecho certo, trecho errado, validação que precisa falhar)
ERROS = {
    "capacidade desconhecida vira 0%": (
        GOLD + "rebalancing_priority.sql", "CASE WHEN any_value(capacity) IS NOT NULL", "CASE WHEN true",
        "priority_keeps_unknown_capacity_and_midday_drain"),
    "queda do meio do dia medida pelo saldo final": (
        GOLD + "rebalancing_priority.sql", "-lowest_running_net >= capacity / 2.0", "-net_flow >= capacity / 2.0",
        "priority_keeps_unknown_capacity_and_midday_drain"),
    "sinal do saldo invertido": (
        GOLD + "station_hourly_flow.sql", "coalesce(a.arrivals, 0) - coalesce(d.departures, 0)",
        "coalesce(d.departures, 0) - coalesce(a.arrivals, 0)", "assert_daily_balance_matches_hourly_flow"),
    "dias sem movimento somem da média": (
        GOLD + "station_daily_balance.sql", "LEFT JOIN {{ ref('station_hourly_flow') }}",
        "INNER JOIN {{ ref('station_hourly_flow') }}", "assert_station_grids_are_complete"),
    "horas sem viagem somem do perfil": (
        GOLD + "hourly_profile.sql", "LEFT JOIN totals", "INNER JOIN totals", "assert_station_grids_are_complete"),
    "hora do ponto mais baixo trocada pela do mais alto": (
        GOLD + "station_daily_balance.sql", "arg_min(flow_hour, (running_net, flow_hour))",
        "arg_max(flow_hour, (running_net, flow_hour))", "daily_balance_finds_the_lowest_hour"),
    "viagens inválidas entram na Gold": (
        GOLD + "valid_trips.sql", "WHERE quality_flag = 'ok'", "WHERE true", "assert_ridership_matches_valid_trips"),
    "viagem duplicada entre arquivos": (
        "models/silver/trips.sql", "QUALIFY row_number() OVER (PARTITION BY ride_id ORDER BY source_month) = 1", "",
        "unique_trips_ride_id"),
    "média arredondada antes do corte": (
        GOLD + "rebalancing_priority.sql", "avg(lowest_running_net) ", "round(avg(lowest_running_net), 2) ",
        "assert_averages_are_not_rounded"),
    "coluna renomeada sem aviso": (
        GOLD + "daily_ridership.sql", "AS trips,", "AS n_trips,", "daily_ridership"),
    "coluna sem descrição": (
        GOLD + "_gold.yml", 'description: "Number of valid trips."', 'description: ""', "assert_gold_is_documented"),
}


@pytest.fixture(scope="module")
def bronze(tmp_path_factory):
    raiz = tmp_path_factory.mktemp("bronze_erros")
    grava_bronze(raiz)
    return raiz


@pytest.mark.parametrize("nome", ERROS)
def test_erro_recolocado_derruba_o_build(nome, bronze, tmp_path):
    dbt = dbt_executavel()
    if dbt is None:
        pytest.skip("dbt não instalado (pip install -r requirements.txt)")
    arquivo, certo, errado, validacao = ERROS[nome]
    projeto = tmp_path / "dbt"
    shutil.copytree(ROOT / "dbt", projeto, ignore=shutil.ignore_patterns("target", "logs"))
    alvo = projeto / arquivo
    codigo = alvo.read_text(encoding="utf-8")
    assert codigo.count(certo) == 1, f"trecho não encontrado uma única vez em {arquivo}"
    alvo.write_text(codigo.replace(certo, errado), encoding="utf-8")
    env = dict(
        os.environ,
        BRONZE_PATH=(bronze / "trips").as_posix(),
        BRONZE_STATIONS_PATH=(bronze / "stations").as_posix(),
        DUCKDB_PATH=(tmp_path / "warehouse.duckdb").as_posix(),
        DBT_SEND_ANONYMOUS_USAGE_STATS="False",
    )
    resultado = subprocess.run(
        [dbt, "build", "--profiles-dir", "."], cwd=projeto, env=env, capture_output=True, text=True, timeout=300,
    )
    assert resultado.returncode != 0, "o build passou com o erro dentro"
    execucao = json.loads((projeto / "target" / "run_results.json").read_text(encoding="utf-8"))
    falhas = [r["unique_id"] for r in execucao["results"] if r["status"] in ("fail", "error")]
    assert any(validacao in f for f in falhas), falhas
