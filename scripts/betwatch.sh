#!/usr/bin/env bash
#
# betwatch.sh — keep a Betfair bet-watcher running, pinging Slack on each match.
#
# The long-running companion to scout_daily.sh: where the Scout pings the armed
# slate when it publishes, this polls Betfair's current orders and posts the
# instant a bet actually gets matched on the exchange. Meant to be driven by
# launchd with KeepAlive, so it stays up and restarts itself if it ever dies.
#
# Config (API key + login + SLACK_WEBHOOK_URL) lives OUTSIDE git, in the same
# env file as the Scout: ~/.config/string/string.env.

set -euo pipefail

REPO_DIR="${STRING_REPO_DIR:-$HOME/FootballBets}"
ENV_FILE="${STRING_ENV_FILE:-$HOME/.config/string/string.env}"
LOG_DIR="${STRING_LOG_DIR:-$HOME/.local/state/string}"
PYTHON_BIN="${STRING_PYTHON:-python3}"

mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/betwatch.log"

printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "=== betwatch starting ===" >> "$LOG_FILE"

# Load config (never committed): BETFAIR_* for the login, SLACK_WEBHOOK_URL for
# the ping. set -a exports everything so the Python process inherits it.
if [[ -f "$ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    set -a; source "$ENV_FILE"; set +a
else
    printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" \
        "WARNING: no config at $ENV_FILE — running with environment as-is" >> "$LOG_FILE"
fi

cd "$REPO_DIR"

# exec so launchd tracks the Python process itself (clean restarts via KeepAlive).
# The command loops internally; --interval is how often it polls Betfair.
exec "$PYTHON_BIN" -m stringtheory watch-bets \
    --interval "${STRING_BETWATCH_INTERVAL:-20}" \
    >> "$LOG_FILE" 2>&1
