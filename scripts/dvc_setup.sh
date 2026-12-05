#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(git rev-parse --show-toplevel)"
cd "$ROOT_DIR"

PYTHON="${PYTHON:-python3}"
V1_TAG="data-v1"
V2_TAG="data-v2"
REMOTE_NAME="repo-local"
REMOTE_PATH="dvc_storage"

if ! command -v dvc >/dev/null 2>&1; then
    echo "DVC is not installed. Install DVC manually, then rerun this script." >&2
    exit 1
fi
if [[ -d .dvc ]]; then
    echo "DVC is already initialized; refusing to overwrite existing DVC state." >&2
    exit 1
fi
if [[ -n "$(git status --porcelain)" ]]; then
    echo "Git worktree must be clean before running DVC setup." >&2
    exit 1
fi
if [[ "$(git branch --show-current)" != "main" ]]; then
    echo "Run this script from the main branch." >&2
    exit 1
fi
if ! git remote get-url origin >/dev/null 2>&1; then
    echo "Git remote 'origin' is required for the scripted pushes." >&2
    exit 1
fi
if [[ ! -f data/raw/all_stocks_5yr.csv ]]; then
    echo "Missing data/raw/all_stocks_5yr.csv; this file is intentionally not committed." >&2
    exit 1
fi

make data PYTHON="$PYTHON"
dvc init
dvc remote add --default "$REMOTE_NAME" "./$REMOTE_PATH"

mkdir -p data/snapshots/v1 data/snapshots/v2 evidence
V1_CUTOFF="$("$PYTHON" -c 'import csv; rows=list(csv.DictReader(open("data/nvda.csv", newline="", encoding="utf-8"))); print(rows[int((len(rows)-1)*0.8)]["date"] if rows else "")')"
if [[ -z "$V1_CUTOFF" ]]; then
    echo "Cannot choose v1 cutoff from an empty NVDA dataset." >&2
    exit 1
fi

"$PYTHON" -m src.data_pipeline snapshot \
    --input data/nvda.csv \
    --output data/snapshots/v1/nvda.csv \
    --through "$V1_CUTOFF"
dvc add data/snapshots/v1/nvda.csv
dvc push
V1_SHA256="$(sha256sum data/snapshots/v1/nvda.csv | cut -d ' ' -f 1)"
V1_ROWS="$(wc -l < data/snapshots/v1/nvda.csv | tr -d ' ')"
V1_ROWS="$((V1_ROWS - 1))"
V1_FIRST="$(sed -n '2s/,.*//p' data/snapshots/v1/nvda.csv)"
V1_LAST="$(tail -n 1 data/snapshots/v1/nvda.csv | cut -d ',' -f 1)"

"$PYTHON" - "$V1_SHA256" "$V1_CUTOFF" "$V1_ROWS" "$V1_FIRST" "$V1_LAST" <<'PY'
import json
import sys
from pathlib import Path

sha256, cutoff, rows, first_date, last_date = sys.argv[1:]
manifest = {
    "roll_no": "23I-0653",
    "source": "data/raw/all_stocks_5yr.csv",
    "snapshots": {
        "v1": {
            "path": "data/snapshots/v1/nvda.csv",
            "cutoff_date": cutoff,
            "row_count": int(rows),
            "first_date": first_date,
            "last_date": last_date,
            "sha256": sha256,
            "dvc_file": "data/snapshots/v1/nvda.csv.dvc",
            "git_tag": "data-v1",
        }
    },
}
Path("evidence/data_manifest.json").write_text(
    json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
PY

DATE_UTC="$(date -u +%Y-%m-%d)"
printf -- '- %s: Created DVC v1 training snapshot through %s (%s rows, SHA-256 %s); local remote is Git-tracked for fresh-clone retrieval.\n' \
    "$DATE_UTC" "$V1_CUTOFF" "$V1_ROWS" "$V1_SHA256" >> README.md
printf -- '- %s: DVC v1 snapshot created and pushed to the in-repository local remote; v1 cutoff is the 80%% chronological row boundary derived from the supplied data.\n' \
    "$DATE_UTC" >> PLAN.md
printf -- '\n- Use an in-repository DVC remote (`dvc_storage`) and include its small NVDA snapshot objects in Git. This is chosen so a fresh clone contains the local remote content and can retrieve tracked snapshots without relying on an unavailable external DVC service.\n' >> DECISIONS.md
git add .dvc/config .dvc/.gitignore data/snapshots/v1 evidence/data_manifest.json README.md PLAN.md DECISIONS.md
git add -f dvc_storage
git commit -m "Add DVC training snapshot v1"
git tag "$V1_TAG"
git push origin main "$V1_TAG"

cp data/nvda.csv data/snapshots/v2/nvda.csv
dvc add data/snapshots/v2/nvda.csv
dvc push
V2_SHA256="$(sha256sum data/snapshots/v2/nvda.csv | cut -d ' ' -f 1)"
V2_ROWS="$(wc -l < data/snapshots/v2/nvda.csv | tr -d ' ')"
V2_ROWS="$((V2_ROWS - 1))"
V2_FIRST="$(sed -n '2s/,.*//p' data/snapshots/v2/nvda.csv)"
V2_LAST="$(tail -n 1 data/snapshots/v2/nvda.csv | cut -d ',' -f 1)"

"$PYTHON" - "$V1_SHA256" "$V1_CUTOFF" "$V1_ROWS" "$V1_FIRST" "$V1_LAST" \
    "$V2_SHA256" "$V2_ROWS" "$V2_FIRST" "$V2_LAST" <<'PY'
import json
import sys
from pathlib import Path

v1_sha, v1_cutoff, v1_rows, v1_first, v1_last, v2_sha, v2_rows, v2_first, v2_last = sys.argv[1:]
manifest = {
    "roll_no": "23I-0653",
    "source": "data/raw/all_stocks_5yr.csv",
    "snapshots": {
        "v1": {
            "path": "data/snapshots/v1/nvda.csv",
            "cutoff_date": v1_cutoff,
            "row_count": int(v1_rows),
            "first_date": v1_first,
            "last_date": v1_last,
            "sha256": v1_sha,
            "dvc_file": "data/snapshots/v1/nvda.csv.dvc",
            "git_tag": "data-v1",
        },
        "v2": {
            "path": "data/snapshots/v2/nvda.csv",
            "cutoff_date": v2_last,
            "row_count": int(v2_rows),
            "first_date": v2_first,
            "last_date": v2_last,
            "sha256": v2_sha,
            "dvc_file": "data/snapshots/v2/nvda.csv.dvc",
            "git_tag": "data-v2",
        },
    },
}
Path("evidence/data_manifest.json").write_text(
    json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
PY

printf -- '- %s: Created DVC v2 full-data snapshot (%s rows, SHA-256 %s); manifest records both snapshot hashes.\n' \
    "$DATE_UTC" "$V2_ROWS" "$V2_SHA256" >> README.md
printf -- '- %s: DVC v2 full snapshot is recorded and tagged; both snapshot hashes are in `evidence/data_manifest.json`.\n' \
    "$DATE_UTC" >> PLAN.md
git add data/snapshots/v2 evidence/data_manifest.json README.md PLAN.md
git add -f dvc_storage
git commit -m "Add DVC full snapshot v2"
git tag "$V2_TAG"
git push origin main "$V2_TAG"

echo "DVC setup complete. Snapshots tagged $V1_TAG and $V2_TAG."