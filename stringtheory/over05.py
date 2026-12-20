"""Over 0.5 Goals selection by break-even base rate — Glen's manual method, automated.

The O0.5 TIGER backs "at least one goal" in-play, price-triggered around 1.34, and
never hedges (any goal wins). So the ONLY question that decides whether a game is
worth including is arithmetic, and it has nothing to do with a match favourite:

    At the trigger price P, the back breaks even at a strike of 1/P (1.34 -> ~75%).
    Include the game only if its historical Over-0.5 rate clears that break-even.

Glen does this by hand off Flashscore's over/under 0.5 table (what fraction of the
relevant games went Over 0.5). A human can only check a handful of games a day; the
machine can check every game, so the net widens from "mismatch games" to "every game
whose goals history pays at 1.34".

This module is pure arithmetic — break-even, the Over-0.5 rate from a run of results,
and the include/exclude decision. Where the per-team rates come from (match history
vs a modelled estimate) is the data layer's job; this just does the maths, offline
and fully tested.
"""
from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence

# The O0.5 is price-triggered here; this is the trigger we size break-even against.
DEFAULT_TRIGGER_PRICE = 1.34


def breakeven_strike(price: float, commission: float = 0.0) -> float:
    """Minimum win rate to break even backing at ``price`` with no hedge.

    profit on a win is (price-1) net of commission; a loss costs the stake, so
    break-even s solves  s*(price-1)*(1-comm) = (1-s), giving
    ``1 / (1 + (price-1)*(1-comm))`` — which is exactly 1/price at zero
    commission (1.34 -> 0.746, i.e. ~75%, matching the hand method).
    """
    if price <= 1.0:
        return 1.0
    edge = (price - 1.0) * (1.0 - commission)
    return 1.0 / (1.0 + edge) if edge > 0 else 1.0


def over05_rate(match_goals: Sequence[int]) -> Optional[float]:
    """Fraction of games that had at least one goal, from a run of total-goal counts.

    ``match_goals`` is total goals per match (home+away). Returns None for an empty
    sample so a game with no history is never waved through on a phantom rate.
    """
    games = [g for g in match_goals if g is not None]
    if not games:
        return None
    return sum(1 for g in games if g >= 1) / len(games)


def poisson_over05(expected_goals: float) -> float:
    """Modelled P(at least one goal) = 1 - e^(-expected total goals).

    A fallback estimate when per-match history isn't to hand: at ~1.39 expected
    goals this crosses 0.75, the 1.34 break-even. Useful as a proxy, but the
    actual historical rate (``over05_rate``) is the method's real signal.
    """
    if expected_goals <= 0:
        return 0.0
    return 1.0 - math.exp(-expected_goals)


def qualifies(rate: Optional[float], price: float = DEFAULT_TRIGGER_PRICE,
              commission: float = 0.0, margin: float = 0.0) -> bool:
    """True if an Over-0.5 rate clears the break-even for ``price`` (plus a margin).

    ``margin`` adds a safety cushion above raw break-even (e.g. 0.03 = require 3
    points of edge). Fails closed on an unknown rate.
    """
    if rate is None:
        return False
    return rate >= breakeven_strike(price, commission) + margin


def no_recent_goalless(match_goals: Sequence[int], recent: int = 5) -> bool:
    """True if NONE of a side's last ``recent`` matches was a 0-0 (total goals 0).

    A single goalless game in recent form kills the pick, so this fails closed
    when there isn't a full ``recent``-match sample to judge on.
    """
    sample = [g for g in list(match_goals)[:recent] if g is not None]
    if len(sample) < recent:
        return False
    return all(g >= 1 for g in sample)


def include_over05(home_goals: Sequence[int], away_goals: Sequence[int],
                   price: float = DEFAULT_TRIGGER_PRICE, commission: float = 0.0,
                   recent: int = 5, margin: float = 0.0, min_sample: int = 6) -> bool:
    """Glen's full Over-0.5 inclusion rule — both gates, favourite-independent.

    ``home_goals`` / ``away_goals`` are each side's recent match TOTAL goals,
    most-recent-first. Include the game only when:

      1. neither side has had a 0-0 in its last ``recent`` matches, and
      2. the pooled Over-0.5 rate clears the break-even for ``price`` (+ margin).

    Fails closed on thin data (fewer than ``recent`` recent games a side, or a
    pooled sample below ``min_sample``).
    """
    if not (no_recent_goalless(home_goals, recent)
            and no_recent_goalless(away_goals, recent)):
        return False
    pooled = [g for g in list(home_goals) + list(away_goals) if g is not None]
    if len(pooled) < min_sample:
        return False
    return qualifies(over05_rate(pooled), price, commission, margin)
