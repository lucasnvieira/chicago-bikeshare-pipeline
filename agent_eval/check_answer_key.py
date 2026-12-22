"""Runs a reference query for each question in each condition, through the same server the agent uses.

Shows whether every question can be answered in every condition, so a wrong answer is the agent's
and not a gap in what it was given. Needs data/agent_eval (see build_databases.py). No AI involved.
"""
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run_eval import grade  # noqa: E402

DIM = "{{{{ Dimension('{}') }}}}".format
BUSY = "FROM gold.rebalancing_priority WHERE avg_daily_departures >= 10"
DAILY = ("WITH d AS (SELECT trip_date, isodow(trip_date) >= 6 AS we, sum(trips) AS n FROM gold.daily_ridership GROUP BY ALL) "
         "SELECT avg(n) FILTER (NOT we), avg(n) FILTER (we) FROM d")
OK = "FROM silver.trips WHERE quality_flag = 'ok'"
# A day-hour balance rebuilt from the trips: what condition A has to do to reach the same number.
BALANCE = f"""
WITH moves AS (
    SELECT start_station_id AS id, trip_date AS day, start_hour AS h, -1 AS n {OK} AND start_station_id IS NOT NULL
    UNION ALL
    SELECT end_station_id, CAST(ended_at AS DATE), hour(ended_at), 1 {OK} AND end_station_id IS NOT NULL AND ended_at < '2026-11-01'
), hourly AS (SELECT id, day, h, sum(n) AS n FROM moves GROUP BY ALL),
running AS (SELECT id, day, sum(n) OVER (PARTITION BY id, day ORDER BY h) AS b FROM hourly),
low AS (SELECT id, day, least(min(b), 0) AS low FROM running GROUP BY ALL),
station AS (SELECT id, sum(low) / 365.0 AS low FROM low GROUP BY id),
out AS (SELECT start_station_id AS id, count(*) / 365.0 AS n {OK} GROUP BY 1)
"""

SQL = {
    "A": {
        1: f"SELECT count(*) {OK}",
        2: f"SELECT count(*) {OK} AND trip_date BETWEEN '2026-07-01' AND '2026-07-31'",
        3: f"SELECT year(trip_date), month(trip_date) {OK} GROUP BY ALL ORDER BY count(*) DESC LIMIT 1",
        4: f"SELECT median(duration_minutes) {OK}",
        5: f"SELECT median(duration_minutes) FILTER (rider_type = 'member'), median(duration_minutes) FILTER (rider_type = 'casual') {OK}",
        6: f"SELECT 100 * avg(CAST(rideable_type = 'electric_bike' AS INT)) {OK}",
        7: f"SELECT 100 * avg(CAST(NOT (has_start_station AND has_end_station) AS INT)) {OK}",
        8: f"WITH d AS (SELECT trip_date, is_weekend AS we, count(*) AS n {OK} GROUP BY ALL) SELECT avg(n) FILTER (NOT we), avg(n) FILTER (we) FROM d",
        9: f"{BALANCE} SELECT count(*) FROM out WHERE id IS NOT NULL AND n >= 10",
        10: f"{BALANCE} SELECT count(*) FROM out JOIN station USING (id) WHERE n >= 10 AND low <= -5",
        11: f"{BALANCE} SELECT station_name FROM station JOIN silver.stations ON id = station_id ORDER BY low LIMIT 1",
        12: f"{BALANCE} SELECT count(DISTINCT id) FROM moves WHERE id NOT IN (SELECT station_id FROM silver.station_capacity)",
    },
    "B": {
        1: "SELECT sum(trips) FROM gold.daily_ridership",
        2: "SELECT sum(trips) FROM gold.daily_ridership WHERE trip_date BETWEEN '2026-07-01' AND '2026-07-31'",
        3: "SELECT year(trip_date), month(trip_date) FROM gold.daily_ridership GROUP BY ALL ORDER BY sum(trips) DESC LIMIT 1",
        6: "SELECT 100 * sum(trips) FILTER (rideable_type = 'electric_bike') / sum(trips) FROM gold.daily_ridership",
        7: "SELECT 100 * (1 - sum(station_to_station_trips) / sum(trips)) FROM gold.daily_ridership",
        8: DAILY,
        9: f"SELECT count(*) {BUSY}",
        10: f"SELECT count(*) {BUSY} AND avg_lowest_running_net <= -5",
        11: "SELECT station_name FROM gold.rebalancing_priority ORDER BY avg_lowest_running_net LIMIT 1",
        12: "SELECT count(*) FROM gold.rebalancing_priority WHERE capacity IS NULL",
    },
}
SQL["C"] = SQL["B"] | {
    4: "SELECT median(duration_minutes) FROM gold.valid_trips",
    5: "SELECT median(duration_minutes) FILTER (rider_type = 'member'), median(duration_minutes) FILTER (rider_type = 'casual') FROM gold.valid_trips",
}
METRICS = {
    1: {"metrics": ["valid_trips"]},
    2: {"metrics": ["valid_trips"], "start": "2026-07-01", "end": "2026-07-31"},
    3: {"metrics": ["valid_trips"], "group_by": ["metric_time__month"], "order_by": ["-valid_trips"], "limit": 1},
    4: {"metrics": ["median_trip_minutes"]},
    5: {"metrics": ["median_trip_minutes"], "group_by": ["ride__rider_type"], "order_by": ["-ride__rider_type"]},
    6: {"metrics": ["electric_share"]},
    7: {"metrics": ["off_station_share"]},
    8: {"metrics": ["trips_per_day"], "group_by": ["ride__is_weekend"], "order_by": ["ride__is_weekend"]},
    9: {"metrics": ["station_count"], "where": DIM("station__is_busy")},
    10: {"metrics": ["station_count"], "where": f"{DIM('station__is_busy')} AND {DIM('station__dips_5_plus')}"},
    11: {"metrics": ["average_lowest_balance"], "group_by": ["station__station_name"], "order_by": ["average_lowest_balance"], "limit": 1},
    12: {"metrics": ["station_count"], "where": f"NOT {DIM('station__capacity_known')}"},
}


def ask_server(condition, data, calls):
    requests = [{"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
                for i, (name, arguments) in calls.items()]
    done = subprocess.run([sys.executable, str(HERE / "data_server.py"), condition, str(data)], encoding="utf-8",
                          input="\n".join(map(json.dumps, requests)), capture_output=True, check=True)
    replies = map(json.loads, done.stdout.splitlines())
    return {r["id"]: r["result"]["content"][0]["text"] for r in replies}


def read(question, text):
    """Turns the CSV of a reference query into the answer format of the question."""
    rows = [line.split(",") for line in text.strip().splitlines()[1:]]
    if "expected_name" in question:
        return {"status": "answered", "numbers": [], "names": [rows[0][0].strip('"')]}
    if question["id"] == 3 and len(rows[0]) == 2 and "-" in rows[0][0]:
        numbers = [int(part) for part in rows[0][0].split("-")[:2]]
    elif len(rows) > 1:
        numbers = [float(row[-1]) for row in rows]
    else:
        numbers = [float(value) for value in rows[0]]
    if question["id"] in (6, 7) and numbers[0] <= 1:
        numbers = [100 * numbers[0]]
    return {"status": "answered", "numbers": numbers, "names": []}


if __name__ == "__main__":
    data = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "data" / "agent_eval")
    questions = {q["id"]: q for q in json.loads((HERE / "questions.json").read_text(encoding="utf-8"))}
    failed = 0
    for condition in "ABCD":
        if condition == "D":
            calls = {i: ("query_metrics", arguments) for i, arguments in METRICS.items()}
        else:
            calls = {i: ("run_sql", {"query": query}) for i, query in SQL[condition].items()}
        for i, text in ask_server(condition, data, calls).items():
            try:
                answer = read(questions[i], text)
                result = grade(questions[i], answer)
            except (ValueError, IndexError):
                answer, result = {"numbers": text, "names": ""}, "error"
            failed += result != "right"
            print(condition, f"Q{i}", result, answer["numbers"] or answer["names"])
    sys.exit(bool(failed))
