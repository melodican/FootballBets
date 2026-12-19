"""Tests for the real-time Betfair bet-watcher (pure helpers, offline)."""
from __future__ import annotations

import os

from stringtheory import betwatch


def _order(bet_id, *, matched=20.89, price=2.04, side="BACK",
           event="Defence Force FC v Club Sando", mtype="MATCH_ODDS",
           runner="Defence Force FC", sport="Soccer"):
    return {
        "betId": bet_id,
        "side": side,
        "sizeMatched": matched,
        "averagePriceMatched": price,
        "itemDescription": {
            "eventDesc": event, "marketType": mtype,
            "runnerDesc": runner, "eventTypeDesc": sport,
        },
    }


def test_is_matched():
    assert betwatch.is_matched(_order("1", matched=5)) is True
    assert betwatch.is_matched(_order("2", matched=0)) is False
    assert betwatch.is_matched({"betId": "3"}) is False


def test_new_matched_announces_once():
    seen = set()
    orders = [_order("111"), _order("222", matched=0)]  # one matched, one not
    fresh, seen = betwatch.new_matched(orders, seen)
    assert [o["betId"] for o in fresh] == ["111"]
    # Second poll: 111 already seen, 222 now matched -> only 222 is new.
    orders2 = [_order("111"), _order("222", matched=4.0)]
    fresh2, seen = betwatch.new_matched(orders2, seen)
    assert [o["betId"] for o in fresh2] == ["222"]
    # Third poll: nothing new.
    fresh3, seen = betwatch.new_matched(orders2, seen)
    assert fresh3 == []


def test_new_matched_soccer_filter():
    seen = set()
    orders = [_order("a", sport="Horse Racing"), _order("b", sport="Soccer")]
    fresh, _ = betwatch.new_matched(orders, seen, soccer_only=True)
    assert [o["betId"] for o in fresh] == ["b"]
    fresh_all, _ = betwatch.new_matched(orders, set(), soccer_only=False)
    assert {o["betId"] for o in fresh_all} == {"a", "b"}


def test_mark_all_primes_without_announcing():
    seen = betwatch.mark_all([_order("x"), _order("y", matched=0)], set())
    assert seen == {"x"}  # only the matched one is primed
    fresh, _ = betwatch.new_matched([_order("x")], seen)
    assert fresh == []    # already primed -> no ping


def test_format_matched_reads_cleanly():
    line = betwatch.format_matched(_order("1", matched=20.89, price=2.04))
    assert "Defence Force FC v Club Sando" in line
    assert "Match Odds" in line
    assert "BACK *Defence Force FC*" in line
    assert "£20.89 @ 2.04" in line


def _current_order(bet_id, *, market_id="1.234", selection_id="8036565",
                   matched=18.80, price=1.34, side="BACK"):
    """A current order as Betfair really returns it: NO readable names, just ids
    and a bare currentItemDescription (the delayed key gives no itemDescription)."""
    return {
        "betId": bet_id,
        "marketId": market_id,
        "selectionId": selection_id,
        "side": side,
        "sizeMatched": matched,
        "averagePriceMatched": price,
        "currentItemDescription": {"marketVersion": {"version": 1}},
    }


def test_format_matched_enriches_from_catalogue():
    catalogue = {"1.234": {
        "event": "Defence Force FC v Club Sando",
        "marketType": "OVER_UNDER_05",
        "runners": {"8036565": "Over 0.5 Goals"},
    }}
    line = betwatch.format_matched(_current_order("456"), catalogue=catalogue)
    assert "Defence Force FC v Club Sando" in line
    assert "Over/Under 0.5" in line
    assert "BACK *Over 0.5 Goals*" in line
    assert "£18.80 @ 1.34" in line
    assert "8036565" not in line          # the raw id must not leak through


def test_format_matched_falls_back_to_ids_without_catalogue():
    """The pre-fix bug scenario: no catalogue, bare current order -> still renders,
    degrading to '?' / 'market' / the selection id rather than crashing."""
    line = betwatch.format_matched(_current_order("456", selection_id="5851483"))
    assert "5851483" in line
    assert "£18.80 @ 1.34" in line


def test_is_machine_bet():
    keys = {("1.234", "8036565")}
    assert betwatch.is_machine_bet(_current_order("1"), keys) is True
    assert betwatch.is_machine_bet(
        _current_order("2", selection_id="999"), keys) is False   # manual bet


def test_format_matched_tags_machine_vs_manual():
    machine = betwatch.format_matched(_current_order("1"), machine=True)
    manual = betwatch.format_matched(
        _current_order("2", matched=176.09, price=1.62), machine=False)
    assert "STRING bet matched" in machine
    assert "Manual bet matched" in manual
    assert "£176.09 @ 1.62" in manual
    # Untagged keeps the neutral header (back-compat).
    assert "Bet live" in betwatch.format_matched(_current_order("3"))


def test_seen_roundtrip(tmp_path):
    path = os.path.join(str(tmp_path), "sub", "seen.json")
    betwatch.save_seen(path, {"111", "222"})
    assert betwatch.load_seen(path) == {"111", "222"}
    assert betwatch.load_seen(os.path.join(str(tmp_path), "missing.json")) == set()
