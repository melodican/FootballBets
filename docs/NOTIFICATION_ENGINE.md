# The Notification Engine — "Watch These Games", automated

This is **Machine 1** from the automation plan: it finds the games and taps you
on the shoulder when the setup appears. It **never touches your money** — you
still place and trade every bet by hand. Its whole job is to make sure you're
*looking at the right game at the right minute*, the way you were with Swansea.

It has two jobs:

| Job | Command | When it runs |
|---|---|---|
| **Morning** — build the shortlist, push it to Telegram, and list the games it'll watch | `python -m stringtheory morning --date <today> --notify` | Once, each morning |
| **Watch** — poll those games live and alert when a favourite is battering them (or a green-up window opens, or a setup breaks) | `python -m stringtheory watch --date <today> --notify` | Always-on, every 60s |

## What the in-play alerts mean

Each alert is one of five reads (encoding the **S — Stats** step of S.T.R.I.N.G):

| Alert | State | What it's telling you |
|---|---|---|
| 🔥 **Battering** | `BATTERING` | Favourite is on top (possession, attacks, dangerous attacks) and hasn't yet put the game to bed. **Your entry window.** Value-check the line, set your exit. |
| 🟢 **Covers your line** | `COVERED` | Favourite now leads by 2+ (settles a −1.5). **Green-up window** — lay back to lock profit. |
| ⏳ **Window closing** | `STALLED` | All pressure, no breakthrough, and it's late. Don't force a fading edge. |
| ⚠️ **Setup broken** | `UPSET` | Favourite is *behind*. If you're holding a back, this is pre-set-exit territory — red up, don't let it ride to zero. |
| 👀 **Building** | `BUILDING` | Pressure rising, not decisive. No push — logged only. |

The thresholds are transparent (see `stringtheory/inplay.py`): dominance is a
0–100 blend of possession edge, attacks ratio, dangerous-attacks ratio and
shots-on-target edge. A battering fires at **dominance ≥ 70** with the favourite
not yet covering.

## Setup on the Mac Mini (the always-on box)

```bash
# 1. One-time
cd ~/ && git clone <repo> FootballBets && cd FootballBets
python3 -m pytest -q                     # confirm green

# 2. Secrets — env vars, NEVER committed
export API_FOOTBALL_KEY=...               # your API-Football key
export TELEGRAM_BOT_TOKEN=...             # from @BotFather (optional*)
export TELEGRAM_CHAT_ID=...               # your chat id (optional*)
```

*\*Telegram is optional.* If you set `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`,
the engine pushes straight to your phone. If you leave them unset, every message
is handed back as text for **Oracle** to relay into the chat you already share —
whichever you prefer.

### Dry-run it first (no API, no network)

```bash
python -m stringtheory morning --file data/fixtures_sample.json
python -m stringtheory watch  --file data/fixtures_sample.json --live-file data/live_sample.json
```

That replays a Malmö battering, a Man City green-up window and a Bodø upset, so
you can see exactly what lands on your phone before it's ever live.

### Always-on, via `launchd` (lives next to the video factory)

Save as `~/Library/LaunchAgents/com.glen.footyhunter.plist`, then
`launchctl load ~/Library/LaunchAgents/com.glen.footyhunter.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.glen.footyhunter</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/python3</string>
    <string>-m</string><string>stringtheory</string>
    <string>watch</string>
    <string>--date</string><string>TODAY</string>   <!-- Oracle rewrites this, or wrap in a tiny shell script -->
    <string>--interval</string><string>60</string>
    <string>--notify</string>
  </array>
  <key>WorkingDirectory</key><string>/Users/glenkirkham/FootballBets</string>
  <key>EnvironmentVariables</key><dict>
    <key>API_FOOTBALL_KEY</key><string>...</string>
    <key>TELEGRAM_BOT_TOKEN</key><string>...</string>
    <key>TELEGRAM_CHAT_ID</key><string>...</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>   <!-- restarts if it ever dies -->
  <key>StandardOutPath</key><string>/Users/glenkirkham/FootballBets/data/hunter.log</string>
  <key>StandardErrorPath</key><string>/Users/glenkirkham/FootballBets/data/hunter.err</string>
</dict></plist>
```

Simplest robust pattern: a one-line wrapper `run-hunter.sh` that sets
`TODAY=$(date +%F)` and `exec python3 -m stringtheory watch --date "$TODAY"
--interval 60 --notify`, pointed at by the plist. `KeepAlive` restarts it if it
crashes; a `launchd` `StartCalendarInterval` (or Oracle) relaunches it each
morning so `--date` rolls over.

### Or let Oracle drive it

Oracle can simply run `morning` at ~9am and keep a `watch` loop alive during
match hours, relaying each message into Telegram. The engine is stateless per
`--once` pass if you'd rather Oracle cron it minute-by-minute (it just loses
in-process dedupe, so you may get a repeat — harmless).

## What it deliberately does NOT do

- It does **not** place, size or lay a single bet. That's Machine 2, and it's
  parked until this has fed you real alerts for weeks and you trust them.
- It does **not** invent games. No on-method fixtures today → it says so.
- It only watches **on-method** games: men's domestic leagues, clear favourite.
  Cups, internationals, friendlies are gated out before the live poll — the one
  honest asterisk being that your Swansea bet itself was a U21 cup, which this
  would *not* have surfaced. That's the engine being stricter than you were, by
  design. (If you want U21 cups in, that's a one-line geography decision we take
  together, with eyes open about the variance.)
```
