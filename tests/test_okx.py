"""Check OKX units, provider isolation and live stream validation."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from api import bybit, client as transport, okx
from repo.storage import read_json_gzip
from api.collection import MarketCollector
from repo.market_data import load_feed
from api.indicators import book_metrics

RECEIVED = datetime(2026, 11, 27, 9, 35, tzinfo=timezone.utc)
STAMP = str(int(RECEIVED.timestamp() * 1000))
OPENING = str(int(STAMP) - 60_000)


def test_okx_and_bybit_candles_use_same_pipeline_with_separate_raw_and_parquet(tmp_path, monkeypatch):
    candle = [OPENING, "100", "102", "99", "101", "8", "0.08", "8.08", "1"]
    forming = [STAMP, *candle[1:-1], "0"]

    def respond(request):
        if request.url.path == "/v5/market/kline":
            rows = [[OPENING, "100", "104", "99", "103", "5", "515"]]
            payload = {"retCode": 0, "time": int(STAMP), "result": {"list": rows}}
        else:
            assert request.url.params["instId"] in ("BTC-USDT", "BTC-USDT-SWAP")
            payload = {"code": "0", "data": [forming, candle]}
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(transport, "utc_now", lambda: RECEIVED)
    service = MarketCollector(tmp_path)
    with httpx.Client(base_url="https://test.invalid", transport=httpx.MockTransport(respond)) as client:
        service.collect_rest(bybit, client, bybit.rest.FEEDS[0])
        for feed in okx.rest.FEEDS[:2]:
            service.collect_rest(okx, client, feed)

    bybit_spot, = load_feed(tmp_path, "spot", "candles", venue="bybit", symbol="BTCUSDT")
    okx_spot, = load_feed(tmp_path, "spot", "candles", venue="okx", symbol="BTCUSDT")
    okx_swap, = load_feed(tmp_path, "linear", "candles", venue="okx", symbol="BTCUSDT")
    assert bybit_spot["close"] == 103
    assert [okx_spot["volume_btc"], okx_swap["volume_btc"]] == [8, 0.08]
    assert okx_swap["turnover_usdt"] == 8.08
    assert bybit_spot["raw_ref"].startswith("bybit/raw/spot-BTCUSDT/candles/")
    assert okx_swap["raw_ref"].startswith("okx/raw/linear-BTCUSDT/candles/")
    assert read_json_gzip(tmp_path / okx_swap["raw_ref"])["payload"]["data"] == [forming, candle]


@pytest.mark.parametrize(("dataset", "fields", "measure", "value"), [
    ("funding", {"fundingTime": STAMP, "realizedRate": "0.0002", "fundingRate": "0.0003"},
     "settled_funding", 0.0002),
    ("indicative_funding", {"ts": STAMP, "fundingRate": "-0.0003"}, "indicative_funding", -0.0003),
    ("open_interest", {"ts": STAMP, "oiCcy": "24", "oi": "2400"}, "open_interest_btc", 24),
])
def test_okx_perpetual_metrics_use_the_correct_native_field(dataset, fields, measure, value):
    wrong_instrument = {"instId": "ETH-USDT-SWAP", **fields}
    native = {"instId": "BTC-USDT-SWAP", **fields}
    row, = okx.schema.parse_records({"data": [wrong_instrument, native]}, dataset, "linear", RECEIVED, "raw")
    assert row[measure] == value
    assert row["exchange_timestamp_utc"] == RECEIVED


def book(action, previous, sequence, bids, asks):
    return {
        "arg": {"channel": "books", "instId": "BTC-USDT-SWAP"},
        "action": action,
        "data": [{"prevSeqId": previous, "seqId": sequence, "ts": STAMP, "bids": bids, "asks": asks}],
    }


def test_okx_book_checks_sequence_and_exposes_spread_and_depth_in_btc():
    stream = okx.stream.Stream("linear", Decimal("0.01"))
    stream.observe(book("snapshot", -1, 9, [["99", "6"]], [["101", "10"]]), RECEIVED)
    # OKX can reset the sequence value during maintenance while maintaining the previous pointer.
    stream.observe(book("update", 9, 1, [["99", "0"], ["100", "8"]], []), RECEIVED)
    [(rows, _)] = stream.sample(RECEIVED + timedelta(seconds=1), "raw", 20)
    assert rows[0]["sequence"] == 1
    assert book_metrics(rows[0]) == pytest.approx({
        "spread_usdt": 1, "spread_bps": 10_000 / 100.5, "bid_depth_btc": 0.08, "ask_depth_btc": 0.1,
    })
    with pytest.raises(ValueError, match="sequence gap"):
        stream.observe(book("update", 20, 21, [], []), RECEIVED)


def test_okx_liquidations_filter_other_instruments_and_convert_contracts():
    stream = okx.stream.Stream("linear", Decimal("0.01"))
    topic = {"channel": "liquidation-orders", "instType": "SWAP"}
    report = {"ts": STAMP, "sz": "12", "bkPx": "100", "side": "sell"}
    wrong = {"instId": "ETH-USDT-SWAP", "details": [report]}
    target = {"instId": "BTC-USDT-SWAP", "details": [report]}
    message = {"arg": topic, "data": [wrong, target]}

    assert stream.observe({"event": "subscribe", "arg": topic}, RECEIVED)
    [(coverage, _)] = stream.sample(RECEIVED + timedelta(seconds=1), "raw", 20)
    assert coverage[0]["coverage_start_utc"] == RECEIVED
    [(rows, _)] = stream.decode_batch([{"received": RECEIVED.isoformat(), "message": message}], "raw")
    row, = rows
    assert row["side"] == "Sell"
    assert row["size_btc"] == 0.12
    assert row["reported_notional_usdt"] == 12
    assert row["exchange_timestamp_utc"] == RECEIVED
