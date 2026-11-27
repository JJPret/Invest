import gzip
import json
from datetime import datetime, timezone

import pytest

from repo.storage import read_json_gzip, read_parquet, write_parquet
from repo.market_data import archive, load_feed, publish


def test_raw_archive_preserves_payload_and_receipt_time(tmp_path):
    timestamp = datetime(2026, 11, 25, tzinfo=timezone.utc)
    payload = {"result": {"list": [["1", "2"]]}}
    first = archive(tmp_path, "candles", "spot", payload, timestamp, venue="bybit", symbol="BTCUSDT")
    second = archive(tmp_path, "candles", "spot", payload, timestamp, venue="bybit", symbol="BTCUSDT")
    assert first != second
    with gzip.open(tmp_path / first, "rt", encoding="utf-8") as stream:
        assert json.load(stream) == {
            "payload": payload,
            "received_timestamp_utc": timestamp.isoformat(),
        }


def test_partition_merge_deduplicates_with_market_isolation(tmp_path):
    pa = pytest.importorskip("pyarrow")
    duckdb = pytest.importorskip("duckdb")
    schema = pa.schema([
        ("exchange", pa.string()),
        ("market_type", pa.string()),
        ("symbol", pa.string()),
        ("dataset", pa.string()),
        ("exchange_timestamp_utc", pa.timestamp("ms", tz="UTC")),
        ("record_id", pa.string()),
        ("value", pa.int64()),
        ("complete", pa.bool_()),
    ])
    record = {
        "exchange": "bybit",
        "market_type": "spot",
        "symbol": "BTCUSDT",
        "dataset": "candles",
        "exchange_timestamp_utc": datetime(2026, 11, 25, tzinfo=timezone.utc),
        "record_id": "1",
        "value": 10,
        "complete": True,
    }
    publish(tmp_path, [record, dict(record, market_type="linear")], schema)
    publish(tmp_path, [dict(record, value=20)], schema)
    spot_file, = (tmp_path / "bybit" / "processed" / "spot-BTCUSDT" / "candles").glob("*/records.parquet")
    before = spot_file.stat().st_mtime_ns
    publish(tmp_path, [dict(record, value=20)], schema)
    assert spot_file.stat().st_mtime_ns == before
    with duckdb.connect() as db:
        assert db.execute(
            "SELECT market_type, value FROM read_parquet(?) ORDER BY market_type",
            [str(tmp_path / "bybit" / "processed" / "**" / "*.parquet")],
        ).fetchall() == [("linear", 10), ("spot", 20)]
    other = dict(record, exchange="another-venue", symbol="ETHUSD", value=30)
    publish(tmp_path, [other], schema)
    saved, = load_feed(tmp_path, "spot", "candles", venue="another-venue", symbol="ETHUSD")
    assert saved["value"] == 30
    original, = load_feed(tmp_path, "spot", "candles", venue="bybit", symbol="BTCUSDT")
    assert original["value"] == 20


def test_atomic_parquet_write_preserves_old_file_on_failure(tmp_path):
    import pyarrow as pa

    path = tmp_path / "custom" / "values.parquet"
    schema = pa.schema([("units", pa.int64())])
    write_parquet(path, [{"units": 5}], schema)
    with pytest.raises(pa.ArrowInvalid):
        write_parquet(path, [{"units": "invalid"}], schema)
    assert read_parquet(path) == [{"units": 5}]
    assert list(path.parent.iterdir()) == [path]


def test_corrupt_gzip_raises_read_error(tmp_path):
    path = tmp_path / "invalid.jsonl.gz"
    path.write_bytes(b"invalid")
    with pytest.raises(OSError):
        read_json_gzip(path)
