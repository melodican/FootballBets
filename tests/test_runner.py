"""Tests for the notification engine (runner) + the API-Football live normaliser."""

from stringtheory import apifootball, runner, shortlist
from stringtheory.inplay import BATTERING, COVERED, LiveStats


FIXTURES = [
    shortlist.Fixture(
        league_name="Allsvenskan", country="Sweden", competition_type="league",
        fixture_id=1001, league_size=16,
        home=shortlist.TeamForm("Malmo", rank=2, played=15, goals_for=33,
                                goals_against=12, form="WWWDW"),
        away=shortlist.TeamForm("Halmstad", rank=15, played=15, goals_for=12,
                                goals_against=34, form="LLDLL"),
    ),
    shortlist.Fixture(
        league_name="World Cup", country="World", competition_type="international",
        fixture_id=2002, league_size=32,
        home=shortlist.TeamForm("France", rank=1, played=3, goals_for=7, goals_against=2),
        away=shortlist.TeamForm("Sweden", rank=3, played=3, goals_for=3, goals_against=5),
    ),
    shortlist.Fixture(
        league_name="Coppa Italia", country="Italy", competition_type="cup",
        fixture_id=3003, league_size=20,
        home=shortlist.TeamForm("Juventus", rank=4, played=16, goals_for=28, goals_against=16),
        away=shortlist.TeamForm("Verona", rank=17, played=16, goals_for=14, goals_against=29),
    ),
]


def test_watch_targets_are_on_method_only():
    targets = runner.watch_targets(FIXTURES, min_score=0.0)
    ids = {t.fixture_id for t in targets}
    assert 1001 in ids               # Sweden league, clear favourite
    assert 2002 not in ids           # international — gated out
    assert 3003 not in ids           # cup — gated out


def test_watch_target_identifies_the_favourite_side():
    t = next(t for t in runner.watch_targets(FIXTURES, min_score=0.0) if t.fixture_id == 1001)
    assert t.favourite == "Malmo"
    assert t.fav_is_home is True
    assert t.underdog == "Halmstad"


def test_watch_pass_fires_battering_and_dedupes():
    targets = runner.watch_targets(FIXTURES, min_score=0.0)
    battering = LiveStats(minute=20, home_attacks=16, away_attacks=2,
                          home_dangerous=13, away_dangerous=2,
                          home_possession=81, away_possession=19,
                          home_shots_on=4, away_shots_on=0)

    def fetch(target):
        return battering if target.fixture_id == 1001 else None

    state = runner.WatchState()
    first = runner.watch_pass(targets, fetch, state=state)
    assert any(r.state == BATTERING for r in first.reads)
    assert first.messages                       # something to push

    # Same snapshot next pass → no repeat alert.
    second = runner.watch_pass(targets, fetch, state=state)
    assert second.messages == []


def test_watch_pass_new_state_fires_again():
    targets = runner.watch_targets(FIXTURES, min_score=0.0)
    state = runner.WatchState()

    battering = LiveStats(minute=20, home_attacks=16, away_attacks=2,
                          home_dangerous=13, away_dangerous=2,
                          home_possession=81, away_possession=19)
    runner.watch_pass(targets, lambda t: battering if t.fixture_id == 1001 else None, state=state)

    covered = LiveStats(minute=40, home_goals=2, away_goals=0,
                        home_attacks=18, away_attacks=3,
                        home_dangerous=12, away_dangerous=2,
                        home_possession=78, away_possession=22)
    result = runner.watch_pass(targets, lambda t: covered if t.fixture_id == 1001 else None,
                               state=state)
    assert any(r.state == COVERED for r in result.reads)


def test_fetch_errors_do_not_crash_the_pass():
    targets = runner.watch_targets(FIXTURES, min_score=0.0)

    def boom(target):
        raise RuntimeError("API down")

    result = runner.watch_pass(targets, boom)
    assert result.reads == []        # swallowed, loop survives


# --- API-Football live normaliser --------------------------------------------

def test_live_stats_from_raw_parses_api_football_shape():
    fixture_obj = {
        "fixture": {"id": 1001, "status": {"elapsed": 16}},
        "teams": {"home": {"id": 50}, "away": {"id": 51}},
        "goals": {"home": 0, "away": 1},
    }
    stats_raw = [
        {"team": {"id": 50}, "statistics": [
            {"type": "Ball Possession", "value": "81%"},
            {"type": "Attacks", "value": 16},
            {"type": "Dangerous Attacks", "value": 13},
            {"type": "Shots on Goal", "value": 4},
        ]},
        {"team": {"id": 51}, "statistics": [
            {"type": "Ball Possession", "value": "19%"},
            {"type": "Attacks", "value": 2},
            {"type": "Dangerous Attacks", "value": 2},
            {"type": "Shots on Goal", "value": None},
        ]},
    ]
    s = apifootball.live_stats_from_raw(fixture_obj, stats_raw)
    assert s.minute == 16
    assert s.home_possession == 81 and s.away_possession == 19
    assert s.home_attacks == 16 and s.away_attacks == 2
    assert s.home_dangerous == 13 and s.away_dangerous == 2
    assert s.home_shots_on == 4 and s.away_shots_on == 0   # None → 0
    assert s.away_goals == 1
