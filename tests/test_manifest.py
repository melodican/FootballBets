"""Tests for the Scout manifest (what the Scout published), offline."""
from __future__ import annotations

from stringtheory import manifest


class _Tip:
    """Minimal stand-in for bfbm.Tip (duck-typed by manifest.record)."""
    def __init__(self, market_id="", selection_id="", event_name="",
                 market_type="", selection_name="", competition=""):
        self.market_id = market_id
        self.selection_id = selection_id
        self.event_name = event_name
        self.market_type = market_type
        self.selection_name = selection_name
        self.competition = competition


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


def test_catalogue_captures_competition_at_arm_time(tmp_path):
    """The manifest keeps the arm-time names + country for later enrichment."""
    path = str(tmp_path / "m.csv")
    manifest.record([
        _Tip("1.100", "501", "Lugano v Vaduz", "MATCH_ODDS", "Lugano",
             competition="Switzerland"),
        _Tip("1.101", "5851483", "Lugano v Vaduz", "OVER_UNDER_05",
             "Over 0.5 Goals", competition="Switzerland"),
    ], path, date="2026-12-20")
    cat = manifest.catalogue(path)
    assert cat["1.100"]["event"] == "Lugano v Vaduz"
    assert cat["1.100"]["marketType"] == "MATCH_ODDS"
    assert cat["1.100"]["competition"] == "Switzerland"
    assert cat["1.100"]["runners"] == {"501": "Lugano"}
    assert cat["1.101"]["runners"] == {"5851483": "Over 0.5 Goals"}


def test_catalogue_missing_file_is_empty(tmp_path):
    assert manifest.catalogue(str(tmp_path / "nope.csv")) == {}


def test_merge_catalogues_primary_wins_and_unions_runners():
    manifest_cat = {
        "1.100": {"event": "Lugano v Vaduz", "marketType": "MATCH_ODDS",
                  "competition": "Switzerland", "runners": {"501": "Lugano"}},
    }
    betfair_cat = {
        "1.100": {"event": "", "marketType": "MATCH_ODDS", "competition": "",
                  "runners": {"501": "Lugano FC", "777": "The Draw"}},
        "1.999": {"event": "X v Y", "marketType": "MATCH_ODDS",
                  "competition": "", "runners": {"9": "X"}},
    }
    merged = manifest.merge_catalogues(manifest_cat, betfair_cat)
    # Manifest (primary) wins on competition and the shared runner name...
    assert merged["1.100"]["competition"] == "Switzerland"
    assert merged["1.100"]["runners"]["501"] == "Lugano"
    # ...but the Betfair-only runner and the Betfair-only market are still there.
    assert merged["1.100"]["runners"]["777"] == "The Draw"
    assert merged["1.999"]["event"] == "X v Y"


def test_merge_catalogues_handles_none():
    assert manifest.merge_catalogues(None, None) == {}
    only = {"1.1": {"event": "A v B", "marketType": "MATCH_ODDS",
                    "competition": "Spain", "runners": {}}}
    assert manifest.merge_catalogues(only, None)["1.1"]["competition"] == "Spain"
    assert manifest.merge_catalogues(None, only)["1.1"]["competition"] == "Spain"
