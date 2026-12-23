"""Testes do gerador do relatório (analysis/build_report.py) e dos números publicados.

Um DuckDB montado à mão, com só as colunas que o script lê, faz o papel do armazém.
Também confere que o README e as páginas citam os mesmos números do analysis/numbers.md.

Rodar: python -m pytest -q
"""
from __future__ import annotations

import json
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import build_report  # noqa: E402

LOOP_1, LOOP_2 = build_report.LOOP_STATIONS[:2]

TABELAS = f"""
CREATE SCHEMA staging; CREATE SCHEMA silver; CREATE SCHEMA gold;

-- 8 linhas na bronze, uma delas repetida entre dois arquivos mensais.
CREATE TABLE staging.stg_trips AS
SELECT * FROM (VALUES ('r1'), ('r1'), ('r2'), ('r3'), ('r4'), ('r5'), ('r6'), ('r7')) t(ride_id);

-- 7 viagens: 4 válidas (3 elétricas, 1 sem estação na chegada, 3 de membros), 2 curtas e 1 longa.
-- Sem horário nem estação: o saldo viagem a viagem tem um teste próprio.
CREATE TABLE silver.trips AS
SELECT *, CAST(NULL AS TIMESTAMP) AS started_at, CAST(NULL AS TIMESTAMP) AS ended_at,
       CAST(NULL AS VARCHAR) AS start_station_id, CAST(NULL AS VARCHAR) AS end_station_id FROM (VALUES
    ('r1', 'ok', 'electric_bike', true, true, 'member'),
    ('r2', 'ok', 'electric_bike', true, false, 'member'),
    ('r3', 'ok', 'electric_bike', true, true, 'casual'),
    ('r4', 'ok', 'classic_bike', true, true, 'member'),
    ('r5', 'too_short', 'classic_bike', true, true, 'member'),
    ('r6', 'too_short', 'classic_bike', true, true, 'member'),
    ('r7', 'too_long', 'classic_bike', true, true, 'casual')
) t(ride_id, quality_flag, rideable_type, has_start_station, has_end_station, rider_type);

CREATE TABLE silver.stations AS
SELECT * FROM (VALUES ('S1', 1), ('S2', 2), ('S3', 1)) t(station_id, name_variants);

CREATE TABLE silver.station_capacity AS
SELECT TIMESTAMP '2026-12-04 05:00:00' AS capacity_snapshot_utc;

-- S1 e S2 são do Loop. S3 tem a maior queda, mas poucas saídas. S4 não tem capacidade no GBFS.
-- Tipos como os do dbt: médias em DOUBLE e capacidade inteira. A variação média é a dos dias abaixo.
CREATE TABLE gold.rebalancing_priority (
    station_id VARCHAR, station_name VARCHAR, lat DOUBLE, lng DOUBLE, avg_daily_departures DOUBLE, avg_daily_net DOUBLE,
    avg_lowest_running_net DOUBLE, capacity BIGINT, avg_daily_swing DOUBLE, share_days_swing_over_capacity DOUBLE);
INSERT INTO gold.rebalancing_priority VALUES
    ('S1', '{LOOP_1}',            41.88, -87.63, 20.0, -1.0, -8.0, 15,   13.0, 0.30),
    ('S2', '{LOOP_2}',            41.88, -87.63, 12.0,  3.0, -2.0, 7,     5.0, 0.50),
    ('S3', 'Estacao Calma',       41.90, -87.70,  3.0,  0.5, -9.0, 20,  100.0, 0.00),
    ('S4', 'Estacao Sem Vagas',   41.80, -87.60, 10.0, -2.5, -5.0, NULL,  9.0, 0.00);

-- Variação de cada dia: S1 passa das 15 vagas em 1 de 2 dias; S2 chega às 7 vagas em 1 de 2 dias.
CREATE TABLE gold.station_daily_balance AS
SELECT *, DATE '2026-01-05' AS flow_date FROM (VALUES ('S1', 16), ('S1', 10), ('S2', 7), ('S2', 3), ('S3', 100), ('S4', 9)) t(station_id, daily_swing);

-- Dias úteis do Loop às 7h e às 16h. O fim de semana e a estação S3 não entram no pêndulo.
CREATE TABLE gold.hourly_profile (
    station_id VARCHAR, is_weekend BOOLEAN, flow_hour BIGINT, avg_arrivals DOUBLE, avg_departures DOUBLE, avg_net_flow DOUBLE);
INSERT INTO gold.hourly_profile VALUES
    ('S1', false, 7, 10.0, 2.0, 8.0), ('S2', false, 7, 5.0, 1.0, 4.0),
    ('S1', false, 16, 1.0, 6.0, -5.0), ('S2', false, 16, 1.0, 4.0, -3.0),
    ('S1', true, 7, 100.0, 0.0, 100.0), ('S3', false, 7, 50.0, 0.0, 50.0);

CREATE TABLE gold.daily_ridership AS
SELECT CAST(d AS DATE) AS trip_date, rider_type, trips FROM (VALUES
    ('2026-01-05', 'member', 10), ('2026-01-20', 'member', 5), ('2026-01-05', 'casual', 3),
    ('2026-02-01', 'member', 7), ('2026-02-01', 'casual', 1)
) t(d, rider_type, trips);
"""


@pytest.fixture
def armazem(tmp_path):
    caminho = tmp_path / "warehouse.duckdb"
    with duckdb.connect(str(caminho)) as con:
        con.execute(TABELAS)
    con = duckdb.connect(str(caminho), read_only=True)
    yield caminho, con
    con.close()


def test_numeros_do_relatorio(armazem):
    _, con = armazem
    linhas = build_report.summary_numbers(con).splitlines()
    for esperada in [
        "- Linhas na camada bronze: 8",
        "- Duplicatas exatas entre arquivos mensais: 1",
        "- Viagens na janela (prata): 7; válidas: 4 (57.1%)",
        "- Estações: 3; com mais de um nome: 1",
        "- Estações com viagens válidas (gold.rebalancing_priority): 4",
        "- Viagens de bicicleta elétrica: 75.0%; sem estação em uma das pontas: 25.0%",
        "- Viagens de membros: 75.0%",
        "- Estações movimentadas (>= 10 saídas/dia): 3",  # o corte inclui a estação com 10 saídas
        "- Delas, caem 5 ou mais bicicletas abaixo do estoque da manhã num dia médio: 2 (67%)",
        "- Dessas 2, com saldo diário entre -2 e +2: 1",
        "- Com o saldo medido viagem a viagem, e não no fim de cada hora, caem 5 ou mais: 0 (0%)",
        "- Loop (5 estações), dias úteis: pico de entrada +12.0/h, pico de saída -8.0/h",
        "- Capacidade (GBFS, retrato de 2026-12-04): 2 das 3 estações movimentadas",
        "- Dias-estação em que a variação do dia passou da capacidade: 2 de 4 (50.0%)",
        "- Estações com pelo menos um desses dias: 2; com 10% ou mais dos dias: 2",
    ]:
        assert esperada in linhas
    # Marcações em ordem decrescente de contagem.
    i = linhas.index("- Viagens na janela (prata): 7; válidas: 4 (57.1%)")
    assert linhas[i + 1:i + 4] == ["  - ok: 4", "  - too_short: 2", "  - too_long: 1"]
    i = linhas.index("- Estações com mais dias acima da capacidade:")
    assert linhas[i + 1:i + 3] == [
        f"  - {LOOP_2}: 7 vagas, variação média 5.0, 50.0% dos dias",
        f"  - {LOOP_1}: 15 vagas, variação média 13.0, 30.0% dos dias",
    ]
    # Maiores quedas: só estações movimentadas (a S3 cai mais, mas fica de fora).
    i = linhas.index("- Maiores quedas no meio do dia:")
    assert linhas[i + 1:] == [
        f"  - {LOOP_1}: saldo diário -1.00, ponto mais baixo -8.00",
        "  - Estacao Sem Vagas: saldo diário -2.50, ponto mais baixo -5.00",
        f"  - {LOOP_2}: saldo diário +3.00, ponto mais baixo -2.00",
        f"- A de maior queda, {LOOP_1}, tem 15 vagas; a variação do dia passou da capacidade em 30.0% dos dias",
    ]


def test_variacao_media_arredonda_uma_vez(tmp_path):
    # 11 dias com média exata 93/11 = 8,4545. A Gold guarda o valor exato; quando guardava 8.45,
    # arredondar de novo dava 8.4 no numbers.md e 8,5 na página.
    caminho = tmp_path / "warehouse.duckdb"
    with duckdb.connect(str(caminho)) as con:
        con.execute(TABELAS)
        con.execute("DELETE FROM gold.station_daily_balance WHERE station_id = 'S2'")
        con.execute("INSERT INTO gold.station_daily_balance SELECT 'S2', unnest([8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 13]), DATE '2026-01-05'")
        con.execute("UPDATE gold.rebalancing_priority SET avg_daily_swing = 93 / 11.0 WHERE station_id = 'S2'")
    with duckdb.connect(str(caminho), read_only=True) as con:
        tabela = {c["station"]: c["swing"] for c in build_report.site_data(con)["capacity"]}
        linhas = build_report.summary_numbers(con).splitlines()
    assert tabela[LOOP_2] == 8.5
    assert f"  - {LOOP_2}: 7 vagas, variação média 8.5, 50.0% dos dias" in linhas


def test_saldo_viagem_a_viagem_ve_a_queda_dentro_da_hora():
    # Janela de 2 dias. No primeiro, saem 10 bicicletas da S1 às 8h05 e voltam 10 às 8h40: o saldo da hora é zero,
    # mas a queda é de 10, ou 5 por dia na média. A S2 perde 8 (média 4) e a S3 perde 20, mas é pouco movimentada.
    with duckdb.connect() as con:
        con.execute("""
            CREATE SCHEMA silver; CREATE SCHEMA gold;
            CREATE TABLE gold.station_daily_balance AS
            SELECT unnest([DATE '2026-01-05', DATE '2026-01-06']) AS flow_date;
            CREATE TABLE gold.rebalancing_priority AS
            SELECT * FROM (VALUES ('S1', 10.0), ('S2', 10.0), ('S3', 3.0)) t(station_id, avg_daily_departures);
            CREATE TABLE silver.trips (quality_flag VARCHAR, start_station_id VARCHAR, end_station_id VARCHAR,
                                       started_at TIMESTAMP, ended_at TIMESTAMP);
            INSERT INTO silver.trips SELECT 'ok', 'S1', NULL, '2026-01-05 08:05', '2026-01-05 09:00' FROM range(10);
            INSERT INTO silver.trips SELECT 'ok', NULL, 'S1', '2026-01-05 08:00', '2026-01-05 08:40' FROM range(10);
            INSERT INTO silver.trips SELECT 'ok', 'S2', NULL, '2026-01-05 08:05', '2026-01-05 09:00' FROM range(8);
            INSERT INTO silver.trips SELECT 'too_short', 'S2', NULL, '2026-01-05 08:05', '2026-01-05 08:05' FROM range(9);
            INSERT INTO silver.trips SELECT 'ok', 'S3', NULL, '2026-01-05 08:05', '2026-01-05 09:00' FROM range(20);
        """)
        assert build_report.busy_stations_dipping_by_trip(con) == 1


def test_dados_dos_graficos(armazem):
    _, con = armazem
    dados = build_report.site_data(con)
    assert dados["pendulum"] == [
        {"hour": 7, "arrivals": 15.0, "departures": 3.0, "net": 12.0},
        {"hour": 16, "arrivals": 2.0, "departures": 10.0, "net": -8.0},
    ]
    # A S3 é pouco movimentada. A S1 cai 8 e termina em -1 (o saldo do dia esconde); a S4 cai 5 e termina em -2,5.
    assert [(s["station"], s["group"]) for s in dados["stations"]] == [
        (LOOP_1, "hidden"), (LOOP_2, "other"), ("Estacao Sem Vagas", "visible")]
    assert [d["station"] for d in dados["dip"]] == [LOOP_1, "Estacao Sem Vagas", LOOP_2]
    assert dados["dip"][0] == {"station": LOOP_1, "net": -1.0, "low": -8.0, "capacity": 15}
    assert [c["station"] for c in dados["capacity"]][:2] == [LOOP_2, LOOP_1]
    assert dados["monthly"] == [
        {"month": "2026-01", "member": 15, "casual": 3},
        {"month": "2026-02", "member": 7, "casual": 1},
    ]


def test_main_grava_data_js_numbers_md_e_exportacoes(armazem, tmp_path, monkeypatch):
    caminho, con = armazem
    con.close()
    raiz = tmp_path / "repo"
    for pasta in ("app", "analysis", "dbt"):
        (raiz / pasta).mkdir(parents=True)
    monkeypatch.chdir(tmp_path)  # main() troca de pasta; o monkeypatch volta para a original
    monkeypatch.setattr(build_report, "ROOT", raiz)
    monkeypatch.setattr(build_report, "WAREHOUSE", caminho)
    monkeypatch.setattr(build_report, "EXPORTS", raiz / "data" / "exports")
    build_report.main()

    texto = (raiz / "app" / "data.js").read_text(encoding="utf-8")
    assert texto.startswith("// Generated by analysis/build_report.py")
    prefixo = "window.BIKES = "
    json_bruto = texto.splitlines()[1]
    assert json_bruto.startswith(prefixo) and json_bruto.endswith(";")
    dados = json.loads(json_bruto[len(prefixo):-1])
    assert set(dados) == {"pendulum", "stations", "dip", "capacity", "monthly"}
    assert (raiz / "analysis" / "numbers.md").read_text(encoding="utf-8").startswith("# Números do relatório")
    exportados = sorted(p.name for p in (raiz / "data" / "exports").iterdir())
    assert exportados == [f"{t}.parquet" for t in sorted(
        ["rebalancing_priority", "hourly_profile", "daily_ridership", "station_daily_balance"])]


def test_estacoes_do_loop_sao_as_citadas_na_legenda():
    nomes = [n.replace("&", "&amp;") for n in build_report.LOOP_STATIONS]
    assert len(nomes) == 5
    for pagina in ("app/index.html", "app/en/index.html"):
        html = (ROOT / pagina).read_text(encoding="utf-8")
        for nome in nomes:
            assert nome in html, (pagina, nome)


def numeros_publicados() -> dict[str, str]:
    """Lê o analysis/numbers.md versionado (gerado pelo pipeline com os dados reais)."""
    texto = (ROOT / "analysis" / "numbers.md").read_text(encoding="utf-8")
    achar = lambda padrao: re.search(padrao, texto).groups()  # noqa: E731
    n = {}
    n["ok"], n["ok_pct"] = achar(r"válidas: ([\d,]+) \(([\d.]+)%\)")
    n["curtas"], = achar(r"too_short: ([\d,]+)")
    n["longas"], = achar(r"too_long: ([\d,]+)")
    n["ebike"], n["sem_estacao"] = achar(r"elétrica: ([\d.]+)%; sem estação em uma das pontas: ([\d.]+)%")
    n["membros"], = achar(r"membros: ([\d.]+)%")
    n["movimentadas"], = achar(r"movimentadas \(>= 10 saídas/dia\): (\d+)")
    n["caem5"], n["caem5_pct"] = achar(r"num dia médio: (\d+) \((\d+)%\)")
    n["por_viagem"], n["por_viagem_pct"] = achar(r"caem 5 ou mais: (\d+) \((\d+)%\)")
    n["equilibradas"], = achar(r"entre -2 e \+2: (\d+)")
    n["pico_entrada"], n["pico_saida"] = achar(r"pico de entrada \+([\d.]+)/h, pico de saída -([\d.]+)/h")
    n["dias_limite"], n["dias"], n["dias_pct"] = achar(r"capacidade: ([\d,]+) de ([\d,]+) \(([\d.]+)%\)")
    n["estacoes10"], = achar(r"com 10% ou mais dos dias: (\d+)")
    n["pior_saldo"], n["pior_baixo"] = achar(r"Indiana Ave & Roosevelt Rd: saldo diário -([\d.]+), ponto mais baixo -([\d.]+)")
    n["com_viagens"], = achar(r"Estações com viagens válidas \(gold\.rebalancing_priority\): ([\d,]+)")
    n["pior_vagas"], n["pior_limite"] = achar(
        r"Indiana Ave & Roosevelt Rd, tem (\d+) vagas; a variação do dia passou da capacidade em ([\d.]+)% dos dias")
    return n


def pt(valor: str) -> str:
    """6,130,112 -> 6.130.112 e 97.4 -> 97,4 (formato do README em português)."""
    return valor.replace(",", "_").replace(".", ",").replace("_", ".")


def test_readme_e_paginas_citam_os_numeros_do_numbers_md():
    n = numeros_publicados()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    readme_pt, readme_en = readme.split("## English")
    pagina_pt = (ROOT / "app" / "index.html").read_text(encoding="utf-8")
    pagina_en = (ROOT / "app" / "en" / "index.html").read_text(encoding="utf-8")
    for texto in (readme_pt, readme_en, pagina_pt, pagina_en):
        assert f"{n['por_viagem']} " in texto and f"({n['por_viagem_pct']}%)" in texto
    trechos_pt = [
        f"{n['caem5']} ({n['caem5_pct']}%)", f"Em {n['equilibradas']} delas",
        f"Das {n['movimentadas']} estações movimentadas",
        f"{pt(n['dias_limite'])} de {pt(n['dias'])} dias-estação ({pt(n['dias_pct'])}%)",
        f"Isso se concentra em {n['estacoes10']} estações",
        f"{pt(n['pico_entrada'])} bicicletas por hora", f"até {pt(n['pico_saida'])} por hora",
        f"{pt(n['ebike'])}% das viagens válidas", f"{pt(n['sem_estacao'])}% não têm estação",
        f"{pt(n['membros'])}% foram de membros",
        f"{pt(n['curtas'])} com menos de 60 segundos", f"{pt(n['longas'])} com mais de 24 horas",
        f"As {pt(n['ok'])} restantes ({pt(n['ok_pct'])}%)",
        f"{pt(n['pior_saldo'])} bicicletas a menos", f"chega a {pt(n['pior_baixo'])} abaixo",
    ]
    for trecho in trechos_pt:
        assert trecho in readme_pt, trecho
    trechos_en = [
        f"{n['caem5']} ({n['caem5_pct']}%)", f"For {n['equilibradas']} of them",
        f"{n['dias_limite']} of {n['dias']} station-days ({n['dias_pct']}%)",
        f"{n['pico_entrada']} more bikes per hour", f"{n['pior_saldo']} bikes short", f"{n['pior_baixo']} below",
    ]
    for trecho in trechos_en:
        assert trecho in readme_en, trecho
    for trecho in [f"{n['movimentadas']} estações", f"{n['caem5']} ({n['caem5_pct']}%)", pt(n["ok"]),
                   f"{pt(n['dias_limite'])} de {pt(n['dias'])} dias-estação ({pt(n['dias_pct'])}%)",
                   f"até {pt(n['pico_entrada'])} bicicletas", f"{pt(n['membros'])}% das viagens válidas",
                   f"{pt(n['com_viagens'])} estações com viagens",
                   f"tem {n['pior_vagas']} vagas e passou do limite em {pt(n['pior_limite'])}% dos dias"]:
        assert trecho in pagina_pt, trecho
    for trecho in [f"{n['movimentadas']} stations", f"{n['caem5']} ({n['caem5_pct']}%)", n["ok"],
                   f"{n['dias_limite']} of {n['dias']} station-days ({n['dias_pct']}%)",
                   f"up to {n['pico_entrada']} more bikes", f"{n['com_viagens']} stations with trips",
                   f"has {n['pior_vagas']} docks and went over the limit on {n['pior_limite']}% of days"]:
        assert trecho in pagina_en, trecho


def test_mapa_da_pagina_bate_com_o_numbers_md():
    """Os números ao lado do mapa são a contagem dos pontos do data.js e somam as estações do numbers.md."""
    n = numeros_publicados()
    js = (ROOT / "app" / "data.js").read_text(encoding="utf-8").splitlines()[1]
    grupos = [s["group"] for s in json.loads(js[len("window.BIKES = "):-1])["stations"]]
    conta = [grupos.count(g) for g in ("hidden", "visible", "other")]
    assert (len(grupos), conta[0] + conta[1], conta[0]) == (int(n["movimentadas"]), int(n["caem5"]), int(n["equilibradas"]))
    for pagina in ("app/index.html", "app/en/index.html"):
        html = (ROOT / pagina).read_text(encoding="utf-8")
        lista = html.split('class="numeros-mapa"')[1].split("</ul>")[0]
        assert [int(v) for v in re.findall(r"<b>(\d+)</b>", lista)] == conta, pagina


def test_tabela_de_capacidade_da_pagina_bate_com_o_numbers_md():
    """A tabela da página sai do data.js, e o navegador arredonda para 1 casa como abaixo (8.45 vira 8,5)."""
    na_pagina = lambda v: str(Decimal(repr(v)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))  # noqa: E731
    texto = (ROOT / "analysis" / "numbers.md").read_text(encoding="utf-8")
    linhas = re.findall(r"  - (.+): (\d+) vagas, variação média ([\d.]+), ([\d.]+)% dos dias", texto)
    js = (ROOT / "app" / "data.js").read_text(encoding="utf-8").splitlines()[1]
    tabela = {c["station"]: c for c in json.loads(js[len("window.BIKES = "):-1])["capacity"]}
    assert len(linhas) == 5
    for nome, vagas, variacao, dias in linhas:
        c = tabela[nome]
        assert (str(c["capacity"]), na_pagina(c["swing"]), na_pagina(c["share"] * 100)) == (vagas, variacao, dias), nome
