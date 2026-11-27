from datetime import datetime, timezone

import httpx
import pyarrow as pa
import pytest

from api import PROVIDERS, bybit
from api.collection import MarketCollector
from api.schema import arrow_schema
from repo.market_data import load_feed
from repo.storage import read_json_gzip


@pytest.mark.parametrize("provider", PROVIDERS)
def test_each_provider_declares_described_outputs(provider):
    contracts = provider.schema.OUTPUT_MODELS
    datasets = {feed[0] for feed in provider.rest.FEEDS}
    assert set(contracts) == datasets | {"orderbook", "liquidations", "liquidation_coverage"}
    for model in contracts.values():
        columns = arrow_schema(model)
        properties = model.model_json_schema()["properties"]
        assert columns.names == list(properties)
        assert all(field.get("description") for field in properties.values())
        assert columns.field("schema_version").type == pa.int16()
        assert columns.field("exchange_timestamp_utc").type == pa.timestamp("ms", tz="UTC")

    book = arrow_schema(contracts["orderbook"])
    assert book.field("bids").type == pa.list_(pa.struct([
        ("price", pa.float64()), ("size_btc", pa.float64()),
    ]))


def test_collector_validates_normalized_output_and_keeps_raw_response(tmp_path, monkeypatch):
    payload = {
        "retCode": 0, "time": 120_000,
        "result": {"list": [["60000", "1", "2", "1", "2", "3", "6"]]},
    }
    original_parser = bybit.schema.parse_records

    def parse_with_invalid_rows(*args):
        good, = original_parser(*args)
        invalid = {**good, "record_id": "missing"}
        del invalid["volume_btc"]
        yield invalid
        yield {**good, "volume_btc": float("inf"), "record_id": "nonfinite"}
        yield {**good, "dataset": "ticker", "record_id": "wrong-dataset"}
        yield good

    monkeypatch.setattr(bybit.schema, "parse_records", parse_with_invalid_rows)
    with httpx.Client(base_url="https://test.invalid",
                      transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))) as client:
        _, saved = MarketCollector(tmp_path).collect_rest(bybit, client, bybit.rest.FEEDS[0])

    row, = saved
    stored, = load_feed(tmp_path, "spot", "candles", venue="bybit", symbol="BTCUSDT")
    assert stored["record_id"] == row["record_id"] == "60000"
    assert stored["exchange_timestamp_utc"] == datetime(1970, 1, 1, 0, 1, tzinfo=timezone.utc)
    assert read_json_gzip(tmp_path / stored["raw_ref"])["payload"] == payload
