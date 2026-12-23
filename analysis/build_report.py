"""Build the data for the GitHub Pages report and the list of numbers quoted in it.

Inputs:  data/warehouse.duckdb (built by dbt)
Outputs: app/data.js (small aggregates drawn by app/app.js; no trip-level rows)
         analysis/numbers.md (every number quoted in the README and the report)
         data/exports/*.parquet (gold tables for a BI dashboard; not committed)
Usage:   python analysis/build_report.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
EXPORTS = ROOT / "data" / "exports"

# Busy station: at least 10 departures on an average day. Smaller stations swing too little to matter for trucks.
BUSY_DEPARTURES = 10
# Loop office-area stations used to show the weekday commute pendulum (top fillers on weekdays).
LOOP_STATIONS = [
    "Franklin St & Monroe St", "Wells St & Madison St", "LaSalle St & Jackson Blvd",
    "Franklin St & Jackson Blvd", "Dearborn St & Madison St",
]
# The gold layer keeps full precision; the numbers are rounded here, once, when they are shown.
SWING = "round(avg_daily_swing, 1)"


def site_data(con: duckdb.DuckDBPyConnection) -> dict:
    """Aggregates for the station map, the three charts and the capacity table of the report."""
    rows = lambda sql, params=None: con.execute(sql, params or []).fetchall()  # noqa: E731
    pendulum = rows(
        """SELECT h.flow_hour, round(sum(h.avg_arrivals), 1), round(sum(h.avg_departures), 1), round(sum(h.avg_net_flow), 1)
        FROM gold.hourly_profile AS h JOIN gold.rebalancing_priority AS r USING (station_id)
        WHERE NOT h.is_weekend AND r.station_name IN (SELECT unnest(?)) GROUP BY 1 ORDER BY 1""",
        [LOOP_STATIONS],
    )
    # hidden: falls 5+ bikes during the day, but the end-of-day net looks balanced; visible: the net shows it too.
    stations = rows(
        f"""SELECT station_name, round(lat, 5), round(lng, 5), round(avg_daily_net, 2), round(avg_lowest_running_net, 2),
                  CASE WHEN avg_lowest_running_net > -5 THEN 'other'
                       WHEN abs(avg_daily_net) < 2 THEN 'hidden' ELSE 'visible' END
        FROM gold.rebalancing_priority WHERE avg_daily_departures >= {BUSY_DEPARTURES} ORDER BY station_id"""
    )
    dip = rows(
        f"""SELECT station_name, round(avg_daily_net, 2), round(avg_lowest_running_net, 2), capacity FROM gold.rebalancing_priority
        WHERE avg_daily_departures >= {BUSY_DEPARTURES} ORDER BY avg_lowest_running_net LIMIT 12"""
    )
    capacity = rows(
        f"""SELECT station_name, capacity, {SWING}, round(share_days_swing_over_capacity, 3) FROM gold.rebalancing_priority
        WHERE avg_daily_departures >= {BUSY_DEPARTURES} ORDER BY share_days_swing_over_capacity DESC LIMIT 8"""
    )
    monthly = rows(
        """SELECT strftime(date_trunc('month', trip_date), '%Y-%m'),
                  sum(trips) FILTER (WHERE rider_type = 'member'), sum(trips) FILTER (WHERE rider_type = 'casual')
        FROM gold.daily_ridership GROUP BY 1 ORDER BY 1"""
    )
    return {
        "pendulum": [{"hour": h, "arrivals": a, "departures": d, "net": n} for h, a, d, n in pendulum],
        "stations": [{"station": s, "lat": a, "lng": o, "net": n, "low": l, "group": g} for s, a, o, n, l, g in stations],
        "dip": [{"station": s, "net": n, "low": l, "capacity": c} for s, n, l, c in dip],
        "capacity": [{"station": s, "capacity": c, "swing": w, "share": p} for s, c, w, p in capacity],
        "monthly": [{"month": m, "member": int(a or 0), "casual": int(b or 0)} for m, a, b in monthly],
    }


def ratio(part, whole):
    """part / whole, or None when there is nothing to divide by (a short window can have no busy station)."""
    return part / whole if whole else None


def fmt(value, spec: str) -> str:
    """Format a number or a date, or write "n/d" when the window left nothing to compute."""
    return "n/d" if value is None else format(value, spec)


def busy_stations_dipping_by_trip(con: duckdb.DuckDBPyConnection) -> int:
    """Busy stations that fall 5 or more bikes on an average day when the balance moves at every trip.

    The gold layer adds the trips up by hour, so a dip that recovers within the hour does not show there.
    """
    return con.execute(
        f"""WITH window_days AS (
            SELECT min(flow_date) AS first_day, max(flow_date) AS last_day FROM gold.station_daily_balance
        ),
        moves AS (
            SELECT start_station_id AS station_id, started_at AS moved_at, -1 AS bikes FROM silver.trips
            WHERE quality_flag = 'ok' AND start_station_id IS NOT NULL
            UNION ALL
            SELECT end_station_id, ended_at, 1 FROM silver.trips
            WHERE quality_flag = 'ok' AND end_station_id IS NOT NULL
        ),
        balance AS (
            -- Default frame: moves at the same instant are added together.
            SELECT station_id, CAST(moved_at AS DATE) AS day,
                   sum(bikes) OVER (PARTITION BY station_id, CAST(moved_at AS DATE) ORDER BY moved_at) AS running
            FROM moves, window_days WHERE CAST(moved_at AS DATE) BETWEEN first_day AND last_day
        ),
        lowest AS (SELECT station_id, day, least(min(running), 0) AS low FROM balance GROUP BY ALL)
        SELECT count(*) FROM (
            SELECT r.station_id FROM lowest JOIN gold.rebalancing_priority AS r USING (station_id)
            WHERE r.avg_daily_departures >= {BUSY_DEPARTURES}
            GROUP BY r.station_id HAVING sum(low) / (SELECT last_day - first_day + 1 FROM window_days) <= -5)"""
    ).fetchone()[0]


def summary_numbers(con: duckdb.DuckDBPyConnection) -> str:
    """Every number used in the README and the report, computed from the warehouse."""
    one = lambda sql: con.execute(sql).fetchone()  # noqa: E731
    bronze_rows, = one("SELECT count(*) FROM staging.stg_trips")
    total, ok = one("SELECT count(*), count(*) FILTER (WHERE quality_flag = 'ok') FROM silver.trips")
    dup = bronze_rows - one("SELECT count(DISTINCT ride_id) FROM staging.stg_trips")[0]
    flags = con.execute("SELECT quality_flag, count(*) FROM silver.trips GROUP BY 1 ORDER BY 2 DESC").fetchall()
    stations, multi = one("SELECT count(*), count(*) FILTER (WHERE name_variants > 1) FROM silver.stations")
    ranked, = one("SELECT count(*) FROM gold.rebalancing_priority")
    busy, dip5 = one(
        f"""SELECT count(*), count(*) FILTER (WHERE avg_lowest_running_net <= -5)
        FROM gold.rebalancing_priority WHERE avg_daily_departures >= {BUSY_DEPARTURES}"""
    )
    dip5_balanced, = one(
        f"""SELECT count(*) FROM gold.rebalancing_priority
        WHERE avg_daily_departures >= {BUSY_DEPARTURES} AND avg_lowest_running_net <= -5
          AND abs(avg_daily_net) < 2"""
    )
    dip5_by_trip = busy_stations_dipping_by_trip(con)
    ebike, dockless = one(
        """SELECT avg(CASE WHEN rideable_type = 'electric_bike' THEN 1 ELSE 0 END),
                  avg(CASE WHEN NOT has_start_station OR NOT has_end_station THEN 1 ELSE 0 END)
           FROM silver.trips WHERE quality_flag = 'ok'"""
    )
    member, = one("SELECT avg(CASE WHEN rider_type = 'member' THEN 1 ELSE 0 END) FROM silver.trips WHERE quality_flag = 'ok'")
    peak_in, peak_out = con.execute(
        """SELECT max(net), min(net) FROM (
             SELECT h.flow_hour, sum(h.avg_net_flow) AS net
             FROM gold.hourly_profile AS h JOIN gold.rebalancing_priority AS r USING (station_id)
             WHERE NOT h.is_weekend AND r.station_name IN (SELECT unnest(?)) GROUP BY 1)""",
        [LOOP_STATIONS],
    ).fetchone()
    top = con.execute(
        f"""SELECT station_name, avg_daily_net, avg_lowest_running_net, capacity, share_days_swing_over_capacity
        FROM gold.rebalancing_priority
        WHERE avg_daily_departures >= {BUSY_DEPARTURES} ORDER BY avg_lowest_running_net LIMIT 3"""
    ).fetchall()
    with_cap, swing_days, all_days, swing_st, st10 = one(
        f"""SELECT
              count(DISTINCT r.station_id) FILTER (WHERE r.capacity IS NOT NULL),
              count(*) FILTER (WHERE b.daily_swing >= r.capacity),
              count(*) FILTER (WHERE r.capacity IS NOT NULL),
              count(DISTINCT r.station_id) FILTER (WHERE b.daily_swing >= r.capacity),
              (SELECT count(*) FROM gold.rebalancing_priority
               WHERE avg_daily_departures >= {BUSY_DEPARTURES} AND share_days_swing_over_capacity >= 0.10)
           FROM gold.station_daily_balance AS b
           JOIN gold.rebalancing_priority AS r USING (station_id)
           WHERE r.avg_daily_departures >= {BUSY_DEPARTURES}"""
    )
    snapshot, = one("SELECT max(capacity_snapshot_utc) FROM silver.station_capacity")
    swing_top = con.execute(
        f"""SELECT station_name, capacity, {SWING}, share_days_swing_over_capacity
        FROM gold.rebalancing_priority WHERE avg_daily_departures >= {BUSY_DEPARTURES}
        ORDER BY share_days_swing_over_capacity DESC LIMIT 5"""
    ).fetchall()
    deepest = []
    if top:
        name, _, _, cap, share = top[0]
        deepest = [f"- A de maior queda, {name}, não tem capacidade no GBFS" if cap is None else
                   f"- A de maior queda, {name}, tem {cap} vagas; a variação do dia passou da capacidade em {share:.1%} dos dias"]
    lines = [
        "# Números do relatório (gerado por analysis/build_report.py)", "",
        f"- Linhas na camada bronze: {bronze_rows:,}",
        f"- Duplicatas exatas entre arquivos mensais: {dup}",
        f"- Viagens na janela (prata): {total:,}; válidas: {ok:,} ({fmt(ratio(ok, total), '.1%')})",
        *[f"  - {flag}: {n:,}" for flag, n in flags],
        f"- Estações: {stations:,}; com mais de um nome: {multi}",
        f"- Estações com viagens válidas (gold.rebalancing_priority): {ranked:,}",
        f"- Viagens de bicicleta elétrica: {fmt(ebike, '.1%')}; sem estação em uma das pontas: {fmt(dockless, '.1%')}",
        f"- Viagens de membros: {fmt(member, '.1%')}",
        f"- Estações movimentadas (>= {BUSY_DEPARTURES} saídas/dia): {busy}",
        f"- Delas, caem 5 ou mais bicicletas abaixo do estoque da manhã num dia médio: {dip5} ({fmt(ratio(dip5, busy), '.0%')})",
        f"- Dessas {dip5}, com saldo diário entre -2 e +2: {dip5_balanced}",
        f"- Com o saldo medido viagem a viagem, e não no fim de cada hora, caem 5 ou mais: {dip5_by_trip} ({fmt(ratio(dip5_by_trip, busy), '.0%')})",
        f"- Loop (5 estações), dias úteis: pico de entrada {fmt(peak_in, '+.1f')}/h, pico de saída {fmt(peak_out, '+.1f')}/h",
        f"- Capacidade (GBFS, retrato de {fmt(snapshot, '%Y-%m-%d')}): {with_cap} das {busy} estações movimentadas",
        f"- Dias-estação em que a variação do dia passou da capacidade: {swing_days:,} de {all_days:,} ({fmt(ratio(swing_days, all_days), '.1%')})",
        f"- Estações com pelo menos um desses dias: {swing_st}; com 10% ou mais dos dias: {st10}",
        "- Estações com mais dias acima da capacidade:",
        *[f"  - {n}: {c} vagas, variação média {sw:.1f}, {p:.1%} dos dias" for n, c, sw, p in swing_top],
        "- Maiores quedas no meio do dia:",
        *[f"  - {name}: saldo diário {net:+.2f}, ponto mais baixo {low:+.2f}" for name, net, low, _, _ in top],
        *deepest,
    ]
    return "\n".join(lines) + "\n"


def export_for_tableau(con: duckdb.DuckDBPyConnection) -> None:
    """Write the gold tables used by the dashboard (aggregates only, no trip-level rows)."""
    EXPORTS.mkdir(parents=True, exist_ok=True)
    for table in ["rebalancing_priority", "hourly_profile", "daily_ridership", "station_daily_balance"]:
        con.execute(f"COPY gold.{table} TO '{EXPORTS / table}.parquet' (FORMAT parquet)")


def main() -> None:
    # The staging view points to the bronze files with a path relative to the dbt folder.
    os.chdir(ROOT / "dbt")
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    payload = json.dumps(site_data(con), ensure_ascii=False, separators=(",", ":"))
    (ROOT / "app" / "data.js").write_text(
        "// Generated by analysis/build_report.py from the gold layer. Aggregates only.\n"
        f"window.BIKES = {payload};\n",
        encoding="utf-8",
    )
    (ROOT / "analysis" / "numbers.md").write_text(summary_numbers(con), encoding="utf-8")
    export_for_tableau(con)
    print((ROOT / "analysis" / "numbers.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
