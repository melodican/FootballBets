"""Tests for the Scout -> Google Sheet publisher (offline; the live push is a seam)."""
from __future__ import annotations

from stringtheory import bfbm, gsheet


def _tips():
    return [
        bfbm.make_tip("STRING", "Top v Bottom", "O0.5"),
        bfbm.make_tip("STRING", "Frosinone v Lazio", "AWAY"),
    ]


def test_tips_to_rows_header_then_rows():
    rows = gsheet.tips_to_rows(_tips())
    assert rows[0] == list(bfbm.COLUMNS)
    assert len(rows) == 3
    # Every row has one cell per column, all strings.
    assert all(len(r) == len(bfbm.COLUMNS) for r in rows)
    assert all(isinstance(cell, str) for r in rows for cell in r)


def test_tips_to_rows_values():
    rows = gsheet.tips_to_rows(_tips())
    # Column order: Provider, EventId, MarketId, SelectionId, MarketType, Handicap, BetType.
    # Ids blank until the Betfair resolver fills them; Handicap defaults to 0.
    assert rows[1] == ["STRING", "", "", "", "OVER_UNDER_05", "0", "BACK"]
    assert rows[2] == ["STRING", "", "", "", "MATCH_ODDS", "0", "BACK"]


def test_write_rows_uses_injected_pusher_and_counts_data_rows():
    captured = []
    n = gsheet.write_rows(gsheet.tips_to_rows(_tips()), captured.append)
    assert n == 2                      # data rows, header excluded
    assert captured and captured[0][0] == list(bfbm.COLUMNS)


def test_write_rows_empty_feed_counts_zero():
    captured = []
    n = gsheet.write_rows(gsheet.tips_to_rows([]), captured.append)
    assert n == 0
    assert captured[0] == [list(bfbm.COLUMNS)]   # header-only


def test_tips_to_rows_reference_columns_trail_the_bfbm_schema():
    from stringtheory import bfbm, gsheet
    tip = bfbm.make_tip("STRING", "Arsenal v Chelsea", "O0.5")
    tip.market_id, tip.selection_id, tip.event_id = "1.234", "5851483", "999"
    rows = gsheet.tips_to_rows([tip], reference=True, stamp="2026-12-20 14:35")
    header, data = rows[0], rows[1]
    # The BFBM schema is untouched and still leads the header.
    assert header[:len(bfbm.COLUMNS)] == list(bfbm.COLUMNS)
    assert header[len(bfbm.COLUMNS):] == ["EventName", "Published"]
    assert data[-2:] == ["Arsenal v Chelsea", "2026-12-20 14:35"]


def test_tips_to_rows_default_is_pure_bfbm_schema():
    from stringtheory import bfbm, gsheet
    tip = bfbm.make_tip("STRING", "Arsenal v Chelsea", "O0.5")
    rows = gsheet.tips_to_rows([tip])
    assert rows[0] == list(bfbm.COLUMNS)        # no reference columns by default
