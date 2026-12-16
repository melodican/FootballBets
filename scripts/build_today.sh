#!/usr/bin/env bash
# MANUAL MODE — score the games you entered by hand into the app feed.
# No API key required. Reads data/today.json (your games), writes webapp/shortlist.json.
# Falls back to the template if you haven't made today.json yet, so it always works.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-python3}"

SRC="data/today.json"
if [ ! -f "$SRC" ]; then
    echo "No data/today.json yet — using the template so you can see it work."
    echo "Copy it to start your own:   cp data/today.template.json data/today.json"
    SRC="data/today.template.json"
fi

OUT="webapp/shortlist.json"
TMP="$(mktemp)"

# Score + rank the hand-entered games into the feed the app reads.
"$PY" -m stringtheory shortlist --file "$SRC" --json > "$TMP"

if "$PY" -c "import json;print(len(json.load(open('$TMP'))))" > /tmp/.stw_n 2>/dev/null; then
    mv "$TMP" "$OUT"
    echo "$(date '+%F %T')  scored $(cat /tmp/.stw_n) games -> $OUT"
    rm -f /tmp/.stw_n
else
    rm -f "$TMP" /tmp/.stw_n
    echo "Couldn't read $SRC — check it's valid JSON (a missing comma or bracket)." >&2
    exit 1
fi
