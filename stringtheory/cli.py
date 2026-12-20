"""Command-line interface for the S.T.R.I.N.G toolkit.

Examples
--------
  # Is the price value for a strike rate you expect?
  python -m stringtheory value --strike 70 --price 1.8

  # What should I stake?
  python -m stringtheory stake --bankroll 500 --frontline 10

  # A goal came - how do I green up / leave a free bet?
  python -m stringtheory hedge --stake 500 --back 1.43 --lay 1.20 --mode green

  # Run the whole S.T.R.I.N.G checklist on a live game
  python -m stringtheory evaluate --country Sweden --minute 55 --score 0-0 \
      --market "Over 1.5 Goals" --shots 8-6 --da 60-40 --possession 63 \
      --form-goal 80 --form-line 91 --strike 80 --price 1.9 \
      --intent "Top vs bottom, home side chasing automatic promotion"

  # Log a settled trade and see your report
  python -m stringtheory log --match "France v Sweden" --country France \
      --market "Over 0.5 Goals" --price 2.05 --stake 500 --pnl 514.52 --strategy STRING
  python -m stringtheory report
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from typing import Optional, Tuple

from . import (analytics, betfair, betfair_markets, betwatch, bfbm,
               campaign as campaign_mod, dashboard, drive_sync, evaluate,
               geography, gsheet, hedging, inplay, journal, ledger, manifest,
               notify, notify_email, notify_slack, numbers, over05, positions,
               runner, shortlist, staking)


def _parse_pair(text: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
    if not text:
        return None, None
    parts = text.replace(":", "-").split("-")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"expected 'home-away', got '{text}'")
    return float(parts[0]), float(parts[1])


def cmd_value(args) -> int:
    v = numbers.assess_value(args.strike, args.price, args.commission)
    print(v.summary)
    print(f"  Break-even price (no commission): {v.required_price:.3f}")
    print(f"  Break-even price (after {args.commission:.0%} comm.): {v.required_price_after_commission:.3f}")
    return 0


def cmd_stake(args) -> int:
    plan = staking.StakingPlan(bankroll=args.bankroll, frontline_pct=args.frontline / 100.0)
    print(plan.describe())
    return 0


def cmd_hedge(args) -> int:
    result = hedging.hedge(args.stake, args.back, args.lay, mode=args.mode, commission=args.commission)
    print(result.summary)
    return 0


def cmd_redup(args) -> int:
    r = hedging.cash_out(args.stake, args.back, args.lay, commission=args.commission)
    locked = r.profit_if_event
    verb = "GREEN UP (locked profit)" if locked >= 0 else "RED UP (capped loss)"
    print(f"{verb}: lay £{r.lay_stake:.2f} @ {r.lay_price:.2f} → "
          f"£{locked:+.2f} either way (liability £{r.liability:.2f}).")
    return 0


def cmd_geo(args) -> int:
    print(geography.assess_country(args.country).summary)
    return 0


def _emit_json(payload) -> None:
    print(json.dumps(payload, default=lambda o: dataclasses.asdict(o)
                     if dataclasses.is_dataclass(o) else str(o), indent=2))


def cmd_evaluate(args) -> int:
    home_shots, away_shots = _parse_pair(args.shots)
    da_home, da_away = _parse_pair(args.da)
    hs, as_ = _parse_pair(args.score)
    ctx = evaluate.MatchContext(
        country=args.country,
        competition_type=args.competition,
        minute=args.minute,
        home_score=int(hs or 0),
        away_score=int(as_ or 0),
        market=args.market,
        dangerous_attacks_home=int(da_home) if da_home is not None else None,
        dangerous_attacks_away=int(da_away) if da_away is not None else None,
        shots_home=int(home_shots) if home_shots is not None else None,
        shots_away=int(away_shots) if away_shots is not None else None,
        possession_home=args.possession,
        goal_after_minute_pct=args.form_goal,
        over_line_pct=args.form_line,
        intent_note=args.intent,
        strike_rate=args.strike,
        offered_price=args.price,
        commission=args.commission,
    )
    result = evaluate.evaluate(ctx)
    if getattr(args, "json", False):
        _emit_json({
            "verdict": result.verdict,
            "checks": [{"letter": c.letter, "status": c.status, "message": c.message}
                       for c in result.checks],
            "value": dataclasses.asdict(result.value) if result.value else None,
            "reasons": result.reasons,
        })
    else:
        print(result.describe())
    return 0


def cmd_log(args) -> int:
    trade = journal.Trade(
        match=args.match,
        country=args.country,
        competition=args.competition,
        market=args.market,
        side=args.side,
        minute=args.minute,
        price=args.price,
        stake=args.stake,
        pnl=args.pnl,
        strategy=args.strategy,
        notes=args.notes,
    )
    journal.append_trade(trade, args.path)
    print(f"Logged: {trade.match} | {trade.market} | £{trade.pnl:+.2f} ({trade.result}) -> {args.path}")
    return 0


def cmd_report(args) -> int:
    print(journal.format_report(args.path))
    return 0


def cmd_analyse(args) -> int:
    print(betfair.format_analysis(args.path, commission=args.commission))
    return 0


def cmd_position(args) -> int:
    open_positions = []
    if args.open:
        for spec in args.open:
            # format: "Match|Selection|Market[|side]"
            parts = spec.split("|")
            open_positions.append(positions.Position(
                match=parts[0], selection=parts[1] if len(parts) > 1 else "",
                market=parts[2] if len(parts) > 2 else "",
                side=parts[3] if len(parts) > 3 else "back",
            ))
    candidate = positions.Position(
        match=args.match, selection=args.selection, market=args.market,
        side=args.side, price=args.price,
        exit_price=args.exit_price, exit_minute=args.exit_minute,
    )
    proposal = positions.propose_entry(
        bankroll=args.bankroll, candidate=candidate, open_positions=open_positions,
        frontline_pct=args.frontline / 100.0, strike_rate=args.strike,
        commission=args.commission,
    )
    print(proposal.telegram)
    return 0


def cmd_shortlist(args) -> int:
    if args.date:
        try:
            fixtures = _fetch_live(args.date, getattr(args, "source", "apifootball"))
        except Exception as exc:  # network blocked here; runs on your machine
            # Warning must go to stderr so --json stdout stays valid JSON for the feed.
            print(f"Live fetch failed ({exc}). Falling back to --file if given.",
                  file=sys.stderr)
            if not args.file:
                return 1
            fixtures = shortlist.load_fixtures_json(args.file)
    else:
        fixtures = shortlist.load_fixtures_json(args.file)
    if getattr(args, "json", False):
        items = shortlist.build_shortlist(fixtures, min_score=args.min_score)[:args.top]
        _emit_json([{
            "match": it.match, "country": it.fixture.country,
            "league": it.fixture.league_name, "kickoff": it.fixture.kickoff,
            "score": it.score, "angle": it.angle, "favourite": it.favourite,
            "home": it.fixture.home.name, "away": it.fixture.away.name,
            "home_form": it.fixture.home.form[-5:].upper(),
            "away_form": it.fixture.away.form[-5:].upper(),
            "reasons": it.reasons,
        } for it in items])
    elif getattr(args, "telegram", False):
        print(shortlist.format_telegram(fixtures, top=args.top, min_score=args.min_score))
    else:
        print(shortlist.format_shortlist(fixtures, top=args.top, min_score=args.min_score,
                                         show_reasons=not args.no_reasons))
    return 0


def _resolve_date(value):
    """Turn 'today'/'tomorrow'/'yesterday' into an ISO YYYY-MM-DD date.

    An explicit ISO date (or anything else) passes straight through, so the
    data source always receives a real date to slice the season from.
    """
    import datetime
    key = (value or "today").strip().lower()
    if key == "today":
        return datetime.date.today().isoformat()
    if key == "tomorrow":
        return (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    if key == "yesterday":
        return (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    return value


def _fetch_live(date, source="apifootball", with_recent=False):
    """Fetch a day's fixtures + tables from the chosen free/paid data source.

    'footballdata' -> football-data.org (free tier: the big leagues).
    'apifootball'  -> API-Football (needs a plan with current-season access).

    ``with_recent`` pulls each on-method team's recent results too (one request
    per team), so the O0.5 base-rate gate has its goals history. API-Football only.
    """
    date = _resolve_date(date)
    if source == "footballdata":
        from . import footballdata
        return footballdata.fixtures_for_date(date)
    from . import apifootball
    return apifootball.fixtures_for_date(date, leagues=apifootball.load_watched_leagues(),
                                         with_recent=with_recent)


def _load_fixtures(args):
    """Shared fixture loader for shortlist/morning/watch: live by date, else file."""
    if getattr(args, "date", None):
        try:
            return _fetch_live(args.date, getattr(args, "source", "apifootball"))
        except Exception as exc:  # network blocked in dev container; runs on the Mac
            print(f"Live fetch failed ({exc}). Falling back to --file.", file=sys.stderr)
            return shortlist.load_fixtures_json(args.file)
    return shortlist.load_fixtures_json(args.file)


def cmd_morning(args) -> int:
    """The morning push: Telegram shortlist + the games it'll watch in play."""
    fixtures = _load_fixtures(args)
    msg = runner.morning_message(fixtures, top=args.top, min_score=args.min_score)
    targets = runner.watch_targets(fixtures, min_score=args.watch_min, top=args.watch_top)
    if getattr(args, "json", False):
        _emit_json({
            "message": msg,
            "watch": [{"fixture_id": t.fixture_id, "match": t.match,
                       "favourite": t.favourite, "country": t.country,
                       "score": t.score, "angle": t.angle} for t in targets],
        })
        return 0
    print(msg)
    if targets:
        print("\nWatching in play:")
        for t in targets:
            fid = t.fixture_id if t.fixture_id is not None else "—"
            print(f"  [{fid}] {t.match} ({t.country}) — fav {t.favourite}, watch {t.score:.0f}")
    if getattr(args, "notify", False):
        status = notify.send(msg)
        print(f"\n[telegram] {'sent' if status['delivered'] else 'relay (set TELEGRAM_* to auto-send)'}",
              file=sys.stderr)
    return 0


def _live_from_file(path):
    """Build a fetch_live backed by a JSON map {fixture_id: live-stats-dict}."""
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    table = {int(k): v for k, v in raw.items()}

    def fetch(target):
        d = table.get(target.fixture_id)
        return inplay.LiveStats(**d) if d else None
    return fetch


def cmd_watch(args) -> int:
    """Poll the live watch games and push the reads worth acting on."""
    import time
    fixtures = _load_fixtures(args)
    targets = runner.watch_targets(fixtures, min_score=args.watch_min, top=args.watch_top)
    if not targets:
        print("No watch targets (no on-method games with a clear favourite + id).")
        return 0

    if args.live_file:
        fetch_live = _live_from_file(args.live_file)   # offline / dry run
        client_send = None
    else:
        from . import apifootball
        fetch_live = runner.live_fetcher(apifootball.Client())
        client_send = notify.send if args.notify else None

    state = runner.WatchState()
    once = args.once or bool(args.live_file) or args.interval <= 0

    def one_pass():
        result = runner.watch_pass(targets, fetch_live, state=state)
        for read in result.reads:
            print(read.telegram)
            print("-" * 40)
            if client_send:
                client_send(read.telegram)
        if not result.reads and args.verbose:
            for r in result.all_reads:
                print(f"[quiet] {r.match}: {r.state} dom {r.dominance:.0f} ({r.score}, {r.minute}')")
        return result

    if once:
        one_pass()
        return 0
    print(f"Watching {len(targets)} game(s) every {args.interval}s. Ctrl-C to stop.",
          file=sys.stderr)
    try:
        while True:
            one_pass()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
    return 0


def cmd_campaign(args) -> int:
    path = args.path
    if args.action == "start":
        c = campaign_mod.Campaign(
            name=args.name, start_bankroll=args.bankroll, bankroll=args.bankroll,
            unit_pct=args.unit / 100.0, hard_cap_pct=args.cap / 100.0,
            ring_fenced=args.ring_fence,
        )
        c.save(path)
        print("Campaign started.\n" + c.describe())
        return 0

    c = campaign_mod.Campaign.load(path)
    if c is None:
        print("No campaign yet. Run:  campaign start --bankroll 300", file=sys.stderr)
        return 1

    if args.action == "status":
        print(c.describe())
    elif args.action == "check":
        level, msg = c.check_stake(args.stake, event=args.event,
                                   event_exposure=args.on_event)
        print(f"{level} — {msg}")
    elif args.action == "record":
        import datetime
        entry = c.record(
            args.pnl,
            event=args.event,
            market=args.market,
            bucket=args.bucket,
            odds=args.odds,
            stake=args.stake,
            result=args.result,
            date=args.date or datetime.date.today().isoformat(),
            note=args.note,
        )
        c.save(path)
        print(f"Recorded #{entry['n']}: £{args.pnl:+.2f} ({entry['result'] or 'settled'}).\n"
              + c.describe())
    return 0


def _parse_markets(text: str) -> tuple:
    """Parse a comma-separated --markets string into a validated tuple."""
    allowed = {"goals", "match_odds", "fade"}
    picked = tuple(m.strip() for m in (text or "").split(",") if m.strip())
    bad = [m for m in picked if m not in allowed]
    if bad:
        raise SystemExit(f"Unknown market(s) {bad}; choose from {sorted(allowed)}.")
    return picked or runner.DEFAULT_MARKETS


def _price_confirm_fade(client, tips, stamp=""):
    """Keep a fade (in-form underdog) MATCH_ODDS tip only if the live price confirms
    the backed side is a genuine underdog inside the fade band. Fails closed: if the
    price fetch errors, every fade row is held rather than fired blind.
    """
    if not tips:
        return tips
    mo_ids = sorted({t.market_id for t in tips if t.market_id})
    try:
        books = client.list_market_book(mo_ids)
    except Exception as exc:  # noqa: BLE001 - no price => don't bet blind
        print(f"[scout {stamp}] fade price check failed ({exc}); "
              f"holding all {len(mo_ids)} fade market(s).", file=sys.stderr)
        return []
    prices = {str(b.get("marketId")): betfair_markets.best_back_prices(b)
              for b in (books or [])}
    kept, dropped = [], []
    for t in tips:
        if betfair_markets.confirm_underdog(prices.get(str(t.market_id), {}),
                                            t.selection_id):
            kept.append(t)
        else:
            dropped.append(t)
    for t in dropped:
        print(f"[fade-unconfirmed] {t.event_name} / {t.selection_name} — "
              "not a genuine underdog in the fade band; held.", file=sys.stderr)
    if dropped:
        print(f"[scout {stamp}] held {len(dropped)} unconfirmed fade row(s).",
              file=sys.stderr)
    return kept


def _price_confirm_match_odds(client, tips, stamp=""):
    """Drop any Match Odds tip the live market doesn't confirm as the favourite.

    Fetches best-back prices for the resolved MATCH_ODDS markets and keeps a row
    only when its backed selection is the market's clear favourite. Fails closed:
    if the price fetch errors, every Match Odds row is held rather than fired
    blind. Non-MO rows (the goals leg) always pass through.
    """
    mo_ids = sorted({t.market_id for t in tips
                     if t.market_type == "MATCH_ODDS" and t.market_id})
    if not mo_ids:
        return tips
    try:
        books = client.list_market_book(mo_ids)
    except Exception as exc:  # noqa: BLE001 - no price => don't bet blind
        print(f"[scout {stamp}] Match Odds price check failed ({exc}); "
              f"holding all {len(mo_ids)} Match Odds market(s).", file=sys.stderr)
        return [t for t in tips if t.market_type != "MATCH_ODDS"]
    prices = {str(b.get("marketId")): betfair_markets.best_back_prices(b)
              for b in (books or [])}
    kept, dropped = betfair_markets.price_confirm_tips(tips, prices)
    for t in dropped:
        print(f"[match-odds-unconfirmed] {t.event_name} / {t.selection_name} — "
              "not the market's clear favourite; held.", file=sys.stderr)
    if dropped:
        print(f"[scout {stamp}] held {len(dropped)} unconfirmed Match Odds row(s).",
              file=sys.stderr)
    return kept


def cmd_bfbm(args) -> int:
    """Emit a BF Bot Manager import CSV — from the Scout, or from manual picks.

    With --pick specs: build those rows directly.
    Otherwise: run the Scout over the fixtures (live --date or --file) and feed
    the on-method shortlist straight through the bridge.
    """
    skipped = []
    if args.pick:
        tips = []
        for spec in args.pick:
            parts = [p.strip() for p in spec.split("|")]
            if len(parts) < 2:
                print(f"Bad --pick {spec!r}; expected "
                      f"'Home v Away|MARKET[|BACK/LAY[|MarketId]]'", file=sys.stderr)
                return 1
            event, market = parts[0], parts[1]
            bet_type = parts[2] if len(parts) > 2 and parts[2] else "BACK"
            market_id = parts[3] if len(parts) > 3 else ""
            try:
                tips.append(bfbm.make_tip(args.provider, event, market,
                                          bet_type=bet_type, market_id=market_id))
            except ValueError as exc:
                print(f"Skipping {spec!r}: {exc}", file=sys.stderr)
                return 1
    else:
        fixtures = _load_fixtures(args)
        feed = runner.bfbm_feed(fixtures, provider=args.provider,
                                goals_line=args.goals_line, min_score=args.min_score,
                                top=args.top, include_unders=args.include_unders,
                                markets=_parse_markets(args.markets))
        tips, skipped = feed.tips, feed.skipped

    if not tips:
        print("No tips. Give --pick specs, or a fixtures source (--date/--file) "
              "with on-method games above --min-score.", file=sys.stderr)
        if skipped:
            for match, reason in skipped:
                print(f"  skipped {match}: {reason}", file=sys.stderr)
        return 1

    published = False
    if args.sheet_id:
        try:
            n = gsheet.publish_feed(tips, args.sheet_id, args.worksheet, args.credentials)
            print(f"Published {n} tip(s) to sheet worksheet '{args.worksheet}'. "
                  "BFBM polls the published-to-web CSV URL.")
            published = True
        except ImportError:
            print("Publishing needs gspread on this machine:  pip install gspread",
                  file=sys.stderr)
            return 1
        except Exception as exc:  # creds/network live only on the mini
            print(f"Sheet publish failed ({exc}). Check --credentials and that the "
                  "sheet is shared with the service account.", file=sys.stderr)
            return 1

    if args.out:
        bfbm.write_csv(tips, args.out)
        print(f"Wrote {len(tips)} tip(s) -> {args.out}")
    elif not published:
        print(bfbm.to_csv(tips), end="")
    for match, reason in skipped:
        print(f"[skipped] {match}: {reason}", file=sys.stderr)
    return 0


def cmd_scout(args) -> int:
    """The daily driver: scout -> feed -> publish to the Sheet -> (optional ping).

    The Sheet is the real output; the notification covers only the one daily
    'here's the slate' moment, since Betfair alerts Glen once a bet fires.
    """
    import datetime
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    print(f"[scout {stamp}] starting", file=sys.stderr)

    # Scout PUBLISHES to the live Sheet that BFBM reads, so — unlike the
    # read-only shortlist/morning commands — it must NEVER fall back to the
    # bundled demo fixtures when a live fetch fails. Feeding fake games to a
    # live betting bot is the one thing we cannot allow. On any fetch failure,
    # publish nothing and exit non-zero so the scheduler/log flags it loudly.
    markets = _parse_markets(args.markets)
    if getattr(args, "date", None):
        try:
            # O0.5 needs each team's recent goals history; pull it when goals are in play.
            fixtures = _fetch_live(args.date, getattr(args, "source", "apifootball"),
                                   with_recent=("goals" in markets))
        except Exception as exc:
            print(f"[scout {stamp}] LIVE FETCH FAILED ({exc}). "
                  "Sheet left untouched — nothing published.", file=sys.stderr)
            return 2
    elif getattr(args, "file", None):
        fixtures = shortlist.load_fixtures_json(args.file)
    else:
        print(f"[scout {stamp}] no --date or --file given; nothing to do.",
              file=sys.stderr)
        return 2

    # Two independent nets, merged: the widened O0.5 base-rate play (every
    # on-method game whose goals history pays at the trigger) and the
    # Top-vs-Whipping-Boys Match Odds back (hard-gated + price-confirmed later).
    entries, skipped = [], []
    if "goals" in markets:
        o5 = runner.over05_feed(fixtures, provider=args.provider,
                                goals_line=args.goals_line,
                                price=getattr(args, "o05_price", over05.DEFAULT_TRIGGER_PRICE),
                                commission=getattr(args, "o05_commission", 0.0),
                                margin=getattr(args, "o05_margin", 0.0))
        entries += o5.entries
        skipped += o5.skipped
    if "match_odds" in markets:
        mo = runner.bfbm_feed(fixtures, provider=args.provider, goals_line=args.goals_line,
                              min_score=args.min_score, top=args.top,
                              include_unders=args.include_unders,
                              markets=("match_odds",))
        entries += mo.entries
        skipped += mo.skipped
    fade_tip_ids = set()
    if "fade" in markets:
        # UNPROVEN opt-in play: back the in-form away side vs a struggling home
        # giant. Tracked by object identity so it's price-confirmed as an UNDERDOG
        # (confirm_underdog), never as a favourite like the hard-gated MO leg.
        fade = runner.fade_feed(fixtures, provider=args.provider)
        entries += fade.entries
        skipped += fade.skipped
        fade_tip_ids = {id(e.tip) for e in fade.entries}
    feed = runner.BfbmFeed(entries=entries, skipped=skipped)

    # Resolve the real Betfair id trio (EventId + MarketId + SelectionId) so BFBM
    # can fire — it bets on ids, not names, and won't place without them. Needs a
    # BETFAIR_APP_KEY + login in the environment; if they aren't set we skip
    # quietly. A resolve failure (e.g. Cloudflare blocks a datacentre IP) never
    # sinks the run.
    import os
    resolved_ran = False
    if os.environ.get("BETFAIR_APP_KEY") and not getattr(args, "no_market_ids", False):
        try:
            client = betfair_markets.client_from_env()
            n_ids, misses = betfair_markets.resolve_tips(
                feed.tips, client, date=_resolve_date(getattr(args, "date", None)))
            resolved_ran = True
            print(f"[scout {stamp}] resolved {n_ids} Betfair id trio(s).",
                  file=sys.stderr)
            for ev, mt in misses:
                print(f"[marketid-miss] {ev} / {mt} — no open market "
                      "(usually a goal already scored, or a name mismatch). Held out.",
                      file=sys.stderr)
        except Exception as exc:
            print(f"[scout {stamp}] MarketId resolve failed ({exc}) — "
                  "publishing with blank ids.", file=sys.stderr)

    # BFBM rejects a row without MarketId + SelectionId, so once resolution has
    # run we publish ONLY fully-resolved rows and hold the rest (already logged as
    # [marketid-miss]). If resolution didn't run (no key), keep every row so the
    # sheet isn't silently emptied.
    publish_tips = feed.tips
    if resolved_ran:
        publish_tips = [t for t in feed.tips if t.market_id and t.selection_id]
        held = len(feed.tips) - len(publish_tips)
        if held:
            print(f"[scout {stamp}] holding {held} unresolved row(s) out of the feed.",
                  file=sys.stderr)
        # Price-confirm by leg: the hard-gated Match Odds back must be the market's
        # clear FAVOURITE; a fade back must be a genuine UNDERDOG in the fade band.
        # Both fail closed — a row we can't price is held, never fired blind. (The
        # goals leg is price-triggered in-play by BFBM, not here.)
        fade_rows = [t for t in publish_tips if id(t) in fade_tip_ids]
        rest = [t for t in publish_tips if id(t) not in fade_tip_ids]
        rest = _price_confirm_match_odds(client, rest, stamp)
        fade_rows = _price_confirm_fade(client, fade_rows, stamp)
        publish_tips = rest + fade_rows

    # Summary reflects what actually fired — not rows held as unresolved or
    # price-unconfirmed — so the Slack/e-mail note never claims a bet we withheld.
    published_feed = dataclasses.replace(
        feed, entries=[e for e in feed.entries if e.tip in publish_tips])
    summary = runner.scout_summary(published_feed)

    publish_failed = False
    if args.sheet_id:
        try:
            n = gsheet.publish_feed(publish_tips, args.sheet_id, args.worksheet,
                                    args.credentials, stamp=stamp)
            print(f"[scout {stamp}] published {n} fireable tip(s) to the Sheet.", file=sys.stderr)
        except ImportError:
            print("Publishing needs gspread on this machine:  pip install gspread",
                  file=sys.stderr)
            publish_failed = True
        except Exception as exc:  # creds/network live only on the mini
            print(f"Sheet publish failed ({exc}).", file=sys.stderr)
            publish_failed = True

    print(summary)

    # Record what we actually published, so the ledger can tell the machine's
    # bets (a game from the Scout) from a manual sheet edit. Keyed on the Betfair
    # id pair BFBM bets on; only fully-resolved rows that genuinely published are
    # logged. Never fatal — a manifest hiccup must not sink the pipeline.
    if not publish_failed and publish_tips:
        try:
            import os
            mpath = os.environ.get("STRING_MANIFEST_PATH") or manifest.DEFAULT_MANIFEST_PATH
            n_m = manifest.record(
                publish_tips, mpath, date=_resolve_date(getattr(args, "date", None)))
            if n_m:
                print(f"[manifest] recorded {n_m} new selection(s) -> {mpath}",
                      file=sys.stderr)
        except Exception as exc:  # noqa: BLE001 - never sink the run over a log
            print(f"[manifest] record failed ({exc}).", file=sys.stderr)

    # Slack ping — the "bets are live" alert. Fires automatically whenever the
    # Scout publishes fireable rows on our games, so Glen sees the armed slate
    # the instant it goes up. It's independent of --notify (which is the daily
    # slate summary): just set SLACK_WEBHOOK_URL on the Mac to switch it on.
    # Guarded on a clean publish with rows, and never fatal — a notification
    # must not be able to sink the pipeline that fires real money.
    if notify_slack.configured() and not publish_failed and publish_tips:
        slack_status = notify_slack.send(
            notify_slack.format_armed(
                publish_tips, date=_resolve_date(getattr(args, "date", None))))
        print(f"[slack] {'posted' if slack_status['delivered'] else slack_status['via']}",
              file=sys.stderr)

    if args.notify == "email":
        status = notify_email.send("STRING — today's slate", summary)
        print(f"[email] {'sent' if status['delivered'] else status['via']}", file=sys.stderr)
    elif args.notify == "telegram":
        status = notify.send(summary)
        print(f"[telegram] {'sent' if status['delivered'] else status['via']}", file=sys.stderr)

    for match, reason in feed.skipped:
        print(f"[skipped] {match}: {reason}", file=sys.stderr)
    # Non-zero when a requested publish failed, so a scheduler/log flags it.
    return 1 if publish_failed else 0


def cmd_betfair_check(args) -> int:
    """Resolve fixtures to Betfair MarketIds and print them — no publish.

    A quick on-the-Mac check that the delayed app key + login work and that our
    team-name matching lines up with Betfair's markets. Exit 1 if any miss.
    """
    if getattr(args, "date", None):
        try:
            fixtures = _fetch_live(args.date, getattr(args, "source", "apifootball"))
        except Exception as exc:
            print(f"Live fetch failed ({exc}).", file=sys.stderr)
            return 2
    else:
        fixtures = shortlist.load_fixtures_json(args.file)
    feed = runner.bfbm_feed(fixtures, provider=args.provider, goals_line=args.goals_line,
                            min_score=args.min_score, top=args.top,
                            include_unders=args.include_unders,
                            markets=_parse_markets(args.markets))
    client = betfair_markets.client_from_env()
    n_ids, misses = betfair_markets.resolve_tips(
        feed.tips, client, date=_resolve_date(getattr(args, "date", None)))
    for tip in feed.tips:
        if tip.market_id and tip.selection_id:
            tag = f"mkt {tip.market_id} / sel {tip.selection_id}"
        else:
            tag = "— NO MATCH —"
        print(f"{tip.event_name:<34} {tip.market_type:<16} "
              f"{tip.selection_name:<22} {tag}")
    print(f"\nResolved {n_ids}/{len(feed.tips)} MarketId(s); {len(misses)} miss(es).",
          file=sys.stderr)
    return 0 if not misses else 1


def cmd_watch_bets(args) -> int:
    """Poll Betfair for freshly-matched bets and ping Slack the instant one fills.

    Runs on the Mac (Betfair blocks datacentre IPs). On first run it primes the
    seen-set from the bets already live — so a mid-session start doesn't flood the
    channel — unless --replay is given. Then each new match is posted once.
    """
    import os
    import time
    client = betfair_markets.client_from_env()
    state_path = args.state or os.path.join(
        os.path.expanduser("~/.local/state/string"), "seen_bets.json")
    soccer_only = not args.all_sports
    manifest_path = (os.environ.get("STRING_MANIFEST_PATH")
                     or manifest.DEFAULT_MANIFEST_PATH)
    machine_only = getattr(args, "machine_only", False)

    first_run = not os.path.exists(state_path)
    seen = betwatch.load_seen(state_path)
    if first_run and not args.replay:
        try:
            betwatch.mark_all(client.list_current_orders(), seen,
                              soccer_only=soccer_only)
            betwatch.save_seen(state_path, seen)
            print(f"[betwatch] primed {len(seen)} live bet(s); will ping only NEW "
                  "matches. Use --replay to announce current ones too.",
                  file=sys.stderr)
        except Exception as exc:  # noqa: BLE001 - login/network live only on the Mac
            print(f"[betwatch] prime failed ({exc}); continuing.", file=sys.stderr)

    def one_pass() -> int:
        try:
            orders = client.list_current_orders()
        except Exception as exc:  # noqa: BLE001 - never let a poll crash the daemon
            print(f"[betwatch] poll failed ({exc}).", file=sys.stderr)
            return 0
        fresh, _ = betwatch.new_matched(orders, seen, soccer_only=soccer_only)
        catalogue = {}
        if fresh:
            try:
                catalogue = client.describe_markets(
                    [o.get("marketId") for o in fresh])
            except Exception as exc:  # noqa: BLE001 - names are best-effort
                print(f"[betwatch] name lookup failed ({exc}); posting with ids.",
                      file=sys.stderr)
        # Reloaded each pass so selections the Scout publishes mid-day are known.
        # When the manifest is empty we can't vouch for anything, so leave bets
        # UNtagged (neutral "Bet live") rather than wrongly asserting "Manual".
        mkeys = manifest.load_keys(manifest_path)
        posted = 0
        for order in fresh:
            machine = betwatch.is_machine_bet(order, mkeys) if mkeys else None
            if machine_only and not machine:
                continue                       # skip manual bets when asked to
            line = betwatch.format_matched(order, catalogue=catalogue,
                                           machine=machine)
            print(line)
            posted += 1
            if notify_slack.configured():
                status = notify_slack.send(line)
                print(f"[slack] {'posted' if status['delivered'] else status['via']}",
                      file=sys.stderr)
        if fresh:
            betwatch.save_seen(state_path, seen)
        return posted

    if args.once or args.interval <= 0:
        one_pass()
        return 0

    print(f"[betwatch] watching Betfair bets every {args.interval}s. Ctrl-C to stop.",
          file=sys.stderr)
    try:
        while True:
            one_pass()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\n[betwatch] stopped.", file=sys.stderr)
    return 0


def cmd_ledger_sync(args) -> int:
    """Pull the machine's settled bets from Betfair into the automation ledger.

    Fully hands-off: reads cleared orders (exact prices, sizes, the hedge leg,
    gross P/L), keeps the automation's, dedupes by betId and appends to a ledger
    CSV kept separate from Glen's manual trades. Runs on the Mac (Betfair blocks
    datacentre IPs). Idempotent — safe to run on a schedule.
    """
    # Decide the machine-vs-manual filter before touching Betfair. The Scout
    # manifest is the default signal: only bets on selections the Scout actually
    # published count, so a manual sheet test never lands on the books. A
    # --strategy-ref overrides it (once BFBM is confirmed to stamp one).
    import os
    strategy_ref = getattr(args, "strategy_ref", None)
    manifest_keys = None
    if not strategy_ref:
        manifest_path = (getattr(args, "manifest", None)
                         or os.environ.get("STRING_MANIFEST_PATH")
                         or manifest.DEFAULT_MANIFEST_PATH)
        if not os.path.exists(manifest_path):
            print(f"[ledger] no Scout manifest at {manifest_path} — nothing to "
                  "reconcile yet (run the Scout first, or pass --strategy-ref). "
                  "Logged nothing.", file=sys.stderr)
            return 0
        manifest_keys = manifest.load_keys(manifest_path)

    client = betfair_markets.client_from_env()
    settled_from = None
    if getattr(args, "since", None):
        settled_from = f"{_resolve_date(args.since)}T00:00:00Z"
    try:
        orders = client.list_cleared_orders(
            settled_from=settled_from,
            event_type_ids=[betfair_markets.SOCCER_EVENT_TYPE])
    except Exception as exc:  # noqa: BLE001 - login/network live only on the Mac
        print(f"[ledger] cleared-orders fetch failed ({exc}).", file=sys.stderr)
        return 2

    # Cleared orders carry no usable names with the delayed key, so enrich
    # event/runner names from listMarketCatalogue (same fix as the watcher).
    # Best-effort: names just fall back to ids if the catalogue lookup fails.
    catalogue = None
    try:
        market_ids = sorted({str(o.get("marketId")) for o in orders
                             if o.get("marketId")})
        if market_ids:
            catalogue = client.describe_markets(market_ids)
    except Exception as exc:  # noqa: BLE001 - names are a nicety, never fatal
        print(f"[ledger] name enrichment skipped ({exc}); using ids.",
              file=sys.stderr)

    # Arm-time truth wins: the Scout manifest captured event / market / runner /
    # competition while each market was OPEN, so it stays reliable after
    # settlement (when the live catalogue drops competition and often the market
    # type). Merge it over the Betfair lookup — manifest first — so the ledger and
    # the learning rows carry real league names, not "?" / "market".
    enrich_manifest = (getattr(args, "manifest", None)
                       or os.environ.get("STRING_MANIFEST_PATH")
                       or manifest.DEFAULT_MANIFEST_PATH)
    catalogue = manifest.merge_catalogues(manifest.catalogue(enrich_manifest), catalogue)

    existing = ledger.existing_bet_ids(args.path)
    trades = ledger.new_trades(orders, existing_ids=existing,
                               strategy_ref=strategy_ref,
                               manifest_keys=manifest_keys,
                               catalogue=catalogue)
    for trade in trades:
        journal.append_trade(trade, args.path)

    staked = sum(t.stake for t in trades)
    pnl = sum(t.pnl for t in trades)
    print(f"[ledger] added {len(trades)} settled bet(s) "
          f"(staked £{staked:,.2f}, gross P/L £{pnl:+,.2f}) -> {args.path}",
          file=sys.stderr)

    # Learning capture: one rich row per position (features + ride-vs-hedge
    # counterfactual) alongside the raw leg ledger. Idempotent, never fatal —
    # a capture hiccup must not sink the book.
    try:
        def _machine(o):
            return ledger.is_machine_order(o, strategy_ref=strategy_ref,
                                           manifest_keys=manifest_keys)
        rows = analytics.position_rows(orders, catalogue=catalogue,
                                       is_machine=_machine)
        apath = (getattr(args, "analytics_path", None)
                 or os.environ.get("STRING_ANALYTICS_PATH")
                 or analytics.DEFAULT_ANALYTICS_PATH)
        added = analytics.append_positions(rows, apath)
        print(f"[ledger] captured {added} new position(s) for learning -> {apath}",
              file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - capture is additive, never fatal
        print(f"[ledger] learning capture skipped ({exc}).", file=sys.stderr)

    # Refresh the self-contained HTML dashboard so every reconcile updates the
    # view (open it on the mini, or sync to Drive for the phone). Never fatal.
    try:
        apath = (getattr(args, "analytics_path", None)
                 or os.environ.get("STRING_ANALYTICS_PATH")
                 or analytics.DEFAULT_ANALYTICS_PATH)
        dpath = (getattr(args, "dashboard_path", None)
                 or os.environ.get("STRING_DASHBOARD_PATH")
                 or dashboard.DEFAULT_DASHBOARD_PATH)
        camp = campaign_mod.Campaign.load(campaign_mod.DEFAULT_PATH)
        dashboard.write_dashboard(analytics.load_positions(apath), dpath,
                                  campaign=camp,
                                  min_n=getattr(args, "min_n", 20) or 20)
        print(f"[ledger] dashboard refreshed -> {dpath}", file=sys.stderr)
        _maybe_sync_drive(dpath, args)
    except Exception as exc:  # noqa: BLE001 - the view must never sink the book
        print(f"[ledger] dashboard refresh skipped ({exc}).", file=sys.stderr)

    if getattr(args, "report", False):
        print(journal.format_report(args.path))
    return 0


def _maybe_sync_drive(dpath, args) -> None:
    """Best-effort push of the dashboard to Drive (phone view). Never fatal.

    Only runs when a folder is configured (--drive-folder or $STRING_DRIVE_FOLDER)
    so the default offline flow is untouched.
    """
    folder = (getattr(args, "drive_folder", None)
              or os.environ.get("STRING_DRIVE_FOLDER"))
    if not folder:
        return
    creds = getattr(args, "credentials", None) or "service_account.json"
    try:
        link = drive_sync.sync_dashboard(dpath, folder, creds)
        print(f"[ledger] dashboard synced to Drive -> {link}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - the phone view must never sink the book
        print(f"[ledger] Drive sync skipped ({exc}).", file=sys.stderr)


def cmd_ledger_dashboard(args) -> int:
    """Render the self-contained HTML dashboard from the captured positions.

    Offline: reads the analytics CSV the sync built (plus the campaign roll) and
    writes one dependency-free HTML page. Open it in any browser — on the mini, or
    synced to Drive for the phone (--drive-folder / $STRING_DRIVE_FOLDER).
    """
    apath = (getattr(args, "analytics_path", None)
             or os.environ.get("STRING_ANALYTICS_PATH")
             or analytics.DEFAULT_ANALYTICS_PATH)
    dpath = (getattr(args, "out", None)
             or os.environ.get("STRING_DASHBOARD_PATH")
             or dashboard.DEFAULT_DASHBOARD_PATH)
    rows = analytics.load_positions(apath)
    camp = campaign_mod.Campaign.load(getattr(args, "campaign_path", None)
                                      or campaign_mod.DEFAULT_PATH)
    dashboard.write_dashboard(rows, dpath, campaign=camp,
                              min_n=getattr(args, "min_n", 20))
    print(f"Dashboard written ({len(rows)} position(s)) -> {dpath}")
    _maybe_sync_drive(dpath, args)
    return 0


def cmd_ledger_learn(args) -> int:
    """Read the captured positions and print the learning report.

    Strike rate / ROI and the ride-vs-hedge verdict, sliced by market, price
    band, competition and home/away — each bucket with its n and a 95% CI, so a
    thin bucket is flagged as noise rather than mistaken for an edge. Offline:
    reads the analytics CSV the sync built, touches no network.
    """
    import os
    apath = (getattr(args, "analytics_path", None)
             or os.environ.get("STRING_ANALYTICS_PATH")
             or analytics.DEFAULT_ANALYTICS_PATH)
    rows = analytics.load_positions(apath)
    print(analytics.learning_report(rows, min_n=getattr(args, "min_n", 20)))
    return 0


def cmd_probe_data(args) -> int:
    """Credit-cheap check: does the API plan serve historical odds + goal timings?

    At most 3 API calls — one to find a recent finished fixture (or use
    --fixture-id for 2), then /odds and /fixtures/events on it. Tells us whether a
    priced match-odds backtest and a timing-aware O0.5 backtest are even possible
    before we spend credits pulling a whole season of them.
    """
    from . import apifootball
    client = apifootball.Client()
    fid = getattr(args, "fixture_id", None)
    name = ""
    if not fid:
        date = _resolve_date(getattr(args, "date", None) or "yesterday")
        try:
            raw = client.fixtures_by_date(date)
        except Exception as exc:
            print(f"[probe] fixtures fetch failed ({exc}).", file=sys.stderr)
            return 2
        finished = [fx for fx in raw
                    if (fx.get("fixture", {}).get("status", {}).get("short") or "")
                    in ("FT", "AET", "PEN") and fx.get("fixture", {}).get("id")]
        if not finished:
            print(f"[probe] no finished fixtures on {date}; pass --date or --fixture-id.",
                  file=sys.stderr)
            return 2
        fx = finished[0]
        fid = fx["fixture"]["id"]
        name = f'{fx.get("teams",{}).get("home",{}).get("name","?")} v ' \
               f'{fx.get("teams",{}).get("away",{}).get("name","?")}'

    print(f"[probe] fixture {fid} {name}".rstrip())
    try:
        odds = client.odds(fid)
        n_books = apifootball.odds_bookmaker_count(odds)
        print(f"  historical odds : {'YES' if n_books else 'no'} "
              f"({n_books} bookmaker(s)) -> priced match-odds backtest "
              f"{'possible' if n_books else 'NOT available'}")
    except Exception as exc:
        print(f"  historical odds : probe failed ({exc})")
    try:
        events = client.fixture_events(fid)
        mins = apifootball.goal_minutes(events)
        print(f"  goal timings    : {'YES' if mins else 'no'} "
              f"(goal minutes {mins}) -> timing-aware O0.5 backtest "
              f"{'possible' if mins else 'NOT available / 0-0 game'}")
    except Exception as exc:
        print(f"  goal timings    : probe failed ({exc})")
    return 0


def cmd_backtest(args) -> int:
    """Prove a selection rule against this/last season's real results.

    Runs on the mini (needs API-Football). Pulls each watched league's season
    fixtures (one request per league), reconstructs each team's pre-match form,
    then replays the rule and reports strike rate + P&L. The in-form rule is
    split home-vs-away: the AWAY-in-form bucket is the 'fade the fallen giant'
    pattern (Twente/Groningen were both away sides beating struggling home
    favourites), measured without needing historical prices.
    """
    from . import apifootball, backtest, over05
    season = getattr(args, "season", None) or _resolve_date(None)[:4]
    season = int(season)
    leagues = apifootball.load_watched_leagues(getattr(args, "leagues", "data/leagues.json"))
    if not leagues:
        print("No watched leagues configured (data/leagues.json) — nothing to backtest.",
              file=sys.stderr)
        return 2

    client = apifootball.Client()
    raw: list = []
    for lid in sorted(leagues):
        try:
            raw.extend(client.league_season_fixtures(lid, season))
        except Exception as exc:
            print(f"[backtest] league {lid} fetch failed ({exc}) — skipped.",
                  file=sys.stderr)
    if not raw:
        print("[backtest] no fixtures fetched — check the API key / season.",
              file=sys.stderr)
        return 2

    history = backtest.build_history(raw, recent=5)
    gap = getattr(args, "min_gap", 4)
    price = getattr(args, "assumed_price", None)
    comm = getattr(args, "commission", 0.0)
    base = backtest.back_in_form_side(min_gap=gap)
    home_only = lambda fx: (lambda s: s if s == backtest.HOME else None)(base(fx))
    away_only = lambda fx: (lambda s: s if s == backtest.AWAY else None)(base(fx))

    print(f"[backtest] {len(history)} finished games, season {season}, "
          f"{len(leagues)} leagues, form gap >= {gap}"
          + (f", assumed price {price}" if price else ", no price (strike rate only)"))
    for label, pick in (("in-form (all)", base),
                        ("in-form HOME (favourite side)", home_only),
                        ("in-form AWAY (fade-the-giant proxy)", away_only)):
        rep = backtest.backtest_match_odds(history, pick, commission=comm,
                                           assumed_price=price)
        print(f"  {label:36s} {rep.summary()}")

    # Bonus: validate the live O0.5 gate on the same history.
    o5 = backtest.backtest_over05(
        history,
        lambda fx: over05.include_over05(fx.home.recent_goals, fx.away.recent_goals),
        price=over05.DEFAULT_TRIGGER_PRICE, commission=comm)
    print(f"  {'O0.5 live gate (@1.34)':36s} {o5.summary()}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="stringtheory", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("value", help="Check if a price is value for a strike rate")
    v.add_argument("--strike", type=float, required=True, help="Strike rate (0-1 or 0-100)")
    v.add_argument("--price", type=float, required=True, help="Offered decimal price")
    v.add_argument("--commission", type=float, default=0.0)
    v.set_defaults(func=cmd_value)

    s = sub.add_parser("stake", help="Golden Equation staking plan")
    s.add_argument("--bankroll", type=float, required=True)
    s.add_argument("--frontline", type=float, default=10.0, help="Frontline %% of bankroll")
    s.set_defaults(func=cmd_stake)

    h = sub.add_parser("hedge", help="Green-up / free-bet calculator")
    h.add_argument("--stake", type=float, required=True, help="Original back stake")
    h.add_argument("--back", type=float, required=True, help="Back price you got on")
    h.add_argument("--lay", type=float, required=True, help="Current (lower) lay price")
    h.add_argument("--mode", choices=["green", "freebet"], default="green")
    h.add_argument("--commission", type=float, default=hedging.DEFAULT_COMMISSION)
    h.set_defaults(func=cmd_hedge)

    ru = sub.add_parser("redup", help="Red-up / stop-loss (or green-up) to equalise at the current price")
    ru.add_argument("--stake", type=float, required=True, help="Original back stake")
    ru.add_argument("--back", type=float, required=True, help="Back price you got on")
    ru.add_argument("--lay", type=float, required=True, help="Current lay price (higher = losing)")
    ru.add_argument("--commission", type=float, default=hedging.DEFAULT_COMMISSION)
    ru.set_defaults(func=cmd_redup)

    g = sub.add_parser("geo", help="Look up the book's stance on a country")
    g.add_argument("country")
    g.set_defaults(func=cmd_geo)

    e = sub.add_parser("evaluate", help="Run the full S.T.R.I.N.G checklist")
    e.add_argument("--country", required=True)
    e.add_argument("--competition", default="domestic")
    e.add_argument("--minute", type=int)
    e.add_argument("--score", default="0-0", help="home-away, e.g. 1-0")
    e.add_argument("--market", default="Over 0.5 Goals")
    e.add_argument("--shots", help="home-away, e.g. 8-6")
    e.add_argument("--da", help="dangerous attacks home-away, e.g. 60-40")
    e.add_argument("--possession", type=float, help="home possession %%")
    e.add_argument("--form-goal", type=float, dest="form_goal", help="%% last-5 with goal after this minute")
    e.add_argument("--form-line", type=float, dest="form_line", help="%% recent games hitting the line")
    e.add_argument("--intent", default="")
    e.add_argument("--strike", type=float, help="your strike-rate estimate")
    e.add_argument("--price", type=float, help="offered decimal price")
    e.add_argument("--commission", type=float, default=numbers.DEFAULT_COMMISSION)
    e.add_argument("--json", action="store_true", help="Machine-readable output for agents")
    e.set_defaults(func=cmd_evaluate)

    lg = sub.add_parser("log", help="Log a settled trade")
    lg.add_argument("--match", required=True)
    lg.add_argument("--country", default="")
    lg.add_argument("--competition", default="domestic")
    lg.add_argument("--market", default="")
    lg.add_argument("--side", default="back", choices=["back", "lay"])
    lg.add_argument("--minute", type=int)
    lg.add_argument("--price", type=float)
    lg.add_argument("--stake", type=float, default=0.0)
    lg.add_argument("--pnl", type=float, default=0.0)
    lg.add_argument("--strategy", default="")
    lg.add_argument("--notes", default="")
    lg.add_argument("--path", default=journal.DEFAULT_PATH)
    lg.set_defaults(func=cmd_log)

    rp = sub.add_parser("report", help="Show your trading analytics")
    rp.add_argument("--path", default=journal.DEFAULT_PATH)
    rp.set_defaults(func=cmd_report)

    an = sub.add_parser("analyse", help="Analyse a Betfair settled-bets CSV export")
    an.add_argument("--path", required=True, help="Path to the ExchangeBets_Settled CSV")
    an.add_argument("--commission", type=float, default=betfair.DEFAULT_COMMISSION)
    an.set_defaults(func=cmd_analyse)

    po = sub.add_parser("position", help="Vet an entry: stake, value, exit + correlation guardrail")
    po.add_argument("--bankroll", type=float, required=True)
    po.add_argument("--frontline", type=float, default=10.0)
    po.add_argument("--match", required=True)
    po.add_argument("--selection", required=True, help="e.g. 'Germany', 'Germany -1.5', 'Over 2.5'")
    po.add_argument("--market", required=True, help="e.g. 'Match Odds', 'Asian Handicap', 'Over/Under 2.5 Goals'")
    po.add_argument("--side", default="back", choices=["back", "lay"])
    po.add_argument("--price", type=float)
    po.add_argument("--strike", type=float, help="your strike-rate estimate (value check)")
    po.add_argument("--commission", type=float, default=0.0)
    po.add_argument("--exit-price", type=float, dest="exit_price")
    po.add_argument("--exit-minute", type=int, dest="exit_minute")
    po.add_argument("--open", action="append", help="Open position 'Match|Selection|Market[|side]' (repeatable)")
    po.set_defaults(func=cmd_position)

    sl = sub.add_parser("shortlist", help="Daily 'Watch These Games' Top-vs-Whipping-Boys shortlist")
    sl.add_argument("--date", help="YYYY-MM-DD for a live fetch")
    sl.add_argument("--source", choices=["apifootball", "footballdata"], default="apifootball",
                    help="Live data source: footballdata (free tier, big leagues, needs "
                         "FOOTBALL_DATA_TOKEN) or apifootball (needs API_FOOTBALL_KEY)")
    sl.add_argument("--file", default="data/fixtures_sample.json", help="Cached/normalised fixtures JSON")
    sl.add_argument("--top", type=int, default=15)
    sl.add_argument("--min-score", type=float, default=0.0, dest="min_score")
    sl.add_argument("--no-reasons", action="store_true")
    sl.add_argument("--json", action="store_true", help="Machine-readable output for agents")
    sl.add_argument("--telegram", action="store_true", help="Compact message for Telegram push")
    sl.set_defaults(func=cmd_shortlist)

    mo = sub.add_parser("morning", help="Morning push: Telegram shortlist + the games to watch in play")
    mo.add_argument("--date", help="YYYY-MM-DD for a live fetch")
    mo.add_argument("--source", choices=["apifootball", "footballdata"], default="apifootball",
                    help="Live data source: footballdata (free tier) or apifootball")
    mo.add_argument("--file", default="data/fixtures_sample.json", help="Cached fixtures JSON")
    mo.add_argument("--top", type=int, default=8, help="Games in the Telegram message")
    mo.add_argument("--min-score", type=float, default=0.0, dest="min_score")
    mo.add_argument("--watch-min", type=float, default=55.0, dest="watch_min",
                    help="Min watch score to monitor a game in play")
    mo.add_argument("--watch-top", type=int, default=12, dest="watch_top")
    mo.add_argument("--notify", action="store_true", help="Push via Telegram (needs TELEGRAM_* env)")
    mo.add_argument("--json", action="store_true")
    mo.set_defaults(func=cmd_morning)

    w = sub.add_parser("watch", help="Poll live watch-games and alert when the setup appears")
    w.add_argument("--date", help="YYYY-MM-DD for live fetch of today's fixtures (targets)")
    w.add_argument("--file", default="data/fixtures_sample.json", help="Cached fixtures JSON (targets)")
    w.add_argument("--watch-min", type=float, default=55.0, dest="watch_min")
    w.add_argument("--watch-top", type=int, default=12, dest="watch_top")
    w.add_argument("--interval", type=int, default=60, help="Seconds between passes (<=0 = one pass)")
    w.add_argument("--once", action="store_true", help="Single pass then exit")
    w.add_argument("--live-file", dest="live_file",
                   help="Offline dry run: JSON map {fixture_id: live-stats}")
    w.add_argument("--notify", action="store_true", help="Push alerts via Telegram (needs TELEGRAM_* env)")
    w.add_argument("--verbose", action="store_true", help="Also print quiet games")
    w.set_defaults(func=cmd_watch)

    cm = sub.add_parser("campaign", help="Bankroll, unit, and the hard staking ceiling")
    cm.add_argument("action", choices=["start", "status", "check", "record"])
    cm.add_argument("--bankroll", type=float, default=300.0, help="start: starting roll")
    cm.add_argument("--name", default="Main")
    cm.add_argument("--unit", type=float, default=10.0, help="start: unit %% of roll (default 10)")
    cm.add_argument("--cap", type=float, default=10.0, help="start: hard ceiling %% (default 10)")
    cm.add_argument("--ring-fence", type=float, default=0.0, dest="ring_fence",
                    help="start: amount banked and kept out of play")
    cm.add_argument("--stake", type=float, default=0.0, help="check/record: the stake")
    cm.add_argument("--event", default="", help="check/record: the game (per-game cap / log)")
    cm.add_argument("--on-event", type=float, default=0.0, dest="on_event",
                    help="check: amount already at risk on that game (for a reload)")
    cm.add_argument("--pnl", type=float, default=0.0, help="record: settled P/L to apply")
    cm.add_argument("--market", default="", help="record: market, e.g. 'Over 0.5 Goals'")
    cm.add_argument("--bucket", default="",
                    help="record: tag, e.g. 'league:PL' or 'NON-METHOD: fun bet'")
    cm.add_argument("--odds", type=float, default=0.0, help="record: decimal odds you got")
    cm.add_argument("--result", default="", choices=["", "win", "loss", "void"],
                    help="record: outcome")
    cm.add_argument("--date", default="", help="record: YYYY-MM-DD (defaults to today)")
    cm.add_argument("--note", default="", help="record: free-text note")
    cm.add_argument("--path", default=campaign_mod.DEFAULT_PATH)
    cm.set_defaults(func=cmd_campaign)

    bf = sub.add_parser("bfbm", help="Emit a BF Bot Manager tips CSV (from the Scout, or manual picks)")
    bf.add_argument("--provider", default="STRING",
                    help="BFBM provider/tipster name (routes tips to a strategy)")
    bf.add_argument("--pick", action="append",
                    help="Manual: 'Home v Away|MARKET[|BACK/LAY[|MarketId]]' (repeatable). "
                         "MARKET e.g. O0.5, O1.5, O2.5, HOME, AWAY, DRAW, BTTS")
    bf.add_argument("--date", help="Scout mode: YYYY-MM-DD for a live fetch")
    bf.add_argument("--source", choices=["apifootball", "footballdata"], default="apifootball",
                    help="Scout live data source (footballdata or apifootball)")
    bf.add_argument("--file", default="data/fixtures_sample.json",
                    help="Scout mode: cached fixtures JSON (used when no --pick)")
    bf.add_argument("--goals-line", default="O0.5", dest="goals_line",
                    help="Scout mode: goals market to back (default O0.5)")
    bf.add_argument("--min-score", type=float, default=55.0, dest="min_score",
                    help="Scout mode: min watch score to feed a game")
    bf.add_argument("--top", type=int, default=12, help="Scout mode: max games")
    bf.add_argument("--include-unders", action="store_true", dest="include_unders",
                    help="Scout mode: also feed unders-lean games (off by default)")
    bf.add_argument("--markets", default="goals",
                    help="Scout mode: which markets to feed. Default goals only; "
                         "add match_odds to re-enable the Top-vs-Whipping-Boys back "
                         "(now gated to genuine mismatches): --markets goals,match_odds")
    bf.add_argument("--out", help="Write CSV to this path (default: stdout)")
    bf.add_argument("--sheet-id", dest="sheet_id",
                    default=os.environ.get("STRING_SHEET_ID"),
                    help="Publish the feed to this Google Sheet id (needs gspread + creds "
                         "on the mini; defaults to $STRING_SHEET_ID)")
    bf.add_argument("--worksheet", default="", help="Sheet tab to write (blank = the first/default tab)")
    bf.add_argument("--credentials",
                    default=os.environ.get("STRING_CREDENTIALS", "service_account.json"),
                    help="Path to the Google service-account JSON key")
    bf.set_defaults(func=cmd_bfbm)

    sc = sub.add_parser("scout", help="Daily driver: scout -> feed -> publish to the Sheet -> optional ping")
    sc.add_argument("--date", help="YYYY-MM-DD for a live fetch")
    sc.add_argument("--source", choices=["apifootball", "footballdata"], default="apifootball",
                    help="Live data source (footballdata or apifootball)")
    sc.add_argument("--file", default="data/fixtures_sample.json", help="Cached fixtures JSON")
    sc.add_argument("--provider", default="STRING", help="BFBM provider/tipster name")
    sc.add_argument("--goals-line", default="O0.5", dest="goals_line",
                    help="Goals market to back (default O0.5)")
    sc.add_argument("--min-score", type=float, default=55.0, dest="min_score",
                    help="Min watch score to feed a game")
    sc.add_argument("--top", type=int, default=12, help="Max games")
    sc.add_argument("--include-unders", action="store_true", dest="include_unders",
                    help="Also feed unders-lean games (off by default)")
    sc.add_argument("--markets", default=os.environ.get("STRING_MARKETS", "goals"),
                    help="Which markets to feed (default $STRING_MARKETS, else goals). "
                         "match_odds = hard-gated favourite back; fade = UNPROVEN "
                         "in-form-underdog back. e.g. --markets goals,match_odds,fade")
    sc.add_argument("--sheet-id", dest="sheet_id",
                    default=os.environ.get("STRING_SHEET_ID"),
                    help="Publish the feed to this Google Sheet id (defaults to $STRING_SHEET_ID)")
    sc.add_argument("--worksheet", default="", help="Sheet tab (blank = first/default tab)")
    sc.add_argument("--credentials",
                    default=os.environ.get("STRING_CREDENTIALS", "service_account.json"),
                    help="Path to the Google service-account JSON key")
    sc.add_argument("--no-market-ids", action="store_true", dest="no_market_ids",
                    help="Skip Betfair MarketId resolution (publish blank ids)")
    sc.add_argument("--notify", choices=["none", "email", "telegram"], default="none",
                    help="One daily ping of the slate (default none: the Sheet is the output)")
    sc.set_defaults(func=cmd_scout)

    bc = sub.add_parser("betfair-check",
                        help="Resolve fixtures to Betfair MarketIds and print (no publish)")
    bc.add_argument("--date", help="YYYY-MM-DD live fetch (default: cached --file)")
    bc.add_argument("--source", choices=["apifootball", "footballdata"],
                    default="apifootball")
    bc.add_argument("--file", default="data/fixtures_sample.json",
                    help="Cached fixtures JSON")
    bc.add_argument("--provider", default="STRING")
    bc.add_argument("--goals-line", default="O0.5", dest="goals_line")
    bc.add_argument("--min-score", type=float, default=55.0, dest="min_score")
    bc.add_argument("--top", type=int, default=12)
    bc.add_argument("--include-unders", action="store_true", dest="include_unders")
    bc.add_argument("--markets", default="goals")
    bc.set_defaults(func=cmd_betfair_check)

    wb = sub.add_parser("watch-bets",
                        help="Watch Betfair for freshly-matched bets and ping Slack")
    wb.add_argument("--interval", type=int, default=20,
                    help="Seconds between polls (<=0 or --once = a single pass)")
    wb.add_argument("--once", action="store_true", help="Single pass then exit")
    wb.add_argument("--all-sports", action="store_true", dest="all_sports",
                    help="Ping every matched bet, not just soccer")
    wb.add_argument("--machine-only", action="store_true", dest="machine_only",
                    help="Only ping the automation's bets (Scout picks, per the "
                         "manifest); stay quiet on your own manual bets")
    wb.add_argument("--replay", action="store_true",
                    help="On first run, also ping bets already matched "
                         "(default: prime quietly so only NEW matches ping)")
    wb.add_argument("--state", help="Seen-bets state file "
                    "(default: ~/.local/state/string/seen_bets.json)")
    wb.set_defaults(func=cmd_watch_bets)

    lsy = sub.add_parser("ledger-sync",
                         help="Pull the machine's settled bets from Betfair into "
                              "the automation ledger")
    lsy.add_argument("--since", help="Only bets settled on/after this date "
                     "(YYYY-MM-DD, or today/yesterday). Default: all settled.")
    lsy.add_argument("--path", default=ledger.DEFAULT_LEDGER_PATH,
                     help="Automation ledger CSV (separate from your manual trades)")
    lsy.add_argument("--manifest", default=None,
                     help="Scout manifest CSV — only bets on selections the Scout "
                          "published are logged (default: $STRING_MANIFEST_PATH or "
                          f"{manifest.DEFAULT_MANIFEST_PATH})")
    lsy.add_argument("--strategy-ref", dest="strategy_ref",
                     help="Instead of the manifest, keep only bets with this Betfair "
                          "customerStrategyRef (once BFBM is confirmed to set one)")
    lsy.add_argument("--report", action="store_true",
                     help="Print the performance report after syncing")
    lsy.add_argument("--analytics-path", dest="analytics_path", default=None,
                     help="Learning-capture CSV: one rich row per position with "
                          "the ride-vs-hedge counterfactual (default: "
                          f"$STRING_ANALYTICS_PATH or {analytics.DEFAULT_ANALYTICS_PATH})")
    lsy.add_argument("--dashboard-path", dest="dashboard_path", default=None,
                     help="HTML dashboard refreshed after each sync (default: "
                          f"$STRING_DASHBOARD_PATH or {dashboard.DEFAULT_DASHBOARD_PATH})")
    lsy.set_defaults(func=cmd_ledger_sync)

    pb = sub.add_parser("probe-data",
                        help="Cheap check (<=3 API calls): are historical odds + goal timings available?")
    pb.add_argument("--date", help="Day to find a finished fixture on (default: yesterday)")
    pb.add_argument("--fixture-id", type=int, default=None, dest="fixture_id",
                    help="Probe this exact API-Football fixture id (skips the lookup call)")
    pb.set_defaults(func=cmd_probe_data)

    bt = sub.add_parser("backtest",
                        help="Prove a selection rule on past results (mini: needs API-Football)")
    bt.add_argument("--season", help="Season start year (default: current year)")
    bt.add_argument("--leagues", default="data/leagues.json",
                    help="Watched-leagues config (league ids to backtest)")
    bt.add_argument("--min-gap", type=int, default=4, dest="min_gap",
                    help="Form-points gap to call a side 'in form' (default 4)")
    bt.add_argument("--assumed-price", type=float, default=None, dest="assumed_price",
                    help="Flat what-if BACK price for P&L when no odds history (e.g. 2.5)")
    bt.add_argument("--commission", type=float, default=0.0,
                    help="Betfair commission as a fraction (e.g. 0.05)")
    bt.set_defaults(func=cmd_backtest)

    ll = sub.add_parser("ledger-learn",
                        help="Read the captured positions and print the learning "
                             "report (strike rate, ROI, ride-vs-hedge by segment)")
    ll.add_argument("--analytics-path", dest="analytics_path", default=None,
                    help="Learning-capture CSV (default: $STRING_ANALYTICS_PATH or "
                         f"{analytics.DEFAULT_ANALYTICS_PATH})")
    ll.add_argument("--min-n", dest="min_n", type=int, default=20,
                    help="Flag any segment bucket below this many bets as noise")
    ll.set_defaults(func=cmd_ledger_learn)

    ld = sub.add_parser("ledger-dashboard",
                        help="Render the self-contained HTML dashboard from the "
                             "captured positions (offline; open in any browser)")
    ld.add_argument("--analytics-path", dest="analytics_path", default=None,
                    help="Learning-capture CSV (default: $STRING_ANALYTICS_PATH or "
                         f"{analytics.DEFAULT_ANALYTICS_PATH})")
    ld.add_argument("--out", default=None,
                    help="HTML file to write (default: $STRING_DASHBOARD_PATH or "
                         f"{dashboard.DEFAULT_DASHBOARD_PATH})")
    ld.add_argument("--campaign-path", dest="campaign_path", default=None,
                    help=f"Campaign JSON for the bankroll tiles (default: {campaign_mod.DEFAULT_PATH})")
    ld.add_argument("--min-n", dest="min_n", type=int, default=20,
                    help="Flag any segment bucket below this many bets as noise")
    ld.set_defaults(func=cmd_ledger_dashboard)

    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
