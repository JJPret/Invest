from collections import defaultdict
from datetime import datetime, timedelta, timezone

import pytest

from api.indicators import MINUTE, calculate, load_indicators, publish_minute, write_indicators
from api import PROVIDERS
from api.schema import Candle, arrow_schema, market_row
from repo.market_data import publish
from repo.storage import read_parquet


def test_minute_indicators():
    start = datetime(2026, 11, 25, tzinfo=timezone.utc)
    end = start + MINUTE

    def row(timestamp, **fields):
        return {"exchange_timestamp_utc": timestamp, "received_timestamp_utc": timestamp, **fields}

    feeds = defaultdict(list)
    for market in ("spot", "linear"):
        feeds[market, "candles"] = [
            row(start - MINUTE, close=100),
            row(start, close=105, volume_btc=4, turnover_usdt=400),
            row(end, close=106, volume_btc=4, turnover_usdt=400),
        ]
        feeds[market, "orderbook"] = [row(
            end, sample_timestamp_utc=end, bids=[{"price": 99, "size_btc": 2}],
            asks=[{"price": 101, "size_btc": 3}],
        )]
    feeds["linear", "ticker"] = [
        row(end, last_price=101, index_price=100, indicative_funding=0.001),
        row(end + timedelta(seconds=1), last_price=200, index_price=100),
    ]
    feeds["linear", "open_interest"] = [
        row(end - 5 * MINUTE, open_interest_btc=10), row(end, open_interest_btc=8),
    ]
    feeds["linear", "funding"] = [row(start, settled_funding=-0.002)]
    feeds["linear", "liquidation_coverage"] = [row(end, coverage_start_utc=start)]
    feeds["linear", "liquidations"] = [row(start, reported_notional_usdt=10)]
    _, current, following = calculate(feeds)
    assert current["premium"] == pytest.approx(0.01)
    assert current["open_interest_change"] == pytest.approx(-0.2)
    assert current["indicative_funding"] == 0.001
    assert current["settled_funding"] == -0.002
    for market in ("spot", "linear"):
        assert current[f"{market}_spread_usdt"] == 2
        assert current[f"{market}_spread_bps"] == 200
        assert current[f"{market}_bid_depth_btc"] == 2
        assert current[f"{market}_ask_depth_btc"] == 3
        assert current[f"{market}_return_1m"] == pytest.approx(0.05)
        assert following[f"{market}_spread_bps"] is None
        assert current[f"{market}_spread_bps_complete"]
        assert not following[f"{market}_spread_bps_complete"]
    assert current["liquidation_intensity"] == 0.025
    assert following["liquidation_intensity"] is None
    feeds["linear", "liquidations"] = []
    assert list(calculate(feeds))[1]["liquidation_intensity"] == 0
    feeds["linear", "candles"][1]["turnover_usdt"] = 0
    assert list(calculate(feeds))[1]["liquidation_intensity"] is None


def test_late_rest_values_and_future_reports_cannot_change_decision():
    cutoff = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)
    decision = cutoff + MINUTE

    def row(exchange_at, received_at, **values):
        return dict(exchange_timestamp_utc=exchange_at, received_timestamp_utc=received_at, **values)

    feeds = defaultdict(list)
    opening = cutoff - MINUTE
    late = decision + timedelta(seconds=1)
    feeds["spot", "candles"] = [row(opening, late, close=100)]
    feeds["linear", "candles"] = [row(opening, decision, turnover_usdt=100)]
    feeds["linear", "open_interest"] = [
        row(cutoff - 10 * MINUTE, cutoff - MINUTE, open_interest_btc=100),
        row(cutoff - 5 * MINUTE, decision, open_interest_btc=90),
        row(cutoff, late, open_interest_btc=1),
    ]
    feeds["linear", "funding"] = [
        row(cutoff - timedelta(hours=8), cutoff - timedelta(hours=7), settled_funding=0.001),
        row(cutoff, late, settled_funding=0.02),
    ]
    feeds["linear", "liquidation_coverage"] = [
        row(cutoff + timedelta(seconds=15), cutoff + timedelta(seconds=15),
            coverage_start_utc=opening + timedelta(seconds=45)),
        row(opening + timedelta(seconds=45), opening + timedelta(seconds=45),
            coverage_start_utc=opening),
    ]
    feeds["linear", "liquidations"] = [row(opening, decision, reported_notional_usdt=2)]
    current, = calculate(feeds)
    assert current["decision_timestamp_utc"] == decision
    assert current["spot_close"] is None
    assert current["realized_spot_close"] == 100
    assert current["open_interest_btc"] == 90
    assert current["open_interest_change"] == pytest.approx(-0.1)
    assert current["settled_funding"] == 0.001
    assert current["liquidation_intensity"] == 0.02
    feeds["linear", "liquidations"] += [
        row(opening, late, reported_notional_usdt=100),
        row(cutoff, cutoff, reported_notional_usdt=100),
    ]
    assert list(calculate(feeds)) == [current]


def test_indicator_parquet_is_repeatable_by_utc_timestamp(tmp_path):
    import duckdb

    end = datetime(2026, 11, 25, tzinfo=timezone.utc)
    feeds = defaultdict(list, {("spot", "candles"): [
        dict(exchange_timestamp_utc=end - MINUTE, received_timestamp_utc=end, close=100)
    ]})
    path = tmp_path / "indicators.parquet"
    with duckdb.connect() as db:
        db.execute("SET TimeZone = 'UTC'")
        def materialize():
            write_indicators(list(calculate(feeds)), path)
            return db.execute("SELECT * FROM read_parquet(?) ORDER BY timestamp_utc", [str(path)]).fetchall()
        assert materialize() == materialize()
        assert db.execute("SELECT spot_candle_timestamp_utc FROM read_parquet(?)", [str(path)]).fetchall() == [
            (end - MINUTE,)
        ]


def test_bounded_load_ignores_older_partitions_and_retains_midnight_context(tmp_path):
    midnight = datetime(2026, 11, 25, tzinfo=timezone.utc)
    schema = arrow_schema(Candle)
    rows = [
        dict(exchange="bybit", market_type="spot", symbol="BTCUSDT", dataset="candles",
             exchange_timestamp_utc=midnight - offset * MINUTE, received_timestamp_utc=midnight,
             record_id=str(offset), complete=True, close=price)
        for offset, price in ((2, 100), (1, 105), (0, 106))
    ]
    publish(tmp_path, rows, schema)
    older = tmp_path / "bybit/processed/spot-BTCUSDT/candles/2026-11-20"
    older.mkdir(parents=True)
    (older / "records.parquet").write_bytes(b"unreadable outside the requested range")
    loaded = load_indicators(tmp_path, midnight.date(), midnight.date())
    first = next(row for row in loaded if row["timestamp_utc"] == midnight)
    assert first["spot_return_1m"] == pytest.approx(0.05)
    assert load_indicators(tmp_path, latest=True) == loaded


@pytest.mark.parametrize(("venue", "quotes"), [
    ("bybit", {"ticker": {"last_price": 105, "index_price": 100}}),
    ("okx", {"ticker": {"last_price": 105}, "index_price": {"index_price": 100}}),
])
def test_live_indicator_partition_uses_provider_quotes_and_is_idempotent(tmp_path, venue, quotes):
    minute = datetime(2026, 11, 25, tzinfo=timezone.utc)
    opening = minute - MINUTE
    candle = market_row(venue, "BTCUSDT", "spot", "candles", "candle", opening, minute, "raw")
    models = next(provider.schema.OUTPUT_MODELS for provider in PROVIDERS if provider.VENUE == venue)
    publish(tmp_path, [{**candle, "close": 102}], arrow_schema(models["candles"]))
    for feed, values in quotes.items():
        quote = market_row(venue, "BTCUSDT", "linear", feed, "quote", minute, minute, "raw")
        late = market_row(venue, "BTCUSDT", "linear", feed, "z-late", minute, minute + 2 * MINUTE, "raw")
        publish(tmp_path, [{**quote, **values}, {**late, **dict.fromkeys(values, 999)}], arrow_schema(models[feed]))

    publish_minute(tmp_path, venue, minute)
    publish_minute(tmp_path, venue, minute)
    partition = tmp_path / venue / "indicators" / "live" / minute.date().isoformat() / "records.parquet"
    row, = read_parquet(partition)
    assert row["timestamp_utc"] == minute
    assert row["decision_timestamp_utc"] == minute + MINUTE
    assert row["spot_close"] == 102
    assert row["premium"] == pytest.approx(0.05)
