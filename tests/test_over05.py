"""Tests for the Over 0.5 break-even selection — pure arithmetic, offline."""
from __future__ import annotations

from stringtheory import over05


def test_breakeven_is_one_over_price_at_zero_commission():
    assert abs(over05.breakeven_strike(1.34) - 1 / 1.34) < 1e-9     # ~0.746
    assert abs(over05.breakeven_strike(2.0) - 0.5) < 1e-9


def test_breakeven_rises_with_commission():
    # Commission eats winnings, so you need a higher strike to break even.
    assert over05.breakeven_strike(1.34, commission=0.05) > over05.breakeven_strike(1.34)
    assert over05.breakeven_strike(1.34, commission=0.05) < 0.77    # ~0.756


def test_over05_rate_counts_games_with_a_goal():
    assert over05.over05_rate([1, 0, 2, 3, 0]) == 0.6               # 3 of 5 had a goal
    assert over05.over05_rate([2, 1, 4]) == 1.0
    assert over05.over05_rate([]) is None                           # no phantom rate


def test_poisson_over05_crosses_075_near_breakeven():
    assert over05.poisson_over05(1.39) >= 0.75                      # ~1.39 xG -> ~75%
    assert over05.poisson_over05(0.9) < 0.75


def test_qualifies_against_breakeven():
    assert over05.qualifies(0.80, 1.34) is True                    # 80% > ~75%
    assert over05.qualifies(0.70, 1.34) is False
    assert over05.qualifies(None, 1.34) is False                   # fails closed
    assert over05.qualifies(0.76, 1.34, margin=0.05) is False      # margin not cleared


def test_no_recent_goalless():
    assert over05.no_recent_goalless([1, 4, 3, 1, 3]) is True      # no 0-0 in last 5
    assert over05.no_recent_goalless([1, 0, 3, 1, 3]) is False     # a 0-0 kills it
    assert over05.no_recent_goalless([1, 2, 3]) is False           # fewer than 5 -> closed


def test_include_over05_sunderland_v_palace_passes():
    # Glen's worked example. Totals, most-recent-first:
    sunderland = [1, 4, 3, 1, 3]        # 1-0, 2-2, 3-0, 0-1, 2-1  -> all had goals
    palace = [1, 3, 4, 6, 3]            # 1-0, 2-1, 2-2, 3-3, 2-1  -> all had goals
    assert over05.include_over05(sunderland, palace, price=1.34) is True


def test_include_over05_blocked_by_single_goalless():
    sunderland = [1, 0, 3, 1, 3]        # one 0-0 in the last 5
    palace = [1, 3, 4, 6, 3]
    assert over05.include_over05(sunderland, palace, price=1.34) is False


def test_include_over05_blocked_by_low_rate():
    # No 0-0 in either last 5, but the pooled rate is under break-even.
    home = [1, 2, 1, 1, 1, 0, 0, 0]     # last 5 (1,2,1,1,1) clean; older games 0-0
    away = [1, 1, 1, 1, 1, 0, 0, 0]
    # pooled 16 games, 6 are 0-0 -> 10/16 = 62.5% < 75%
    assert over05.include_over05(home, away, price=1.34) is False


def test_include_over05_fails_closed_on_thin_data():
    assert over05.include_over05([1, 2, 3], [1, 2, 3], price=1.34) is False
