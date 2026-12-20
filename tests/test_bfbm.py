"""Tests for the S.T.R.I.N.G -> BF Bot Manager tips-CSV bridge."""
from __future__ import annotations

import pytest

from stringtheory import bfbm
from stringtheory.cli import main


def test_resolve_goals_markets():
    assert bfbm.resolve_market("O0.5") == ("OVER_UNDER_05", "Over 0.5 Goals")
    assert bfbm.resolve_market("O1.5") == ("OVER_UNDER_15", "Over 1.5 Goals")
    assert bfbm.resolve_market("U2.5") == ("OVER_UNDER_25", "Under 2.5 Goals")
    assert bfbm.resolve_market("BTTS") == ("BOTH_TEAMS_TO_SCORE", "Yes")


def test_resolve_goals_markets_case_insensitive():
    assert bfbm.resolve_market("o1.5") == ("OVER_UNDER_15", "Over 1.5 Goals")


def test_resolve_match_odds_uses_team_names():
    assert bfbm.resolve_market("HOME", "Nurnberg", "Osnabruck") == ("MATCH_ODDS", "Nurnberg")
    assert bfbm.resolve_market("AWAY", "Frosinone", "Lazio") == ("MATCH_ODDS", "Lazio")
    assert bfbm.resolve_market("DRAW", "A", "B") == ("MATCH_ODDS", "The Draw")


def test_split_event():
    assert bfbm.split_event("NK Istra v Osijek") == ("NK Istra", "Osijek")
    assert bfbm.split_event("Frosinone vs Lazio") == ("Frosinone", "Lazio")


def test_split_event_bad_raises():
    with pytest.raises(ValueError):
        bfbm.split_event("just one name")


def test_unknown_market_raises():
    with pytest.raises(ValueError):
        bfbm.resolve_market("CORRECT_SCORE_2_1")


def test_match_odds_home_needs_team():
    with pytest.raises(ValueError):
        bfbm.resolve_market("HOME")


def test_make_tip_resolves_away_to_team():
    tip = bfbm.make_tip("STRING", "Frosinone v Lazio", "AWAY", bet_type="BACK")
    assert tip.market_type == "MATCH_ODDS"
    assert tip.selection_name == "Lazio"
    assert tip.bet_type == "BACK"


def test_to_csv_header_and_row():
    tip = bfbm.make_tip("STRING", "NK Istra v Osijek", "O1.5", bet_type="BACK")
    text = bfbm.to_csv([tip])
    lines = text.strip().splitlines()
    # BFBM 3.1.x native id-based format (from its own Export tips to file).
    assert lines[0] == "Provider,EventId,MarketId,SelectionId,MarketType,Handicap,BetType"
    # Ids blank until the Betfair resolver fills them; Handicap defaults to 0.
    assert lines[1] == "STRING,,,,OVER_UNDER_15,0,BACK"


def test_to_csv_keeps_market_id_when_supplied():
    tip = bfbm.make_tip("STRING", "A v B", "O0.5", market_id="1.2385687216801")
    text = bfbm.to_csv([tip])
    # MarketId is the 3rd column; it must survive verbatim (full precision).
    assert text.splitlines()[1] == "STRING,,1.2385687216801,,OVER_UNDER_05,0,BACK"


def test_lay_bet_type_uppercased():
    tip = bfbm.make_tip("STRING", "A v B", "O2.5", bet_type="lay")
    assert tip.as_record()["BetType"] == "LAY"


def test_cli_bfbm_emits_csv(tmp_path, capsys):
    out = tmp_path / "tips.csv"
    rc = main([
        "bfbm", "--provider", "STRING",
        "--pick", "NK Istra v Osijek|O1.5|BACK",
        "--pick", "Frosinone v Lazio|AWAY|BACK",
        "--out", str(out),
    ])
    assert rc == 0
    body = out.read_text(encoding="utf-8")
    # No names in the id-based CSV; market type + bet type still identify the rows.
    assert "OVER_UNDER_15,0,BACK" in body
    assert "MATCH_ODDS,0,BACK" in body


def test_cli_bfbm_bad_pick_fails(capsys):
    rc = main(["bfbm", "--pick", "NoTeams|CORRECT_SCORE"])
    assert rc == 1


# --- Scout -> bridge feed ----------------------------------------------------

def _fx(home, away, country="England", comp="league", hr=1, ar=20,
        hgf=30, hga=8, agf=8, aga=30, hform="WWWWW", aform="LLLLL"):
    from stringtheory.shortlist import Fixture, TeamForm
    return Fixture(
        league_name="Test", country=country, competition_type=comp,
        home=TeamForm(name=home, rank=hr, played=15, goals_for=hgf,
                      goals_against=hga, form=hform),
        away=TeamForm(name=away, rank=ar, played=15, goals_for=agf,
                      goals_against=aga, form=aform),
        fixture_id=1001,
    )


def test_feed_backs_goals_line_for_goals_games():
    from stringtheory import runner
    feed = runner.bfbm_feed([_fx("Top", "Bottom")], provider="STRING",
                            goals_line="O0.5", min_score=0.0, markets=("goals",))
    assert len(feed.tips) == 1
    tip = feed.tips[0]
    assert tip.event_name == "Top v Bottom"
    assert tip.market_type == "OVER_UNDER_05"
    assert tip.selection_name == "Over 0.5 Goals"
    assert tip.bet_type == "BACK"
    assert tip.market_id == ""          # Scout doesn't know the Betfair id
    assert feed.entries[0].score > 0    # confidence carried alongside the tip


def test_feed_both_markets_backs_goals_and_favourite():
    from stringtheory import runner
    # Top (home, rank 1) is the clear favourite over Bottom (away, rank 20).
    feed = runner.bfbm_feed([_fx("Top", "Bottom")], min_score=0.0,
                            markets=("goals", "match_odds"))
    types = {(t.market_type, t.selection_name) for t in feed.tips}
    assert ("OVER_UNDER_05", "Over 0.5 Goals") in types
    assert ("MATCH_ODDS", "Top") in types          # backs the home favourite by name
    assert len(feed.tips) == 2


def test_feed_match_odds_backs_away_favourite():
    from stringtheory import runner
    # Make the AWAY side the favourite (rank 1 away vs rank 20 home).
    fx = _fx("WeakHome", "StrongAway", hr=20, ar=1,
             hform="LLLLL", aform="WWWWW", hgf=8, hga=30, agf=30, aga=8)
    feed = runner.bfbm_feed([fx], min_score=0.0, markets=("match_odds",))
    assert len(feed.tips) == 1
    assert feed.tips[0].market_type == "MATCH_ODDS"
    assert feed.tips[0].selection_name == "StrongAway"


def test_feed_match_odds_skipped_without_clear_favourite():
    from stringtheory import runner
    # Equal ranks -> no favourite -> no match-odds row.
    fx = _fx("A", "B", hr=10, ar=10, hform="WDLWD", aform="WDLWD")
    feed = runner.bfbm_feed([fx], min_score=0.0, markets=("match_odds",))
    assert feed.tips == []


def test_feed_match_odds_skips_midtable_near_level():
    from stringtheory import runner
    # Live misfire #1 (Feyenoord 6th v Twente 4th): both mid-table, a coin-flip.
    # League rank would call the away side "favourite" (and the market had it the
    # other way). The method must NOT arm this.
    fx = _fx("Feyen", "Twen", hr=6, ar=4, hform="LWLDL", aform="WLWLL")
    feed = runner.bfbm_feed([fx], min_score=0.0, markets=("match_odds",))
    assert feed.tips == []


def test_feed_match_odds_skips_small_gap():
    from stringtheory import runner
    # Live misfire #2 (Cambuur 12th v Groningen 9th): three places, ~even money.
    fx = _fx("Camb", "Gron", hr=12, ar=9, hform="LWDLW", aform="WDLDW")
    feed = runner.bfbm_feed([fx], min_score=0.0, markets=("match_odds",))
    assert feed.tips == []


def test_feed_match_odds_arms_genuine_top_vs_whipping_boys():
    from stringtheory import runner
    # 1st v 20th is the real shape — still armed when match_odds is requested.
    feed = runner.bfbm_feed([_fx("Top", "Bottom", hr=1, ar=20)],
                            min_score=0.0, markets=("match_odds",))
    assert [t.selection_name for t in feed.tips] == ["Top"]


def test_match_odds_off_by_default():
    from stringtheory import runner
    # Default feed is goals-only: even a genuine mismatch gets no MATCH_ODDS row
    # unless the caller opts in with markets=(..., "match_odds").
    assert "match_odds" not in runner.DEFAULT_MARKETS
    feed = runner.bfbm_feed([_fx("Top", "Bottom", hr=1, ar=20)], min_score=0.0)
    assert all(t.market_type != "MATCH_ODDS" for t in feed.tips)
    assert any(t.market_type == "OVER_UNDER_05" for t in feed.tips)


def test_scout_summary_format():
    from stringtheory import runner
    feed = runner.bfbm_feed([_fx("Top", "Bottom")], min_score=0.0)
    msg = runner.scout_summary(feed)
    assert "fed to BFBM" in msg
    assert "Top v Bottom / Over 0.5 Goals /" in msg


def test_scout_summary_empty():
    from stringtheory import runner
    feed = runner.bfbm_feed([_fx("A", "B", comp="cup")], min_score=0.0)
    msg = runner.scout_summary(feed)
    assert "no on-method games" in msg.lower()


def test_feed_skips_unders_by_default():
    from stringtheory import runner
    # Japan leans UNDERS in geography; low goals expectancy reinforces it.
    feed = runner.bfbm_feed(
        [_fx("JTop", "JBottom", country="Japan", hgf=12, hga=10, agf=9, aga=14)],
        min_score=0.0)
    assert feed.tips == []
    assert feed.skipped and "unders" in feed.skipped[0][1].lower()


def test_feed_skips_off_method_competitions():
    from stringtheory import runner
    feed = runner.bfbm_feed([_fx("A", "B", comp="cup")], min_score=0.0)
    assert feed.tips == []


def test_cli_bfbm_scout_mode_from_file(tmp_path):
    import json
    from stringtheory.shortlist import load_fixtures_json  # noqa: F401
    fixtures = [{
        "league_name": "Test", "country": "England", "competition_type": "league",
        "fixture_id": 7, "home": {"name": "Top", "rank": 1, "played": 15,
                                   "goals_for": 32, "goals_against": 8, "form": "WWWWW"},
        "away": {"name": "Bottom", "rank": 20, "played": 15,
                 "goals_for": 8, "goals_against": 33, "form": "LLLLL"},
    }]
    fx_path = tmp_path / "fx.json"
    fx_path.write_text(json.dumps(fixtures), encoding="utf-8")
    out = tmp_path / "tips.csv"
    rc = main(["bfbm", "--file", str(fx_path), "--min-score", "0", "--out", str(out)])
    assert rc == 0
    body = out.read_text(encoding="utf-8")
    assert "STRING,,,,OVER_UNDER_05,0,BACK" in body
