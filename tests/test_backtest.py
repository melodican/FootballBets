"""Tests for the backtest metrics engine and example rules."""

from stringtheory import backtest
from stringtheory.backtest import HistResult, HOME, AWAY, build_history
from stringtheory import shortlist


def _fx(home_form="", away_form="", home_name="Home", away_name="Away"):
    return shortlist.Fixture(
        league_name="Test League", country="England", competition_type="league",
        home=shortlist.TeamForm(home_name, form=home_form),
        away=shortlist.TeamForm(away_name, form=away_form),
    )


def _game(home_goals, away_goals, prices=None, **form):
    return HistResult(fixture=_fx(**form), home_goals=home_goals,
                      away_goals=away_goals, back_prices=prices or {})


def test_outcome_and_total_goals():
    assert _game(2, 1).outcome == HOME
    assert _game(1, 2).outcome == AWAY
    assert _game(1, 1).outcome == "DRAW"
    assert _game(1, 2).total_goals == 3
    assert _game(0, 0).total_goals == 0


def test_recent_form_points():
    assert backtest.recent_form_points("WWWWW") == 15
    assert backtest.recent_form_points("WDLWD") == 3 + 1 + 0 + 3 + 1
    assert backtest.recent_form_points("") == 0


def test_back_in_form_side_picks_the_in_form_team_or_passes():
    pick = backtest.back_in_form_side(min_gap=4)
    assert pick(_fx(home_form="WWWWW", away_form="LLLLL")) == HOME   # 15 vs 0
    assert pick(_fx(home_form="LLLLL", away_form="WWWWW")) == AWAY
    assert pick(_fx(home_form="WWDLW", away_form="WWDLD")) is None   # gap < 4


def test_match_odds_pnl_and_strike_with_prices():
    # Always back AWAY at 3.65; two games, away wins one, loses one.
    games = [
        _game(1, 2, prices={AWAY: 3.65}),   # away win -> +2.65
        _game(2, 0, prices={AWAY: 3.65}),   # away loss -> -1.00
    ]
    r = backtest.backtest_match_odds(games, lambda fx: AWAY)
    assert r.n_bets == 2 and r.n_priced == 2 and r.wins == 1
    assert abs(r.strike_rate - 0.5) < 1e-9
    assert abs(r.pnl - (2.65 - 1.0)) < 1e-9          # +1.65u net
    assert abs(r.avg_price - 3.65) < 1e-9
    assert abs(r.breakeven_strike - (1 / 3.65)) < 1e-9
    assert r.edge > 0                                  # 50% beats 27.4% break-even


def test_match_odds_commission_reduces_winnings():
    games = [_game(1, 2, prices={AWAY: 3.0})]         # away win at 3.0
    r = backtest.backtest_match_odds(games, lambda fx: AWAY, commission=0.05)
    assert abs(r.pnl - (2.0 * 0.95)) < 1e-9           # (3-1)*0.95


def test_match_odds_unpriced_bet_excluded_from_pnl():
    games = [_game(1, 2, prices={}), _game(0, 1, prices={AWAY: 2.0})]
    r = backtest.backtest_match_odds(games, lambda fx: AWAY)
    assert r.n_bets == 2 and r.n_priced == 1          # first has no price
    assert r.wins == 1 and abs(r.pnl - 1.0) < 1e-9    # only the priced away win


def test_match_odds_assumed_price_fills_missing():
    games = [_game(1, 2, prices={})]
    r = backtest.backtest_match_odds(games, lambda fx: AWAY, assumed_price=3.0)
    assert r.n_priced == 1 and abs(r.pnl - 2.0) < 1e-9


def test_no_bet_when_rule_returns_none():
    games = [_game(1, 2), _game(0, 0)]
    r = backtest.backtest_match_odds(games, lambda fx: None)
    assert r.n_considered == 2 and r.n_bets == 0
    assert r.strike_rate is None and r.roi is None


def test_over05_wins_on_any_goal_loses_on_nil_nil():
    games = [_game(1, 0), _game(0, 0), _game(2, 2)]   # goal, 0-0, goals
    r = backtest.backtest_over05(games, lambda fx: True, price=1.34)
    assert r.n_bets == 3 and r.n_priced == 3 and r.wins == 2
    # +0.34 +0.34 -1.00
    assert abs(r.pnl - (0.34 + 0.34 - 1.0)) < 1e-9


def test_over05_respects_include_rule():
    games = [_game(1, 0, home_form="WWWWW"), _game(1, 1, home_form="LLLLL")]
    only_in_form = lambda fx: backtest.recent_form_points(fx.home.form) >= 10
    r = backtest.backtest_over05(games, only_in_form)
    assert r.n_bets == 1 and r.wins == 1


# --- history reconstruction --------------------------------------------------

def _raw(date, hid, hname, aid, aname, hg, ag, status="FT", league="Eredivisie"):
    return {"fixture": {"id": hash((date, hid, aid)) & 0xffff, "date": date,
                        "status": {"short": status}},
            "league": {"name": league, "country": "Netherlands"},
            "teams": {"home": {"id": hid, "name": hname}, "away": {"id": aid, "name": aname}},
            "goals": {"home": hg, "away": ag}}


def test_build_history_reconstructs_pre_match_form_no_hindsight():
    # Twente (id 2) play three times; check form going into game 3 reflects only
    # games 1 and 2, and never game 3 itself.
    raw = [
        _raw("2026-09-01T14:00:00+00:00", 1, "Ajax", 2, "Twente", 0, 1),   # Twente W (away)
        _raw("2026-09-08T14:00:00+00:00", 2, "Twente", 3, "PSV", 2, 2),    # Twente D (home)
        _raw("2026-09-15T14:00:00+00:00", 4, "Feyenoord", 2, "Twente", 1, 3),  # the spot
    ]
    hist = build_history(raw, recent=5)
    assert len(hist) == 3
    g3 = hist[2]
    assert g3.fixture.away.name == "Twente"
    # Going into game 3, Twente's last two were D (newest) then W — no game-3 leak.
    assert g3.fixture.away.form == "DW"
    assert g3.outcome == AWAY                       # Twente won 3-1 away


def test_build_history_orders_by_date_and_drops_unfinished():
    raw = [
        _raw("2026-09-15T14:00:00+00:00", 1, "A", 2, "B", 1, 0),
        _raw("2026-09-01T14:00:00+00:00", 1, "A", 3, "C", 2, 2),
        _raw("2026-09-20T14:00:00+00:00", 1, "A", 4, "D", 0, 0, status="NS"),  # not played
    ]
    hist = build_history(raw)
    assert [h.home_goals + h.away_goals for h in hist] == [4, 1]   # Sep1 then Sep15; NS dropped


def test_build_history_feeds_backtest_end_to_end():
    raw = [
        _raw("2026-09-01T14:00:00+00:00", 1, "Home1", 2, "InForm", 0, 3),
        _raw("2026-09-08T14:00:00+00:00", 3, "Home2", 2, "InForm", 1, 2),
        _raw("2026-09-15T14:00:00+00:00", 4, "Home3", 2, "InForm", 0, 1),
    ]
    hist = build_history(raw)
    # By game 3, InForm (away) is WW; back_in_form_side should back them away.
    r = backtest.backtest_match_odds(hist, backtest.back_in_form_side(min_gap=4),
                                     assumed_price=2.5)
    assert r.n_bets >= 1


# --- data-availability probe helpers -----------------------------------------

def test_odds_bookmaker_count():
    from stringtheory import apifootball
    assert apifootball.odds_bookmaker_count([]) == 0
    assert apifootball.odds_bookmaker_count([{"bookmakers": []}]) == 0
    assert apifootball.odds_bookmaker_count([{"bookmakers": [{"id": 1}, {"id": 2}]}]) == 2


def test_goal_minutes_filters_and_sorts():
    from stringtheory import apifootball
    events = [
        {"type": "Card", "time": {"elapsed": 12}},
        {"type": "Goal", "time": {"elapsed": 67}},
        {"type": "subst", "time": {"elapsed": 70}},
        {"type": "Goal", "time": {"elapsed": 23}},
        {"type": "Goal", "time": {"elapsed": None}},   # malformed — skipped
    ]
    assert apifootball.goal_minutes(events) == [23, 67]
    assert apifootball.goal_minutes([]) == []
