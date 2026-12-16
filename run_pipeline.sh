#!/usr/bin/env bash
# Full run: download -> bronze -> dbt (silver, gold, tests) -> figures.
# Usage: ./run_pipeline.sh [START YYYY-MM] [END YYYY-MM]
set -euo pipefail
START="${1:-2025-11}"
END="${2:-2026-10}"
cd "$(dirname "$0")"

# dbt analyses the same months that were downloaded: from the first day of START
# to the first day after END (the window_end of dbt_project.yml is exclusive).
if [[ ! "$START" =~ ^[0-9]{4}-[0-9]{2}$ || ! "$END" =~ ^[0-9]{4}-[0-9]{2}$ ]]; then
    echo "usage: $0 [START YYYY-MM] [END YYYY-MM]" >&2
    exit 2
fi
end_year=$((10#${END%-*}))
end_month=$((10#${END#*-} + 1))
if (( end_month > 12 )); then end_year=$((end_year + 1)); end_month=1; fi
WINDOW="{window_start: \"$START-01\", window_end: \"$(printf '%04d-%02d' "$end_year" "$end_month")-01\"}"

python pipeline/ingest.py --start "$START" --end "$END"
(cd dbt && dbt build --profiles-dir . --vars "$WINDOW")
python analysis/build_report.py
