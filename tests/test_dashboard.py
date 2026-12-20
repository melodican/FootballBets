"""Tests for the self-contained HTML dashboard renderer (offline, pure)."""
from __future__ import annotations

from stringtheory import dashboard


def _row(**kw):
    base = {
        "date": "2026-12-20", "event": "A v B", "competition": "",
        "market": "Match Odds", "selection": "A", "location": "home",
        "entry_price": "2.0", "price_band": "1.8-2.2", "stake": "10",
        "hedged": "no", "result": "won", "actual_pnl": "10", "ride_pnl": "10",
        "ride_result": "won", "hedge_delta": "0", "position_id": "1.1:1",
    }
    base.update(kw)
    return base


def test_empty_renders_placeholder_page():
    html = dashboard.render_dashboard([])
    assert "No positions captured yet" in html
    assert "<html" in html and "</html>" in html


def test_render_has_headline_and_sections():
    rows = [
        _row(competition="Spain", result="won", actual_pnl="15", ride_pnl="15",
             stake="10", position_id="1.1:1"),
        _row(competition="Turkey", result="lost", actual_pnl="-10", ride_pnl="-10",
             stake="10", position_id="1.2:1", market="Over 0.5 Goals",
             location="", selection="Over 0.5 Goals"),
        _row(competition="Turkey", result="won", actual_pnl="4", ride_pnl="12",
             hedge_delta="-8", stake="10", hedged="yes", position_id="1.3:1"),
    ]
    html = dashboard.render_dashboard(rows, min_n=20)
    # Headline + the four cuts are present.
    assert "The Machine" in html
    assert "Country league table" in html
    assert "Ride vs hedge" in html
    assert "By market" in html
    assert "By entry price" in html
    # Country buckets render.
    assert "Spain" in html
    assert "Turkey" in html
    # Small sample is flagged honestly.
    assert "noise" in html.lower()
    assert "thin" in html.lower()


def test_hedge_effect_sign_is_computed():
    # actual 4 vs ride 12 -> hedging cost 8 on this one.
    rows = [_row(result="won", actual_pnl="4", ride_pnl="12", hedge_delta="-8",
                 hedged="yes", stake="10")]
    html = dashboard.render_dashboard(rows)
    assert "Hedging effect" in html
    # -£8.00 banked-minus-ride shows as a negative somewhere in the tiles.
    assert "-\u00a38.00" in html


def test_competition_empty_shows_capture_note():
    rows = [_row(competition=""), _row(competition="?", position_id="1.9:1")]
    html = dashboard.render_dashboard(rows)
    assert "capture" in html.lower()        # the league-table placeholder note


def test_write_dashboard_creates_file(tmp_path):
    out = str(tmp_path / "deep" / "dashboard.html")
    rows = [_row(competition="Spain")]
    path = dashboard.write_dashboard(rows, out)
    assert path == out
    with open(out, encoding="utf-8") as fh:
        text = fh.read()
    assert "<!doctype html>" in text
    assert "Spain" in text


def test_campaign_tiles_render_when_given():
    class _Camp:
        bankroll = 420.0
        profit = 120.0
        ring_fenced = 50.0
    html = dashboard.render_dashboard([_row(competition="Spain")], campaign=_Camp())
    assert "Bankroll" in html
    assert "Banked (safe)" in html
