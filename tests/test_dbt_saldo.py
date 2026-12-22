"""Roda o projeto dbt inteiro sobre uma camada bronze sintética e confere o saldo por estação.

Cobre o núcleo do resultado: sinal de chegadas e saídas, ponto mais baixo e mais alto do dia,
viagens que cruzam a meia-noite, viagens sem estação, bordas da janela, filtros de qualidade
e deduplicação. Também roda os 40 testes de dados do próprio projeto (dbt build).

Rodar: python -m pytest -q   (precisa de dbt-duckdb, já listado em requirements.txt)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
RAW_COLUMNS = [
    "ride_id", "rideable_type", "started_at", "ended_at",
    "start_station_name", "start_station_id", "end_station_name", "end_station_id",
    "start_lat", "start_lng", "end_lat", "end_lng", "member_casual",
]

# Estações inventadas: (nome, id, lat, lng). SEM_ESTACAO = bicicleta presa fora de estação.
A = ("Estacao A", "CHI00001", "41.880", "-87.630")
B = ("Estacao B", "CHI00002", "41.890", "-87.640")
C = ("Estacao C", "CHI00003", "41.900", "-87.650")
SEM_ESTACAO = ("", "", "41.910", "-87.660")
TESTE = ("Divvy TEST station", "TEST0001", "41.920", "-87.670")


def viagem(ride_id, inicio, fim, origem, destino, bike="classic_bike", rider="member"):
    return {
        "ride_id": ride_id, "rideable_type": bike, "started_at": inicio, "ended_at": fim,
        "start_station_name": origem[0], "start_station_id": origem[1],
        "end_station_name": destino[0], "end_station_id": destino[1],
        "start_lat": origem[2], "start_lng": origem[3], "end_lat": destino[2], "end_lng": destino[3],
        "member_casual": rider,
    }


# Arquivo mensal -> viagens. Horários em hora local de Chicago, como no arquivo publicado.
MESES = {
    "202511": [
        viagem("antes", "2025-10-31 23:55:00", "2025-11-01 00:05:00", A, B),  # começou antes da janela
    ],
    "202603": [
        viagem("v01", "2026-03-02 08:10:00", "2026-03-02 08:25:00", A, B),
        viagem("v02", "2026-03-02 08:30:00", "2026-03-02 08:50:00", A, B),
        viagem("v03", "2026-03-02 09:05:00", "2026-03-02 09:20:00", A, C, bike="electric_bike"),
        viagem("v04", "2026-03-02 17:00:00", "2026-03-02 17:15:00", B, A, rider="casual"),
        viagem("v05", "2026-03-02 23:50:00", "2026-03-03 00:10:00", B, A),  # cruza a meia-noite
        viagem("v06", "2026-03-03 10:00:00", "2026-03-03 10:20:00", SEM_ESTACAO, B, bike="electric_bike"),
        viagem("v07", "2026-03-03 11:00:00", "2026-03-03 11:30:00", A, SEM_ESTACAO, bike="electric_bike"),
        viagem("curta", "2026-03-03 12:00:00", "2026-03-03 12:00:30", A, A),
        viagem("longa", "2026-03-01 09:00:00", "2026-03-02 10:00:01", A, B),
        viagem("negativa", "2026-03-03 12:00:00", "2026-03-03 11:59:00", B, A),
        viagem("teste", "2026-03-03 13:00:00", "2026-03-03 13:20:00", TESTE, A),
    ],
    # A mesma viagem aparece nos arquivos de abril e de maio, como as 35 do arquivo real.
    "202604": [viagem("dup", "2026-04-30 23:50:00", "2026-05-01 00:10:00", A, B)],
    "202605": [viagem("dup", "2026-04-30 23:50:00", "2026-05-01 00:10:00", A, B)],
    "202610": [
        viagem("fim", "2026-10-31 23:50:00", "2026-11-01 00:10:00", A, B),  # termina depois da janela
    ],
}

GBFS = [
    {"gbfs_station_id": "g1", "short_name": "CHI00001", "name": A[0], "capacity": 3},
    {"gbfs_station_id": "g2", "short_name": "CHI00002", "name": B[0], "capacity": 10},
    {"gbfs_station_id": "g9", "short_name": None, "name": "Suporte publico", "capacity": 0},
]


def grava_bronze(raiz: Path) -> None:
    con = duckdb.connect()
    colunas = ", ".join(f"CAST(v['{c}'] AS VARCHAR) AS {c}" for c in RAW_COLUMNS)
    for mes, viagens in MESES.items():
        pasta = raiz / "trips" / f"month={mes}"
        pasta.mkdir(parents=True)
        con.execute(
            f"""COPY (
                    SELECT {colunas}, '{mes}-divvy-tripdata.zip' AS source_zip,
                           '{mes}-divvy-tripdata.csv' AS source_file, '{mes}' AS source_month,
                           TIMESTAMP '2026-12-01 00:00:00' AS loaded_at_utc
                    FROM (SELECT unnest(?) AS v)
                ) TO '{pasta / 'trips.parquet'}' (FORMAT parquet)""",
            [viagens],
        )
    pasta = raiz / "stations"
    pasta.mkdir(parents=True)
    linhas = [dict(s, lat=41.8, lon=-87.6, snapshot_utc="2026-12-04T00:00:00+00:00") for s in GBFS]
    con.execute("CREATE TEMP TABLE gbfs AS SELECT * FROM (SELECT unnest(?, recursive := true))", [linhas])
    con.execute(f"COPY gbfs TO '{pasta / 'station_information.parquet'}' (FORMAT parquet)")


def dbt_executavel() -> str | None:
    vizinho = Path(sys.executable).with_name("dbt.exe" if os.name == "nt" else "dbt")
    return str(vizinho) if vizinho.exists() else shutil.which("dbt")


@pytest.fixture(scope="module")
def armazem(tmp_path_factory):
    """Roda `dbt build` (modelos e testes de dados) e devolve uma conexão ao DuckDB resultante."""
    dbt = dbt_executavel()
    if dbt is None:
        pytest.skip("dbt não instalado (pip install -r requirements.txt)")
    raiz = tmp_path_factory.mktemp("bronze")
    grava_bronze(raiz)
    env = dict(
        os.environ,
        BRONZE_PATH=(raiz / "trips").as_posix(),
        BRONZE_STATIONS_PATH=(raiz / "stations").as_posix(),
        DUCKDB_PATH=(raiz / "warehouse.duckdb").as_posix(),
        DBT_SEND_ANONYMOUS_USAGE_STATS="False",
    )
    alvo = raiz / "target"
    resultado = subprocess.run(
        [dbt, "build", "--profiles-dir", ".", "--target-path", str(alvo), "--log-path", str(raiz / "logs")],
        cwd=ROOT / "dbt", env=env, capture_output=True, text=True, timeout=300,
    )
    assert resultado.returncode == 0, resultado.stdout[-3000:] + resultado.stderr[-3000:]
    execucao = json.loads((alvo / "run_results.json").read_text(encoding="utf-8"))
    con = duckdb.connect(str(raiz / "warehouse.duckdb"), read_only=True)
    yield con, execucao["results"]
    con.close()


def consulta(con, sql, params=None):
    cursor = con.execute(sql, params or [])
    nomes = [d[0] for d in cursor.description]
    return [dict(zip(nomes, linha)) for linha in cursor.fetchall()]


def test_os_40_testes_de_dados_do_projeto_passam(armazem):
    _, resultados = armazem
    testes = [r for r in resultados if r["unique_id"].startswith("test.")]
    assert len(testes) == 40
    assert {r["status"] for r in testes} == {"pass"}


def test_filtros_de_qualidade_e_deduplicacao(armazem):
    con, _ = armazem
    marcas = {r["ride_id"]: r["quality_flag"] for r in consulta(con, "SELECT ride_id, quality_flag FROM silver.trips")}
    assert "antes" not in marcas  # começou antes de 1/11/2025
    assert marcas["curta"] == "too_short"
    assert marcas["longa"] == "too_long"
    assert marcas["negativa"] == "negative_duration"
    assert marcas["teste"] == "test_station"
    assert marcas["fim"] == "ok"
    dup = consulta(con, "SELECT source_month FROM silver.trips WHERE ride_id = 'dup'")
    assert dup == [{"source_month": "202604"}]  # uma cópia só, a do primeiro arquivo


def test_saldo_hora_a_hora_e_ponto_mais_baixo(armazem):
    con, _ = armazem
    linhas = consulta(con, """
        SELECT station_id, flow_date, departures, arrivals, net_flow,
               lowest_running_net, highest_running_net, daily_swing
        FROM gold.station_daily_balance
        WHERE flow_date IN ('2026-03-02', '2026-03-03') AND departures + arrivals > 0
        ORDER BY station_id, flow_date""")
    dia2, dia3 = date(2026, 3, 2), date(2026, 3, 3)
    esperado = [
        # A: sai 2 às 8h e 1 às 9h (fica 3 abaixo), recebe 1 às 17h: fecha em -2.
        ("CHI00001", dia2, 3, 1, -2, -3, 0, 3),
        # A: recebe às 0h a viagem que saiu de B às 23h50 da véspera e sai 1 às 11h para fora de estação.
        ("CHI00001", dia3, 1, 1, 0, 0, 1, 1),
        # B: recebe 2 às 8h, sai 1 às 17h e 1 às 23h50.
        ("CHI00002", dia2, 2, 2, 0, 0, 2, 2),
        # B: recebe 1 às 10h de uma bicicleta que estava fora de estação.
        ("CHI00002", dia3, 0, 1, 1, 0, 1, 1),
        ("CHI00003", dia2, 0, 1, 1, 0, 1, 1),
    ]
    assert [tuple(l.values()) for l in linhas] == esperado


def test_viagem_que_cruza_a_meia_noite_conta_em_dias_diferentes(armazem):
    con, _ = armazem
    linhas = consulta(con, """
        SELECT station_id, flow_date, flow_hour, departures, arrivals
        FROM gold.station_hourly_flow
        WHERE (station_id = 'CHI00002' AND flow_date = '2026-03-02' AND flow_hour = 23)
           OR (station_id = 'CHI00001' AND flow_date = '2026-03-03' AND flow_hour = 0)
        ORDER BY flow_date""")
    assert [tuple(l.values()) for l in linhas] == [
        ("CHI00002", date(2026, 3, 2), 23, 1, 0),
        ("CHI00001", date(2026, 3, 3), 0, 0, 1),
    ]


def test_viagens_sem_estacao_nao_viram_estacao_nula(armazem):
    con, _ = armazem
    nulos = consulta(con, "SELECT count(*) AS n FROM gold.station_hourly_flow WHERE station_id IS NULL")
    assert nulos == [{"n": 0}]
    estacoes = {r["station_id"] for r in consulta(con, "SELECT DISTINCT station_id FROM gold.station_daily_balance")}
    assert estacoes == {"CHI00001", "CHI00002", "CHI00003"}  # a estação de teste fica de fora


def test_bordas_da_janela(armazem):
    con, _ = armazem
    calendario = consulta(con, """
        SELECT min(flow_date) AS primeiro, max(flow_date) AS ultimo, count(DISTINCT flow_date) AS dias
        FROM gold.station_daily_balance""")
    assert calendario == [{"primeiro": date(2025, 11, 1), "ultimo": date(2026, 10, 31), "dias": 365}]
    # A viagem que sai em 31/10/2026 às 23h50 conta como saída; a chegada, em 1/11, fica fora da janela.
    fim = consulta(con, """
        SELECT station_id, departures, arrivals FROM gold.station_daily_balance
        WHERE flow_date = '2026-10-31' AND departures + arrivals > 0""")
    assert fim == [{"station_id": "CHI00001", "departures": 1, "arrivals": 0}]
    depois = consulta(con, "SELECT count(*) AS n FROM gold.station_hourly_flow WHERE flow_date >= '2026-11-01'")
    assert depois == [{"n": 0}]


def test_prioridade_usa_capacidade_e_media_de_365_dias(armazem):
    con, _ = armazem
    linhas = {r["station_id"]: r for r in consulta(con, "SELECT * FROM gold.rebalancing_priority")}
    a = linhas["CHI00001"]
    assert a["days"] == 365
    assert a["capacity"] == 3
    # Só em 2/3 a variação do dia (3) chegou ao número de vagas (3).
    assert a["share_days_swing_over_capacity"] == pytest.approx(1 / 365)
    # Pontos mais baixos: -3 em 2/3, -1 em 30/4 e -1 em 31/10; nos outros dias, 0.
    assert a["avg_lowest_running_net"] == pytest.approx(-5 / 365)
    assert a["station_name"] == "Estacao A"


def test_perfil_por_hora_divide_pelo_numero_de_dias_uteis(armazem):
    con, _ = armazem
    uteis = sum(
        1 for i in range(365) if (date(2025, 11, 1) + timedelta(days=i)).isoweekday() < 6
    )
    linha = consulta(con, """
        SELECT avg_departures FROM gold.hourly_profile
        WHERE station_id = 'CHI00001' AND NOT is_weekend AND flow_hour = 8""")
    assert linha == [{"avg_departures": pytest.approx(2 / uteis)}]


def test_relatorio_roda_numa_janela_sem_estacao_movimentada(armazem):
    # Poucos dados: nenhuma estação chega a 10 saídas por dia e abril só tem viagem de membro.
    con, _ = armazem
    sys.path.insert(0, str(ROOT / "analysis"))
    import build_report

    dados = build_report.site_data(con)
    assert {"month": "2026-04", "member": 1, "casual": 0} in dados["monthly"]
    assert dados["dip"] == [] and dados["pendulum"] == []
    linhas = build_report.summary_numbers(con).splitlines()
    assert "- Estações movimentadas (>= 10 saídas/dia): 0" in linhas
    assert "- Delas, caem 5 ou mais bicicletas abaixo do estoque da manhã num dia médio: 0 (n/d)" in linhas
    assert "- Dias-estação em que a variação do dia passou da capacidade: 0 de 0 (n/d)" in linhas
