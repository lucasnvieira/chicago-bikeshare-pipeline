"""Export the two aggregate tables used by the Tableau Public dashboard.

Inputs:  data/warehouse.duckdb (built by dbt)
Outputs: data/exports/tableau_estacoes.csv (one row per station)
         data/exports/tableau_estacao_hora.csv (station x weekday/weekend x hour)
Usage:   python analysis/export_tableau.py

Aggregates only, no trip-level rows. The files stay outside the repository (data/ is ignored),
and the published workbook keeps "allow download" off: the Divvy license does not allow
redistributing the data as a stand-alone dataset.
"""
from __future__ import annotations

import os
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
EXPORTS = ROOT / "data" / "exports"
# Stations with fewer departures than this barely move and only add noise to the map.
MIN_DAILY_DEPARTURES = 1

STATIONS = f"""
SELECT
    station_id                          AS id_estacao,
    station_name                        AS estacao,
    lat,
    lng                                 AS lon,
    capacity                            AS vagas,
    CASE end_of_day_role
        WHEN 'ends_lower' THEN 'Esvazia'
        WHEN 'ends_higher' THEN 'Enche'
        ELSE 'Equilibrada'
    END                                 AS papel,
    round(avg_daily_departures, 2)      AS saidas_dia,
    round(avg_daily_arrivals, 2)        AS chegadas_dia,
    round(avg_daily_net, 2)             AS saldo_dia,
    round(avg_weekday_net, 2)           AS saldo_dia_util,
    round(avg_weekend_net, 2)           AS saldo_fim_de_semana,
    -- Not rounded: the workbook compares it with -5, and -4.997 would round into the group.
    avg_lowest_running_net              AS ponto_mais_baixo,
    round(avg_daily_swing, 2)           AS variacao_dia,
    round(share_days_swing_over_capacity, 3) AS dias_acima_capacidade
FROM gold.rebalancing_priority
WHERE avg_daily_departures >= {MIN_DAILY_DEPARTURES}
  AND lat IS NOT NULL
"""

HOURLY = f"""
-- Zero-filled grid: hours without any trip still appear, so the hourly line never skips a point.
WITH estacoes AS (
    SELECT station_id FROM gold.rebalancing_priority
    WHERE avg_daily_departures >= {MIN_DAILY_DEPARTURES} AND lat IS NOT NULL
),
grade AS (
    SELECT e.station_id, w.is_weekend, h.flow_hour
    FROM estacoes AS e
    CROSS JOIN (VALUES (false), (true)) AS w(is_weekend)
    CROSS JOIN (SELECT unnest(range(24)) AS flow_hour) AS h
)
SELECT
    g.station_id                                            AS id_estacao,
    CASE WHEN g.is_weekend THEN 'Fim de semana' ELSE 'Dia útil' END AS tipo_dia,
    g.flow_hour                                             AS hora,
    round(coalesce(p.avg_arrivals, 0), 3)                   AS chegadas,
    round(coalesce(p.avg_departures, 0), 3)                 AS saidas,
    round(coalesce(p.avg_net_flow, 0), 3)                   AS saldo
FROM grade AS g
LEFT JOIN gold.hourly_profile AS p
    ON p.station_id = g.station_id AND p.is_weekend = g.is_weekend AND p.flow_hour = g.flow_hour
"""


def main() -> None:
    os.chdir(ROOT / "dbt")  # the staging view uses a path relative to the dbt folder
    EXPORTS.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    for name, sql in [("tableau_estacoes", STATIONS), ("tableau_estacao_hora", HOURLY)]:
        target = EXPORTS / f"{name}.csv"
        con.execute(f"COPY ({sql}) TO '{target}' (HEADER, DELIMITER ',')")
        rows = con.execute(f"SELECT count(*) FROM read_csv('{target}')").fetchone()[0]
        print(f"{target.name}: {rows:,} rows")


if __name__ == "__main__":
    main()
