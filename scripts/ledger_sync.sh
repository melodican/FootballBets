#!/usr/bin/env bash
#
# ledger_sync.sh — pull the machine's settled bets into the automation ledger.
#
# Runs daily on the Mac (Betfair blocks datacentre IPs). Reads cleared orders
# from Betfair, keeps the automation's, and appends them to a ledger CSV kept
# OUTSIDE git and separate from Glen's manual trades. Idempotent (dedup by
# betId), so the lookback window can overlap safely — nothing is double-logged.
#
# Config lives in the same env file as the Scout: ~/.config/string/string.env.

set -euo pipefail

REPO_DIR="${STRING_REPO_DIR:-$HOME/FootballBets}"
ENV_FILE="${STRING_ENV_FILE:-$HOME/.config/string/string.env}"
LOG_DIR="${STRING_LOG_DIR:-$HOME/.local/state/string}"
PYTHON_BIN="${STRING_PYTHON:-python3}"

mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/ledger.log"
log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG_FILE"; }

log "=== ledger-sync starting ==="

if [[ -f "$ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    set -a; source "$ENV_FILE"; set +a
else
    log "WARNING: no config at $ENV_FILE — running with environment as-is"
fi

cd "$REPO_DIR"

# Ledger lives in the state dir (persistent, outside git), not data/ (which a
# fresh clone would overwrite). A rolling lookback catches anything a skipped
# run missed; dedup makes the overlap free.
LEDGER_PATH="${STRING_LEDGER_PATH:-$LOG_DIR/ledger_automation.csv}"
MANIFEST_PATH="${STRING_MANIFEST_PATH:-$LOG_DIR/scout_manifest.csv}"
LOOKBACK="${STRING_LEDGER_LOOKBACK_DAYS:-7}"
SINCE="$(date -v-"${LOOKBACK}"d +%F 2>/dev/null || date +%F)"   # BSD date (macOS)

# Only bets on selections the Scout actually published (per the manifest) are
# logged — a manual sheet test is never "a game from the Scout".
set +e
"$PYTHON_BIN" -m stringtheory ledger-sync \
    --since "$SINCE" \
    --path "$LEDGER_PATH" \
    --manifest "$MANIFEST_PATH" \
    >> "$LOG_FILE" 2>&1
RC=$?
set -e

log "=== ledger-sync done (exit $RC) ==="
exit "$RC"
