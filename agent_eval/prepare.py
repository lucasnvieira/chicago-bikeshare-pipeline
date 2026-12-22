"""Prepares everything the test needs, from the public data to the four databases, and checks the answer key.

    python agent_eval/prepare.py [--gbfs-file station_information.json]

Run it from the root of the repository, with agent_eval/requirements.txt installed. No AI involved.
"""
import argparse
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OLD = ROOT / "data" / "old_gold"
OLD_COMMIT = "b963b66"  # last version before the gold layer was revised


def run(*command, cwd=ROOT, **env):
    print(">", *command, flush=True)
    subprocess.run(command, cwd=cwd, check=True, env={**os.environ, "PYTHONUTF8": "1", **env})


def build(version, bronze):
    run("dbt", "build", "--profiles-dir", ".", cwd=version / "dbt",
        DUCKDB_PATH=(version / "data" / "warehouse.duckdb").as_posix(),
        BRONZE_PATH=(bronze / "trips").as_posix(), BRONZE_STATIONS_PATH=(bronze / "stations").as_posix())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gbfs-file", help="saved copy of the station feed, to reproduce the published capacities")
    args = parser.parse_args()
    bronze = ROOT / "data" / "bronze"
    gbfs = ["--gbfs-file", str(pathlib.Path(args.gbfs_file).resolve())] if args.gbfs_file else []
    run(sys.executable, "pipeline/ingest.py", "--start", "2025-11", "--end", "2026-10", *gbfs)
    if not OLD.exists():
        run("git", "worktree", "add", "--detach", str(OLD), OLD_COMMIT)
    (OLD / "data").mkdir(exist_ok=True)
    build(ROOT, bronze)
    build(OLD, bronze)
    run(sys.executable, "agent_eval/build_databases.py",
        "--new", "data/warehouse.duckdb", "--new-manifest", "dbt/target/manifest.json",
        "--old", str(OLD / "data" / "warehouse.duckdb"), "--old-manifest", str(OLD / "dbt" / "target" / "manifest.json"))
    run(sys.executable, "agent_eval/check_answer_key.py")
