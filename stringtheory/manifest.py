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

FIELDS = ["date", "market_id", "selection_id", "event", "market_type", "selection"]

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
