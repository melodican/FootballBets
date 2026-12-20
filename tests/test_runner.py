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


# --- Over-0.5 widened net (favourite-independent high-volume play) ------------

def _o5_fixture(home_name, away_name, country, hg, ag, *,
                competition_type="league", league_size=16):
    """A domestic-league fixture carrying each side's recent goal totals."""
    return shortlist.Fixture(
        league_name=f"{country} League", country=country,
        competition_type=competition_type, fixture_id=9000, league_size=league_size,
        home=shortlist.TeamForm(home_name, rank=8, played=15, goals_for=20,
                                goals_against=18, form="WDLWD", recent_goals=hg),
        away=shortlist.TeamForm(away_name, rank=9, played=15, goals_for=19,
                                goals_against=19, form="DLWDW", recent_goals=ag),
    )


def test_over05_feed_includes_high_rate_goalless_free_game():
    # No 0-0 in either last 5, pooled rate well above the 1.34 break-even (~75%).
    fx = _o5_fixture("Sunderland", "Crystal Palace", "England",
                     [3, 1, 2, 4, 1], [2, 2, 1, 3, 1])
    feed = runner.over05_feed([fx])
    assert [e.tip.event_name for e in feed.entries] == ["Sunderland v Crystal Palace"]
    e = feed.entries[0]
    assert e.tip.market_type == "OVER_UNDER_05" and e.tip.bet_type == "BACK"
    assert e.score == 100.0                      # every recent game had a goal


def test_over05_feed_skips_recent_goalless():
    # A single 0-0 in the last 5 (a 0 total) bars the game outright.
    fx = _o5_fixture("Team A", "Team B", "England",
                     [0, 1, 2, 1, 3], [2, 2, 1, 3, 1])
    feed = runner.over05_feed([fx])
    assert feed.entries == []
    assert any("recent 0-0" in reason for _, reason in feed.skipped)


def test_over05_feed_skips_sub_breakeven_rate():
    # Last 5 each are goal-rich (no 0-0 gate trip), but 0-0s earlier in the
    # 10-game sample drag the pooled rate below the 1.34 break-even (~75%).
    fx = _o5_fixture("Team C", "Team D", "England",
                     [1, 1, 1, 1, 1, 0, 0, 0, 0, 0],
                     [1, 1, 1, 1, 1, 0, 0, 0, 0, 0])
    feed = runner.over05_feed([fx])
    assert feed.entries == []                     # pooled 10/20 = 50% < 75%
    assert any("sub-break-even" in reason for _, reason in feed.skipped)


def test_over05_feed_fails_closed_without_recent_history():
    # The data layer couldn't populate recent_goals — never guess, just skip.
    fx = _o5_fixture("Team E", "Team F", "England", [], [])
    feed = runner.over05_feed([fx])
    assert feed.entries == []


def test_over05_feed_skips_unders_lean_league():
    # Japan is UNDERS-biased — the O0.5 overs play is explicitly not for it.
    fx = _o5_fixture("Kashima", "Sanfrecce", "Japan",
                     [3, 2, 4, 1, 2], [2, 3, 1, 2, 4])
    feed = runner.over05_feed([fx])
    assert feed.entries == []
    assert any("unders" in reason.lower() for _, reason in feed.skipped)


def test_over05_feed_skips_cups_and_internationals_silently():
    cup = _o5_fixture("Juve", "Verona", "Italy", [3, 2, 1, 2, 3], [2, 1, 2, 3, 1],
                      competition_type="cup")
    feed = runner.over05_feed([cup])
    assert feed.entries == []
    assert feed.skipped == []                    # off-method: silent, not noisy


def test_recent_total_goals_decided_only_newest_first():
    raw = [
        {"fixture": {"date": "2026-01-10T15:00:00+00:00",
                     "status": {"short": "FT"}}, "goals": {"home": 2, "away": 1}},
        {"fixture": {"date": "2026-01-17T15:00:00+00:00",
                     "status": {"short": "FT"}}, "goals": {"home": 0, "away": 0}},
        {"fixture": {"date": "2026-01-24T15:00:00+00:00",
                     "status": {"short": "NS"}}, "goals": {"home": None, "away": None}},
    ]
    assert apifootball.recent_total_goals(raw) == [0, 3]   # newest first; NS dropped


def test_over05_feed_skips_game_that_already_has_a_goal():
    # A goal is already in: the Over 0.5 market is settled, so never feed it —
    # even though its recent-goals history would otherwise qualify.
    fx = _o5_fixture("Team G", "Team H", "England", [2, 1, 3, 1, 2], [1, 2, 1, 3, 2])
    fx.goals_so_far = 1
    feed = runner.over05_feed([fx])
    assert feed.entries == []
    assert any("already has a goal" in reason for _, reason in feed.skipped)


def test_over05_feed_keeps_live_goalless_game():
    # Live but still 0-0 (goals_so_far == 0) is a prime 55'-rule candidate — keep it.
    fx = _o5_fixture("Team I", "Team J", "England", [2, 1, 3, 1, 2], [1, 2, 1, 3, 2])
    fx.goals_so_far = 0
    feed = runner.over05_feed([fx])
    assert [e.tip.event_name for e in feed.entries] == ["Team I v Team J"]


def test_goals_so_far_none_before_kickoff_total_when_live():
    not_started = {"fixture": {"status": {"short": "NS"}}, "goals": {"home": None, "away": None}}
    live_0_0 = {"fixture": {"status": {"short": "1H"}}, "goals": {"home": 0, "away": 0}}
    live_2_1 = {"fixture": {"status": {"short": "2H"}}, "goals": {"home": 2, "away": 1}}
    full_time = {"fixture": {"status": {"short": "FT"}}, "goals": {"home": 1, "away": 1}}
    assert apifootball._goals_so_far(not_started) is None
    assert apifootball._goals_so_far(live_0_0) == 0
    assert apifootball._goals_so_far(live_2_1) == 3
    assert apifootball._goals_so_far(full_time) == 2


# --- fade-the-fallen-giant (UNPROVEN opt-in play) ----------------------------

def _fade_fixture(home_name, away_name, country, home_form, away_form,
                  competition_type="league"):
    return shortlist.Fixture(
        league_name=f"{country} League", country=country,
        competition_type=competition_type, fixture_id=7700, league_size=18,
        home=shortlist.TeamForm(home_name, rank=3, played=16, goals_for=30,
                                goals_against=20, form=home_form),
        away=shortlist.TeamForm(away_name, rank=6, played=16, goals_for=28,
                                goals_against=22, form=away_form),
    )


def test_fade_feed_backs_in_form_away_against_struggling_home():
    # Away five points of form clear of home -> back the away side (Match Odds).
    fx = _fade_fixture("Feyenoord", "Twente", "Netherlands",
                       home_form="LLDLL", away_form="LWWDW")   # 1 vs 10 pts
    feed = runner.fade_feed([fx], gap=4)
    assert [e.tip.event_name for e in feed.entries] == ["Feyenoord v Twente"]
    e = feed.entries[0]
    assert e.tip.market_type == "MATCH_ODDS" and e.tip.selection_name == "Twente"
    assert e.tip.bet_type == "BACK"


def test_fade_feed_passes_when_form_gap_too_small():
    fx = _fade_fixture("A", "B", "England", home_form="WWDLW", away_form="WDWLD")
    feed = runner.fade_feed([fx], gap=4)
    assert feed.entries == []


def test_fade_feed_fails_closed_on_thin_form():
    fx = _fade_fixture("A", "B", "England", home_form="L", away_form="WW")
    feed = runner.fade_feed([fx], gap=4, min_games=3)
    assert feed.entries == []
    assert any("thin form" in reason for _, reason in feed.skipped)


def test_fade_feed_skips_cups_and_internationals():
    fx = _fade_fixture("A", "B", "Italy", home_form="LLLLL", away_form="WWWWW",
                       competition_type="cup")
    feed = runner.fade_feed([fx], gap=4)
    assert feed.entries == [] and feed.skipped == []     # off-method, silent
