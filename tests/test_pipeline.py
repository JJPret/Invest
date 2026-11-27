"""Exercise the real layered path without external network or storage."""

import json
import threading
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from urllib.request import urlopen

import httpx
import pytest

from api import bybit, client as transport
from api.bybit.rest import FEEDS
from repo.storage import read_json_gzip
from repo.market_data import load_feed
from api.collection import MarketCollector
from ui.dashboard import handler


def test_bybit_response_reaches_dashboard_through_api(tmp_path, monkeypatch):
    close = int(datetime(2026, 11, 25, 12, tzinfo=timezone.utc).timestamp() * 1000)

    def respond(request):
        assert request.url.params["symbol"] == "BTCUSDT"
        if request.url.path.endswith("/kline"):
            price = "100" if request.url.params["category"] == "spot" else "105"
            rows = [[str(close - 60_000), price, price, price, price, "3", "315"]]
        else:
            rows = [{"symbol": "BTCUSDT", "lastPrice": "105", "markPrice": "104",
                     "indexPrice": "100", "fundingRate": "0.001"}]
        return httpx.Response(200, json={"retCode": 0, "time": close, "result": {"list": rows}})

    close_time = datetime.fromtimestamp(close / 1000, timezone.utc)
    monkeypatch.setattr(transport, "utc_now", lambda: close_time)
    service = MarketCollector(tmp_path)
    with httpx.Client(base_url="https://test.invalid", transport=httpx.MockTransport(respond)) as client:
        for feed in FEEDS[:3]:
            service.collect_rest(bybit, client, feed)

    ticker, = load_feed(tmp_path, "linear", "ticker", venue="bybit", symbol="BTCUSDT")
    assert read_json_gzip(tmp_path / ticker["raw_ref"])["payload"]["result"]["list"][0]["indexPrice"] == "100"
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(tmp_path)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/figure?start=2026-11-25&end=2026-11-25"
            with urlopen(url, timeout=10) as response:
                traces = json.load(response)["data"]
        finally:
            server.shutdown()
            thread.join()
    premium, = [trace for trace in traces if trace["name"].startswith("Perpetual premium")]
    assert premium["y"] == pytest.approx([0.05])


def test_default_runner_starts_all_provider_workers_and_live_indicators(tmp_path, monkeypatch):
    collector = MarketCollector(tmp_path)
    workers_ready = threading.Barrier(7, timeout=5)
    started = []

    def poll(provider, stop, deadline, *, once, base_url):
        started.append((provider.VENUE, "rest"))
        workers_ready.wait()
        return True

    def stream(provider, base_url, market, cadence, deadline, stop):
        started.append((provider.VENUE, market))
        workers_ready.wait()
        return True

    def calculate(stop, deadline):
        started.append(("runner", "indicators"))
        workers_ready.wait()
        return True

    monkeypatch.setattr(collector, "_poll_rest", poll)
    monkeypatch.setattr(collector, "collect_stream", stream)
    monkeypatch.setattr(collector, "_calculate_live", calculate)
    assert collector.run() == 0
    expected = [(venue, job) for venue in ("bybit", "okx") for job in ("linear", "rest", "spot")]
    assert sorted(started) == [*expected, ("runner", "indicators")]
