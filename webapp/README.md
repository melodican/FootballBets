# Watch These Games — daily shortlist app

A phone-first page that shows the day's matches fitting the pre-match S.T.R.I.N.G
criteria, ranked by fit score. It is **selection only** — it places no bets and
names no stakes. The read happens in-play, on your terms.

`index.html` is self-contained: open it anywhere and it shows a baked-in sample
day. On the Mac Mini it looks for a live `shortlist.json` sitting next to it and
uses that instead, so each morning's real games appear automatically.

## Run it on the Mac Mini

Serve this folder and refresh the shortlist every morning.

```bash
# 1. From the repo root, write today's shortlist next to the page:
python -m stringtheory shortlist --json > webapp/shortlist.json

# 2. Serve the folder (any static server works):
cd webapp && python -m http.server 8080
```

Open `http://<mini-ip>:8080/` on your phone (same Wi-Fi). The page fetches
`shortlist.json` on load; if it isn't there yet, it falls back to the sample day
and says so at the bottom.

## Refresh it automatically each morning

Add one line so the shortlist regenerates before you wake up. With the
notification engine's launchd setup already in place, the simplest route is a
`cron`/launchd entry (adjust paths):

```bash
# every day at 08:00 — regenerate the shortlist the app reads
0 8 * * *  cd /path/to/FootballBets && /usr/bin/python3 -m stringtheory shortlist --json > webapp/shortlist.json
```

Oracle can also run `python -m stringtheory shortlist --json` on demand and drop
the output into `webapp/shortlist.json` whenever you ask over Telegram.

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
