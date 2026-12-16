"""Tests for the campaign ledger + staking ceiling."""

import os
import tempfile

from stringtheory.campaign import Campaign


def test_unit_and_cap_scale_with_bankroll():
    c = Campaign(start_bankroll=300, bankroll=300, unit_pct=0.01, hard_cap_pct=0.05)
    assert c.unit == 3.0
    assert c.max_stake == 15.0
    c.record(100)                      # roll grows → unit grows
    assert c.bankroll == 400
    assert c.unit == 4.0
    assert c.max_stake == 20.0


def test_check_stake_blocks_over_the_ceiling():
    c = Campaign(bankroll=300, unit_pct=0.01, hard_cap_pct=0.05)
    level, _ = c.check_stake(82.34)    # the all-in Liverpool/Bayern size
    assert level.startswith("🔴")
    level, _ = c.check_stake(3.0)      # on-unit
    assert level.startswith("🟢")
    level, _ = c.check_stake(10.0)     # above unit, under cap
    assert level.startswith("🟡")


def test_round_trip_save_load():
    c = Campaign(name="Test", start_bankroll=300, bankroll=342.5, trades=4)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "campaign.json")
        c.save(p)
        back = Campaign.load(p)
    assert back is not None
    assert back.bankroll == 342.5
    assert back.trades == 4
    assert back.name == "Test"


def test_load_missing_returns_none():
    assert Campaign.load("/no/such/campaign.json") is None


def test_profit_tracks_from_start():
    c = Campaign(start_bankroll=300, bankroll=300)
    c.record(-302 + 302)               # net flat
    assert c.profit == 0.0
    c.record(45)
    assert c.profit == 45.0
