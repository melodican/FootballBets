"""In-play dominance detector — the "tap on the shoulder" engine.

The morning shortlist (``shortlist.py``) tells you *which* games to watch. This
module watches those games *live* and fires an alert at the moment the setup the
book wants actually appears on the pitch — the favourite battering the whipping
boys, exactly like Swansea U21 pinning Gillingham in (81% possession, 16 attacks
to 2) before the goal that covered the -1.5.

It encodes the **S (Stats)** step of S.T.R.I.N.G as a transparent trigger. It
never places a bet — it points your eyes at the right game at the right minute
and reminds you of the two rules you break when excited: check value, set your
exit.

Pure and offline-testable: give it a ``LiveStats`` snapshot, get back a read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class LiveStats:
    """A snapshot of in-play stats (as Bet365/API-Football report them)."""
    minute: int
    home_goals: int = 0
    away_goals: int = 0
    home_attacks: int = 0
    away_attacks: int = 0
    home_dangerous: int = 0
    away_dangerous: int = 0
    home_possession: int = 0          # percent (0-100)
    away_possession: int = 0
    home_shots_on: int = 0
    away_shots_on: int = 0

    def for_favourite(self, fav_is_home: bool) -> "FavView":
        """Project the stats from the favourite's point of view."""
        if fav_is_home:
            return FavView(
                fav_goals=self.home_goals, dog_goals=self.away_goals,
                fav_attacks=self.home_attacks, dog_attacks=self.away_attacks,
                fav_dangerous=self.home_dangerous, dog_dangerous=self.away_dangerous,
                fav_possession=self.home_possession or (100 - self.away_possession
                                                        if self.away_possession else 0),
                fav_shots_on=self.home_shots_on, dog_shots_on=self.away_shots_on,
            )
        return FavView(
            fav_goals=self.away_goals, dog_goals=self.home_goals,
            fav_attacks=self.away_attacks, dog_attacks=self.home_attacks,
            fav_dangerous=self.away_dangerous, dog_dangerous=self.home_dangerous,
            fav_possession=self.away_possession or (100 - self.home_possession
                                                    if self.home_possession else 0),
            fav_shots_on=self.away_shots_on, dog_shots_on=self.home_shots_on,
        )


@dataclass
class FavView:
    fav_goals: int
    dog_goals: int
    fav_attacks: int
    dog_attacks: int
    fav_dangerous: int
    dog_dangerous: int
    fav_possession: int
    fav_shots_on: int
    dog_shots_on: int

    @property
    def goal_diff(self) -> int:
        return self.fav_goals - self.dog_goals


# --- states ------------------------------------------------------------------
BATTERING = "BATTERING"      # dominating, goal not yet in / lead not yet 2 — the entry window
COVERED = "COVERED"          # already leads by 2+ (covers -1.5) — green-up window
STALLED = "STALLED"          # dominating but late and no breakthrough — window closing
UPSET = "UPSET"              # favourite is BEHIND — setup broken / warning
BUILDING = "BUILDING"        # pressure rising but not yet decisive
QUIET = "QUIET"             # nothing doing — no alert

# How hard is the favourite pressing? (0-100, transparent components.)
def dominance(fv: FavView) -> float:
    def ratio_score(fav: int, dog: int, at: float = 3.0) -> float:
        # 1.0 when the favourite has `at`x the opponent's count.
        if fav + dog == 0:
            return 0.0
        r = fav / max(1, dog)
        return max(0.0, min(1.0, (r - 1.0) / (at - 1.0)))

    poss = max(0.0, min(1.0, (fv.fav_possession - 50) / 20.0)) if fv.fav_possession else 0.0
    attacks = ratio_score(fv.fav_attacks, fv.dog_attacks)
    danger = ratio_score(fv.fav_dangerous, fv.dog_dangerous)
    shots = max(0.0, min(1.0, (fv.fav_shots_on - fv.dog_shots_on) / 4.0))

    # If no attack/possession feed yet, don't fabricate pressure.
    if fv.fav_attacks + fv.dog_attacks == 0 and not fv.fav_possession:
        return 0.0
    return round(100 * (0.30 * poss + 0.30 * attacks + 0.25 * danger + 0.15 * shots), 1)


@dataclass
class LiveRead:
    state: str
    dominance: float
    minute: int
    score: str                       # "home-away" from favourite POV label
    should_alert: bool
    headline: str
    nudge: str
    favourite: str = ""
    match: str = ""

    @property
    def telegram(self) -> str:
        emoji = {
            BATTERING: "🔥", COVERED: "🟢", STALLED: "⏳",
            UPSET: "⚠️", BUILDING: "👀", QUIET: "·",
        }.get(self.state, "•")
        head = f"{emoji} *{self.headline}*"
        where = f"\n{self.match}" if self.match else ""
        return f"{head}{where}\n{self.nudge}"


def assess_live(favourite: str, underdog: str, fav_is_home: bool,
                stats: LiveStats, cover_margin: int = 2) -> LiveRead:
    """Classify a live favourite-vs-underdog snapshot into an actionable read.

    ``cover_margin`` is the lead that settles your main handicap line (2 goals
    for a -1.5). Below it, a battering is an *entry* window; at/above it, it's a
    *green-up* window.
    """
    fv = stats.for_favourite(fav_is_home)
    dom = dominance(fv)
    minute = stats.minute
    gd = fv.goal_diff
    fav_score = f"{fv.fav_goals}-{fv.dog_goals}"
    match = f"{favourite} v {underdog}" if fav_is_home else f"{underdog} v {favourite}"

    strong = dom >= 70
    pressing = dom >= 55

    # Favourite behind — the setup is broken; warn, don't tempt.
    if gd < 0:
        return LiveRead(
            UPSET, dom, minute, fav_score, should_alert=True,
            headline=f"{favourite} BEHIND {fav_score} — setup broken",
            nudge=("If you're holding a back on them, this is your pre-set-exit "
                   "territory — don't let a let-ride ride to zero. Red up / reassess."),
            favourite=favourite, match=match,
        )

    # Already covering the handicap — bank it.
    if gd >= cover_margin:
        return LiveRead(
            COVERED, dom, minute, fav_score, should_alert=True,
            headline=f"{favourite} {fav_score} — covers your line",
            nudge=("GREEN-UP WINDOW. Lay back to lock profit either way "
                   "(`hedge --mode green`). Don't hand it back to variance."),
            favourite=favourite, match=match,
        )

    # Dominating, not yet decisive — the money moment.
    if strong and gd < cover_margin:
        if minute >= 70 and gd <= 0:
            return LiveRead(
                STALLED, dom, minute, fav_score, should_alert=True,
                headline=f"{favourite} dominating {fav_score} but {minute}' — window closing",
                nudge=("All pressure, no breakthrough, and time's short. The book "
                       "says don't force a fading edge — smaller, or let it go."),
                favourite=favourite, match=match,
            )
        return LiveRead(
            BATTERING, dom, minute, fav_score, should_alert=True,
            headline=f"{favourite} battering {underdog} — {fav_score}, {minute}', dom {dom:.0f}",
            nudge=("Your watch-game is live and the favourite's on top. Value-check "
                   "the handicap/goals line (`value`) and SET YOUR EXIT before you enter."),
            favourite=favourite, match=match,
        )

    if pressing:
        return LiveRead(
            BUILDING, dom, minute, fav_score, should_alert=False,
            headline=f"{favourite} building pressure — {fav_score}, {minute}'",
            nudge="Pressure rising, not decisive yet. Keep it open; revisit shortly.",
            favourite=favourite, match=match,
        )

    return LiveRead(
        QUIET, dom, minute, fav_score, should_alert=False,
        headline=f"{match} — quiet ({fav_score}, {minute}')",
        nudge="Nothing to do. No pressure signal.",
        favourite=favourite, match=match,
    )
