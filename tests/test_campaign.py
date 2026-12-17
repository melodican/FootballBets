"""Tests for the campaign ledger + staking ceiling."""

import os
import tempfile

from stringtheory.campaign import Campaign, banded_stake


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


def test_banded_stake_steps_per_100():
    assert banded_stake(301, 0.10) == 30.0     # anywhere in the £300s -> £30
    assert banded_stake(399, 0.10) == 30.0
    assert banded_stake(400, 0.10) == 40.0     # cross £400 -> £40
    assert banded_stake(450, 0.10) == 40.0     # stays £40 through the band
    assert banded_stake(1000, 0.10) == 100.0


def test_band_stake_steps_down_on_drawdown():
    c = Campaign(bankroll=450, unit_pct=0.10, hard_cap_pct=0.10)
    assert c.unit == 40.0
    c.record(-40)                      # 450 -> 410, still the £400s
    assert c.unit == 40.0
    c.record(-40)                      # 410 -> 370, back to the £300s
    assert c.unit == 30.0              # stake steps DOWN — % never climbs over 10%


def test_harvest_sweeps_profit_above_the_floor():
    c = Campaign(start_bankroll=2000, bankroll=2000, unit_pct=0.10,
                 hard_cap_pct=0.10, harvest_floor=2000)
    assert c.unit == 200.0             # flat 10% of the floor
    c.record(300, event="win", result="win")
    assert c.bankroll == 2000.0        # float pinned back to the floor
    assert c.ring_fenced == 300.0      # profit banked, out of play
    assert c.profit == 300.0


def test_harvest_holds_stake_and_ceiling_below_the_floor():
    c = Campaign(start_bankroll=2000, bankroll=2000, unit_pct=0.10,
                 hard_cap_pct=0.10, harvest_floor=2000)
    c.record(-200, result="loss")      # 2000 -> 1800, no sweep below the floor
    assert c.bankroll == 1800.0
    assert c.unit == 200.0             # keep staking £200 to climb back
    level, _ = c.check_stake(200)      # holding the flat stake is by design, not a breach
    assert level.startswith("🟢")


def test_event_cap_blocks_a_full_second_unit():
    # The Napoli mistake: £30 already on the game, another full £30 reload.
    c = Campaign(bankroll=300, unit_pct=0.10, hard_cap_pct=0.10)
    assert c.unit == 30.0
    assert c.max_event_stake == 37.5            # 1.25x the band stake
    level, msg = c.check_stake(30, event="Napoli", event_exposure=30)
    assert level.startswith("🔴")
    assert "per-game" in msg


def test_event_cap_allows_a_tapered_reload():
    c = Campaign(bankroll=300, unit_pct=0.10, hard_cap_pct=0.10)
    level, _ = c.check_stake(7, event="Napoli", event_exposure=30)    # £37 total, small top-up
    assert level.startswith("🟢")


def test_event_cap_warns_when_reload_not_smaller():
    c = Campaign(bankroll=300, unit_pct=0.10, hard_cap_pct=0.10)
    level, _ = c.check_stake(20, event="X", event_exposure=15)        # under cap, but add > base
    assert level.startswith("🟡")


def test_single_bet_is_unaffected_by_the_event_cap():
    c = Campaign(bankroll=300, unit_pct=0.10, hard_cap_pct=0.10)
    level, _ = c.check_stake(30, event="Napoli", event_exposure=0)    # first bet on the game
    assert level.startswith("🟢")


def test_event_cap_scales_with_the_band():
    c = Campaign(bankroll=283.41, unit_pct=0.10, hard_cap_pct=0.10)   # £200s band
    assert c.unit == 20.0
    assert c.max_event_stake == 25.0            # 1.25 x £20


def test_cli_record_captures_full_detail():
    import json
    from stringtheory.cli import main
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "campaign.json")
        main(["campaign", "start", "--bankroll", "300", "--path", p])
        main(["campaign", "record", "--pnl", "8.04", "--event", "A v B",
              "--market", "Over 0.5 Goals", "--bucket", "men's league",
              "--odds", "1.41", "--stake", "20", "--result", "win",
              "--date", "2026-12-17", "--note", "first clean one", "--path", p])
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    assert data["trades"] == 1
    e = data["log"][0]
    assert e["event"] == "A v B"
    assert e["market"] == "Over 0.5 Goals"
    assert e["odds"] == 1.41
    assert e["stake"] == 20
    assert e["result"] == "win"
    assert e["note"] == "first clean one"
    assert e["roll_after"] == 308.04


def test_record_appends_a_trade_to_the_log():
    c = Campaign(bankroll=300, unit_pct=0.10, hard_cap_pct=0.10)
    entry = c.record(19.80, event="Forest U21 v Real Sociedad U21",
                     market="Over 0.5 Goals", bucket="U21-cup", odds=1.66,
                     stake=30, result="win", date="2026-12-16")
    assert c.trades == 1
    assert len(c.log) == 1
    assert entry["n"] == 1
    assert entry["result"] == "win"
    assert entry["roll_after"] == 319.80
