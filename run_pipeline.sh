#!/usr/bin/env bash
# Full run: download -> bronze -> dbt (silver, gold, tests) -> figures.
# Usage: ./run_pipeline.sh [START YYYY-MM] [END YYYY-MM]
set -euo pipefail
START="${1:-2025-11}"
END="${2:-2026-10}"
cd "$(dirname "$0")"

python pipeline/ingest.py --start "$START" --end "$END"
(cd dbt && dbt build --profiles-dir .)
python analysis/build_figures.py
