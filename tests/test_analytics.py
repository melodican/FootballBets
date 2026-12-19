"""Tests for the learning-capture layer (pure: features + ride-vs-hedge)."""
from __future__ import annotations

from stringtheory import analytics


def _order(bet_id, *, market_id, selection_id, side="BACK", price=2.0,
           size=10.0, profit=10.0, settled="2026-12-19T15:00:00.000Z"):
    return {
        "betId": bet_id, "marketId": market_id, "selectionId": selection_id,
        "side": side, "priceMatched": price, "sizeSettled": size,
        "profit": profit, "settledDate": settled,
    }


CAT = {
    "1.240": {"event": "Watford v Bolton", "marketType": "MATCH_ODDS",
              "competition": "Championship", "runners": {"48322": "Bolton"}},
    "1.266": {"event": "Barcelona v Real Sociedad", "marketType": "OVER_UNDER_05",
              "competition": "La Liga", "runners": {"5851483": "Over 0.5 Goals"}},
}


def test_price_band_edges():
    assert analytics.price_band(1.34) == "<=1.5"
    assert analytics.price_band(1.5) == "<=1.5"
    assert analytics.price_band(1.75) == "1.5-1.8"
    assert analytics.price_band(2.0) == "1.8-2.2"
    assert analytics.price_band(4.5) == "3.0-5.0"
    assert analytics.price_band(9.0) == ">5.0"
    assert analytics.price_band(0) == "?"


def test_backed_location():
    assert analytics.backed_location("Watford v Bolton", "Bolton") == "away"
    assert analytics.backed_location("Watford v Bolton", "Watford") == "home"
    assert analytics.backed_location("Watford v Bolton", "Over 0.5 Goals") == ""
    assert analytics.backed_location("", "x") == ""


def test_ride_vs_hedge_counterfactual_hedged_winner():
    # Backed at 2.0 for £10 (ride would win +£10), then greened with a lay that
    # banked +£2 net overall. Ride = back leg alone (+10); actual = back+lay.
    orders = [
        _order("B", market_id="1.240", selection_id="48322",
               side="BACK", price=2.0, size=10.0, profit=10.0),
        _order("L", market_id="1.240", selection_id="48322",
               side="LAY", price=1.8, size=11.0, profit=-8.0),
    ]
    rows = analytics.position_rows(orders, catalogue=CAT)
    assert len(rows) == 1
    r = rows[0]
    assert r["ride_pnl"] == 10.0            # back leg carried to settlement
    assert r["actual_pnl"] == 2.0           # back + lay green
    assert r["hedge_delta"] == -8.0         # hedging cost £8 vs riding here
    assert r["hedged"] == "yes"
    assert r["result"] == "won"
    assert r["ride_result"] == "won"
    assert r["entry_price"] == 2.0
    assert r["price_band"] == "1.8-2.2"
    assert r["location"] == "away"
    assert r["competition"] == "Championship"
    assert r["market"] == "Match Odds"
    assert r["position_id"] == "1.240:48322"


def test_hedge_saved_a_loser():
    # Backed a side that LOST (ride -£10), but the lay green banked +£6 before
    # the goal went the other way — hedging turned -10 into -4.
    orders = [
        _order("B", market_id="1.240", selection_id="48322",
               side="BACK", price=2.0, size=10.0, profit=-10.0),
        _order("L", market_id="1.240", selection_id="48322",
               side="LAY", price=1.7, size=10.0, profit=6.0),
    ]
    r = analytics.position_rows(orders, catalogue=CAT)[0]
    assert r["ride_pnl"] == -10.0
    assert r["actual_pnl"] == -4.0
    assert r["hedge_delta"] == 6.0          # hedging helped here
    assert r["result"] == "lost"


def test_unhedged_o05_ride_equals_actual():
    orders = [
        _order("B", market_id="1.266", selection_id="5851483",
               side="BACK", price=1.34, size=20.0, profit=6.8),
    ]
    r = analytics.position_rows(orders, catalogue=CAT)[0]
    assert r["hedged"] == "no"
    assert r["ride_pnl"] == r["actual_pnl"] == 6.8
    assert r["hedge_delta"] == 0.0
    assert r["market"] == "Over/Under 0.5"
    assert r["competition"] == "La Liga"


def test_size_weighted_entry_price():
    # Two part-matches at 1.9 (£10) and 2.1 (£10) -> weighted entry 2.0.
    orders = [
        _order("B1", market_id="1.240", selection_id="48322", price=1.9,
               size=10.0, profit=9.0),
        _order("B2", market_id="1.240", selection_id="48322", price=2.1,
               size=10.0, profit=11.0),
    ]
    r = analytics.position_rows(orders, catalogue=CAT)[0]
    assert r["entry_price"] == 2.0
    assert r["stake"] == 20.0
    assert r["ride_pnl"] == 20.0


def test_is_machine_filter_drops_manual():
    orders = [
        _order("B", market_id="1.240", selection_id="48322"),        # keep
        _order("M", market_id="1.999", selection_id="0000"),         # drop
    ]
    published = {("1.240", "48322")}
    rows = analytics.position_rows(
        orders, catalogue=CAT,
        is_machine=lambda o: (str(o.get("marketId")), str(o.get("selectionId"))) in published)
    assert len(rows) == 1
    assert rows[0]["position_id"] == "1.240:48322"


def test_append_positions_is_idempotent(tmp_path):
    path = str(tmp_path / "analytics.csv")
    orders = [_order("B", market_id="1.240", selection_id="48322")]
    rows = analytics.position_rows(orders, catalogue=CAT)
    assert analytics.append_positions(rows, path) == 1
    assert analytics.append_positions(rows, path) == 0   # same position, no dup
    assert len(analytics.load_positions(path)) == 1


def test_learning_report_overall_and_thin_flag():
    orders = [
        _order("B", market_id="1.240", selection_id="48322",
               side="BACK", price=2.0, size=10.0, profit=10.0),
        _order("L", market_id="1.240", selection_id="48322",
               side="LAY", price=1.8, size=11.0, profit=-8.0),
        _order("O", market_id="1.266", selection_id="5851483",
               side="BACK", price=1.34, size=20.0, profit=6.8),
    ]
    rows = analytics.position_rows(orders, catalogue=CAT)
    report = analytics.learning_report(rows, min_n=20)
    assert "STRING learning report" in report
    assert "Hedging's net effect" in report
    assert "noise" in report                 # 2 positions < min_n -> flagged
    assert "By competition:" in report


def test_learning_report_empty():
    assert "No positions captured yet" in analytics.learning_report([])
