"""Download monthly Divvy trip files and land them as raw Parquet (bronze).

Inputs:  public monthly zip files from https://divvy-tripdata.s3.amazonaws.com
Outputs: data/bronze/trips/month=YYYYMM/trips.parquet (one file per month, columns as published)
         data/bronze/stations/station_information.parquet (dock capacity from the public GBFS feed)
Usage:   python pipeline/ingest.py --start 2025-11 --end 2026-10
         python pipeline/ingest.py --start 2025-11 --end 2026-10 --gbfs-file saved_station_information.json

The raw files are not redistributed in this repository. The Divvy data license
allows analysis and published studies, but not hosting the data as a stand-alone dataset.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

import duckdb

ROOT = Path(__file__).resolve().parents[1]
BRONZE = ROOT / "data" / "bronze" / "trips"
CACHE = ROOT / "data" / "cache"
BASE_URL = "https://divvy-tripdata.s3.amazonaws.com/{month}-divvy-tripdata.zip"
GBFS_URL = "https://gbfs.lyft.com/gbfs/2.3/chi/en/station_information.json"
STATIONS = ROOT / "data" / "bronze" / "stations"

# Columns of the current Divvy schema (since April 2020). Read as text on purpose:
# typing and cleaning belong to the silver layer, so bronze keeps what was published.
RAW_COLUMNS = [
    "ride_id", "rideable_type", "started_at", "ended_at",
    "start_station_name", "start_station_id", "end_station_name", "end_station_id",
    "start_lat", "start_lng", "end_lat", "end_lng", "member_casual",
]


def sql_path(path: Path) -> str:
    """Quote a file path as a SQL string literal (COPY ... TO does not take a parameter)."""
    return "'" + str(path).replace("'", "''") + "'"


def month_range(start: str, end: str) -> list[str]:
    """Return months between start and end (inclusive) as YYYYMM strings."""
    first = datetime.strptime(start, "%Y-%m")
    last = datetime.strptime(end, "%Y-%m")
    if first > last:
        raise ValueError(f"start {start} is after end {end}")
    months, current = [], first
    while current <= last:
        months.append(current.strftime("%Y%m"))
        current = current.replace(year=current.year + current.month // 12, month=current.month % 12 + 1)
    return months


def download(month: str) -> Path:
    """Download one monthly zip into the local cache, unless a valid copy is already there."""
    CACHE.mkdir(parents=True, exist_ok=True)
    target = CACHE / f"{month}-divvy-tripdata.zip"
    if not zipfile.is_zipfile(target):  # missing, or cut short by an earlier run
        # Write under a temporary name first, so an interrupted write never looks like a cached zip.
        partial = target.with_name(target.name + ".part")
        with urlopen(BASE_URL.format(month=month), timeout=300) as response:
            partial.write_bytes(response.read())
        partial.replace(target)
    return target


def extract_csv(zip_path: Path) -> tuple[str, bytes]:
    """Return the name and bytes of the single trip CSV inside a monthly zip.

    The file name inside the zip is not trusted: the January 2026 zip holds a file
    called 202501-divvy-tripdata.csv, although its trips are from January 2026.
    """
    with zipfile.ZipFile(zip_path) as archive:
        names = [n for n in archive.namelist() if n.endswith(".csv") and not n.startswith("__MACOSX")]
        if len(names) != 1:
            raise ValueError(f"{zip_path.name}: expected one CSV, found {names}")
        return names[0], archive.read(names[0])


def land(month: str, con: duckdb.DuckDBPyConnection) -> int:
    """Write one month to bronze Parquet with lineage columns; return the row count."""
    zip_path = download(month)
    inner_name, payload = extract_csv(zip_path)
    tmp_csv = CACHE / f"{month}.csv"
    tmp_csv.write_bytes(payload)

    out_dir = BRONZE / f"month={month}"
    out_dir.mkdir(parents=True, exist_ok=True)
    loaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    types = {c: "VARCHAR" for c in RAW_COLUMNS}
    target = out_dir / "trips.parquet"
    # Names that come from the zip go in as parameters, never pasted into the SQL text.
    con.execute(
        f"""
        COPY (
            SELECT
                {", ".join(RAW_COLUMNS)},
                ?::VARCHAR    AS source_zip,
                ?::VARCHAR    AS source_file,
                ?::VARCHAR    AS source_month,
                ?::TIMESTAMP  AS loaded_at_utc
            FROM read_csv(?, header = true, delim = ',', quote = '"', escape = '"', columns = {types})
        ) TO {sql_path(target)} (FORMAT parquet, COMPRESSION zstd)
        """,
        [zip_path.name, inner_name, month, loaded_at[:19], str(tmp_csv)],
    )
    tmp_csv.unlink()
    rows = con.execute("SELECT count(*) FROM read_parquet(?)", [str(target)]).fetchone()[0]
    return rows


def land_stations(gbfs_file: str | None, con: duckdb.DuckDBPyConnection) -> int:
    """Write the current station list with dock capacity to bronze Parquet; return the row count.

    GBFS is a live feed, so this is a snapshot of today's capacity, not the capacity of each past day.
    """
    if gbfs_file:
        payload = json.loads(Path(gbfs_file).read_text(encoding="utf-8"))
    else:
        with urlopen(GBFS_URL, timeout=120) as response:
            payload = json.loads(response.read())
    snapshot = datetime.fromtimestamp(payload["last_updated"], tz=timezone.utc).isoformat(timespec="seconds")
    rows = [
        {
            "gbfs_station_id": s["station_id"],
            "short_name": s.get("short_name"),
            "name": s.get("name"),
            "capacity": s.get("capacity"),
            "lat": s.get("lat"),
            "lon": s.get("lon"),
            "snapshot_utc": snapshot,
        }
        for s in payload["data"]["stations"]
    ]
    STATIONS.mkdir(parents=True, exist_ok=True)
    con.execute("CREATE OR REPLACE TEMP TABLE gbfs AS SELECT * FROM (SELECT unnest(?, recursive := true))", [rows])
    con.execute(f"COPY gbfs TO {sql_path(STATIONS / 'station_information.parquet')} (FORMAT parquet)")
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", required=True, help="first month, YYYY-MM")
    parser.add_argument("--end", required=True, help="last month, YYYY-MM")
    parser.add_argument("--gbfs-file", help="use a saved station_information.json instead of the live feed")
    args = parser.parse_args()

    con = duckdb.connect()
    total = 0
    for month in month_range(args.start, args.end):
        rows = land(month, con)
        total += rows
        print(f"{month}: {rows:>9,} rows landed")
    print(f"total: {total:,} rows")
    print(f"stations (GBFS): {land_stations(args.gbfs_file, con):,} rows landed")


if __name__ == "__main__":
    main()
