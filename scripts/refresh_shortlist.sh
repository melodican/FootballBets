#!/usr/bin/env bash
# Regenerate the daily "Watch These Games" feed the web app reads.
# Writes webapp/shortlist.json from today's on-method fixtures.
# Runs on the Mac Mini (where the API key lives); safe to run by hand or from launchd.
set -euo pipefail

# Repo root = one level up from this script, wherever it's checked out.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="${PYTHON:-python3}"
OUT="webapp/shortlist.json"
TMP="$(mktemp)"
TODAY="$(date +%F)"

# Build today's shortlist. On the Mini with a live API key, --date pulls real
# fixtures; here (and if the fetch fails) it falls back to the bundled sample set.
# Warnings go to stderr, so stdout stays clean JSON.
"$PY" -m stringtheory shortlist --json --date "$TODAY" > "$TMP" || \
"$PY" -m stringtheory shortlist --json          > "$TMP" || true

# Only replace the live feed if what we built is valid JSON — never serve a broken file.
if "$PY" -c "import json,sys;n=len(json.load(open('$TMP')));print(n)" > /tmp/.stw_n 2>/dev/null; then
    mv "$TMP" "$OUT"
    echo "$(date '+%F %T')  wrote $OUT ($(cat /tmp/.stw_n) games)"
    rm -f /tmp/.stw_n
else
    rm -f "$TMP" /tmp/.stw_n
    echo "$(date '+%F %T')  shortlist refresh FAILED (invalid output) — keeping previous $OUT" >&2
    exit 1
fi
