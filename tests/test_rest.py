from datetime import datetime, timezone

import duckdb
import httpx
import pytest

from api import bybit
from api.bybit.rest import ENDPOINTS, FEEDS, fetch
from api.bybit.schema import parse_records
from api.collection import MarketCollector, next_poll


@pytest.mark.parametrize(("dataset", "item", "field", "value"), [
    ("ticker", {"symbol": "BTCUSDT", "lastPrice": "100", "markPrice": "99",
                "indexPrice": "98", "fundingRate": "0.001"}, "indicative_funding", 0.001),
    ("open_interest", {"timestamp": "120000", "openInterest": "45"}, "open_interest_btc", 45),
    ("funding", {"symbol": "BTCUSDT", "fundingRateTimestamp": "120000",
                 "fundingRate": "-0.002"}, "settled_funding", -0.002),
])
def test_derivatives_rows(dataset, item, field, value):
    observed = datetime.now(timezone.utc)
    payload = {"time": 121000, "result": {"list": [item]}}
    row, = parse_records(payload, dataset, "linear", observed, "raw")
    assert row[field] == value
    assert row["received_timestamp_utc"] == observed
    assert row["raw_ref"] == "raw"


def test_rest_collect_repeated_candles_and_skip_open_bar(tmp_path):
    def respond(request):
        assert request.url.path == "/v5/market/kline"
        assert request.url.params["category"] in ("spot", "linear")
        return httpx.Response(200, json={
            "retCode": 0, "time": 121000,
            "result": {"list": [
                ["120000", "1", "2", "1", "2", "3", "4"],
                ["60000", "1", "2", "1", "2", "3", "4"],
                ["invalid"],
            ]},
        })

    with httpx.Client(base_url="https://test.invalid", transport=httpx.MockTransport(respond)) as client:
        MarketCollector(tmp_path).collect_rest(bybit, client, FEEDS[0])
        MarketCollector(tmp_path).collect_rest(bybit, client, FEEDS[1])
        MarketCollector(tmp_path).collect_rest(bybit, client, FEEDS[0])
    with duckdb.connect() as db:
        rows = db.execute(
            "SELECT market_type, record_id, turnover_usdt FROM read_parquet(?) ORDER BY market_type",
            [str(tmp_path / "bybit" / "processed" / "**" / "*.parquet")],
        ).fetchall()
    assert rows == [("linear", "60000", 4), ("spot", "60000", 4)]
    assert len(list((tmp_path / "bybit" / "raw").rglob("*.jsonl.gz"))) == 3


@pytest.mark.parametrize(("index", "end_key"), [(0, "end"), (3, "endTime"), (4, "endTime")])
def test_backfill_pages_without_crossing_range(tmp_path, index, end_key):
    calls = []
    feed = FEEDS[index]

    def respond(request):
        params = request.url.params
        calls.append(params)
        if len(calls) > 2:
            return httpx.Response(200, json={"retCode": 0, "time": 500000, "result": {"list": []}})
        value = str(180000 if len(calls) == 1 else 120000)
        row = {
            0: [value, "1", "2", "1", "2", "3", "4"],
            3: {"timestamp": value, "openInterest": "45"},
            4: {"symbol": "BTCUSDT", "fundingRateTimestamp": value, "fundingRate": "0.001"},
        }[index]
        cursor = "next" if len(calls) == 1 else ""
        return httpx.Response(200, json={"retCode": 0, "time": 500000,
                                        "result": {"list": [row], "nextPageCursor": cursor}})

    start = datetime.fromtimestamp(120, timezone.utc)
    end = datetime.fromtimestamp(240, timezone.utc)
    with httpx.Client(base_url="https://test.invalid", transport=httpx.MockTransport(respond)) as client:
        assert MarketCollector(tmp_path).backfill(bybit, client, feed, start, end) == 2
    assert len(calls) == 2
    assert calls[0][end_key] == "239999"
    if index == 3:
        assert calls[1]["cursor"] == "next"
    else:
        assert calls[1][end_key] == "179999"


def test_next_rest_poll_uses_utc_grid_after_delay():
    assert next_poll(62.3, 60) == 65
    assert next_poll(65, 60) == 125
    assert next_poll(102.7, 60) == 125
    assert next_poll(303, 300) == 305


def test_transient_rest_retries_preserve_response_archives(tmp_path, monkeypatch):
    delays = []
    monkeypatch.setattr("api.client.time.sleep", delays.append)
    results = iter([
        httpx.Response(429, headers={"Retry-After": "2"}, text="rate limited"),
        httpx.Response(200, json={"retCode": 10016}),
        httpx.Response(200, json={"retCode": 0, "time": 120000, "result": {"list": []}}),
    ])
    with httpx.Client(base_url="https://test.invalid",
                      transport=httpx.MockTransport(lambda _: next(results))) as client:
        _, rows = MarketCollector(tmp_path).collect_rest(bybit, client, FEEDS[0])
    assert not rows
    assert delays == [2, 2]
    assert len(list((tmp_path / "bybit" / "raw").rglob("*.jsonl.gz"))) == 3


def test_bybit_adapter_passes_response_to_caller_without_storage():
    payload = {"retCode": 0, "time": 120000, "result": {"list": []}}
    deliveries = []

    def respond(request):
        assert request.url.path == "/v5/market/kline"
        assert dict(request.url.params) == {
            "category": "spot", "symbol": "BTCUSDT", "interval": "1", "limit": "200",
        }
        return httpx.Response(200, json=payload)

    def observe(body, timestamp):
        deliveries.append((body, timestamp))
        return "caller-reference"

    with httpx.Client(base_url="https://test.invalid", transport=httpx.MockTransport(respond)) as client:
        body, received, reference = fetch(client, ENDPOINTS[0], observe)
    assert deliveries == [(payload, received)]
    assert body == payload and reference == "caller-reference"
