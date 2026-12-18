#!/usr/bin/env bash
#
# scout_daily.sh — the morning run of the machine, made safe to schedule.
#
# Scouts today's on-method games and publishes the slate to the Google Sheet
# that BF Bot Manager polls. Designed to be driven by launchd/cron: it loads
# its own config, logs every run with a timestamp, and can't take the Mac down
# — a bad data fetch or a failed publish is logged and surfaced via exit code,
# never a crash.
#
# Config lives OUTSIDE git. Copy config/string.env.example to the path below and
# fill it in (API key, sheet id, optional SMTP). Secrets never touch the repo.

set -euo pipefail

# --- where things are (edit REPO_DIR if you cloned elsewhere) ----------------
REPO_DIR="${STRING_REPO_DIR:-$HOME/FootballBets}"
ENV_FILE="${STRING_ENV_FILE:-$HOME/.config/string/string.env}"
LOG_DIR="${STRING_LOG_DIR:-$HOME/.local/state/string}"
PYTHON_BIN="${STRING_PYTHON:-python3}"

mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/scout.log"

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG_FILE"; }

log "=== scout run starting ==="

# --- load config (never committed) -------------------------------------------
if [[ -f "$ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    set -a; source "$ENV_FILE"; set +a
    log "loaded config from $ENV_FILE"
else
    log "WARNING: no config at $ENV_FILE — running with environment as-is"
fi

if [[ ! -d "$REPO_DIR" ]]; then
    log "FATAL: repo not found at $REPO_DIR (set STRING_REPO_DIR)"; exit 2
fi
cd "$REPO_DIR"

# --- required settings -------------------------------------------------------
: "${STRING_SHEET_ID:?set STRING_SHEET_ID in $ENV_FILE}"
NOTIFY="${STRING_NOTIFY:-none}"
CREDS="${STRING_CREDENTIALS:-$HOME/.config/string/service_account.json}"
TODAY="$(date '+%Y-%m-%d')"

# --- run it (append all output to the log; keep going on failure) ------------
set +e
"$PYTHON_BIN" -m stringtheory scout \
    --date "$TODAY" \
    --sheet-id "$STRING_SHEET_ID" \
    --worksheet "${STRING_WORKSHEET:-}" \
    --credentials "$CREDS" \
    --min-score "${STRING_MIN_SCORE:-55}" \
    --top "${STRING_TOP:-12}" \
    --notify "$NOTIFY" \
    >> "$LOG_FILE" 2>&1
RC=$?
set -e

if [[ $RC -eq 0 ]]; then
    log "=== scout run OK ==="
else
    log "=== scout run FAILED (exit $RC) — see above ==="
fi
exit "$RC"
