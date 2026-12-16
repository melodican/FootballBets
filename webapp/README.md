# Watch These Games — daily shortlist app

A phone-first page that shows the day's matches fitting the pre-match S.T.R.I.N.G
criteria, ranked by fit score. It is **selection only** — it places no bets and
names no stakes. The read happens in-play, on your terms.

`index.html` is self-contained: open it anywhere and it shows a baked-in sample
day. On the Mac Mini it looks for a live `shortlist.json` sitting next to it and
uses that instead, so each morning's real games appear automatically.

## Manual mode — no API key, no cost

The quickest way to run the app for real, while you decide on a paid data plan:
**you jot down the day's standout mismatches, the toolkit scores and ranks them.**

```bash
# once: start your own daily file from the template
cp data/today.template.json data/today.json

# each morning: edit data/today.json with the games you fancy, then:
./scripts/build_today.sh          # scores + ranks them -> webapp/shortlist.json
```

For each game you add one block, read straight off a league table (Flashscore,
the league's own site): both teams' **position, games played, goals for/against,
and last-5 form**. The scorer does the rest — the Top-vs-Whipping-Boys read, the
expected-goals and form checks, the ranking — and drops it into the same app.
`data/today.json` is git-ignored (it's your working file). Run `build_today.sh`
with no `today.json` and it scores the template so you can see it work.

This needs no API key and never goes online. When you're ready to automate it
with live data, add an API-Football **Pro** key (see below) and the morning job
takes over — same app, same scoring, no more typing.

## Run it on the Mac Mini (automatic, with an API key)

Serve this folder and refresh the shortlist every morning.

```bash
# 1. From the repo root, write today's shortlist next to the page:
./scripts/refresh_shortlist.sh          # -> webapp/shortlist.json

# 2. Serve the folder (any static server works):
cd webapp && python3 -m http.server 8080
```

Open `http://<mini-ip>:8080/` on your phone (same Wi-Fi). The page fetches
`shortlist.json` on load; if it isn't there yet, it falls back to the sample day
and says so at the bottom. The app is dark by default; the ◐ button toggles light.

`refresh_shortlist.sh` only replaces the live feed when it builds valid JSON, so a
bad morning (a failed fetch) leaves yesterday's list in place rather than a broken page.

## Refresh it automatically from 8am

One launchd agent regenerates the shortlist every morning at 08:00. Save as
`~/Library/LaunchAgents/com.glen.shortlist.plist` (change `/path/to/FootballBets`
to the real checkout), then load it:

```bash
launchctl load ~/Library/LaunchAgents/com.glen.shortlist.plist
```

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.glen.shortlist</string>
  <key>ProgramArguments</key><array>
    <string>/bin/bash</string>
    <string>/path/to/FootballBets/scripts/refresh_shortlist.sh</string>
  </array>
  <!-- 08:00 every day; launchd also fires it once at load if the Mac was asleep at 8 -->
  <key>StartCalendarInterval</key><dict>
    <key>Hour</key><integer>8</integer>
    <key>Minute</key><integer>0</integer>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>EnvironmentVariables</key><dict>
    <!-- your API-Football key, so --date pulls real fixtures -->
    <key>API_FOOTBALL_KEY</key><string>REPLACE_ME</string>
  </dict>
  <key>StandardOutPath</key><string>/tmp/stringtheory-shortlist.log</string>
  <key>StandardErrorPath</key><string>/tmp/stringtheory-shortlist.err</string>
</dict></plist>
```

That writes `webapp/shortlist.json` at 8am; the served page picks it up on your
next refresh. To keep the page itself always available, run the `http.server` line
above under its own always-on agent (same pattern as the notification engine), or
just leave a terminal serving it.

Oracle can also run `./scripts/refresh_shortlist.sh` on demand whenever you ask
over Telegram — e.g. "refresh today's watchlist".

## What the feed contains

`shortlist --json` emits an array, one object per qualifying game:

| field | meaning |
|-------|---------|
| `match` | "Home v Away" |
| `country`, `league` | competition (on-method men's domestic leagues only) |
| `kickoff` | local kickoff time |
| `score` | 0–100 fit score; the cards rank and band on this |
| `favourite` | the side expected to dominate |
| `angle` | the trade shape the setup points to |
| `reasons` | why it qualified (Top vs Whipping Boys, expected goals, form) |

The page needs no live data connection of its own — it only reads the JSON the
toolkit produces, so your API key never leaves the Mini.
