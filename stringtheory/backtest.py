"""Backtest a selection rule against historical results — proof before money.

The point of this module: never promote a betting idea on the strength of one
good night. A rule is a function ``Fixture -> side`` (or ``-> bool`` for the
goals leg); a backtest replays it over labelled historical games and reports the
only things that matter — how often it won, and whether it made money.

Pure and stdlib-only, so the logic is unit-tested offline. The historical data
(results, and where available the market prices) is pulled on the mini, exactly
like the live Scout, and fed in as ``HistResult`` records.

Two honest limits are baked into the report:
* Without a market price for a pick we cannot compute P&L, only a strike rate —
  so the report counts priced vs unpriced bets separately and never pretends an
  unpriced bet made or lost money.
* A strike rate is only an edge relative to the price. ``breakeven_strike`` (the
  win rate the average price needs just to break even) sits next to the actual
  strike rate so the two are always read together.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from .shortlist import Fixture, TeamForm

_FINISHED = {"FT", "AET", "PEN"}

HOME, AWAY, DRAW = "HOME", "AWAY", "DRAW"


@dataclass
class HistResult:
    """One finished game: the inputs a rule sees, plus what actually happened.

    ``back_prices`` maps a side (HOME/AWAY/DRAW) to the price you could have
    backed it at, when known. Leave it empty if prices aren't available — the
    backtest then reports strike rate only for those picks.
    """
    fixture: Fixture
    home_goals: int
    away_goals: int
    back_prices: Dict[str, float] = field(default_factory=dict)

    @property
    def outcome(self) -> str:
        if self.home_goals > self.away_goals:
            return HOME
        if self.away_goals > self.home_goals:
            return AWAY
        return DRAW

    @property
    def total_goals(self) -> int:
        return self.home_goals + self.away_goals


@dataclass
class BacktestReport:
    """What a replay found. P&L is in units of stake (1.0 stake per bet)."""
    n_considered: int = 0          # games the rule looked at
    n_bets: int = 0                # games it chose to bet
    n_priced: int = 0             # bets we could value (had a price)
    wins: int = 0                  # priced bets that won
    staked: float = 0.0            # total staked on priced bets
    pnl: float = 0.0               # net profit on priced bets, after commission
    _price_sum: float = 0.0        # for the average price

    @property
    def strike_rate(self) -> Optional[float]:
        """Fraction of priced bets that won (None if no priced bets)."""
        return (self.wins / self.n_priced) if self.n_priced else None

    @property
    def roi(self) -> Optional[float]:
        """Net return per unit staked (None if nothing staked)."""
        return (self.pnl / self.staked) if self.staked else None

    @property
    def avg_price(self) -> Optional[float]:
        return (self._price_sum / self.n_priced) if self.n_priced else None

    @property
    def breakeven_strike(self) -> Optional[float]:
        """Win rate the average price needs just to break even (1 / avg_price)."""
        ap = self.avg_price
        return (1.0 / ap) if ap else None

    @property
    def edge(self) -> Optional[float]:
        """Strike rate minus break-even — positive means a real edge at these prices."""
        sr, be = self.strike_rate, self.breakeven_strike
        return (sr - be) if (sr is not None and be is not None) else None

    def summary(self) -> str:
        if not self.n_bets:
            return f"No bets ({self.n_considered} games considered)."
        bits = [f"{self.n_bets} bets from {self.n_considered} games"]
        if self.n_priced:
            sr = self.strike_rate * 100
            be = self.breakeven_strike * 100
            bits.append(f"strike {sr:.1f}% vs break-even {be:.1f}% "
                        f"(avg price {self.avg_price:.2f})")
            bits.append(f"P&L {self.pnl:+.2f}u  ROI {self.roi * 100:+.1f}%")
            if self.n_priced != self.n_bets:
                bits.append(f"[{self.n_bets - self.n_priced} unpriced, excluded from P&L]")
        else:
            bits.append("no prices — strike rate unavailable")
        return " | ".join(bits)


def _settle_back(report: BacktestReport, won: bool, price: float,
                 stake: float, commission: float) -> None:
    """Book one priced BACK bet into the report."""
    report.n_priced += 1
    report.staked += stake
    report._price_sum += price
    if won:
        report.wins += 1
        report.pnl += (price - 1.0) * stake * (1.0 - commission)
    else:
        report.pnl -= stake


def backtest_match_odds(games: List[HistResult],
                        pick: Callable[[Fixture], Optional[str]],
                        *, stake: float = 1.0, commission: float = 0.0,
                        assumed_price: Optional[float] = None) -> BacktestReport:
    """Replay a Match-Odds BACK rule. ``pick`` returns the side to back, or None.

    Price for a pick comes from the game's ``back_prices``; failing that from
    ``assumed_price`` (a flat what-if). A pick with neither is counted as a bet
    but left out of P&L (it lands in n_bets, not n_priced).
    """
    report = BacktestReport()
    for g in games:
        report.n_considered += 1
        side = pick(g.fixture)
        if side is None:
            continue
        report.n_bets += 1
        price = g.back_prices.get(side, assumed_price)
        if price is None:
            continue                                   # unpriced — no P&L
        _settle_back(report, won=(g.outcome == side),
                     price=price, stake=stake, commission=commission)
    return report


def backtest_over05(games: List[HistResult],
                    include: Callable[[Fixture], bool],
                    *, price: float = 1.34, stake: float = 1.0,
                    commission: float = 0.0) -> BacktestReport:
    """Replay the O0.5 BACK rule: bet when ``include`` is true, win on any goal.

    The trigger ``price`` is flat (that's what the market pays near the trigger),
    so every bet is priced — this leg always has full P&L.
    """
    report = BacktestReport()
    for g in games:
        report.n_considered += 1
        if not include(g.fixture):
            continue
        report.n_bets += 1
        _settle_back(report, won=(g.total_goals >= 1),
                     price=price, stake=stake, commission=commission)
    return report


# --- History reconstruction (turn a season's raw fixtures into HistResults) ---

def build_history(raw_fixtures: List[dict], *, recent: int = 5) -> List[HistResult]:
    """Rebuild each team's pre-match form + recent goals from a season's fixtures.

    Takes raw API-Football fixtures (a league-season fetch), keeps finished games,
    replays them oldest-first, and for each one snapshots what each side's form
    looked like *going in* (their previous ``recent`` results, most-recent-first)
    before booking that game's actual result. That snapshot is exactly what a
    live selection rule would have seen, so a replay is honest — no hindsight
    leaks into the inputs. Pure: no network, fully offline-testable.
    """
    finished = []
    for fx in raw_fixtures:
        status = ((fx.get("fixture", {}).get("status", {}) or {}).get("short") or "")
        g = fx.get("goals", {}) or {}
        if status in _FINISHED and g.get("home") is not None and g.get("away") is not None:
            finished.append(fx)
    finished.sort(key=lambda fx: fx.get("fixture", {}).get("date", "") or "")

    form: Dict[int, List[str]] = defaultdict(list)       # team id -> results, newest first
    goals: Dict[int, List[int]] = defaultdict(list)      # team id -> totals, newest first
    out: List[HistResult] = []
    for fx in finished:
        teams = fx.get("teams", {})
        home, away = teams.get("home", {}), teams.get("away", {})
        hid, aid = home.get("id"), away.get("id")
        hg, ag = int(fx["goals"]["home"]), int(fx["goals"]["away"])
        league = fx.get("league", {})

        def side(tid, name):
            return TeamForm(name=name or "?", form="".join(form[tid][:recent]),
                            recent_goals=list(goals[tid][:recent]))

        fixture = Fixture(
            league_name=league.get("name", "?"), country=league.get("country", "?"),
            competition_type="league",
            home=side(hid, home.get("name")), away=side(aid, away.get("name")),
            kickoff=(fx.get("fixture", {}).get("date", "") or "")[11:16],
            fixture_id=fx.get("fixture", {}).get("id"),
        )
        out.append(HistResult(fixture=fixture, home_goals=hg, away_goals=ag))

        # Book this result into the running history for the NEXT time these teams play.
        hr, ar = ("W", "L") if hg > ag else ("L", "W") if hg < ag else ("D", "D")
        form[hid].insert(0, hr)
        form[aid].insert(0, ar)
        goals[hid].insert(0, hg + ag)
        goals[aid].insert(0, hg + ag)
    return out


# --- Example rules (the hypotheses we actually want to test) -----------------

def recent_form_points(form: str) -> int:
    """Points from a form string (W=3, D=1, L=0); other chars ignored."""
    return sum({"W": 3, "D": 1, "L": 0}.get(ch.upper(), 0) for ch in (form or ""))


def back_in_form_side(min_gap: int = 4) -> Callable[[Fixture], Optional[str]]:
    """Back whichever side is in markedly better recent form (by >= min_gap pts).

    The baseline for the "fade the collapsing favourite" idea Twente v Feyenoord
    suggested. It is form-only and price-blind, so a priced backtest tells us
    whether in-form sides win often enough to pay at their market prices — i.e.
    whether the market under-rates form. A no-call when the forms are close.
    """
    def pick(fx: Fixture) -> Optional[str]:
        hp = recent_form_points(fx.home.form)
        ap = recent_form_points(fx.away.form)
        if hp - ap >= min_gap:
            return HOME
        if ap - hp >= min_gap:
            return AWAY
        return None
    return pick
