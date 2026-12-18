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


def test_cmd_scout_never_publishes_on_live_fetch_failure(monkeypatch):
    """A failed live fetch must leave the Sheet untouched — never publish demo
    fixtures to a live betting feed. Exit code is non-zero so the log flags it."""
    import types

    published = []

    def boom(*a, **k):
        raise RuntimeError("api down / no key")

    monkeypatch.setattr(cli, "_fetch_live", boom)
    monkeypatch.setattr(cli.gsheet, "publish_feed",
                        lambda *a, **k: published.append(a))

    args = types.SimpleNamespace(
        date="2026-12-18", source="apifootball", sheet_id="SHEET_ID",
        worksheet="", credentials="x", provider="STRING", goals_line="05",
        min_score=55, top=12, include_unders=False,
        markets="goals,match_odds", notify="none")

    rc = cli.cmd_scout(args)
    assert rc == 2
    assert published == []  # nothing written to the Sheet
