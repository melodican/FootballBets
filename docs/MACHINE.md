# The Machine — Scout → Google Sheet → BF Bot Manager

Automates the two manual jobs: **picking** on-method games and **feeding** them
to BF Bot Manager, which then **places and hedges** on Betfair. The Scout is the
brain, BFBM is the hands, and a Google Sheet is the clean bridge between them.

## Where each piece runs

Because BFBM is Windows-only and runs in **Parallels** on the mini, while the
Scout is Python on the **Mac** side, the Sheet is what lets them talk without
either needing the other installed locally.

```
  MAC SIDE (macOS)                  GOOGLE CLOUD              WINDOWS VM (Parallels)
  ┌───────────────────┐            ┌───────────────┐         ┌────────────────────┐
  │ Scout (Python)    │  gspread   │ Google Sheet  │  CSV    │ BF Bot Manager     │
  │ stringtheory      │ ─────────► │ "STRING –     │  URL    │ Import Tips polls  │
  │ `scout` daily run │  (writes   │  BFBM Feed"   │ ──────► │ the published URL, │
  │                   │   rows)    │ (publish→CSV) │  (poll) │ places + hedges    │
  └───────────────────┘            └───────────────┘         └────────────────────┘
        │                                                             │
        └─ one daily email ping (optional)        Betfair's own alerts cover you
           of the slate                           from the moment a bet fires
```

Key point: BFBM reads a Google Sheet **only** via its *Publish to web → CSV* URL
(a normal share link will not work). The Scout *replaces* the sheet each run, so
BFBM always polls the current slate and nothing stale.

## The Sheet

- **Name:** `STRING – BFBM Feed` (in Glen's Google Drive)
- **ID:** `1fZL5_wmnSrpLDlGTAmx2K2VARUFDVWT9KzT_5-ATAaA`
- **Columns (BFBM's fixed, case-sensitive set):**
  `Provider, EventName, MarketId, MarketType, SelectionName, BetType, Handicap, StartTime, MinPrice, MaxPrice`

`MarketId` is left blank — the Scout knows API-Football ids, not Betfair market
ids, so BFBM auto-loads each market by `EventName + MarketType`. (If you'd rather
feed Betfair market ids directly, that's a later add — the bridge supports it.)

## The daily command (on the Mac)

```
python3 -m stringtheory scout \
    --date $(date +%F) \
    --sheet-id 1fZL5_wmnSrpLDlGTAmx2K2VARUFDVWT9KzT_5-ATAaA \
    --notify email        # or: none (just the Sheet) / telegram
```

What it does: scouts today's domestic men's leagues → scores S.T.R.I.N.G → for
each game emits **Over 0.5 Goals** (the green-on-the-goal banker) **and**, where
there's a clear favourite, **Match Odds on that favourite** (back the home
team/favourite) → publishes the slate to the Sheet → optionally emails you the
one "here's today's slate" ping. Unders-lean games (e.g. Japan) are held back.

Pick markets with `--markets goals,match_odds` (default is both); the two rows
run as separate BFBM strategies, told apart by the `MarketType` column
(`OVER_UNDER_05` vs `MATCH_ODDS`).

Without `--date` it reads a cached `--file` of fixtures, so you can dry-run offline.

## One-time setup (mini, when you're back)

1. **gspread:** `pip3 install gspread`
2. **Google service account** (so the Scout can write unattended):
   - Google Cloud Console → new project → enable the **Google Sheets API**.
   - Create a **service account** → create a **JSON key** → save it on the Mac
     (e.g. `~/.config/string/service_account.json`), pass it with `--credentials`.
   - **Share** the Sheet with the service account's email
     (`…@….iam.gserviceaccount.com`) as **Editor**.
3. **Publish to web → CSV:** in the Sheet, File → Share → Publish to web → the
   tab → CSV → copy the URL.
4. **BFBM:** Import Tips → point it at that published CSV URL, set the poll
   interval, and map the feed to your strategies (O0.5, Home Win, etc.).
5. **Email ping (optional):** set `SMTP_USER` / `SMTP_PASS` (a Gmail **App
   Password**, not your login) and `NOTIFY_EMAIL_TO` as env vars; or skip it and
   just read the Sheet (`--notify none`).
6. **Schedule it:** see *Scheduling* below — a `launchd` job runs it each morning.

## Scheduling (runs itself every morning)

Three files in the repo do this; nothing secret is committed.

1. **Config** (outside git):
   ```
   mkdir -p ~/.config/string
   cp config/string.env.example ~/.config/string/string.env
   chmod 600 ~/.config/string/string.env      # then fill it in
   ```
2. **The wrapper** `scripts/scout_daily.sh` loads that config, runs the Scout,
   logs every run to `~/.local/state/string/scout.log`, and exits non-zero (for
   the scheduler) if a publish fails — it never crashes the Mac. Test it by hand:
   ```
   bash scripts/scout_daily.sh ; tail ~/.local/state/string/scout.log
   ```
3. **The launchd job** `scripts/com.glen.string-scout.plist` fires it daily at
   08:30 (edit the two `/Users/CHANGE_ME` paths first):
   ```
   cp scripts/com.glen.string-scout.plist ~/Library/LaunchAgents/
   launchctl load ~/Library/LaunchAgents/com.glen.string-scout.plist
   launchctl start com.glen.string-scout      # run once now to check
   ```
   If the Mac was asleep at 08:30, launchd runs it on wake. Add more blocks under
   `StartCalendarInterval` for extra runs (e.g. a midday refresh).

## Data feed

Live fixtures/tables need an API-Football key in `API_FOOTBALL_KEY` (or
football-data.org via `FOOTBALL_DATA_TOKEN` with `--source footballdata`).
Keys live in environment variables on the Mac — never in git.

## Mini housekeeping (disk space)

The Parallels VM is the big consumer. If space gets tight:
- Parallels → the VM → **free up disk space** / reclaim unused space; delete old
  **snapshots** you don't need.
- Empty the macOS and Windows **Trash/Recycle Bin**.
- `brew cleanup` and clear `~/Library/Caches` on the Mac side.
- The Scout itself is tiny (pure Python, no heavy deps) — it's not the problem.
