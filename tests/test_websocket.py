from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from api import bybit, client as transport
from api.bybit import websocket
from repo.market_data import load_feed

from api.client import utc_now
from api import collection
from api.bybit.websocket import OrderBook
from api.bybit.schema import liquidation_rows


def book_message(kind, update_id, bids, asks):
    return {"type": kind, "ts": 120000, "data": {
        "u": update_id, "seq": 100 + update_id, "b": bids, "a": asks,
    }}


def test_reconstruct_book_and_reset_after_reconnect():
    received = utc_now()
    book = OrderBook()
    delta = book_message("delta", 35, [["99", "0"], ["100", "4"]], [["102", "5"]])
    with pytest.raises(ValueError, match="fresh snapshot"):
        book.apply(delta, received)
    book.apply(book_message("snapshot", 30, [["99", "1"]], [["102", "2"]]), received)
    book.apply(delta, received)
    book.apply(delta, received)
    assert book.levels() == {
        "bids": [{"price": 100, "size_btc": 4}],
        "asks": [{"price": 102, "size_btc": 5}],
    }
    with pytest.raises(ValueError, match="regressed"):
        book.apply(book_message("delta", 34, [], []), received)
    with pytest.raises(ValueError, match="crossed"):
        book.apply(book_message("delta", 36, [["103", "1"]], []), received)
    book.apply(book_message("snapshot", 1, [["98", "1"]], [["103", "2"]]), received)
    assert book.levels()["bids"] == [{"price": 98, "size_btc": 1}]


def test_liquidation_batch_keeps_distinct_rows_and_stable_keys():
    received = utc_now()
    event = {"T": 120000, "s": "BTCUSDT", "S": "Buy", "v": "0.1", "p": "50000"}
    message = {"ts": 120005, "data": [event, event]}
    rows = list(liquidation_rows(message, received, "raw"))
    keys = [row["record_id"] for row in rows]
    assert len(set(keys)) == 2
    assert keys == [row["record_id"] for row in liquidation_rows(message, received, "second-archive")]
    assert [row["reported_notional_usdt"] for row in rows] == [5000, 5000]


def test_collector_reconnect_preserves_gap_and_reconstructs_new_book(tmp_path, monkeypatch):
    epoch = datetime(2026, 11, 25, tzinfo=timezone.utc)
    elapsed = 0.0
    subscriptions = []

    def advance(seconds):
        nonlocal elapsed
        elapsed += seconds

    def snapshot(update_id, price):
        return dict(book_message("snapshot", update_id, [[str(price), "2"]], [["110", "1"]]),
                    topic=websocket.BOOK, ts=int(epoch.timestamp() * 1000))

    class Socket:
        def __init__(self, events):
            self.events = iter(events)
            self.next = next(self.events, None)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send(self, raw):
            message = json.loads(raw)
            if message["op"] == "subscribe":
                subscriptions.append(message["args"])

        def recv(self, timeout):
            if self.next is None or self.next[0] > elapsed + timeout:
                advance(timeout)
                raise TimeoutError
            at, message = self.next
            advance(at - elapsed)
            self.next = next(self.events, None)
            if message is None:
                raise OSError("disconnected")
            return json.dumps(message)

    ack = {"op": "subscribe", "success": True}
    connections = iter([
        Socket([(0.1, ack), (1, snapshot(90, 100)), (11, None)]),
        Socket([(13, ack), (14, snapshot(1, 105))]),
    ])
    monkeypatch.setattr(transport, "connect", lambda *args, **kwargs: next(connections))
    monkeypatch.setattr(collection, "time", SimpleNamespace(monotonic=lambda: elapsed))
    monkeypatch.setattr(transport, "time", SimpleNamespace(monotonic=lambda: elapsed))
    monkeypatch.setattr(collection, "utc_now", lambda: epoch + timedelta(seconds=elapsed))
    stop = SimpleNamespace(is_set=lambda: False, wait=advance)
    assert collection.MarketCollector(tmp_path).collect_stream(bybit, "wss://example.invalid", "linear", 10, 24, stop)
    assert subscriptions == [[websocket.BOOK, websocket.LIQUIDATIONS]] * 2

    samples = load_feed(tmp_path, "linear", "orderbook", venue="bybit", symbol="BTCUSDT")
    coverage = load_feed(tmp_path, "linear", "liquidation_coverage", venue="bybit", symbol="BTCUSDT")
    assert [row["bids"][0]["price"] for row in samples] == [100, 105]
    assert [row["update_id"] for row in samples] == [90, 1]
    assert [row["sample_timestamp_utc"] for row in samples] == [
        epoch + timedelta(seconds=10), epoch + timedelta(seconds=22),
    ]
    assert coverage[0]["exchange_timestamp_utc"] == epoch + timedelta(seconds=10)
    assert coverage[1]["coverage_start_utc"] == epoch + timedelta(seconds=13)
