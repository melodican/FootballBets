"""Append-only record of what the Scout actually published.

This is what makes the ledger honest about "a game from the Scout". A settled
Betfair bet counts as the machine's ONLY if its ``(marketId, selectionId)`` was
published here by a Scout run — not merely because it's a soccer bet in a method
market. So a selection Glen types into the sheet by hand (a manual test) never
appears in this manifest, and therefore never lands on the automation's books.

Keyed on ``(market_id, selection_id)``: the exact id pair BFBM bets on and that
Betfair echoes back on every cleared order. Append-only and deduped by key, so
the thrice-daily Scout runs never bloat it or double-count a selection.
"""

from __future__ import annotations

import csv
import datetime
import os
from typing import Iterable, Optional, Set, Tuple

# Lives beside the ledger. In production both sit in the state dir (outside git);
# the CLI/wrapper point at that via STRING_MANIFEST_PATH.
DEFAULT_MANIFEST_PATH = "data/scout_manifest.csv"

FIELDS = ["date", "market_id", "selection_id", "event", "market_type",
          "selection", "competition"]

Key = Tuple[str, str]


def load_keys(path: str) -> Set[Key]:
    """The set of ``(market_id, selection_id)`` the Scout has ever published.

    Missing file -> empty set (the Scout hasn't published anything yet).
    """
    keys: Set[Key] = set()
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                mid = (row.get("market_id") or "").strip()
                sid = (row.get("selection_id") or "").strip()
                if mid and sid:
                    keys.add((mid, sid))
    except FileNotFoundError:
        pass
    return keys


def catalogue(path: str) -> dict:
    """A ``describe_markets``-shaped lookup built from the manifest.

    Returns ``{market_id: {"event", "marketType", "competition", "runners":
    {selection_id: name}}}`` — the names/league the Scout captured *at arm-time*,
    while each market was still open. That makes it reliable even after the market
    closes, which is exactly when Betfair's ``listMarketCatalogue`` stops returning
    competition (and, for settled markets, often the market type). Missing file ->
    empty dict.
    """
    out: dict = {}
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                mid = (row.get("market_id") or "").strip()
                if not mid:
                    continue
                entry = out.setdefault(mid, {
                    "event": "", "marketType": "", "competition": "", "runners": {},
                })
                entry["event"] = entry["event"] or (row.get("event") or "").strip()
                entry["marketType"] = (entry["marketType"]
                                       or (row.get("market_type") or "").strip())
                entry["competition"] = (entry["competition"]
                                        or (row.get("competition") or "").strip())
                sid = (row.get("selection_id") or "").strip()
                sel = (row.get("selection") or "").strip()
                if sid and sel:
                    entry["runners"][sid] = sel
    except FileNotFoundError:
        pass
    return out


def merge_catalogues(primary: Optional[dict], secondary: Optional[dict]) -> dict:
    """Combine two ``describe_markets``-shaped lookups; ``primary`` wins per field.

    A non-empty value in ``primary`` is kept, else ``secondary``'s is used; runner
    maps are unioned (primary's names win on a shared selection id). Lets the
    reliable arm-time manifest (primary) supply event / market / competition /
    runner names, falling back to a live Betfair catalogue (secondary) for anything
    it doesn't carry. Either argument may be ``None``.
    """
    primary = primary or {}
    secondary = secondary or {}
    out: dict = {}
    for mid in set(primary) | set(secondary):
        p = primary.get(mid) or {}
        s = secondary.get(mid) or {}
        runners = dict(s.get("runners") or {})
        runners.update(p.get("runners") or {})
        out[mid] = {
            "event": p.get("event") or s.get("event") or "",
            "marketType": p.get("marketType") or s.get("marketType") or "",
            "competition": p.get("competition") or s.get("competition") or "",
            "runners": runners,
        }
    return out


def record(tips: Iterable, path: str, *, date: Optional[str] = None) -> int:
    """Append newly-published selections to the manifest; return how many added.

    Only tips carrying BOTH a ``market_id`` and ``selection_id`` are recorded —
    an unresolved row has nothing to key on and BFBM couldn't bet it anyway.
    Deduped by key against what's already on file, so re-publishing the same
    selection later in the day is a no-op.
    """
    date = date or datetime.date.today().isoformat()
    seen = load_keys(path)
    new_rows = []
    for tip in tips:
        mid = (getattr(tip, "market_id", "") or "").strip()
        sid = (getattr(tip, "selection_id", "") or "").strip()
        if not mid or not sid:
            continue
        key = (mid, sid)
        if key in seen:
            continue
        seen.add(key)
        new_rows.append({
            "date": date,
            "market_id": mid,
            "selection_id": sid,
            "event": getattr(tip, "event_name", "") or "",
            "market_type": getattr(tip, "market_type", "") or "",
            "selection": getattr(tip, "selection_name", "") or "",
            "competition": getattr(tip, "competition", "") or "",
        })
    if not new_rows:
        return 0
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    write_header = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        if write_header:
            writer.writeheader()
        writer.writerows(new_rows)
    return len(new_rows)
