"""Watch Betfair for freshly-matched bets and announce each one once.

This is the real-time half of the Slack alerting: where the Scout pings the
*armed slate* when it publishes, this pings the instant BFBM's bet actually gets
matched on the exchange. It runs on the Mac (same reason as the resolver —
Betfair refuses datacentre IPs), polling ``listCurrentOrders`` and posting a
line the first time a bet shows matched money.

A persisted "seen" set of betIds stops a bet being re-announced on the next poll
or after a restart. The pure helpers below (matched-detection, message build,
state round-trip) are unit-tested offline; the poll loop and Betfair/Slack I/O
live in the CLI (``stringtheory watch-bets``).
"""

from __future__ import annotations

import json
import os
from typing import Iterable, List, Set, Tuple

SOCCER = "soccer"

# Betfair marketType -> a short human label for the ping.
_MARKET_LABEL = {
    "MATCH_ODDS": "Match Odds",
    "OVER_UNDER_05": "Over/Under 0.5",
    "OVER_UNDER_15": "Over/Under 1.5",
    "OVER_UNDER_25": "Over/Under 2.5",
    "OVER_UNDER_35": "Over/Under 3.5",
    "BOTH_TEAMS_TO_SCORE": "BTTS",
}


def market_label(market_type: str) -> str:
    """A short human label for a Betfair marketType, e.g. MATCH_ODDS -> Match Odds."""
    return _MARKET_LABEL.get(market_type) or market_type or "market"


def is_matched(order: dict) -> bool:
    """True once any money has been matched on the order."""
    try:
        return float(order.get("sizeMatched") or 0) > 0
    except (TypeError, ValueError):
        return False


def _is_soccer(order: dict) -> bool:
    """Keep soccer bets (and ones with no event-type info); drop other sports."""
    desc = order.get("itemDescription") or {}
    et = (desc.get("eventTypeDesc") or "").strip().lower()
    return et in ("", SOCCER)


def new_matched(orders: Iterable[dict], seen: Set[str],
                *, soccer_only: bool = True) -> Tuple[List[dict], Set[str]]:
    """Orders newly matched since the last poll, plus the updated ``seen`` set.

    A bet is "new" when it has matched money and its betId isn't already in
    ``seen``. ``seen`` is mutated in place (and returned) so the caller can
    persist it — each bet is therefore announced exactly once.
    """
    fresh: List[dict] = []
    for order in orders:
        bet_id = str(order.get("betId") or "")
        if not bet_id or bet_id in seen:
            continue
        if not is_matched(order):
            continue
        if soccer_only and not _is_soccer(order):
            continue
        seen.add(bet_id)
        fresh.append(order)
    return fresh, seen


def is_machine_bet(order: dict, manifest_keys: Set[Tuple[str, str]]) -> bool:
    """True if this order is on a selection the Scout published (vs a manual bet).

    Keyed on the ``(marketId, selectionId)`` pair the Scout records in the
    manifest — the same signal the ledger uses, so the Slack ping and the books
    agree on what's "the machine's".
    """
    key = (str(order.get("marketId") or ""), str(order.get("selectionId") or ""))
    return key in manifest_keys


def mark_all(orders: Iterable[dict], seen: Set[str],
             *, soccer_only: bool = True) -> Set[str]:
    """Add every currently-matched betId to ``seen`` without announcing.

    Used to prime the state on first run so a watcher started mid-session does
    not flood the channel with bets that were already live.
    """
    for order in orders:
        bet_id = str(order.get("betId") or "")
        if not bet_id or not is_matched(order):
            continue
        if soccer_only and not _is_soccer(order):
            continue
        seen.add(bet_id)
    return seen


def format_matched(order: dict, *, catalogue: dict = None,
                   machine: bool = None) -> str:
    """A Slack line for one freshly-matched bet, e.g.::

        🤖 STRING bet matched — Defence Force FC v Club Sando · Match Odds · BACK Defence Force FC £20.89 @ 2.04

    Names come from ``catalogue`` (a ``{marketId: {event, marketType, runners}}``
    lookup from ``Client.describe_markets``) when given — current orders don't
    carry readable descriptions under the delayed key. Falls back to any order
    description, then to the raw ids, so a line always renders.

    ``machine`` tags whose bet it is: True -> the automation (a Scout pick),
    False -> a manual bet, None -> untagged (whoever's). So a big manual trade
    on the same game can't be mistaken for the machine misfiring.
    """
    info = (catalogue or {}).get(str(order.get("marketId") or "")) or {}
    # Current orders use currentItemDescription; cleared use itemDescription.
    desc = order.get("itemDescription") or order.get("currentItemDescription") or {}
    sel_id = str(order.get("selectionId") or "")
    event = info.get("event") or desc.get("eventDesc") or "?"
    mtype = info.get("marketType") or desc.get("marketType") or ""
    if mtype:
        market = market_label(mtype)
    else:
        market = desc.get("marketDesc") or "market"
    runner = (info.get("runners") or {}).get(sel_id) or desc.get("runnerDesc") or sel_id
    side = (order.get("side") or "BACK").upper()
    try:
        size = float(order.get("sizeMatched") or 0)
    except (TypeError, ValueError):
        size = 0.0
    price = (order.get("averagePriceMatched")
             or (order.get("priceSize") or {}).get("price") or 0)
    try:
        price = float(price)
    except (TypeError, ValueError):
        price = 0.0
    if machine is True:
        header = ":robot_face: *STRING bet matched*"
    elif machine is False:
        header = ":bust_in_silhouette: *Manual bet matched*"
    else:
        header = ":white_check_mark: *Bet live*"
    return (f"{header} — {event} · {market} · "
            f"{side} *{runner}* £{size:.2f} @ {price:.2f}")


# --- seen-set persistence ----------------------------------------------------

def load_seen(path: str) -> Set[str]:
    """Load the set of already-announced betIds; empty set if none/unreadable."""
    try:
        with open(path, encoding="utf-8") as fh:
            return {str(x) for x in json.load(fh)}
    except (OSError, ValueError):
        return set()


def save_seen(path: str, seen: Set[str]) -> None:
    """Persist the seen betIds. Never raises — a notifier must not sink the run."""
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(sorted(seen), fh)
    except OSError:
        pass
