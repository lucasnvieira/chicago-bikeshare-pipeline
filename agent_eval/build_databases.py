"""Builds one small database per condition, so the agent only sees what that condition allows.

    A  silver tables                         --new warehouse
    B  gold tables before the revision       --old warehouse
    C  gold tables after the revision        --new warehouse
    D  the same gold as C, read through MetricFlow

Each database comes with a catalog (JSON) taken from the dbt manifest: tables, columns, types and
the descriptions that existed in that version. No description was written for the test.
"""
import argparse
import json
import pathlib

import duckdb

CONDITIONS = {
    "A": ("new", "silver", ["trips", "stations", "station_capacity"]),
    "B": ("old", "gold", ["daily_ridership", "station_hourly_flow", "station_daily_balance",
                          "hourly_profile", "rebalancing_priority"]),
    "C": ("new", "gold", ["valid_trips", "daily_ridership", "station_hourly_flow", "station_daily_balance",
                          "hourly_profile", "rebalancing_priority"]),
}
CONDITIONS["D"] = ("new", "gold", CONDITIONS["C"][2] + ["metricflow_time_spine"])


def find_schema(con, table):
    row = con.execute(
        "SELECT table_schema FROM information_schema.tables WHERE table_catalog = 'src' AND table_name = ? "
        "AND table_schema <> 'main_staging'", [table]).fetchall()
    return row[0][0]


def build(condition, warehouse, manifest, out):
    _, layer, tables = CONDITIONS[condition]
    # dbt names the database after the file, and MetricFlow looks for "warehouse".
    path = out / condition / "warehouse.duckdb"
    path.parent.mkdir(exist_ok=True)
    path.unlink(missing_ok=True)
    con = duckdb.connect(str(path))
    con.execute(f"ATTACH '{warehouse}' AS src (READ_ONLY)")
    models = {n["name"]: n for n in manifest["nodes"].values() if n["resource_type"] == "model"}
    catalog = []
    for table in tables:
        schema = find_schema(con, table)
        # MetricFlow reads the tables under the names dbt gave them; the other conditions use a plain schema name.
        target = schema if condition == "D" else layer
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {target}")
        con.execute(f"CREATE TABLE {target}.{table} AS SELECT * FROM src.{schema}.{table}")
        node = models[table]
        columns = []
        for name, dtype in con.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_catalog = current_database() AND table_schema = ? AND table_name = ? "
                "ORDER BY ordinal_position", [target, table]).fetchall():
            doc = node["columns"].get(name, {})
            column = {"name": name, "type": dtype}
            if doc.get("description"):
                column["description"] = doc["description"]
            rule = doc.get("config", {}).get("meta", {}).get("aggregation")
            if rule:
                column["aggregation"] = rule
            columns.append(column)
        entry = {"table": f"{target}.{table}", "columns": columns}
        if node["description"]:
            entry["description"] = node["description"]
        catalog.append(entry)
    con.execute("DETACH src")
    con.close()
    (out / f"{condition}.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=1), encoding="utf-8")
    print(condition, len(tables), "tables,", path.stat().st_size // 2**20, "MB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for version in ("new", "old"):
        parser.add_argument(f"--{version}", required=True, help=f"warehouse.duckdb of the {version} gold")
        parser.add_argument(f"--{version}-manifest", required=True, help="dbt/target/manifest.json of that version")
    parser.add_argument("--out", default="data/agent_eval")
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for condition, (version, _, _) in CONDITIONS.items():
        manifest = json.loads(pathlib.Path(getattr(args, f"{version}_manifest")).read_text(encoding="utf-8"))
        build(condition, getattr(args, version), manifest, out)
