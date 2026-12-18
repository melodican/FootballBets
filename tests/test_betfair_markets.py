"""Tests for the Betfair MarketId resolver — pure matching/parsing, offline.

The live HTTP (login + listMarketCatalogue) runs on the Mac behind Cloudflare
and isn't unit-tested here; the fiddly bit — mapping stats-feed team names to
Betfair's markets — is, via a fake catalogue.
"""

from stringtheory import betfair_markets as bfm, bfbm


def test_normalise_strips_accents_and_aliases():
    assert bfm._normalise_team("Bayern München") == "bayern munich"
    assert bfm._normalise_team("Internazionale") == "inter"
    assert bfm._normalise_team("Arsenal FC") == "arsenal"
    assert bfm._normalise_team("Lazio") == "lazio"


def test_team_match_handles_contains():
    assert bfm._team_match("leeds", "leeds united")
    assert bfm._team_match("leeds united", "leeds")
    assert not bfm._team_match("leeds", "fulham")
    assert not bfm._team_match("", "leeds")


_CATALOGUE = [
    {"marketId": "1.266529405", "event": {"name": "Leeds v Fulham"},
     "description": {"marketType": "OVER_UNDER_05"}},
    {"marketId": "1.266529400", "event": {"name": "Leeds v Fulham"},
     "description": {"marketType": "MATCH_ODDS"}},
    {"marketId": "1.300000001", "event": {"name": "Bayern Munich v Werder Bremen"},
     "description": {"marketType": "OVER_UNDER_05"}},
    {"marketId": "1.999", "event": {"name": "Leeds v Fulham"}},  # no marketType -> skipped
]


def test_catalogue_index_builds_lookup():
    idx = bfm.catalogue_index(_CATALOGUE)
    assert idx[("leeds", "fulham", "OVER_UNDER_05")] == "1.266529405"
    assert idx[("leeds", "fulham", "MATCH_ODDS")] == "1.266529400"
    assert len([k for k in idx if k[:2] == ("leeds", "fulham")]) == 2


def test_match_market_id_exact():
    idx = bfm.catalogue_index(_CATALOGUE)
    assert bfm.match_market_id(idx, "Leeds v Fulham", "OVER_UNDER_05") == "1.266529405"


def test_match_market_id_fuzzy_and_accents():
    idx = bfm.catalogue_index(_CATALOGUE)
    # stats feed says "Leeds United"; Betfair says "Leeds" -> contains-match
    assert bfm.match_market_id(idx, "Leeds United v Fulham", "MATCH_ODDS") == "1.266529400"
    # accented feed name resolves to Betfair's "Bayern Munich"
    assert bfm.match_market_id(
        idx, "Bayern München v Werder Bremen", "OVER_UNDER_05") == "1.300000001"


def test_match_market_id_miss_returns_none():
    idx = bfm.catalogue_index(_CATALOGUE)
    assert bfm.match_market_id(idx, "Real Madrid v Barcelona", "MATCH_ODDS") is None


class _FakeClient:
    """Returns canned catalogue rows for any query mentioning a known team."""
    def __init__(self, markets):
        self.markets = markets
        self.calls = []

    def list_market_catalogue(self, text_query, market_types, date=None):
        self.calls.append((text_query, tuple(market_types), date))
        words = text_query.lower().split()
        first_word = words[0] if words else ""
        return [m for m in self.markets
                if first_word and first_word in (m.get("event") or {}).get("name", "").lower()]


def test_resolve_tips_fills_market_ids():
    tips = [
        bfbm.make_tip("STRING", "Leeds v Fulham", "O0.5"),
        bfbm.make_tip("STRING", "Leeds v Fulham", "HOME"),
    ]
    client = _FakeClient(_CATALOGUE)
    resolved, misses = bfm.resolve_tips(tips, client, date="2026-12-19")
    assert resolved == 2
    assert misses == []
    assert tips[0].market_id == "1.266529405"   # Over 0.5
    assert tips[1].market_id == "1.266529400"   # Match Odds (Leeds)
    assert len(client.calls) == 1               # one call for the event, not per tip


def test_resolve_tips_records_misses():
    tips = [bfbm.make_tip("STRING", "Real Madrid v Barcelona", "O0.5")]
    client = _FakeClient(_CATALOGUE)
    resolved, misses = bfm.resolve_tips(tips, client, date="2026-12-19")
    assert resolved == 0
    assert misses == [("Real Madrid v Barcelona", "OVER_UNDER_05")]
    assert tips[0].market_id == ""


def test_resolve_query_is_accent_folded():
    # the Betfair search query must be accent-free (and alias-applied), or an
    # event like "Bayern München" never matches Betfair's "Bayern Munich".
    tip = bfbm.make_tip("STRING", "Bayern München v Werder Bremen", "HOME")
    client = _FakeClient(_CATALOGUE)
    bfm.resolve_tips([tip], client, date="2026-12-19")
    query = client.calls[0][0]
    assert "münchen" not in query.lower()
    assert "munich" in query


def test_resolve_tips_leaves_existing_ids():
    tip = bfbm.make_tip("STRING", "Leeds v Fulham", "O0.5", market_id="1.already")
    client = _FakeClient(_CATALOGUE)
    resolved, misses = bfm.resolve_tips([tip], client, date="2026-12-19")
    assert resolved == 0
    assert tip.market_id == "1.already"
