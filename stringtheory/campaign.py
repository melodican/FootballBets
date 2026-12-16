"""The campaign ledger — your bankroll, your staking, and the trade log.

This is what turns "a few good bets" into a business. It holds one running
campaign and every settled bet, so the numbers are always the real ones.

STAKING — two phases, both purely mechanical:

1. BUILD phase (the roll is climbing to the harvest mark). Stake is a flat
   amount per £100 band: 10% of the roll rounded DOWN to the nearest £100.
     £300–399  ->  £30     £700–799  ->  £70
     £400–499  ->  £40     £1,000    ->  £100
   It steps UP as you cross each £100 mark on the way up, and steps DOWN if a
   drawdown drops you back under one — so the staked percentage never climbs
   above 10%, which is the rule we committed to. (At a band floor it's exactly
   10%; near the top of a band it drifts down toward 8%. Never over 10%.)

2. HARVEST phase (``harvest_floor`` set, e.g. £2,000). The working float is
   pinned at the floor. The stake is a flat 10% of the floor (£200 at £2,000).
   After a winning bet the profit above the floor is swept into ``ring_fenced``
   — banked, out of play, never staked again. After a losing bet you keep
   staking the same flat amount to climb back to the floor, then resume
   sweeping. That ratchets realised profit out of harm's way.

The HARD CAP stays at 10%: in the build phase it's 10% of the live roll; in the
harvest phase it's 10% of the floor (so holding the flat stake through a dip
below the floor is by design, not a breach). Its real job is to stop freelancing
above the system — and to still catch the 100%-of-roll all-in that actually blew
up the old account.

State persists to ``data/campaign.json`` (personal, git-ignored). Oracle updates
it after each settled bet so the stake tracks the roll.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, asdict, field
from typing import Optional

DEFAULT_PATH = "data/campaign.json"

DEFAULT_UNIT_PCT = 0.10      # 10% of the roll — Glen's working stake
HARD_CAP_PCT = 0.10          # never stake more than 10% on one bet (his rule to £1,000+)
EVENT_CAP_UNITS = 1.25       # per-game ceiling = 1.25x the band stake: base bet + a small (~quarter) reload
BAND_SIZE = 100.0            # build-phase stake steps in £100 bands


def banded_stake(balance: float, pct: float, band: float = BAND_SIZE) -> float:
    """Build-phase stake: ``pct`` of the balance rounded DOWN to the nearest band.

    £301 and £399 both stake 10% of £300 = £30; cross £400 and it's £40.
    """
    if balance < band:
        return round(max(balance, 0.0) * pct, 2)
    floor = math.floor(balance / band) * band
    return round(floor * pct, 2)


@dataclass
class Campaign:
    name: str = "Main"
    start_bankroll: float = 300.0
    bankroll: float = 300.0
    unit_pct: float = DEFAULT_UNIT_PCT
    hard_cap_pct: float = HARD_CAP_PCT
    ring_fenced: float = 0.0          # banked, out of play, never counted in staking
    harvest_floor: float = 0.0        # 0 = build phase; >0 = pin the float here and sweep profit
    event_cap_units: float = EVENT_CAP_UNITS  # per-game ceiling = this x the band stake
    trades: int = 0
    log: list = field(default_factory=list)   # one dict per settled bet

    # --- staking ---
    @property
    def harvesting(self) -> bool:
        return self.harvest_floor > 0

    @property
    def unit(self) -> float:
        """The working stake the system wants on the next bet."""
        if self.harvesting:
            return round(self.harvest_floor * self.unit_pct, 2)
        return banded_stake(self.bankroll, self.unit_pct)

    @property
    def band(self) -> float:
        """The £100 band floor the current roll sits in (build phase)."""
        if self.harvesting:
            return self.harvest_floor
        return math.floor(self.bankroll / BAND_SIZE) * BAND_SIZE if self.bankroll >= BAND_SIZE else 0.0

    @property
    def max_stake(self) -> float:
        base = self.harvest_floor if self.harvesting else self.bankroll
        return round(base * self.hard_cap_pct, 2)

    @property
    def max_event_stake(self) -> float:
        """Most that may be at risk on ONE game across every ticket combined.

        A multiple of the band stake, so a reload is allowed but must be a
        small top-up, not a second full unit: at 1.25x, a full-unit base bet
        leaves room for only a quarter-unit more.
        """
        return round(self.event_cap_units * self.unit, 2)

    @property
    def profit(self) -> float:
        """Total profit = current roll + everything banked, minus the start."""
        return round(self.bankroll + self.ring_fenced - self.start_bankroll, 2)

    def check_stake(self, stake: float, *, event: str = "",
                    event_exposure: float = 0.0) -> tuple[str, str]:
        """Classify a proposed stake against the system.

        🟢 at the band/working stake, 🟡 above it but under the 10% ceiling,
        🔴 over the ceiling (freelancing above the system).

        ``event_exposure`` is how much is ALREADY at risk on the same game (all
        open tickets summed). When given, the stake is also checked against the
        per-game ceiling — because same-game bets stack into one position, which
        the per-bet cap alone can't see. This is the Napoli guardrail: £30 on
        Over 2.5 + £30 on Lay-the-Draw is not two £30 bets, it's £60 on one game.
        """
        pct = stake / self.bankroll if self.bankroll else 1.0

        # Per-GAME ceiling: correlated same-game tickets stack into one position.
        # Reloading a game that looks destined is allowed — but the total is
        # capped and the add must taper DOWN, never match the base bet.
        total_on_event = round(event_exposure + stake, 2)
        if event_exposure > 0.005:
            where = event or "this game"
            if total_on_event > self.max_event_stake + 0.005:
                return ("🔴 BLOCK",
                        f"£{stake:.2f} would put £{total_on_event:.2f} on {where} — over your "
                        f"per-game ceiling of £{self.max_event_stake:.2f} "
                        f"({self.event_cap_units:g}x your £{self.unit:.2f} stake). You've already "
                        f"got £{event_exposure:.2f} on it; same-game bets stack into ONE position. "
                        f"This is the Napoli mistake. Reload smaller, or not at all.")
            if stake > event_exposure + 0.005:
                return ("🟡 CAUTION",
                        f"Reload of £{stake:.2f} is bigger than the £{event_exposure:.2f} already on "
                        f"{where}. Reloads taper DOWN, not up — add less than your base bet.")
            return ("🟢 OK",
                    f"Reload £{stake:.2f} on {where} → £{total_on_event:.2f} total: within your "
                    f"£{self.max_event_stake:.2f} per-game cap and smaller than the base. Disciplined.")

        # Per-BET ceiling.
        if stake > self.max_stake + 0.005:
            return ("🔴 BLOCK",
                    f"£{stake:.2f} is {pct:.0%} of your £{self.bankroll:.2f} roll — "
                    f"over your {self.hard_cap_pct:.0%} rule (£{self.max_stake:.2f}). "
                    f"That's freelancing above the system. Don't.")
        if stake > self.unit + 0.005:
            return ("🟡 CAUTION",
                    f"£{stake:.2f} is above your £{self.unit:.2f} band stake but under the "
                    f"£{self.max_stake:.2f} ceiling. Conscious choice only — the system says "
                    f"£{self.unit:.2f}.")
        return ("🟢 OK",
                f"£{stake:.2f} is {pct:.0%} of roll — your £{self.unit:.2f} band stake. "
                f"Disciplined.")

    # --- recording ---
    def record(self, pnl: float, *, event: str = "", market: str = "",
               bucket: str = "", odds: float = 0.0, stake: float = 0.0,
               result: str = "", date: str = "", note: str = "") -> dict:
        """Settle one bet: update the roll, harvest if due, append to the log."""
        self.bankroll = round(self.bankroll + pnl, 2)
        self.trades += 1

        banked = 0.0
        if self.harvesting and self.bankroll > self.harvest_floor:
            banked = round(self.bankroll - self.harvest_floor, 2)
            self.ring_fenced = round(self.ring_fenced + banked, 2)
            self.bankroll = self.harvest_floor

        entry = {
            "n": self.trades,
            "date": date,
            "event": event,
            "market": market,
            "bucket": bucket,           # e.g. "league:PL" or "U21-cup (off-method)"
            "odds": odds,
            "stake": stake,
            "result": result,          # "win" / "loss" / "void"
            "pnl": round(pnl, 2),
            "banked": banked,
            "roll_after": self.bankroll,
            "note": note,
        }
        self.log.append(entry)
        return entry

    # --- persistence ---
    def save(self, path: str = DEFAULT_PATH) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(asdict(self), fh, indent=2)

    @classmethod
    def load(cls, path: str = DEFAULT_PATH) -> Optional["Campaign"]:
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return cls(**json.load(fh))

    def describe(self) -> str:
        phase = f"HARVEST (float pinned at £{self.harvest_floor:.0f})" if self.harvesting else "BUILD"
        lines = [
            f"CAMPAIGN: {self.name}   [{phase}]",
            f"  Start:        £{self.start_bankroll:.2f}",
            f"  Bankroll:     £{self.bankroll:.2f}   ({self.profit:+.2f} total, {self.trades} bets)",
            f"  Band stake:   £{self.unit:.2f}   ({self.unit_pct:.0%} of £{self.band:.0f})",
            f"  Hard cap:     £{self.max_stake:.2f}   ({self.hard_cap_pct:.0%} — NEVER cross)",
            f"  Per-game cap: £{self.max_event_stake:.2f}   ({self.event_cap_units:g}x stake — reloads must taper)",
        ]
        non_method = round(sum(e["pnl"] for e in self.log
                               if "non-method" in e.get("bucket", "").lower()), 2)
        if non_method:
            lines.append(f"  Method P&L:   £{self.profit - non_method:+.2f}   "
                         f"(excl. £{non_method:+.2f} non-method leak)")
        if self.ring_fenced:
            lines.append(f"  Banked (safe): £{self.ring_fenced:.2f}")
        if self.log:
            last = self.log[-1]
            lines.append(f"  Last bet (#{last['n']}): {last['result']} {last['pnl']:+.2f}"
                         f"  {last['event']}")
        return "\n".join(lines)
