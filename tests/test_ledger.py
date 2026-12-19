"""Tests for the automation ledger (pure mapping / filter / dedup, offline)."""
from __future__ import annotations

from stringtheory import journal, ledger


def _cleared(bet_id, *, side="BACK", price=1.39, size=20.89, profit=8.15,
             event="Defence Force FC v Club Sando", mtype="OVER_UNDER_05",
             runner="Over 0.5 Goals", sport="Soccer", ref=None,
             market_id="1.111", selection_id="5555"):
    order = {
        "betId": bet_id,
        "side": side,
        "priceMatched": price,
        "sizeSettled": size,
        "profit": profit,
        "marketId": market_id,
        "selectionId": selection_id,
        "settledDate": "2026-12-19T02:00:00.000Z",
        "placedDate": "2026-12-19T01:13:56.000Z",
        "itemDescription": {
            "eventDesc": event, "marketType": mtype,
            "runnerDesc": runner, "eventTypeDesc": sport,
        },
    }
    if ref is not None:
        order["customerStrategyRef"] = ref
    return order


def test_is_machine_order_market_filter():
    assert ledger.is_machine_order(_cleared("1")) is True              # soccer O0.5
    assert ledger.is_machine_order(_cleared("2", mtype="MATCH_ODDS")) is True
    assert ledger.is_machine_order(_cleared("3", sport="Horse Racing")) is False
    assert ledger.is_machine_order(_cleared("4", mtype="HALF_TIME")) is False


def test_is_machine_order_strategy_ref():
    o = _cleared("5", ref="STRING")
    assert ledger.is_machine_order(o, strategy_ref="STRING") is True
    assert ledger.is_machine_order(o, strategy_ref="OTHER") is False
    # With a ref required, a method-market soccer bet without the ref is excluded.
    assert ledger.is_machine_order(_cleared("6"), strategy_ref="STRING") is False


def test_is_machine_order_manifest_filter():
    # Only the (marketId, selectionId) pairs the Scout published count.
    published = {("1.111", "5555")}
    on = _cleared("7", market_id="1.111", selection_id="5555")
    off = _cleared("8", market_id="1.999", selection_id="8888")   # a manual bet
    assert ledger.is_machine_order(on, manifest_keys=published) is True
    assert ledger.is_machine_order(off, manifest_keys=published) is False
    # Empty manifest (Scout has published nothing) matches nothing — even a
    # textbook soccer method-market bet is excluded.
    assert ledger.is_machine_order(on, manifest_keys=set()) is False


def test_manifest_overrides_market_heuristic():
    """A manual soccer method-market bet that the loose filter would keep is
    dropped once we have the manifest."""
    manual = _cleared("9", mtype="MATCH_ODDS", market_id="1.manual",
                      selection_id="4321")
    assert ledger.is_machine_order(manual) is True                       # loose
    assert ledger.is_machine_order(manual, manifest_keys={("1.x", "1")}) is False


def test_new_trades_filters_by_manifest():
    published = {("1.111", "5555")}
    orders = [
        _cleared("A", market_id="1.111", selection_id="5555"),          # keep
        _cleared("B", market_id="1.999", selection_id="0000"),          # drop
    ]
    trades = ledger.new_trades(orders, existing_ids=set(), manifest_keys=published)
    assert len(trades) == 1
    assert "betId=A" in trades[0].notes


def test_cleared_to_trade_maps_fields():
    t = ledger.cleared_to_trade(_cleared("456017727796"))
    assert t.match == "Defence Force FC v Club Sando"
    assert t.market == "Over/Under 0.5"
    assert t.side == "back"
    assert t.price == 1.39
    assert t.stake == 20.89
    assert t.pnl == 8.15
    assert t.result == "won"
    assert t.date == "2026-12-19"
    assert "betId=456017727796" in t.notes


def test_cleared_to_trade_enriches_from_catalogue():
    # The real delayed-key shape: itemDescription is empty, so names must come
    # from the listMarketCatalogue map keyed by marketId.
    order = {
        "betId": "C1", "side": "BACK", "priceMatched": 1.62,
        "sizeSettled": 10.0, "profit": 6.2,
        "marketId": "1.240", "selectionId": "47999",
        "settledDate": "2026-12-19T15:00:00.000Z",
        "itemDescription": None,
    }
    catalogue = {
        "1.240": {
            "event": "Watford v Bolton",
            "marketType": "MATCH_ODDS",
            "runners": {"47999": "Bolton"},
        }
    }
    t = ledger.cleared_to_trade(order, catalogue=catalogue)
    assert t.match == "Watford v Bolton"
    assert t.market == "Match Odds"
    assert "Bolton" in t.notes


def test_cleared_to_trade_catalogue_beats_itemdescription():
    # Catalogue is the trusted source; prefer it over any stale itemDescription.
    order = _cleared("C2", market_id="1.240", selection_id="47999")
    catalogue = {
        "1.240": {"event": "Right Event", "marketType": "MATCH_ODDS",
                  "runners": {"47999": "Right Runner"}},
    }
    t = ledger.cleared_to_trade(order, catalogue=catalogue)
    assert t.match == "Right Event"
    assert t.market == "Match Odds"
    assert "Right Runner" in t.notes


def test_cleared_to_trade_falls_back_to_ids_without_names():
    order = {
        "betId": "C3", "side": "BACK", "priceMatched": 1.5,
        "sizeSettled": 5.0, "profit": 2.5,
        "marketId": "1.999", "selectionId": "12345",
        "itemDescription": None,
    }
    t = ledger.cleared_to_trade(order)              # no catalogue, no desc
    assert t.match == "?"
    assert "12345" in t.notes


def test_new_trades_passes_catalogue_through():
    published = {("1.240", "47999")}
    orders = [{
        "betId": "C4", "side": "BACK", "priceMatched": 1.62,
        "sizeSettled": 10.0, "profit": 6.2,
        "marketId": "1.240", "selectionId": "47999",
        "itemDescription": None,
    }]
    catalogue = {"1.240": {"event": "Watford v Bolton", "marketType": "MATCH_ODDS",
                           "runners": {"47999": "Bolton"}}}
    trades = ledger.new_trades(orders, existing_ids=set(),
                               manifest_keys=published, catalogue=catalogue)
    assert len(trades) == 1
    assert trades[0].match == "Watford v Bolton"


def test_new_trades_dedupes_and_filters():
    orders = [
        _cleared("111"),                                   # keep
        _cleared("222", mtype="MATCH_ODDS", runner="Defence Force FC",
                 side="BACK", price=2.04, profit=-20.89),  # keep (a loss)
        _cleared("333", sport="Tennis"),                   # drop (not soccer)
        _cleared("111"),                                   # drop (dup within batch)
    ]
    trades = ledger.new_trades(orders, existing_ids={"999"})
    ids = [t.notes for t in trades]
    assert len(trades) == 2
    assert any("betId=111" in n for n in ids)
    assert any("betId=222" in n for n in ids)


def test_new_trades_skips_already_logged():
    trades = ledger.new_trades([_cleared("111")], existing_ids={"111"})
    assert trades == []


def test_existing_bet_ids_roundtrip(tmp_path):
    path = str(tmp_path / "ledger.csv")
    journal.append_trade(ledger.cleared_to_trade(_cleared("A1")), path)
    journal.append_trade(ledger.cleared_to_trade(_cleared("B2", runner="X")), path)
    assert ledger.existing_bet_ids(path) == {"A1", "B2"}


def test_hedged_trade_nets_out(tmp_path):
    """Back + lay hedge on the same selection sum to the net P/L in the report."""
    path = str(tmp_path / "ledger.csv")
    back = _cleared("B", mtype="MATCH_ODDS", runner="Defence Force FC",
                    side="BACK", price=2.04, size=20.89, profit=21.72)
    lay = _cleared("L", mtype="MATCH_ODDS", runner="Defence Force FC",
                   side="LAY", price=1.43, size=20.89, profit=-9.00)
    for t in ledger.new_trades([back, lay], existing_ids=set()):
        journal.append_trade(t, path)
    summary = journal.summarise(journal.load_trades(path))
    assert round(summary["profit"], 2) == 12.72  # 21.72 - 9.00 rides on our team
