"""The notification engine — what Oracle loops on Glen's Mac.

Two jobs, both built from pieces the rest of the package already provides:

* **Morning** — build the "Watch These Games" shortlist and hand back the
  Telegram message *and* the list of games to watch in play (with their
  API-Football ids and which side is the favourite).

* **Watch** — on each pass, poll the live stats of the watch games and return
  only the reads worth pushing (the favourite battering them, a green-up window,
  a broken setup). Dedupe so Glen isn't pinged the same thing every minute.

Everything here is pure except two thin seams — ``fetch_live`` (a callable that
returns a ``LiveStats`` for a fixture id) and ``send`` (a callable that pushes a
string) — so the whole engine is testable offline with no network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from . import bfbm, geography, inplay, over05, shortlist
from .inplay import LiveRead, LiveStats
from .shortlist import Fixture, ShortlistItem


@dataclass
class WatchTarget:
    fixture_id: int
    favourite: str
    underdog: str
    fav_is_home: bool
    match: str
    country: str
    angle: str = ""
    score: float = 0.0
    cover_margin: int = 2


def watch_targets(fixtures: List[Fixture], min_score: float = 55.0,
                  top: int = 12) -> List[WatchTarget]:
    """Pick the shortlist games we can actually watch in play.

    Needs a clear favourite and an API id. ``min_score`` keeps the live poll
    focused on the games most likely to produce the book's setup.
    """
    items = shortlist.build_shortlist(fixtures, min_score=min_score)[:top]
    targets: List[WatchTarget] = []
    for it in items:
        fx = it.fixture
        if not it.favourite or fx.fixture_id is None:
            continue
        fav_is_home = it.favourite == fx.home.name
        underdog = fx.away.name if fav_is_home else fx.home.name
        targets.append(WatchTarget(
            fixture_id=fx.fixture_id, favourite=it.favourite, underdog=underdog,
            fav_is_home=fav_is_home, match=it.match, country=fx.country,
            angle=it.angle, score=it.score,
        ))
    return targets


def morning_message(fixtures: List[Fixture], top: int = 8,
                    min_score: float = 0.0) -> str:
    """The Telegram 'Watch These Games' push (thin wrapper, kept here for Oracle)."""
    return shortlist.format_telegram(fixtures, top=top, min_score=min_score)


@dataclass
class FeedEntry:
    """One fed selection, with the Scout's confidence kept alongside the tip."""
    tip: "bfbm.Tip"
    score: float


@dataclass
class BfbmFeed:
    """The Scout's daily output, ready for BF Bot Manager."""
    entries: List[FeedEntry]
    skipped: List[tuple]             # (match, reason) for games left out of the feed

    @property
    def tips(self) -> List["bfbm.Tip"]:
        return [e.tip for e in self.entries]


# Match Odds is OFF by default: its selection backs a team the league table ranks
# highest, which ignores home advantage and the market price and misfired live
# (backing market underdogs and mid-table coin-flips). It only arms when a caller
# explicitly asks for it AND the game is a genuine Top-vs-Whipping-Boys mismatch
# (_strong_favourite). The O0.5 goals leg — price-triggered in-play — is unaffected.
DEFAULT_MARKETS = ("goals",)


def _strong_favourite(fx) -> bool:
    """True only for a genuine Top-vs-Whipping-Boys mismatch worth backing.

    Both ranks known; the favourite sits in the top slice of the table AND the
    underdog in the bottom slice, with a gap of at least half the division. This
    rejects the mid-table near-level games (6th v 4th, 12th v 9th) that a plain
    rank difference would wrongly wave through as a "clear favourite" — including
    ones the market prices the other way. Fails closed when the table is unknown,
    so a missing rank never arms a blind Match Odds bet.
    """
    h, a = fx.home.rank, fx.away.rank
    n = fx.league_size or 0
    if h is None or a is None or n < 4:
        return False
    fav, dog = (h, a) if h < a else (a, h)       # smaller rank number = higher
    top_slice = max(1, round(n / 4))
    bottom_slice = n - top_slice + 1
    return fav <= top_slice and dog >= bottom_slice and abs(h - a) >= n // 2


def bfbm_feed(fixtures: List[Fixture], provider: str = "STRING",
              goals_line: str = "O0.5", min_score: float = 55.0,
              top: int = 12, include_unders: bool = False,
              markets=DEFAULT_MARKETS) -> BfbmFeed:
    """Turn today's on-method shortlist into BF Bot Manager import tips.

    ``markets`` chooses which bets to emit per game — any of:
      * ``"goals"``      -> back the goals line (``goals_line``, default O0.5):
                            the green-on-the-goal trade.
      * ``"match_odds"`` -> back the favourite to win (the Top-vs-Whipping-Boys
                            play), when the game has a clear favourite.
    A game that fits both gets a row for each (they run as separate BFBM
    strategies, distinguished by the MarketType column).

    UNDERS games (e.g. Japan) are the opposite shape — a goal goes AGAINST the
    bet — so they're left out of the auto-feed (flagged) unless ``include_unders``
    is set, and never get a back-the-favourite row.

    The Scout knows API-Football fixture ids, not Betfair MarketIds, so MarketId
    is left blank and BFBM auto-loads each market by EventName + MarketType (plus
    SelectionName — the exact team name — for Match Odds).
    """
    items = shortlist.build_shortlist(fixtures, min_score=min_score)[:top]
    entries: List[FeedEntry] = []
    skipped: List[tuple] = []
    for it in items:
        is_unders = "UNDERS" in it.angle
        if is_unders and not include_unders:
            skipped.append((it.match, "unders lean — manual only (goal goes against)"))
            continue

        if "goals" in markets:
            market = "U2.5" if is_unders else goals_line
            try:
                tip = bfbm.make_tip(provider, it.match, market, bet_type="BACK",
                                    competition=it.fixture.country)
                entries.append(FeedEntry(tip=tip, score=it.score))
            except ValueError as exc:
                skipped.append((it.match, str(exc)))

        # Back the favourite to win — the Top-vs-Whipping-Boys play. ONLY a
        # genuine mismatch: a real top side against a real whipping boy. A plain
        # rank difference is NOT enough — a mid-table pair two places apart (6th
        # v 4th, 12th v 9th) is a coin-flip at short odds, and league rank can't
        # see home advantage or the market, so it can even label the market
        # underdog the "favourite". _strong_favourite demands a wide, unambiguous
        # table gap; price confirmation is the next layer (see module note).
        strong = (it.favourite and not is_unders
                  and _strong_favourite(it.fixture))
        if "match_odds" in markets and strong:
            side = "HOME" if it.favourite == it.fixture.home.name else "AWAY"
            try:
                tip = bfbm.make_tip(provider, it.match, side, bet_type="BACK",
                                    competition=it.fixture.country)
                entries.append(FeedEntry(tip=tip, score=it.score))
            except ValueError as exc:
                skipped.append((it.match, f"match odds: {exc}"))

    return BfbmFeed(entries=entries, skipped=skipped)


def over05_feed(fixtures: List[Fixture], provider: str = "STRING",
                goals_line: str = "O0.5",
                price: float = over05.DEFAULT_TRIGGER_PRICE,
                commission: float = 0.0, recent: int = 5, margin: float = 0.0,
                min_sample: int = 6, max_games: Optional[int] = None) -> BfbmFeed:
    """The widened Over-0.5 net — every on-method game whose goals history pays.

    Favourite-independent: scans ALL tradeable domestic-league fixtures (skipping
    cups/internationals and UNDERS-lean leagues) and includes a game only when it
    clears both O0.5 gates — no 0-0 in either side's last ``recent`` matches AND a
    pooled Over-0.5 rate above the break-even for ``price`` (see over05). This is
    the high-volume play, decoupled from the Top-vs-Whipping-Boys shortlist.

    Needs each side's ``recent_goals`` populated (the data layer's with_recent
    pull); a game with no history fails closed and is skipped.
    """
    entries: List[FeedEntry] = []
    skipped: List[tuple] = []
    for fx in fixtures:
        match = f"{fx.home.name} v {fx.away.name}"
        if not geography.is_tradeable_competition(fx.competition_type):
            continue                      # cups/internationals: silent, off-method
        geo = geography.assess_country(fx.country)
        if not geo.tradeable:
            continue                      # off-method country: silent
        if geo.bias == geography.UNDERS:
            skipped.append((match, "unders-lean league — O0.5 is not the play"))
            continue
        if fx.goals_so_far is not None and fx.goals_so_far > 0:
            # Already a goal — the Over 0.5 market is settled/gone. Drop it here so
            # we never chase a dead market on Betfair. (A live 0-0 stays in.)
            skipped.append((match, "already has a goal — O0.5 market gone"))
            continue
        hg, ag = fx.home.recent_goals, fx.away.recent_goals
        if over05.include_over05(hg, ag, price=price, commission=commission,
                                 recent=recent, margin=margin, min_sample=min_sample):
            pooled = [g for g in list(hg) + list(ag) if g is not None]
            rate = over05.over05_rate(pooled) or 0.0
            try:
                tip = bfbm.make_tip(provider, match, goals_line, bet_type="BACK",
                                    competition=fx.country)
                entries.append(FeedEntry(tip=tip, score=round(rate * 100, 1)))
            except ValueError as exc:
                skipped.append((match, f"O0.5: {exc}"))
        else:
            skipped.append((match, "O0.5 gate: recent 0-0 or sub-break-even rate"))
    entries.sort(key=lambda e: e.score, reverse=True)
    if max_games is not None:
        entries = entries[:max_games]
    return BfbmFeed(entries=entries, skipped=skipped)


def _form_points(form: str) -> int:
    """Points from a form string (W=3, D=1, L=0); other characters ignored."""
    return sum({"W": 3, "D": 1, "L": 0}.get(c.upper(), 0) for c in (form or ""))


def fade_feed(fixtures: List[Fixture], provider: str = "STRING",
              gap: int = 4, min_games: int = 3,
              max_games: Optional[int] = None) -> BfbmFeed:
    """Fade-the-fallen-giant: back the in-form AWAY side vs a struggling home side.

    UNPROVEN — the 605-game backtest rated this edge marginal, so it is OFF by
    default and opt-in via the "fade" market. It arms a MATCH_ODDS BACK on the
    away team only when the away side's recent form is markedly better than the
    home side's (by >= ``gap`` points over their form strings). The underdog
    PRICE band is enforced downstream at resolve time (confirm_underdog), so a
    fade only ever fires when the market actually makes that in-form side an
    underdog — the mispricing the play is meant to exploit. Fails closed on a
    thin form sample; silently passes games where the gap is too small.
    """
    entries: List[FeedEntry] = []
    skipped: List[tuple] = []
    for fx in fixtures:
        match = f"{fx.home.name} v {fx.away.name}"
        if not geography.is_tradeable_competition(fx.competition_type):
            continue                      # cups/internationals: off-method, silent
        if not geography.assess_country(fx.country).tradeable:
            continue                      # off-method country: silent
        hform, aform = fx.home.form or "", fx.away.form or ""
        if len(hform) < min_games or len(aform) < min_games:
            skipped.append((match, "fade: thin form sample — fails closed"))
            continue
        gap_pts = _form_points(aform) - _form_points(hform)
        if gap_pts >= gap:
            try:
                tip = bfbm.make_tip(provider, match, "AWAY", bet_type="BACK",
                                    competition=fx.country)
                entries.append(FeedEntry(tip=tip, score=float(gap_pts)))
            except ValueError as exc:
                skipped.append((match, f"fade: {exc}"))
        # gap too small => not a fallen-giant spot; pass silently (would be noise).
    entries.sort(key=lambda e: e.score, reverse=True)
    if max_games is not None:
        entries = entries[:max_games]
    return BfbmFeed(entries=entries, skipped=skipped)


def scout_summary(feed: BfbmFeed, header: str = "Scouted today") -> str:
    """Channel-neutral summary of what the Scout fed BFBM: Match / Market / score.

    Mirrors Glen's wanted format — 'Man Utd v Leeds / Over 0.5 Goals / ✅ 82' —
    and reads fine in an e-mail, a terminal log, or a Telegram message.
    """
    if not feed.entries:
        base = f"⚽ {header}: no on-method games cleared the bar."
        return base + (f" ({len(feed.skipped)} skipped.)" if feed.skipped else "")
    lines = [f"⚽ {header} — {len(feed.entries)} fed to BFBM:"]
    for e in feed.entries:
        fire = "🔥" if e.score >= 80 else ("✅" if e.score >= 60 else "•")
        lines.append(f"{e.tip.event_name} / {e.tip.selection_name} / {fire}{e.score:.0f}")
    if feed.skipped:
        lines.append(f"({len(feed.skipped)} skipped — off-method / unders.)")
    return "\n".join(lines)


def read_target(target: WatchTarget, stats: LiveStats) -> LiveRead:
    """Assess one watch game's live snapshot, tagged with its shortlist context."""
    read = inplay.assess_live(
        target.favourite, target.underdog, target.fav_is_home, stats,
        cover_margin=target.cover_margin,
    )
    read.match = target.match
    return read


# What counts as "the same alert" so we don't repeat it every pass.
def _alert_key(target: WatchTarget, read: LiveRead) -> str:
    return f"{target.fixture_id}:{read.state}:{read.score}"


@dataclass
class WatchState:
    """Carried between passes so each alert fires once per change."""
    sent: Dict[str, bool] = field(default_factory=dict)


@dataclass
class WatchResult:
    reads: List[LiveRead]              # alertable reads this pass (new only)
    all_reads: List[LiveRead]         # every read this pass (for logging)
    messages: List[str]               # telegram strings for the new alerts


def watch_pass(targets: List[WatchTarget],
               fetch_live: Callable[[WatchTarget], Optional[LiveStats]],
               state: Optional[WatchState] = None) -> WatchResult:
    """One sweep over the watch games. Returns the *new* alerts to push.

    ``fetch_live(target)`` returns a ``LiveStats`` or ``None`` (game not in play
    / no data yet). ``state`` dedupes: pass the same object across calls and each
    distinct alert goes out once.
    """
    state = state or WatchState()
    new_reads: List[LiveRead] = []
    all_reads: List[LiveRead] = []
    messages: List[str] = []

    for target in targets:
        stats = None
        try:
            stats = fetch_live(target)
        except Exception:
            stats = None
        if stats is None:
            continue
        read = read_target(target, stats)
        all_reads.append(read)
        if not read.should_alert:
            continue
        key = _alert_key(target, read)
        if state.sent.get(key):
            continue
        state.sent[key] = True
        new_reads.append(read)
        messages.append(read.telegram)

    return WatchResult(reads=new_reads, all_reads=all_reads, messages=messages)


# --- live glue (uses the API-Football client; runs on Glen's Mac) ------------

def live_fetcher(client) -> Callable[[WatchTarget], Optional[LiveStats]]:
    """A ``fetch_live`` backed by the API-Football client."""
    def fetch(target: WatchTarget) -> Optional[LiveStats]:
        return client.live_stats(target.fixture_id)
    return fetch


def run_watch(targets: List[WatchTarget], client,
              send: Optional[Callable[[str], None]] = None,
              state: Optional[WatchState] = None) -> WatchResult:
    """Live one-pass watch: poll via the client, push new alerts via ``send``."""
    result = watch_pass(targets, live_fetcher(client), state=state)
    if send:
        for msg in result.messages:
            send(msg)
    return result
