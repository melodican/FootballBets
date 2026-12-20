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
    {"marketId": "1.266529405", "event": {"name": "Leeds v Fulham", "id": "33999"},
     "description": {"marketType": "OVER_UNDER_05"},
     "runners": [{"selectionId": 5851483, "runnerName": "Under 0.5 Goals"},
                 {"selectionId": 5851482, "runnerName": "Over 0.5 Goals"}]},
    {"marketId": "1.266529400", "event": {"name": "Leeds v Fulham", "id": "33999"},
     "description": {"marketType": "MATCH_ODDS"},
     "runners": [{"selectionId": 1001, "runnerName": "Leeds"},
                 {"selectionId": 1002, "runnerName": "Fulham"},
                 {"selectionId": 58805, "runnerName": "The Draw"}]},
    {"marketId": "1.300000001", "event": {"name": "Bayern Munich v Werder Bremen", "id": "34000"},
     "description": {"marketType": "OVER_UNDER_05"},
     "runners": [{"selectionId": 47973, "runnerName": "Over 0.5 Goals"},
                 {"selectionId": 47972, "runnerName": "Under 0.5 Goals"}]},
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


def test_catalogue_entries_captures_ids_and_runners():
    idx = bfm.catalogue_entries(_CATALOGUE)
    entry = idx[("leeds", "fulham", "MATCH_ODDS")]
    assert entry["market_id"] == "1.266529400"
    assert entry["event_id"] == "33999"
    assert ("1001", "Leeds") in entry["runners"]
    assert ("58805", "The Draw") in entry["runners"]
    # the row with no marketType is skipped
    assert all(k[2] for k in idx)


def test_match_selection_id_exact_and_fuzzy():
    idx = bfm.catalogue_entries(_CATALOGUE)
    goals = idx[("leeds", "fulham", "OVER_UNDER_05")]["runners"]
    odds = idx[("leeds", "fulham", "MATCH_ODDS")]["runners"]
    # exact, case-insensitive: goals line and the draw
    assert bfm.match_selection_id(goals, "Over 0.5 Goals") == "5851482"
    assert bfm.match_selection_id(odds, "The Draw") == "58805"
    # team fuzzy: "Leeds United" -> Betfair's "Leeds"
    assert bfm.match_selection_id(odds, "Leeds United") == "1001"
    # no such runner
    assert bfm.match_selection_id(odds, "Chelsea") is None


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


def test_resolve_tips_fills_id_trio():
    tips = [
        bfbm.make_tip("STRING", "Leeds v Fulham", "O0.5"),
        bfbm.make_tip("STRING", "Leeds v Fulham", "HOME"),
    ]
    client = _FakeClient(_CATALOGUE)
    resolved, misses = bfm.resolve_tips(tips, client, date="2026-12-19")
    assert resolved == 2
    assert misses == []
    # Over 0.5 Goals -> market + runner + event ids
    assert tips[0].market_id == "1.266529405"
    assert tips[0].selection_id == "5851482"
    assert tips[0].event_id == "33999"
    # Match Odds, HOME selection resolves to "Leeds" -> that runner's id
    assert tips[1].market_id == "1.266529400"
    assert tips[1].selection_id == "1001"
    assert len(client.calls) == 1               # one call for the event, not per tip


def test_resolve_tips_records_misses():
    tips = [bfbm.make_tip("STRING", "Real Madrid v Barcelona", "O0.5")]
    client = _FakeClient(_CATALOGUE)
    resolved, misses = bfm.resolve_tips(tips, client, date="2026-12-19")
    assert resolved == 0
    assert misses == [("Real Madrid v Barcelona", "OVER_UNDER_05")]
    assert tips[0].market_id == ""
    assert tips[0].selection_id == ""


def test_resolve_tips_market_found_but_runner_missing_is_a_miss():
    # Market exists but the selection name matches no runner -> still a miss,
    # because BFBM can't fire without a SelectionId.
    cat = [{"marketId": "1.5", "event": {"name": "Leeds v Fulham", "id": "9"},
            "description": {"marketType": "MATCH_ODDS"},
            "runners": [{"selectionId": 1, "runnerName": "Leeds"},
                        {"selectionId": 2, "runnerName": "Fulham"}]}]
    tip = bfbm.make_tip("STRING", "Leeds v Fulham", "DRAW")  # "The Draw" absent
    client = _FakeClient(cat)
    resolved, misses = bfm.resolve_tips([tip], client, date="2026-12-19")
    assert resolved == 0
    assert misses == [("Leeds v Fulham", "MATCH_ODDS")]
    assert tip.market_id == "" and tip.selection_id == ""


def test_event_query_uses_one_strong_word_not_every_word():
    # The bug that hid markets: sending every word (Betfair AND-matches them all).
    # Now we search on the home team's single strongest word.
    assert bfm._event_query("Bayer Leverkusen", "Eintracht Frankfurt") == "leverkusen"
    assert bfm._event_query("FC Augsburg", "SC Paderborn 07") == "augsburg"
    assert bfm._event_query("Stoke City", "Burnley") == "stoke"       # drops "city"
    assert bfm._event_query("Swindon Town", "Tranmere") == "swindon"  # drops "town"
    assert bfm._event_query("FC St. Gallen", "Lausanne") == "gallen"  # drops "fc"/"st"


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


# --- Match Odds price confirmation -------------------------------------------

def _book(**sid_price):
    """A fake listMarketBook entry: runner selectionId -> best back price."""
    return {"marketId": "1.1", "runners": [
        {"selectionId": int(sid) if sid.isdigit() else sid,
         "ex": {"availableToBack": [{"price": price, "size": 100.0}]}}
        for sid, price in sid_price.items()
    ]}


def test_best_back_prices_reads_top_of_book():
    prices = bfm.best_back_prices(_book(**{"11": 2.02, "22": 3.75, "33": 3.6}))
    assert prices == {"11": 2.02, "22": 3.75, "33": 3.6}


def test_best_back_prices_omits_runners_without_offers():
    entry = {"runners": [
        {"selectionId": 11, "ex": {"availableToBack": [{"price": 1.5}]}},
        {"selectionId": 22, "ex": {"availableToBack": []}},   # no liquidity
        {"selectionId": 33, "ex": {}},
    ]}
    assert bfm.best_back_prices(entry) == {"11": 1.5}


def test_confirm_favourite_true_for_clear_short_favourite():
    prices = {"11": 1.55, "22": 5.0, "33": 4.2}   # 11 uniquely shortest, odds-on
    assert bfm.confirm_favourite(prices, "11") is True


def test_confirm_favourite_rejects_non_favourite():
    # The Feyenoord/Twente error: we'd back 22 (3.75) but 11 (Feyenoord) is shortest.
    prices = {"11": 2.02, "22": 3.75, "33": 3.6}
    assert bfm.confirm_favourite(prices, "22") is False


def test_confirm_favourite_rejects_too_long_even_if_shortest():
    # Shortest but a near coin-flip (Groningen 2.44): past the away ceiling (2.0).
    prices = {"11": 2.44, "22": 2.8, "33": 4.2}
    assert bfm.confirm_favourite(prices, "11") is False


def test_confirm_favourite_rejects_tie_for_shortest():
    prices = {"11": 1.9, "22": 1.9, "33": 10.0}   # dead heat at the top
    assert bfm.confirm_favourite(prices, "11") is False


def test_confirm_favourite_fails_closed_on_missing_price():
    assert bfm.confirm_favourite({}, "11") is False
    assert bfm.confirm_favourite({"22": 1.5}, "11") is False   # backed not priced


def test_price_confirm_tips_keeps_goals_drops_unconfirmed_mo():
    goals = bfbm.make_tip("STRING", "A v B", "O0.5")          # non-MO: always kept
    good = bfbm.make_tip("STRING", "Top v Bottom", "HOME")     # confirmed favourite
    good.market_id, good.selection_id = "1.good", "11"
    bad = bfbm.make_tip("STRING", "Mid v Mid", "AWAY")         # not the favourite
    bad.market_id, bad.selection_id = "1.bad", "22"
    prices = {
        "1.good": {"11": 1.5, "22": 6.0, "33": 4.5},
        "1.bad": {"11": 2.02, "22": 3.75, "33": 3.6},
    }
    kept, dropped = bfm.price_confirm_tips([goals, good, bad], prices)
    assert goals in kept and good in kept
    assert dropped == [bad]


def test_price_confirm_tips_fails_closed_when_market_unpriced():
    mo = bfbm.make_tip("STRING", "Top v Bottom", "HOME")
    mo.market_id, mo.selection_id = "1.x", "11"
    kept, dropped = bfm.price_confirm_tips([mo], {})   # no prices for 1.x
    assert kept == [] and dropped == [mo]


def test_price_confirm_home_favourite_allowed_up_to_2_2():
    # Stoke at home, 2.1 — the market's clear favourite, within the home ceiling.
    t = bfbm.make_tip("STRING", "Stoke v Hull", "HOME")
    t.market_id, t.selection_id = "1.s", "11"
    prices = {"1.s": {"11": 2.1, "22": 3.5, "33": 3.4}}
    kept, dropped = bfm.price_confirm_tips([t], prices)
    assert kept == [t] and dropped == []


def test_price_confirm_home_favourite_rejected_above_2_2():
    t = bfbm.make_tip("STRING", "Stoke v Hull", "HOME")
    t.market_id, t.selection_id = "1.s", "11"
    prices = {"1.s": {"11": 2.3, "22": 3.2, "33": 3.3}}   # 2.3 > home cap 2.2
    kept, dropped = bfm.price_confirm_tips([t], prices)
    assert dropped == [t]


def test_price_confirm_away_favourite_allowed_up_to_2_0():
    # Lugano away, 1.96 — a clear, short away favourite.
    t = bfbm.make_tip("STRING", "Vaduz v Lugano", "AWAY")
    t.market_id, t.selection_id = "1.l", "22"
    prices = {"1.l": {"11": 3.6, "22": 1.96, "33": 3.5}}
    kept, dropped = bfm.price_confirm_tips([t], prices)
    assert kept == [t] and dropped == []


def test_price_confirm_away_favourite_rejected_above_2_0():
    # 2.1 is fine at home but too long for an away favourite (much less credence).
    t = bfbm.make_tip("STRING", "Hull v Stoke", "AWAY")
    t.market_id, t.selection_id = "1.a", "22"
    prices = {"1.a": {"11": 3.4, "22": 2.1, "33": 3.3}}
    kept, dropped = bfm.price_confirm_tips([t], prices)
    assert dropped == [t]


def test_confirm_underdog_accepts_genuine_underdog_in_band():
    from stringtheory import betfair_markets as bm
    # Backed (id 2) at 3.0 is an underdog (fav id 1 at 1.5) and inside [2.2, 4.5].
    prices = {"1": 1.5, "2": 3.0, "3": 5.0}
    assert bm.confirm_underdog(prices, "2") is True


def test_confirm_underdog_rejects_the_favourite():
    from stringtheory import betfair_markets as bm
    prices = {"1": 1.8, "2": 3.0}
    assert bm.confirm_underdog(prices, "1") is False     # shortest = favourite


def test_confirm_underdog_rejects_longshot_above_ceiling():
    from stringtheory import betfair_markets as bm
    prices = {"1": 1.3, "2": 6.0}
    assert bm.confirm_underdog(prices, "2") is False     # 6.0 > 4.5 ceiling


def test_confirm_underdog_rejects_below_floor():
    from stringtheory import betfair_markets as bm
    prices = {"1": 1.9, "2": 2.0}
    assert bm.confirm_underdog(prices, "2") is False     # 2.0 < 2.2 floor


def test_confirm_underdog_fails_closed_without_prices():
    from stringtheory import betfair_markets as bm
    assert bm.confirm_underdog({}, "2") is False
    assert bm.confirm_underdog({"2": 3.0}, "") is False
