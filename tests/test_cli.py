"""Tests for CLI helpers — esp. date resolution, which must never silently
fall through to demo fixtures in a live betting context."""

import datetime

from stringtheory import cli


def test_resolve_date_today():
    assert cli._resolve_date("today") == datetime.date.today().isoformat()


def test_resolve_date_none_defaults_to_today():
    assert cli._resolve_date(None) == datetime.date.today().isoformat()


def test_resolve_date_tomorrow():
    expected = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    assert cli._resolve_date("tomorrow") == expected


def test_resolve_date_yesterday():
    expected = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    assert cli._resolve_date("yesterday") == expected


def test_resolve_date_is_case_and_space_insensitive():
    assert cli._resolve_date("  Today ") == datetime.date.today().isoformat()


def test_resolve_date_passes_iso_through():
    assert cli._resolve_date("2026-12-18") == "2026-12-18"


def test_resolved_date_has_four_digit_year_for_season_slice():
    # apifootball derives the season from int(date[:4]); 'today' used to reach
    # it verbatim and raise ValueError('toda'), falling back to demo data.
    resolved = cli._resolve_date("today")
    assert int(resolved[:4]) >= 2024
