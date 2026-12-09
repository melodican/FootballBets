"""Tests for the in-play dominance detector."""

from stringtheory import inplay
from stringtheory.inplay import LiveStats


def _swansea_like(minute=20, hg=0, ag=0):
    # Home side battering: 81% poss, 16-2 attacks, 13-2 dangerous (the Swansea read).
    return LiveStats(minute=minute, home_goals=hg, away_goals=ag,
                     home_attacks=16, away_attacks=2,
                     home_dangerous=13, away_dangerous=2,
                     home_possession=81, away_possession=19,
                     home_shots_on=4, away_shots_on=0)


def test_battering_fires_the_entry_alert():
    read = inplay.assess_live("Swansea", "Gillingham", True, _swansea_like())
    assert read.state == inplay.BATTERING
    assert read.should_alert
    assert read.dominance >= 80
    assert "SET YOUR EXIT" in read.nudge.upper()


def test_favourite_can_be_the_away_side():
    # Mirror the stats onto the away team; away is the favourite.
    stats = LiveStats(minute=20, home_attacks=2, away_attacks=16,
                      home_dangerous=2, away_dangerous=13,
                      home_possession=19, away_possession=81,
                      home_shots_on=0, away_shots_on=4)
    read = inplay.assess_live("Swansea", "Gillingham", False, stats)
    assert read.state == inplay.BATTERING
    assert read.dominance >= 80


def test_covered_triggers_green_up_window():
    stats = _swansea_like(minute=35, hg=2, ag=0)      # leads by 2 → covers -1.5
    read = inplay.assess_live("Swansea", "Gillingham", True, stats)
    assert read.state == inplay.COVERED
    assert read.should_alert
    assert "GREEN-UP" in read.nudge.upper()


def test_favourite_behind_is_an_upset_warning():
    stats = _swansea_like(minute=60, hg=0, ag=1)
    read = inplay.assess_live("Swansea", "Gillingham", True, stats)
    assert read.state == inplay.UPSET
    assert read.should_alert
    assert "exit" in read.nudge.lower()


def test_late_and_still_level_is_stalled():
    stats = _swansea_like(minute=78, hg=0, ag=0)
    read = inplay.assess_live("Swansea", "Gillingham", True, stats)
    assert read.state == inplay.STALLED
    assert "window closing" in read.headline.lower()


def test_even_game_is_quiet_no_alert():
    stats = LiveStats(minute=25, home_attacks=6, away_attacks=5,
                      home_dangerous=3, away_dangerous=3,
                      home_possession=52, away_possession=48)
    read = inplay.assess_live("A", "B", True, stats)
    assert read.state == inplay.QUIET
    assert not read.should_alert


def test_no_feed_yet_does_not_fabricate_pressure():
    stats = LiveStats(minute=3, home_goals=0, away_goals=0)   # nothing reported
    read = inplay.assess_live("A", "B", True, stats)
    assert read.dominance == 0.0
    assert not read.should_alert


def test_telegram_message_has_emoji_and_match():
    read = inplay.assess_live("Swansea", "Gillingham", True, _swansea_like())
    msg = read.telegram
    assert "Swansea" in msg and "Gillingham" in msg
    assert "🔥" in msg
