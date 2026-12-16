"""The campaign ledger — your bankroll, your unit, and the staking ceiling.

This is what turns "a few good bets" into a business. It holds one running
campaign: a starting bankroll, the current bankroll, the unit (a % of the
current roll, the Golden Equation way), and a HARD CAP no single bet may cross —
the guardrail that would have stopped the all-in Liverpool and Bayern bets before
they were ever placed.

State persists to ``data/campaign.json`` (personal, git-ignored). Oracle updates
it after each settled bet so the unit scales with the roll.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from typing import Optional

DEFAULT_PATH = "data/campaign.json"

DEFAULT_UNIT_PCT = 0.01      # 1% of bankroll — the Golden Equation unit
HARD_CAP_PCT = 0.05          # never stake more than 5% on one bet, ever


@dataclass
class Campaign:
    name: str = "Main"
    start_bankroll: float = 300.0
    bankroll: float = 300.0
    unit_pct: float = DEFAULT_UNIT_PCT
    hard_cap_pct: float = HARD_CAP_PCT
    ring_fenced: float = 0.0          # banked, out of play, never counted in staking
    trades: int = 0

    @property
    def unit(self) -> float:
        return round(self.bankroll * self.unit_pct, 2)

    @property
    def max_stake(self) -> float:
        return round(self.bankroll * self.hard_cap_pct, 2)

    @property
    def profit(self) -> float:
        return round(self.bankroll - self.start_bankroll, 2)

    def check_stake(self, stake: float) -> tuple[str, str]:
        """Classify a proposed stake against the campaign rules.

        Returns (level, message): 🟢 at/under unit-ish, 🟡 above unit but under the
        cap, 🔴 over the hard cap (the bet the business rules forbid).
        """
        pct = stake / self.bankroll if self.bankroll else 1.0
        if stake > self.max_stake:
            return ("🔴 BLOCK",
                    f"£{stake:.2f} is {pct:.0%} of your £{self.bankroll:.2f} roll — "
                    f"over the {self.hard_cap_pct:.0%} ceiling (£{self.max_stake:.2f}). "
                    f"This is the all-in mistake. Don't.")
        if stake > self.unit * 1.5:
            return ("🟡 CAUTION",
                    f"£{stake:.2f} is {pct:.0%} of roll — above your £{self.unit:.2f} unit "
                    f"but under the £{self.max_stake:.2f} ceiling. Conscious choice only.")
        return ("🟢 OK",
                f"£{stake:.2f} is {pct:.0%} of roll — at/near your £{self.unit:.2f} unit. "
                f"Disciplined.")

    def record(self, pnl: float) -> None:
        self.bankroll = round(self.bankroll + pnl, 2)
        self.trades += 1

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
        lines = [
            f"CAMPAIGN: {self.name}",
            f"  Start:     £{self.start_bankroll:.2f}",
            f"  Bankroll:  £{self.bankroll:.2f}   ({self.profit:+.2f}, {self.trades} trades)",
            f"  Unit:      £{self.unit:.2f}   ({self.unit_pct:.0%} of roll)",
            f"  Hard cap:  £{self.max_stake:.2f}   ({self.hard_cap_pct:.0%} — NEVER cross)",
        ]
        if self.ring_fenced:
            lines.append(f"  Ring-fenced (banked, safe): £{self.ring_fenced:.2f}")
        return "\n".join(lines)
