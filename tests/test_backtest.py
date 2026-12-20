"""Tests for the backtest metrics engine and example rules."""

from stringtheory import backtest
from stringtheory.backtest import HistResult, HOME, AWAY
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
