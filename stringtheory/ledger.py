"""Turn Betfair settled (cleared) orders into automation-ledger entries.

The ledger records what THE MACHINE did — exact matched prices, sizes, the hedge
leg, and gross P/L — pulled straight from ``listClearedOrders``, so there's no
manual export/import. Entries reuse the journal's ``Trade``/CSV, so the existing
``report`` analytics work on the automation's book out of the box
(``stringtheory report --path <ledger>``).

It's kept SEPARATE from Glen's own manual trades: the sync writes to its own
ledger file and keeps only the automation's bets. The precise test is the Scout
manifest — a bet counts only if its ``(marketId, selectionId)`` was actually
published by a Scout run (``manifest.py``), so a selection typed into the sheet
by hand never lands on the books. A BFBM ``customerStrategyRef`` can be used
instead once we confirm BFBM stamps one; a loose "soccer + method market"
heuristic is the last-resort fallback.

Pure helpers here (mapping, machine-filter, dedup) are unit-tested offline; the
Betfair fetch and file append live in the CLI (``stringtheory ledger-sync``).
"""

from __future__ import annotations

import re
from typing import Iterable, List, Optional, Set, Tuple

from . import betwatch, journal

# The market types the machine bets — the default "is this one of ours?" test
# when we can't key on a strategy reference.
METHOD_MARKET_TYPES = frozenset({
    "MATCH_ODDS", "OVER_UNDER_05", "OVER_UNDER_15", "OVER_UNDER_25",
    "OVER_UNDER_35", "BOTH_TEAMS_TO_SCORE",
})

# Separate from data/trades.csv (Glen's manual book) on purpose.
DEFAULT_LEDGER_PATH = "data/ledger_automation.csv"

_BET_ID_RE = re.compile(r"betId=(\S+)")


def _f(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def is_machine_order(order: dict, *,
                     market_types: Iterable[str] = METHOD_MARKET_TYPES,
                     strategy_ref: Optional[str] = None,
                     manifest_keys: Optional[Set[Tuple[str, str]]] = None) -> bool:
    """Does this cleared order belong to the automation (vs a manual bet)?

    Precedence, strongest signal first:

    1. ``strategy_ref`` — match Betfair's ``customerStrategyRef`` exactly (the
       precise signal, once we confirm BFBM stamps one).
    2. ``manifest_keys`` — the ``(marketId, selectionId)`` pairs the Scout
       actually published (see ``manifest.py``). This is the real "a game from
       the Scout" test: a selection Glen types into the sheet by hand was never
       published, so it isn't in the manifest and is correctly excluded. An empty
       set matches nothing (the Scout hasn't published anything yet).
    3. Fallback heuristic — "soccer + a method market type". Loose: a manual
       soccer bet in a method market would slip in, so it's only used when
       neither precise signal is available.
    """
    if strategy_ref:
        return (order.get("customerStrategyRef") or "") == strategy_ref
    if manifest_keys is not None:
        key = (str(order.get("marketId") or ""), str(order.get("selectionId") or ""))
        return key in manifest_keys
    desc = order.get("itemDescription") or {}
    event_type = (desc.get("eventTypeDesc") or "").strip().lower()
    if event_type and event_type != "soccer":
        return False
    return (desc.get("marketType") or "") in set(market_types)


def cleared_to_trade(order: dict, *, catalogue: Optional[dict] = None) -> journal.Trade:
    """Map one Betfair cleared order to a journal ``Trade`` (one leg = one row).

    A hedged trade yields two rows — the BACK entry and the LAY green-up — each
    with its own exact price/size/profit, so the detail is preserved and the net
    falls straight out of summing P/L by market in the report.

    ``itemDescription`` comes back empty on cleared orders with the delayed app
    key (the same quirk that blanked the bet-watcher pings), so names are taken
    from ``catalogue`` — the ``{marketId: {event, marketType, runners}}`` map
    built by ``betfair_markets.describe_markets`` (listMarketCatalogue) — first,
    then any itemDescription, then the raw ids as a last resort.
    """
    desc = order.get("itemDescription") or {}
    mkt = (catalogue or {}).get(str(order.get("marketId") or "")) or {}
    sel_id = str(order.get("selectionId") or "")
    event = mkt.get("event") or desc.get("eventDesc") or "?"
    market_type = mkt.get("marketType") or desc.get("marketType") or ""
    runner = (mkt.get("runners") or {}).get(sel_id) or desc.get("runnerDesc") or sel_id
    bet_id = str(order.get("betId") or "")
    settled = str(order.get("settledDate") or order.get("placedDate") or "")[:10]

    kwargs = dict(
        match=event,
        market=betwatch.market_label(market_type),
        side=(order.get("side") or "back").lower(),
        price=_f(order.get("priceMatched")),
        stake=_f(order.get("sizeSettled")),
        pnl=_f(order.get("profit")),              # gross of commission
        strategy=order.get("customerStrategyRef") or "STRING",
        notes=f"betId={bet_id} | {runner}",
    )
    if settled:                                   # else Trade defaults to today
        kwargs["date"] = settled
    return journal.Trade(**kwargs)


def existing_bet_ids(path: str) -> Set[str]:
    """betIds already in the ledger CSV (parsed from each row's notes)."""
    ids: Set[str] = set()
    for row in journal.load_trades(path):
        match = _BET_ID_RE.search(row.get("notes") or "")
        if match:
            ids.add(match.group(1))
    return ids


def new_trades(orders: Iterable[dict], *, existing_ids: Set[str],
               market_types: Iterable[str] = METHOD_MARKET_TYPES,
               strategy_ref: Optional[str] = None,
               manifest_keys: Optional[Set[Tuple[str, str]]] = None,
               catalogue: Optional[dict] = None
               ) -> List[journal.Trade]:
    """Machine orders not already logged, as Trades — idempotent by betId.

    Dedups against ``existing_ids`` (and within the batch), so re-running the
    sync never double-logs a settled bet. See ``is_machine_order`` for how the
    machine-vs-manual filter is decided from ``manifest_keys``/``strategy_ref``.
    ``catalogue`` enriches event/runner names (see ``cleared_to_trade``).
    """
    seen = set(existing_ids)
    trades: List[journal.Trade] = []
    for order in orders:
        bet_id = str(order.get("betId") or "")
        if not bet_id or bet_id in seen:
            continue
        if not is_machine_order(order, market_types=market_types,
                                strategy_ref=strategy_ref,
                                manifest_keys=manifest_keys):
            continue
        seen.add(bet_id)
        trades.append(cleared_to_trade(order, catalogue=catalogue))
    return trades
