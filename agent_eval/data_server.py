"""MCP server (stdio) that gives the agent the data of one condition and nothing else.

A, B, C: list_tables + run_sql (read only).   D: list_metrics + query_metrics (MetricFlow, no SQL).
"""
import csv
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

import duckdb

MAX_ROWS = 100
CONDITION = sys.argv[1]
DATA = pathlib.Path(sys.argv[2]).resolve()
DBT = pathlib.Path(__file__).resolve().parent.parent / "dbt"
TEXT = {"type": "string"}
TEXTS = {"type": "array", "items": TEXT}


def to_csv(header, rows):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows[:MAX_ROWS])
    more = f"\n(only the first {MAX_ROWS} rows are shown)" if len(rows) > MAX_ROWS else ""
    return out.getvalue() + more


def list_tables():
    return (DATA / f"{CONDITION}.json").read_text(encoding="utf-8")


def run_sql(query):
    con = duckdb.connect(str(DATA / CONDITION / "warehouse.duckdb"), read_only=True,
                         config={"enable_external_access": "false"})
    try:
        cursor = con.execute(query)
        return to_csv([c[0] for c in cursor.description], cursor.fetchmany(MAX_ROWS + 1))
    finally:
        con.close()


def list_metrics():
    manifest = json.loads((DBT / "target" / "semantic_manifest.json").read_text(encoding="utf-8"))
    models = {m["name"]: m for m in manifest["semantic_models"]}
    entity = {m["name"]: next(e["name"] for e in m["entities"] if e["type"] == "primary")
              for m in manifest["semantic_models"]}
    owner = {x["name"]: m["name"] for m in manifest["semantic_models"] for x in m["measures"]}
    metrics = {m["name"]: m for m in manifest["metrics"]}

    def source(metric):
        params = metric["type_params"]
        if metric["type"] == "ratio":
            return source(metrics[params["numerator"]["name"]])
        return owner[params["measure"]["name"]]

    dimensions = {name: [{"name": f"{entity[name]}__{d['name']}", "type": d["type"], "description": d["description"]}
                         for d in model["dimensions"]] for name, model in models.items()}
    result = []
    for metric in manifest["metrics"]:
        model = source(metric)
        groups = [model]
        # A measure by station and day can also be read by the attributes of the station.
        groups += [other for other in models if other != model
                   and entity[other] in [e["name"] for e in models[model]["entities"]]]
        result.append({"metric": metric["name"], "description": metric["description"], "dimensions_from": groups})
    return json.dumps({"metrics": result, "dimensions": dimensions}, ensure_ascii=False, indent=1)


def query_metrics(metrics, group_by=(), where=None, start=None, end=None, order_by=(), limit=None):
    with tempfile.TemporaryDirectory() as folder:
        target = pathlib.Path(folder) / "result.csv"
        command = ["mf", "query", "--metrics", ",".join(metrics), "--csv", str(target), "--decimals", "6"]
        for flag, value in (("--group-by", ",".join(group_by)), ("--where", where), ("--start-time", start),
                            ("--end-time", end), ("--order", ",".join(order_by)), ("--limit", limit)):
            if value:
                command += [flag, str(value)]
        env = {**os.environ, "DUCKDB_PATH": str(DATA / "D" / "warehouse.duckdb"), "DBT_PROFILES_DIR": str(DBT),
               "DBT_SEND_ANONYMOUS_USAGE_STATS": "false", "PYTHONUTF8": "1"}
        done = subprocess.run(command, cwd=DBT, env=env, capture_output=True, text=True, encoding="utf-8",
                              stdin=subprocess.DEVNULL)
        if not target.exists():
            message = re.sub(r"[⠁-⣿] [^⠁-⣿\n]*…", "", done.stdout + done.stderr)
            raise RuntimeError(message.strip()[-3000:])
        rows = [row for row in csv.reader(target.open(encoding="utf-8")) if row]  # on Windows, mf leaves blank lines
        return to_csv(rows[0], rows[1:])


SQL_TOOLS = {
    "list_tables": (list_tables, "Tables, columns, types and the documentation available for them.", {}, []),
    "run_sql": (run_sql, f"Runs one read-only DuckDB SQL query and returns up to {MAX_ROWS} rows as CSV.",
                {"query": TEXT}, ["query"]),
}
METRIC_TOOLS = {
    "list_metrics": (list_metrics, "Metrics, what each one means and the dimensions that can filter or group it.", {}, []),
    "query_metrics": (
        query_metrics,
        f"Queries metrics through MetricFlow and returns up to {MAX_ROWS} rows as CSV. "
        "Dimensions use the full name from list_metrics; metric_time also accepts a grain, as in metric_time__month. "
        "where example: {{ Dimension('entity__dimension') }} = 'value'. start and end are inclusive dates (YYYY-MM-DD). "
        "order_by accepts a metric or dimension of the query; put - in front for descending order.",
        {"metrics": TEXTS, "group_by": TEXTS, "where": TEXT, "start": TEXT, "end": TEXT, "order_by": TEXTS,
         "limit": {"type": "integer"}}, ["metrics"]),
}
TOOLS = METRIC_TOOLS if CONDITION == "D" else SQL_TOOLS


def call(name, arguments):
    try:
        return {"content": [{"type": "text", "text": TOOLS[name][0](**arguments)}]}
    except Exception as error:  # the agent reads the message and can try again
        return {"content": [{"type": "text", "text": f"Error: {error}"}], "isError": True}


def answer(request):
    method, params = request["method"], request.get("params", {})
    if method == "initialize":
        return {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                "serverInfo": {"name": "data", "version": "1.0"}}
    if method == "tools/list":
        return {"tools": [{"name": name, "description": text,
                           "inputSchema": {"type": "object", "properties": fields, "required": required}}
                          for name, (_, text, fields, required) in TOOLS.items()]}
    if method == "tools/call":
        return call(params["name"], params.get("arguments") or {})
    return {}


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        message = json.loads(line)
        if "id" in message:
            reply = {"jsonrpc": "2.0", "id": message["id"], "result": answer(message)}
            print(json.dumps(reply, ensure_ascii=False), flush=True)
