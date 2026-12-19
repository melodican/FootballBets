"""Turn settled Betfair orders into a rich, analysable row per bet position.

The leg-level ledger (``ledger.py``) is the raw book: one row per matched order.
This module sits on top and builds the *learning* substrate Glen's after — one
row per POSITION (a market+selection), carrying the features worth slicing on
and, crucially, the hedge-vs-ride counterfactual:

* **ride_pnl**  — what the position would have returned with NO hedge, i.e. the
  BACK leg carried to settlement. Betfair settles each order on its own, so the
  back leg's cleared ``profit`` IS the ride outcome — no modelling, just arithmetic.
* **actual_pnl** — what we actually banked (back leg + any lay green-up leg).
* **hedge_delta** = actual - ride. Positive: the hedge added money on this one.
  Negative: riding bare would have won more. Summed across a real sample, that's
  the flat answer to "is hedging adding EV, and in which price bands?".

Plus the pre-match features: entry price and its band, competition/league,
home/away, market type. Enough to ask "do favourites under 1.8 come in more
often than over 1.8?" once the sample is big enough to mean anything.

Everything here is pure (orders in, rows/report out) and unit-tested offline;
the Betfair fetch and file append live in the CLI (``stringtheory ledger-sync``).

NB: this is capture + description, not a model. It never changes a bet. It hands
you numbers to read; refining the Scout's rules from them stays your call.
"""

from __future__ import annotations

import csv
import math
import os
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from . import betwatch

# Sits beside the ledger; kept out of git like the rest of the live book.
DEFAULT_ANALYTICS_PATH = "data/ledger_analytics.csv"

ANALYTICS_FIELDS = [
    "date", "event", "competition", "market", "selection", "location",
    "entry_price", "price_band", "stake", "hedged",
    "result", "actual_pnl", "ride_pnl", "ride_result", "hedge_delta",
    "position_id",
]

# Entry-price buckets — the spine of "favourites under 1.8 vs over 1.8". Edges
# chosen to separate strong favourites, coin-flips and dogs; tweak freely once
# the sample says where the breaks actually are.
_PRICE_BANDS: Tuple[Tuple[float, str], ...] = (
    (1.5, "<=1.5"),
    (1.8, "1.5-1.8"),
    (2.2, "1.8-2.2"),
    (3.0, "2.2-3.0"),
    (5.0, "3.0-5.0"),
)


def _f(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def price_band(price) -> str:
    """Bucket a decimal entry price into a readable band (e.g. ``"1.5-1.8"``)."""
    p = _f(price)
    if p <= 0:
        return "?"
    for edge, label in _PRICE_BANDS:
        if p <= edge:
            return label
    return ">5.0"


def backed_location(event: str, selection: str) -> str:
    """"home" / "away" / "" — which side of ``A v B`` the selection is.

    Betfair events read ``Home v Away``. A goals-line pick ("Over 0.5 Goals")
    sits on neither team, so it returns ""— correct, there's no home/away edge
    to attribute to it.
    """
    if not event or not selection:
        return ""
    parts = event.split(" v ")
    if len(parts) != 2:
        return ""
    home, away = parts[0].strip().lower(), parts[1].strip().lower()
    sel = selection.strip().lower()
    if sel == home:
        return "home"
    if sel == away:
        return "away"
    return ""


def aggregate_positions(orders: Iterable[dict]) -> Dict[Tuple[str, str], dict]:
    """Group matched legs into positions keyed by ``(marketId, selectionId)``.

    A STRING position is a BACK (the entry) plus an optional LAY (the green-up),
    both on the same selection. Returns, per position, the size-weighted back
    entry price, total back stake, the back-only P&L (= the ride outcome), the
    lay P&L, the net, whether it was hedged, and the earliest settle date.
    """
    agg: Dict[Tuple[str, str], dict] = {}
    for o in orders:
        mid = str(o.get("marketId") or "")
        sid = str(o.get("selectionId") or "")
        if not mid or not sid:
            continue
        key = (mid, sid)
        a = agg.setdefault(key, {
            "market_id": mid, "selection_id": sid,
            "back_stake": 0.0, "back_price_num": 0.0, "back_pnl": 0.0,
            "lay_stake": 0.0, "lay_pnl": 0.0,
            "strategy_ref": o.get("customerStrategyRef") or "",
            "settled": "", "bet_ids": [],
        })
        side = (o.get("side") or "").upper()
        size = _f(o.get("sizeSettled"))
        price = _f(o.get("priceMatched"))
        pnl = _f(o.get("profit"))
        bet_id = str(o.get("betId") or "")
        if bet_id:
            a["bet_ids"].append(bet_id)
        settled = str(o.get("settledDate") or o.get("placedDate") or "")[:10]
        if settled and (not a["settled"] or settled < a["settled"]):
            a["settled"] = settled
        if side == "LAY":
            a["lay_stake"] += size
            a["lay_pnl"] += pnl
        else:                                  # treat anything non-LAY as the back
            a["back_stake"] += size
            a["back_price_num"] += price * size   # size-weighted
            a["back_pnl"] += pnl
    return agg


def position_row(key: Tuple[str, str], a: dict, *,
                 catalogue: Optional[dict] = None) -> dict:
    """Build one analytics row (features + ride/hedge counterfactual) for a position."""
    mid, sid = key
    mkt = (catalogue or {}).get(mid) or {}
    event = mkt.get("event") or "?"
    market_type = mkt.get("marketType") or ""
    selection = (mkt.get("runners") or {}).get(sid) or sid
    back_stake = a["back_stake"]
    entry_price = (a["back_price_num"] / back_stake) if back_stake else 0.0
    ride_pnl = a["back_pnl"]                       # back leg alone = ride
    actual_pnl = a["back_pnl"] + a["lay_pnl"]      # back + green = what we banked
    hedged = a["lay_stake"] > 0
    return {
        "date": a.get("settled") or "",
        "event": event,
        "competition": mkt.get("competition") or "",
        "market": betwatch.market_label(market_type),
        "selection": selection,
        "location": backed_location(event, selection),
        "entry_price": round(entry_price, 3) if entry_price else "",
        "price_band": price_band(entry_price),
        "stake": round(back_stake, 2),
        "hedged": "yes" if hedged else "no",
        "result": "won" if actual_pnl > 0 else "lost" if actual_pnl < 0 else "scratch",
        "actual_pnl": round(actual_pnl, 2),
        "ride_pnl": round(ride_pnl, 2),
        "ride_result": "won" if ride_pnl > 0 else "lost" if ride_pnl < 0 else "scratch",
        "hedge_delta": round(actual_pnl - ride_pnl, 2),
        "position_id": f"{mid}:{sid}",
    }


def position_rows(orders: Iterable[dict], *,
                  catalogue: Optional[dict] = None,
                  is_machine: Optional[Callable[[dict], bool]] = None
                  ) -> List[dict]:
    """Analytics rows for machine positions, one per market+selection.

    ``is_machine`` is the same order-level filter the ledger uses (manifest /
    strategy-ref); when given, a position is kept only if its legs pass it.
    """
    kept = [o for o in orders if (is_machine is None or is_machine(o))]
    agg = aggregate_positions(kept)
    return [position_row(key, a, catalogue=catalogue) for key, a in agg.items()]


def existing_position_ids(path: str) -> set:
    """``position_id``s already captured — so re-running the sync is idempotent."""
    ids = set()
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                pid = (row.get("position_id") or "").strip()
                if pid:
                    ids.add(pid)
    except FileNotFoundError:
        pass
    return ids


def append_positions(rows: Iterable[dict], path: str) -> int:
    """Append not-yet-captured analytics rows; return how many were added."""
    rows = list(rows)
    if not rows:
        return 0
    seen = existing_position_ids(path)
    fresh = [r for r in rows if r.get("position_id") not in seen]
    if not fresh:
        return 0
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    write_header = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=ANALYTICS_FIELDS, lineterminator="\n")
        if write_header:
            writer.writeheader()
        for r in fresh:
            writer.writerow({k: r.get(k, "") for k in ANALYTICS_FIELDS})
    return len(fresh)


def load_positions(path: str) -> List[dict]:
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    except FileNotFoundError:
        return []


def _wilson(wins: int, n: int) -> Tuple[float, float]:
    """95% Wilson score interval for a strike rate — honest error bars on small n."""
    if n == 0:
        return (0.0, 0.0)
    z = 1.96
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def segment_report(rows: Iterable[dict], *, by: str, min_n: int = 20) -> str:
    """Strike rate, ROI and ride-vs-hedge per bucket of ``by`` (a column name).

    The guardrail against fooling ourselves: every bucket shows its ``n`` and a
    95%% confidence interval on the strike rate, and any bucket under ``min_n``
    is tagged ``(thin — noise)``. Nothing here is a rule until the sample earns it.
    """
    buckets: Dict[str, dict] = {}
    for r in rows:
        k = (r.get(by) or "?") or "?"
        b = buckets.setdefault(k, {"n": 0, "wins": 0, "stake": 0.0,
                                   "actual": 0.0, "ride": 0.0})
        b["n"] += 1
        b["wins"] += 1 if (r.get("result") == "won") else 0
        b["stake"] += _f(r.get("stake"))
        b["actual"] += _f(r.get("actual_pnl"))
        b["ride"] += _f(r.get("ride_pnl"))

    if not buckets:
        return f"(no data to segment by {by} yet)"

    lines = [f"By {by}:",
             f"  {'bucket':<16} {'n':>3}  {'strike (95% CI)':<22} "
             f"{'ROI':>7}  {'hedge Δ':>8}"]
    for k in sorted(buckets, key=lambda x: buckets[x]["n"], reverse=True):
        b = buckets[k]
        sr = b["wins"] / b["n"] if b["n"] else 0.0
        lo, hi = _wilson(b["wins"], b["n"])
        roi = (b["actual"] / b["stake"] * 100) if b["stake"] else 0.0
        delta = b["actual"] - b["ride"]           # + = hedging helped vs riding
        ci = f"{sr*100:4.0f}% [{lo*100:3.0f}-{hi*100:3.0f}]"
        tag = "  (thin — noise)" if b["n"] < min_n else ""
        lines.append(f"  {str(k):<16} {b['n']:>3}  {ci:<22} "
                     f"{roi:>6.1f}%  £{delta:>+7.2f}{tag}")
    return "\n".join(lines)


def learning_report(rows: Iterable[dict], *, min_n: int = 20) -> str:
    """The full read: overall ride-vs-hedge verdict + segment tables."""
    rows = list(rows)
    if not rows:
        return ("No positions captured yet. The automation ledger records them as "
                "bets settle; this report gets meaningful after a few hundred.")

    n = len(rows)
    wins = sum(1 for r in rows if r.get("result") == "won")
    stake = sum(_f(r.get("stake")) for r in rows)
    actual = sum(_f(r.get("actual_pnl")) for r in rows)
    ride = sum(_f(r.get("ride_pnl")) for r in rows)
    hedged = [r for r in rows if (r.get("hedged") == "yes")]

    out = [
        "=== STRING learning report ===",
        f"Positions: {n}  |  strike {wins}/{n} ({wins/n*100:.0f}%)  |  "
        f"staked £{stake:,.2f}",
        f"Banked (hedged where we did): £{actual:+,.2f}  "
        f"({actual/stake*100:+.1f}% ROI)" if stake else f"Banked: £{actual:+,.2f}",
        f"Had we ridden every bet bare: £{ride:+,.2f}  "
        f"({ride/stake*100:+.1f}% ROI)" if stake else f"Ride-all: £{ride:+,.2f}",
        f"Hedging's net effect: £{actual - ride:+,.2f}  "
        f"(+ = hedging helped, - = riding would've won more; {len(hedged)} hedged)",
    ]
    if n < min_n:
        out.append(f"\n⚠  Only {n} positions — everything below is noise until the "
                   f"sample passes ~{min_n}+. Reading patterns now will mislead you.")
    out.append("")
    for col in ("market", "price_band", "competition", "location"):
        out.append(segment_report(rows, by=col, min_n=min_n))
        out.append("")
    return "\n".join(out).rstrip()
