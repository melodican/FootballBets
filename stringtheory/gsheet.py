"""Publish the Scout's BFBM feed into a Google Sheet.

BF Bot Manager reads a Google Sheet only through its *Publish to web -> CSV*
URL (a normal share link will NOT work). So the daily flow is:

    Scout  -> writes the current slate into a worksheet   (this module, on the mini)
    Glen   -> File > Share > Publish to web > CSV, once    (gives BFBM a URL to poll)
    BFBM   -> polls that published CSV URL every few minutes, places + hedges.

Because the Scout *replaces* the worksheet each run (clear, then write header +
rows), BFBM always sees the current games and nothing stale.

Design: the row-building is pure and fully tested offline; the actual Google
write is a thin injected ``pusher`` seam, mirroring runner.py's fetch_live/send
style. The one live pusher uses gspread with a Google *service account* (a JSON
key file) — no browser login, no token refresh, ideal for an unattended daily
job. gspread is imported lazily, so installing it is only needed on the machine
that actually publishes; the rest of the toolkit stays dependency-free.

Mini setup (one time):
    pip install gspread
    # In Google Cloud: a project with the Google Sheets API enabled, a service
    # account, and its JSON key downloaded to the mini.
    # Share the target sheet with the service account's e-mail (…iam.gserviceaccount.com)
    # as an Editor, then publish the sheet to web as CSV for BFBM.
"""
from __future__ import annotations

from typing import Callable, List, Sequence

from . import bfbm

Rows = List[List[str]]


def tips_to_rows(tips: Sequence["bfbm.Tip"], *, reference: bool = False,
                 stamp: str = "") -> Rows:
    """Header row + one row per tip, as plain strings (sheet/CSV ready).

    ``reference`` appends human-only columns (EventName + Published) AFTER the
    BFBM schema. BFBM ignores trailing columns it isn't mapped to, so these are a
    safe at-a-glance check of the slate — they never touch the id trio BFBM bets
    on. ``stamp`` labels every row with the run time (defaults to now, UTC).
    """
    header = list(bfbm.COLUMNS)
    if reference:
        header += ["EventName", "Published"]
        if not stamp:
            import datetime
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
                "%Y-%m-%d %H:%M UTC")
    rows: Rows = [header]
    for tip in tips:
        rec = tip.as_record()
        row = [str(rec[col]) for col in bfbm.COLUMNS]
        if reference:
            row += [tip.event_name, stamp]
        rows.append(row)
    return rows


def write_rows(rows: Rows, pusher: Callable[[Rows], None]) -> int:
    """Push rows via an injected sink. Returns the number of data rows written.

    The seam that keeps this testable: tests pass a list-collecting pusher; the
    mini passes :func:`service_account_pusher`.
    """
    pusher(rows)
    return max(0, len(rows) - 1)   # minus the header


def service_account_pusher(sheet_id: str, worksheet: str = "",
                           credentials_path: str = "service_account.json"
                           ) -> Callable[[Rows], None]:
    """A live pusher that replaces a worksheet's contents via gspread.

    Clears the worksheet and writes header + rows, so BFBM always polls the
    current slate. ``worksheet`` empty means the sheet's first/default tab (so a
    fresh one-tab sheet just works); a name targets or creates that tab.
    gspread is imported lazily — only this path needs it.
    """
    def push(rows: Rows) -> None:
        import gspread  # lazy: keeps the core package dependency-free

        client = gspread.service_account(filename=credentials_path)
        spreadsheet = client.open_by_key(sheet_id)
        if worksheet:
            try:
                ws = spreadsheet.worksheet(worksheet)
            except gspread.WorksheetNotFound:
                cols = len(rows[0]) if rows else len(bfbm.COLUMNS)
                ws = spreadsheet.add_worksheet(title=worksheet, rows=100, cols=cols)
        else:
            ws = spreadsheet.sheet1
        ws.clear()
        if rows:
            # append_rows (after clear) is stable across gspread versions.
            ws.append_rows(rows, value_input_option="RAW")

    return push


def publish_feed(tips: Sequence["bfbm.Tip"], sheet_id: str,
                 worksheet: str = "",
                 credentials_path: str = "service_account.json",
                 *, stamp: str = "") -> int:
    """Build rows from tips and write them to the sheet. Returns data rows written.

    Writes the reference columns (EventName + Published) so the slate is legible
    and its freshness obvious at a glance; BFBM ignores them.
    """
    rows = tips_to_rows(tips, reference=True, stamp=stamp)
    return write_rows(rows, service_account_pusher(sheet_id, worksheet, credentials_path))
