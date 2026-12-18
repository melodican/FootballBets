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
    assert lines[0] == ("Provider,EventName,MarketId,MarketType,SelectionName,"
                        "BetType,Handicap,StartTime,MinPrice,MaxPrice")
    assert lines[1].startswith("STRING,NK Istra v Osijek,,OVER_UNDER_15,Over 1.5 Goals,BACK,")


def test_to_csv_keeps_market_id_when_supplied():
    tip = bfbm.make_tip("STRING", "A v B", "O0.5", market_id="1.2385687216801")
    text = bfbm.to_csv([tip])
    assert "1.2385687216801" in text.splitlines()[1]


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
    assert "OVER_UNDER_15,Over 1.5 Goals,BACK" in body
    assert "MATCH_ODDS,Lazio,BACK" in body


def test_cli_bfbm_bad_pick_fails(capsys):
    rc = main(["bfbm", "--pick", "NoTeams|CORRECT_SCORE"])
    assert rc == 1
