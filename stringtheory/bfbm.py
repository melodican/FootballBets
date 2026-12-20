"""Bridge from a S.T.R.I.N.G selection to a BF Bot Manager (BFBM) tips CSV.

This is the seam between the *brain* (the Scout — which game, which market) and the
*hands* (BFBM — placing and hedging the bet on Betfair). We never touch Betfair's
API: the Scout writes rows into a CSV, BFBM's "Import tips" feature polls that file
on a timer, loads the matching market, and runs its OWN staking (e.g. 2% of bank)
and after-bet hedge rules (lay off when the goal comes). So the discipline lives in
BFBM; our job is only to hand it on-method selections in the exact format it wants.

BFBM column names are FIXED and case-sensitive, and the market/selection fields use
Betfair's own codes:

  MarketType            SelectionName (must match Betfair exactly)
  --------------------  -------------------------------------------
  OVER_UNDER_05         Over 0.5 Goals / Under 0.5 Goals
  OVER_UNDER_15         Over 1.5 Goals / Under 1.5 Goals
  OVER_UNDER_25/35      Over 2.5 Goals / ...
  MATCH_ODDS            <exact team name> / The Draw
  FIRST_HALF_GOALS_05   Over 0.5 Goals / ...
  BOTH_TEAMS_TO_SCORE   Yes / No

Match the bet to the EDGE: a goals read (e.g. 28/30 of these teams' games over 0.5)
belongs on an OVER_UNDER market, not MATCH_ODDS — on a goals market EITHER team's
goal brings it in, which is a wider, safer target than "one specific team must win".

TWO THINGS TO CONFIRM against one real row of Glen's current BFBM import template:
  1. The exact column set (names/order) his "Import tips" expects.
  2. Whether we supply the Betfair ``MarketId`` (leave it blank here and BFBM
     auto-loads the market from EventName + MarketType), or must resolve it.
The MATCH_ODDS SelectionName must be Betfair's exact team name — mapping the stats
feed's team name to Betfair's spelling is the one genuinely fiddly join.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import Optional

# Our market key -> (Betfair MarketType, exact SelectionName).
# These resolve with no event context. MATCH_ODDS is handled separately because
# its selection is one of the two team names (or "The Draw").
_GOALS_MARKETS = {
    "O0.5": ("OVER_UNDER_05", "Over 0.5 Goals"),
    "U0.5": ("OVER_UNDER_05", "Under 0.5 Goals"),
    "O1.5": ("OVER_UNDER_15", "Over 1.5 Goals"),
    "U1.5": ("OVER_UNDER_15", "Under 1.5 Goals"),
    "O2.5": ("OVER_UNDER_25", "Over 2.5 Goals"),
    "U2.5": ("OVER_UNDER_25", "Under 2.5 Goals"),
    "O3.5": ("OVER_UNDER_35", "Over 3.5 Goals"),
    "U3.5": ("OVER_UNDER_35", "Under 3.5 Goals"),
    "1H_O0.5": ("FIRST_HALF_GOALS_05", "Over 0.5 Goals"),
    "1H_O1.5": ("FIRST_HALF_GOALS_15", "Over 1.5 Goals"),
    "BTTS": ("BOTH_TEAMS_TO_SCORE", "Yes"),
    "BTTS_NO": ("BOTH_TEAMS_TO_SCORE", "No"),
}

# Match Odds sides -> resolved from the event's team names.
_MATCH_ODDS_SIDES = {"HOME", "AWAY", "DRAW"}

# The columns we write, in order. This is BFBM 3.1.x's NATIVE tips format,
# taken verbatim from its own "Export tips to file" (header-only) output:
#   "Provider","EventId","MarketId","SelectionId","MarketType","Handicap","BetType"
# BFBM identifies the exact bet by Betfair *IDs* (MarketId + SelectionId), NOT by
# event/selection names — a name-based CSV imports 0 rows. So the resolver fills
# the ids (see betfair_markets.resolve_tips) and we emit this exact column set and
# order. Names (event/selection) are kept on the Tip for logging, not written.
COLUMNS = [
    "Provider", "EventId", "MarketId", "SelectionId",
    "MarketType", "Handicap", "BetType",
]


def known_markets() -> list[str]:
    """Every market key the bridge understands (for help text / validation)."""
    return list(_GOALS_MARKETS) + sorted(_MATCH_ODDS_SIDES)


def split_event(event_name: str) -> tuple[str, str]:
    """Split 'Home v Away' (or 'Home vs Away') into (home, away)."""
    for sep in (" vs ", " v ", " V "):
        if sep in event_name:
            home, away = event_name.split(sep, 1)
            return home.strip(), away.strip()
    raise ValueError(f"Can't read teams from event name {event_name!r} "
                     f"(expected 'Home v Away').")


def resolve_market(market: str, home: str = "", away: str = "") -> tuple[str, str]:
    """Map our market key -> (Betfair MarketType, exact SelectionName).

    Goals/BTTS keys need no teams; MATCH_ODDS sides (HOME/AWAY/DRAW) do.
    """
    key = market.strip()
    upper = key.upper()
    if upper in _MATCH_ODDS_SIDES:
        if upper == "HOME":
            if not home:
                raise ValueError("MATCH_ODDS HOME needs the home team name.")
            return ("MATCH_ODDS", home)
        if upper == "AWAY":
            if not away:
                raise ValueError("MATCH_ODDS AWAY needs the away team name.")
            return ("MATCH_ODDS", away)
        return ("MATCH_ODDS", "The Draw")
    for k, value in _GOALS_MARKETS.items():
        if k.upper() == upper:
            return value
    raise ValueError(f"Unknown market {market!r}. Known: {', '.join(known_markets())}.")


@dataclass
class Tip:
    """One BFBM import row: a selection for BFBM to place and then manage.

    ``event_name``/``selection_name`` are human-readable and used for resolving
    and logging; they are NOT written to the CSV. What BFBM actually bets on is
    the id trio (``event_id``/``market_id``/``selection_id``), filled by the
    Betfair resolver.
    """
    provider: str
    event_name: str
    market_type: str
    selection_name: str
    bet_type: str = "BACK"          # BACK or LAY
    market_id: str = ""             # Betfair MarketId, e.g. 1.266857690
    selection_id: str = ""          # Betfair SelectionId (runner id) within that market
    event_id: str = ""              # Betfair EventId
    competition: str = ""           # country/league, captured at arm-time (for per-country learning)
    handicap: str = ""
    start_time: str = ""            # UTC if supplied; blank is fine for in-play
    min_price: Optional[float] = None
    max_price: Optional[float] = None

    def as_record(self) -> dict:
        return {
            "Provider": self.provider,
            "EventId": self.event_id,
            "MarketId": self.market_id,
            "SelectionId": self.selection_id,
            "MarketType": self.market_type,
            "Handicap": self.handicap or "0",
            "BetType": self.bet_type.upper(),
        }


def make_tip(provider: str, event_name: str, market: str, *,
             bet_type: str = "BACK", market_id: str = "", competition: str = "",
             start_time: str = "", min_price: Optional[float] = None,
             max_price: Optional[float] = None) -> Tip:
    """Build a Tip from a market key, resolving the teams from the event name."""
    home, away = split_event(event_name)
    market_type, selection = resolve_market(market, home, away)
    return Tip(provider=provider, event_name=event_name,
               market_type=market_type, selection_name=selection,
               bet_type=bet_type, market_id=market_id, competition=competition,
               start_time=start_time, min_price=min_price, max_price=max_price)


def to_csv(tips: list[Tip]) -> str:
    """Render tips as a BFBM import CSV (header + one row per tip)."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for tip in tips:
        writer.writerow(tip.as_record())
    return buf.getvalue()


def write_csv(tips: list[Tip], path: str) -> None:
    """Write the BFBM import CSV to ``path`` (newline-safe for the csv module)."""
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(to_csv(tips))
