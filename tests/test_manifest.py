"""Tests for the Scout manifest (what the Scout published), offline."""
from __future__ import annotations

from stringtheory import manifest


class _Tip:
    """Minimal stand-in for bfbm.Tip (duck-typed by manifest.record)."""
    def __init__(self, market_id="", selection_id="", event_name="",
                 market_type="", selection_name=""):
        self.market_id = market_id
        self.selection_id = selection_id
        self.event_name = event_name
        self.market_type = market_type
        self.selection_name = selection_name


def test_load_keys_missing_file_is_empty(tmp_path):
    assert manifest.load_keys(str(tmp_path / "nope.csv")) == set()


def test_record_then_load_roundtrip(tmp_path):
    path = str(tmp_path / "m.csv")
    tips = [
        _Tip("1.100", "501", "A v B", "MATCH_ODDS", "A"),
        _Tip("1.101", "502", "A v B", "OVER_UNDER_05", "Over 0.5 Goals"),
    ]
    added = manifest.record(tips, path, date="2026-12-20")
    assert added == 2
    assert manifest.load_keys(path) == {("1.100", "501"), ("1.101", "502")}


def test_record_skips_unresolved_tips(tmp_path):
    """A tip with no Betfair ids has nothing to key on and is not recorded."""
    path = str(tmp_path / "m.csv")
    added = manifest.record([_Tip("", "", "A v B", "MATCH_ODDS", "A")], path)
    assert added == 0
    assert manifest.load_keys(path) == set()


def test_record_dedupes_across_runs(tmp_path):
    """Thrice-daily runs re-publishing the same selection don't duplicate it."""
    path = str(tmp_path / "m.csv")
    tip = _Tip("1.100", "501", "A v B", "MATCH_ODDS", "A")
    assert manifest.record([tip], path, date="2026-12-20") == 1
    assert manifest.record([tip], path, date="2026-12-20") == 0            # same run key
    assert manifest.record([_Tip("1.100", "999")], path) == 1             # new selection
    assert manifest.load_keys(path) == {("1.100", "501"), ("1.100", "999")}


def test_record_creates_parent_dir(tmp_path):
    path = str(tmp_path / "state" / "deep" / "m.csv")
    assert manifest.record([_Tip("1.1", "2")], path) == 1
    assert manifest.load_keys(path) == {("1.1", "2")}
