"""Tests for the football-data.org adapter — pure normaliser, no network."""
from stringtheory import footballdata as fd
from stringtheory import shortlist


# A realistic football-data.org v4 shape (trimmed to what we read).
STANDINGS_PL = [
    {"position": 1, "team": {"id": 65, "name": "Manchester City FC", "shortName": "Man City"},
     "playedGames": 16, "won": 13, "draw": 2, "lost": 1,
     "points": 41, "goalsFor": 42, "goalsAgainst": 14, "form": "W,W,W,W,D"},
    {"position": 20, "team": {"id": 356, "name": "Sheffield United FC", "shortName": "Sheffield Utd"},
     "playedGames": 16, "won": 1, "draw": 2, "lost": 13,
     "points": 5, "goalsFor": 12, "goalsAgainst": 38, "form": "L,L,L,D,L"},
]

MATCH_PL = {
    "id": 998877,
    "utcDate": "2026-12-16T20:00:00Z",
    "status": "TIMED",
    "area": {"name": "England"},
    "competition": {"id": 2021, "name": "Premier League", "code": "PL"},
    "homeTeam": {"id": 65, "name": "Manchester City FC", "shortName": "Man City"},
    "awayTeam": {"id": 356, "name": "Sheffield United FC", "shortName": "Sheffield Utd"},
}


def test_team_row_maps_rank_goals_and_form():
    tf = fd._team_from_row(STANDINGS_PL[0])
    assert tf.name == "Man City"
    assert tf.rank == 1
    assert tf.played == 16
    assert tf.goals_for == 42 and tf.goals_against == 14
    assert tf.form == "WWWWD"          # commas stripped
    assert tf.points == 41


def test_fixture_from_match_wires_both_sides_and_league_size():
    fx = fd._fixture_from_match(MATCH_PL, {"PL": STANDINGS_PL})
    assert fx.league_name == "Premier League"
    assert fx.country == "England"
    assert fx.competition_type == "league"
    assert fx.home.name == "Man City" and fx.home.rank == 1
    assert fx.away.name == "Sheffield Utd" and fx.away.rank == 20
    assert fx.away.form == "LLLDL"
    assert fx.league_size == len(STANDINGS_PL)
    assert fx.fixture_id == 998877


def test_kickoff_formats_to_hh_mm():
    # 20:00 UTC is 20:00 in London in December (GMT).
    assert fd._kickoff("2026-12-16T20:00:00Z") == "20:00"
    assert fd._kickoff("") == ""


def test_missing_table_row_degrades_to_name_only():
    fx = fd._fixture_from_match(MATCH_PL, {})      # no standings supplied
    assert fx.home.name == "Man City"
    assert fx.home.rank is None                    # no table -> no rank
    assert fx.league_size == 20                    # default when table empty


def test_normalised_fixture_scores_as_a_mismatch():
    # The whole point: a normalised fixture flows through the scorer and the
    # dominant side is picked as favourite.
    fixtures = fd.normalise([MATCH_PL], {"PL": STANDINGS_PL})
    items = shortlist.build_shortlist(fixtures)
    assert items, "expected the mismatch to produce a shortlist item"
    assert items[0].favourite == "Man City"
    assert items[0].score > 0
