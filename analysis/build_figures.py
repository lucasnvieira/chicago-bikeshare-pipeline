"""Build the report figures and the summary numbers from the gold layer.

Inputs:  data/warehouse.duckdb (built by dbt)
Outputs: docs/img/*.png (figures for the GitHub Pages report)
         docs/numbers.md (every number quoted in the report, regenerated on each run)
         data/exports/*.parquet (gold tables for the Tableau dashboard; not committed)
Usage:   python analysis/build_figures.py
"""
from __future__ import annotations

import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
IMG = ROOT / "docs" / "img"
EXPORTS = ROOT / "data" / "exports"

GREY = "#9aa0a6"
DARK = "#3c4043"
ACCENT = "#c2410c"   # one accent color, used only for the point of each chart
ACCENT_2 = "#1d4ed8"

# Busy station: at least 10 departures on an average day. Smaller stations swing too little to matter for trucks.
BUSY_DEPARTURES = 10
# Loop office-area stations used to show the weekday commute pendulum (top fillers on weekdays).
LOOP_STATIONS = [
    "Franklin St & Monroe St", "Wells St & Madison St", "LaSalle St & Jackson Blvd",
    "Franklin St & Jackson Blvd", "Dearborn St & Madison St",
]


def style() -> None:
    """Shared look for every chart: no top/right spines, light grid, readable sizes."""
    plt.rcParams.update({
        "font.family": ["Inter", "DejaVu Sans"],
        "font.size": 11,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": GREY,
        "axes.labelcolor": DARK,
        "xtick.color": DARK,
        "ytick.color": DARK,
        "axes.grid": True,
        "grid.color": "#e8eaed",
        "grid.linewidth": 0.8,
        "figure.dpi": 150,
        "savefig.bbox": "tight",
        "axes.axisbelow": True,
    })


def fig_pendulum(con: duckdb.DuckDBPyConnection) -> None:
    """Weekday net flow per hour for five Loop stations: bikes pile up at 8 and leave at 17."""
    df = con.execute(
        """
        SELECT h.flow_hour, sum(h.avg_net_flow) AS net
        FROM gold.hourly_profile AS h
        JOIN gold.rebalancing_priority AS r USING (station_id)
        WHERE NOT h.is_weekend AND r.station_name IN (SELECT unnest(?))
        GROUP BY 1 ORDER BY 1
        """,
        [LOOP_STATIONS],
    ).df()
    fig, ax = plt.subplots(figsize=(8, 4))
    colors = [ACCENT if v > 0 else ACCENT_2 for v in df["net"]]
    ax.bar(df["flow_hour"], df["net"], color=colors, width=0.8)
    ax.axhline(0, color=DARK, linewidth=0.8)
    ax.set_xticks(range(0, 24, 2))
    ax.set_xlabel("Hora do dia (dias úteis)")
    ax.set_ylabel("Chegadas menos saídas por hora")
    ax.set_title("Cinco estações do Loop: bicicletas chegam de manhã e saem no fim da tarde",
                 loc="left", fontsize=12, color=DARK)
    fig.savefig(IMG / "pendulo_loop.png")
    plt.close(fig)


def fig_hidden_deficit(con: duckdb.DuckDBPyConnection) -> None:
    """Daily net vs lowest point of the day for the 15 stations with the deepest dip."""
    df = con.execute(
        f"""
        SELECT station_name, avg_daily_net, avg_lowest_running_net
        FROM gold.rebalancing_priority
        WHERE avg_daily_departures >= {BUSY_DEPARTURES}
        ORDER BY avg_lowest_running_net
        LIMIT 15
        """
    ).df().iloc[::-1]
    fig, ax = plt.subplots(figsize=(8, 6))
    y = range(len(df))
    ax.hlines(y, df["avg_lowest_running_net"], df["avg_daily_net"], color="#dadce0", linewidth=2)
    ax.scatter(df["avg_daily_net"], y, color=GREY, s=40, label="Saldo no fim do dia", zorder=3)
    ax.scatter(df["avg_lowest_running_net"], y, color=ACCENT, s=40, label="Ponto mais baixo do dia", zorder=3)
    ax.set_yticks(list(y))
    ax.set_yticklabels(df["station_name"])
    ax.axvline(0, color=DARK, linewidth=0.8)
    ax.set_xlabel("Bicicletas em relação ao estoque da manhã (média por dia)")
    ax.set_title("O saldo do fim do dia esconde o buraco do meio do dia",
                 loc="left", fontsize=12, color=DARK)
    ax.legend(frameon=False, loc="lower left")
    ax.grid(axis="y", visible=False)
    fig.savefig(IMG / "deficit_escondido.png")
    plt.close(fig)


def fig_monthly(con: duckdb.DuckDBPyConnection) -> None:
    """Monthly valid trips by rider type, for context on seasonality."""
    df = con.execute(
        """
        SELECT date_trunc('month', trip_date) AS month, rider_type, sum(trips) AS trips
        FROM gold.daily_ridership GROUP BY ALL ORDER BY 1
        """
    ).df().pivot(index="month", columns="rider_type", values="trips")
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.plot(df.index, df["member"], color=ACCENT_2, linewidth=2.2)
    ax.plot(df.index, df["casual"], color=GREY, linewidth=2.2)
    ax.text(df.index[-1], df["member"].iloc[-1], "  membros", color=ACCENT_2, va="center")
    ax.text(df.index[-1], df["casual"].iloc[-1], "  avulsos", color=GREY, va="center")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v/1000:.0f} mil"))
    ax.set_ylabel("Viagens por mês")
    ax.set_title("Viagens válidas por mês, nov/2025 a out/2026", loc="left", fontsize=12, color=DARK)
    fig.savefig(IMG / "viagens_mes.png")
    plt.close(fig)


def summary_numbers(con: duckdb.DuckDBPyConnection) -> str:
    """Every number used in the README and the report, computed from the warehouse."""
    one = lambda sql: con.execute(sql).fetchone()  # noqa: E731
    bronze_rows, = one("SELECT count(*) FROM staging.stg_trips")
    total, ok = one("SELECT count(*), count(*) FILTER (WHERE quality_flag = 'ok') FROM silver.trips")
    dup = bronze_rows - one("SELECT count(DISTINCT ride_id) FROM staging.stg_trips")[0]
    flags = con.execute("SELECT quality_flag, count(*) FROM silver.trips GROUP BY 1 ORDER BY 2 DESC").fetchall()
    stations, multi = one("SELECT count(*), count(*) FILTER (WHERE name_variants > 1) FROM silver.stations")
    busy, dip5 = one(
        f"""SELECT count(*), count(*) FILTER (WHERE avg_lowest_running_net <= -5)
        FROM gold.rebalancing_priority WHERE avg_daily_departures >= {BUSY_DEPARTURES}"""
    )
    dip5_balanced, = one(
        f"""SELECT count(*) FROM gold.rebalancing_priority
        WHERE avg_daily_departures >= {BUSY_DEPARTURES} AND avg_lowest_running_net <= -5
          AND abs(avg_daily_net) < 2"""
    )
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
        f"""SELECT station_name, avg_daily_net, avg_lowest_running_net FROM gold.rebalancing_priority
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
        f"""SELECT station_name, capacity, avg_daily_swing, share_days_swing_over_capacity
        FROM gold.rebalancing_priority WHERE avg_daily_departures >= {BUSY_DEPARTURES}
        ORDER BY share_days_swing_over_capacity DESC LIMIT 5"""
    ).fetchall()
    lines = [
        "# Números do relatório (gerado por analysis/build_figures.py)", "",
        f"- Linhas na camada bronze: {bronze_rows:,}",
        f"- Duplicatas exatas entre arquivos mensais: {dup}",
        f"- Viagens na janela (prata): {total:,}; válidas: {ok:,} ({ok/total:.1%})",
        *[f"  - {flag}: {n:,}" for flag, n in flags],
        f"- Estações: {stations:,}; com mais de um nome: {multi}",
        f"- Viagens de bicicleta elétrica: {ebike:.1%}; sem estação em uma das pontas: {dockless:.1%}",
        f"- Viagens de membros: {member:.1%}",
        f"- Estações movimentadas (>= {BUSY_DEPARTURES} saídas/dia): {busy}",
        f"- Delas, caem 5 ou mais bicicletas abaixo do estoque da manhã num dia médio: {dip5} ({dip5/busy:.0%})",
        f"- Dessas {dip5}, com saldo diário entre -2 e +2: {dip5_balanced}",
        f"- Loop (5 estações), dias úteis: pico de entrada {peak_in:+.1f}/h, pico de saída {peak_out:+.1f}/h",
        f"- Capacidade (GBFS, retrato de {snapshot:%Y-%m-%d}): {with_cap} das {busy} estações movimentadas",
        f"- Dias-estação em que a variação do dia passou da capacidade: {swing_days:,} de {all_days:,} ({swing_days/all_days:.1%})",
        f"- Estações com pelo menos um desses dias: {swing_st}; com 10% ou mais dos dias: {st10}",
        "- Estações com mais dias acima da capacidade:",
        *[f"  - {n}: {c} vagas, variação média {sw:.1f}, {p:.1%} dos dias" for n, c, sw, p in swing_top],
        "- Maiores quedas no meio do dia:",
        *[f"  - {name}: saldo diário {net:+.2f}, ponto mais baixo {low:+.2f}" for name, net, low in top],
    ]
    return "\n".join(lines) + "\n"


def export_for_tableau(con: duckdb.DuckDBPyConnection) -> None:
    """Write the gold tables used by the dashboard (aggregates only, no trip-level rows)."""
    EXPORTS.mkdir(parents=True, exist_ok=True)
    for table in ["rebalancing_priority", "hourly_profile", "daily_ridership", "station_daily_balance"]:
        con.execute(f"COPY gold.{table} TO '{EXPORTS / table}.parquet' (FORMAT parquet)")


def main() -> None:
    IMG.mkdir(parents=True, exist_ok=True)
    style()
    # The staging view points to the bronze files with a path relative to the dbt folder.
    os.chdir(ROOT / "dbt")
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    fig_pendulum(con)
    fig_hidden_deficit(con)
    fig_monthly(con)
    (ROOT / "docs" / "numbers.md").write_text(summary_numbers(con), encoding="utf-8")
    export_for_tableau(con)
    print((ROOT / "docs" / "numbers.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
