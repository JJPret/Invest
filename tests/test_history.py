"""Offline acceptance tests for the independent public history workflow."""

import csv
import hashlib
import io
import json
import tarfile
import zipfile
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from api import indicators
from api.history import workflow as history
from api.history.archives import Asset, Budget, BudgetExceeded, archive_lines, book_rows, csv_rows, download
from api.history.coverage import millis, missing_slots
from api.history.inventory import SERIES
from api.history.sources import bybit, okx
from api.schema import arrow_schema
from repo.market_data import load_feed
from repo.storage import read_json_gzip
from repo.trades import stage_trades

START = datetime(2024, 1, 1, tzinfo=timezone.utc)
END = START + timedelta(days=1)
LO, HI = millis(START), millis(END)
RECEIVED = END + timedelta(days=5)


def series(venue="bybit", market="linear", dataset="candles"):
    return next(s for s in SERIES if (s.venue, s.market, s.dataset) == (venue, market, dataset))


def bar(ts, *, okx=False, confirm="1"):
    row = [str(ts), "101", "103", "100", "102", "21", "0.21", "2150", confirm]
    return row if okx else row[:5] + ["0.21", "2150"]


def http_fixture(handler):
    def client(base_url, **kwargs):
        return httpx.Client(base_url=base_url, transport=httpx.MockTransport(handler), **kwargs)
    return client


@pytest.fixture(autouse=True)
def fixed_clock_and_no_throttling(monkeypatch):
    monkeypatch.setattr(history, "utc_now", lambda: RECEIVED)
    monkeypatch.setattr(bybit.time, "sleep", lambda _: None)


def capture(payload, received):
    return "sample"


def test_bybit_full_1000_page_and_duplicate_boundary():
    requests = []

    def response(request):
        q = request.url.params
        requests.append(q)
        assert q["limit"] == "1000"
        count = 1000 if len(requests) == 1 else 440
        if count == 1000:
            rows = [bar(HI - i * 60_000) for i in range(1, 1001)]
        else:
            rows = [bar(HI - i * 60_000) for i in range(1000, 1441)]
        return httpx.Response(200, json={"retCode": 0, "result": {"list": rows}, "time": HI})

    with http_fixture(response)("https://api.bybit.com") as client:
        output = list(bybit.pages(client, series(), LO, HI, capture))
    assert {stamp for rows, _, _ in output for stamp, _ in rows} == set(range(LO, HI, 60_000))
    assert requests[0]["end"] == str(HI - 1)
    assert requests[1]["end"] == str(HI - 1000 * 60_000 - 1)


def test_bybit_running_bar_is_excluded():
    def response(request):
        return httpx.Response(200, json={"retCode": 0, "result": {"list": [bar(LO + 60_000), bar(LO)]},
                                         "time": LO + 75_000})

    with http_fixture(response)("https://api.bybit.com") as client:
        rows, _, _ = next(bybit.pages(client, series(), LO, LO + 120_000, capture))
    assert [stamp for stamp, _ in rows] == [LO]


def test_bybit_oi_cursor_and_no_progress():
    def response(request):
        q = request.url.params
        assert q["intervalTime"] == "5min" and q["startTime"] == str(LO)
        return httpx.Response(200, json={"retCode": 0, "result": {
            "list": [{"timestamp": str(LO + 300_000), "openInterest": "2"}], "nextPageCursor": "repeat",
        }, "time": HI})
    with http_fixture(response)("https://api.bybit.com") as client:
        with pytest.raises(ValueError, match="Nonadvancing"):
            list(bybit.pages(client, series(dataset="open_interest"), LO, HI, capture))


def test_okx_archive_boundaries_and_settled_field():
    spot = series("okx", "spot", "candles")
    swap = series("okx", "linear", "funding")
    params = okx.catalog_params(spot, "2", START.date(), END.date())
    assert params["instIdList"] == "BTC-USDT" and params["begin"] == LO - 8 * 3_600_000
    params = okx.catalog_params(swap, "3", START.date(), END.date())
    assert params["instFamilyList"] == "BTC-USDT" and params["dateAggrType"] == "monthly"
    params = okx.catalog_params(swap, "4", START.date(), END.date())
    assert params["begin"] == LO
    assert okx.values(swap, {"instId": swap.instrument, "realizedRate": "0.01", "fundingRate": "0.02"}) == {
        "settled_funding": "0.01",
    }


def test_okx_archive_catalog_instrument_and_reverse_order():
    spot = series("okx", "spot", "candles")
    target = "BTC-USDT-candlesticks-2024-01-02.zip"
    url = f"https://static.okx.com/{target}"
    docs = {"code": "0", "data": [{"details": [{"groupDetails": [
        {"filename": target, "url": url, "sizeMB": "0.04"},
        {"filename": "BTC-USDT-SWAP-candlesticks-2024-01-01.zip", "url": url, "sizeMB": "0.02"},
    ]}]}]}
    with http_fixture(lambda request: httpx.Response(200, json=docs))("") as client:
        items = list(okx.catalog(client, spot, "2", START.date(), END.date()))
    assert [(item[0], item[2]) for item in items] == [(END.date(), target)]


def test_okx_archive_csv_rejects_unconfirmed_and_uses_base_size():
    stream = io.StringIO(
        "instrument_name,open,high,low,close,vol,vol_ccy,vol_quote,open_time,confirm\n"
        f"BTC-USDT-SWAP,10,11,9,10,20,0.2,2,{LO},0\n"
        f"BTC-USDT-SWAP,10,11,9,10,21,0.21,2.1,{LO + 60_000},1\n"
    )
    stats = {"source_rows": 0}
    row, = list(csv_rows(stream, series("okx"), stats))
    assert row[0] == LO + 60_000 and row[2]["volume_btc"] == "0.21"
    assert stats == {"source_rows": 2, "unconfirmed": 1, "contract_ratios": {"0.01"}}


def levels(price, direction):
    return [[str(price + i * direction), "2"] for i in range(55)]


def bybit_book(stamp, update, action, bids=None, asks=None):
    return json.dumps({"topic": "orderbook.200.BTCUSDT", "ts": stamp, "type": action,
                       "data": {"s": "BTCUSDT", "u": update, "seq": update * 10,
                                "b": bids if bids is not None else [], "a": asks if asks is not None else []}})


def test_book_gap_requires_snapshot_and_preserves_top_50():
    rows = [
        bybit_book(LO + 10_000, 10, "snapshot", levels(100, -1), levels(102, 1)),
        bybit_book(LO + 15_000, 11, "delta", [["100", "0"], ["101", "3"]]),
        bybit_book(LO + 25_000, 12, "delta"),
        bybit_book(LO + 35_000, 14, "delta"),
        bybit_book(LO + 40_000, 15, "delta"),
        bybit_book(LO + 50_000, 17, "snapshot", levels(100, -1), levels(102, 1)),
    ]
    stats = {"source_rows": 0}
    snapshots = list(book_rows(rows, series(dataset="orderbook"), LO, LO + 60_000, 10, 1, stats))
    assert [fields["sample_ms"] - LO for _, _, fields in snapshots] == [20_000, 60_000]
    first = snapshots[0][2]
    assert len(first["bids"]) == len(first["asks"]) == 50
    assert first["bids"][0] == {"price": 101.0, "size_btc": 3.0}
    assert indicators.book_metrics(first)["spread_usdt"] == 1
    assert stats["sequence_or_time_gaps"] == 1


def test_okx_legacy_book_tgz_stream_and_staleness(tmp_path):
    asset = Asset(START.date(), False, "BTC-USDT-L2orderbook-400lv-2024-01-01.tar.gz",
                  "https://static.okx.com/fixture", None)
    path = tmp_path / asset.name
    message = json.dumps({"instId": "BTC-USDT", "action": "snapshot", "ts": str(LO + 10_000),
                          "bids": levels(100, -1), "asks": levels(102, 1)}).encode() + b"\n"
    with tarfile.open(path, "w:gz") as archive:
        member = tarfile.TarInfo("book.data")
        member.size = len(message)
        archive.addfile(member, io.BytesIO(message))
    stats = {"source_rows": 0}
    with archive_lines(path, asset) as (lines, expanded):
        rows = list(book_rows(lines, series("okx", "spot", "orderbook"), LO, LO + 60_000, 20, 1, stats))
    assert expanded == len(message) and stats["no_sequence"]
    assert [fields["sample_ms"] - LO for _, _, fields in rows] == [20_000, 40_000]
    path.write_bytes(path.read_bytes()[:-8])
    with pytest.raises(EOFError):
        with archive_lines(path, asset) as (lines, _):
            list(lines)


def test_archive_size_magic_checksum_and_temporary_cleanup(tmp_path):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("fixture.csv", "a,b\n1,2\n")
    content = data.getvalue()
    asset = Asset(START.date(), False, "fixture.zip", "https://static.okx.com/fixture.zip", len(content))

    def response(request):
        return httpx.Response(200, stream=httpx.ByteStream(content), headers={"Content-Length": str(len(content))})

    with http_fixture(response)("") as client:
        with pytest.raises(BudgetExceeded):
            with download(client, asset, tmp_path, Budget(len(content) - 1)):
                pytest.fail("Oversized download opened")
        with download(client, asset, tmp_path, Budget(len(content))) as (path, info):
            assert info["sha256"] == hashlib.sha256(content).hexdigest()
            with archive_lines(path, asset) as (lines, _):
                assert list(csv.reader(lines)) == [["a", "b"], ["1", "2"]]
    assert not list(tmp_path.glob("*.part"))
    broken = tmp_path / "broken.zip"
    broken.write_bytes(content[:-10])
    with pytest.raises(zipfile.BadZipFile):
        with archive_lines(broken, asset):
            pass


def test_trade_partitions_sorted_dedup_and_overlap(tmp_path):
    trade = series("okx", "spot", "trades")
    values = {"price": 50, "size": 2, "size_unit": "BTC", "side": "Buy"}
    records = [history.observation(trade, LO + stamp, str(stamp), values, RECEIVED, "raw")
               for stamp in (30, 1, 1)]
    for expected_conflicts in (0, 1):
        with stage_trades(tmp_path, "okx", "spot", arrow_schema(trade.model),
                          symbol="BTCUSDT", staging=tmp_path / "staging") as staged:
            staged.load(iter(records))
            actual, unique, first, last, conflicts = staged.commit()
        assert (actual, unique, millis(first), millis(last), conflicts) == (3, 2, LO + 1, LO + 30, expected_conflicts)
        records = [{**r, "price": r["price"] + (r["record_id"] == "1")} for r in records]
    assert [r["price"] for r in load_feed(tmp_path, "spot", "trades", venue="okx", symbol="BTCUSDT")] == [50, 50]


def test_cli_gap_recovery_existing_overlap_and_duckdb(tmp_path, monkeypatch):
    amounts = {"bybit": {0, 120_000}, "okx": {0, 60_000, 120_000}}
    hits = []

    def handler(request):
        q = request.url.params
        venue = "okx" if "okx" in request.url.host else "bybit"
        bound = int(q["after"]) if venue == "okx" else int(q["end"]) + 1
        rows = [bar(LO + stamp, okx=venue == "okx") for stamp in sorted(amounts[venue], reverse=True) if LO + stamp < bound]
        hits.append(venue)
        body = ({"code": "0", "data": rows} if venue == "okx"
                else {"retCode": 0, "result": {"list": rows}, "time": HI})
        return httpx.Response(200, json=body)

    monkeypatch.setattr(history, "http_client", http_fixture(handler))
    monkeypatch.setattr(history, "catalog", lambda *args: ())
    options = ["--data-dir", str(tmp_path), "--from", "2024-01-01", "--to", "2024-01-01T00:03Z",
               "--market", "spot", "--dataset", "candles"]
    assert history.main(["run", *options]) == 0
    amounts["bybit"].add(60_000)
    assert history.main(["run", *options]) == 0
    current_hits = len(hits)
    assert history.main(["run", *options]) == 0 and len(hits) == current_hits
    for venue in ("bybit", "okx"):
        rows = load_feed(tmp_path, "spot", "candles", venue=venue, symbol="BTCUSDT")
        assert [millis(r["exchange_timestamp_utc"]) for r in rows] == [LO, LO + 60_000, LO + 120_000]
        assert read_json_gzip(tmp_path / rows[0]["raw_ref"])["payload"]["source_type"] == "rest_history"
        assert indicators.dashboard_indicators(tmp_path, START.date(), START.date(), venue=venue)
    assert history.main(["indicators", "--data-dir", str(tmp_path), "--changed-only"]) == 0
    assert (tmp_path / "bybit/indicators/backfilled/2024-01-01/records.parquet").exists()


def test_audit_gap_for_absent_liquidation_data(tmp_path):
    assert history.main(["audit", "--data-dir", str(tmp_path), "--dataset", "liquidations",
                         "--to", "2024-01-02"]) == 0
    with (tmp_path / "_history/coverage.csv").open(newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 2
    assert all(r["status"] == "unavailable" and r["records"] == "0" and r["percent"] == "" and r["gap_count"] == "1"
               for r in rows)


def test_row_integrity_and_full_day_grid():
    spot = series(market="spot")
    values = {"open": 2, "high": 3, "low": 1, "close": 2, "volume_btc": 1, "turnover_usdt": 2}
    assert missing_slots(START, END, set(range(LO, HI, 60_000)), 60) == (1440, 1440, [])
    with pytest.raises(ValueError, match="OHLC"):
        history.observation(spot, LO, LO, {**values, "high": 1}, RECEIVED, "raw")
    with pytest.raises(ValueError, match="Negative"):
        history.observation(spot, LO, LO, {**values, "volume_btc": -1}, RECEIVED, "raw")
    with pytest.raises(ValidationError):
        history.observation(spot, LO, LO, {**values, "volume_btc": float("nan")}, RECEIVED, "raw")


def test_bybit_spot_trade_monthly_schema():
    lines = io.StringIO(f"id,timestamp,price,volume,side\n1,{LO + 477},42283.99,0.042569,sell\n")
    stamp, key, values = next(csv_rows(lines, series("bybit", "spot", "trades"), {"source_rows": 0}))
    assert stamp == LO + 477 and key == f"{LO + 477}:1"
    assert values == {"price": "42283.99", "size": "0.042569", "side": "Sell", "size_unit": "BTC"}


def test_okx_recent_oi_reports_unavailable_older_slots(tmp_path, monkeypatch):
    earliest = millis(RECEIVED - timedelta(hours=5))
    stamps = list(range(earliest, millis(RECEIVED), 300_000))

    def handler(request):
        q = request.url.params
        assert q["period"] == "5m"
        upper = int(q["end"])
        rows = [[str(stamp), "200", "2", "100"] for stamp in stamps if stamp < upper]
        return httpx.Response(200, json={"code": "0", "data": rows[::-1][:int(q["limit"])]})

    monkeypatch.setattr(history, "http_client", http_fixture(handler))
    assert history.main(["run", "--data-dir", str(tmp_path), "--exchange", "okx", "--dataset", "open_interest"]) == 0
    with (tmp_path / "_history/coverage.csv").open(newline="") as file:
        row, = list(csv.DictReader(file))
    assert row["status"] == "partial" and row["records"] == "60" and row["gap_count"] == "1"
    assert row["earliest"] == (RECEIVED - timedelta(hours=5)).isoformat()
    paths = list((tmp_path / "_history/manifest").rglob("retention.json"))
    manifest = json.loads(paths[0].read_text())
    assert manifest["status"] == "unavailable"


def test_retrospective_reads_reference_closes_and_fresh_archived_books(tmp_path):
    from repo.market_data import publish

    venue = "bybit"
    row = {"open": 100, "high": 120, "low": 90, "close": 110}
    for dataset, measures in (("candles", {**row, "volume_btc": 1, "turnover_usdt": 110}),
                              ("index_candles", {**row, "close": 100}), ("mark_candles", {**row, "close": 108})):
        source = series(venue, "linear", dataset)
        record = history.observation(source, LO, LO, measures, RECEIVED, "raw")
        publish(tmp_path, [record], arrow_schema(source.model))

    book = series(venue, "spot", "orderbook")
    record = history.observation(book, LO + 59_500, LO + 60_000, {
        "bids": [{"price": 100, "size_btc": 2}], "asks": [{"price": 101, "size_btc": 3}],
        "update_id": 1, "sequence": 2, "sample_ms": LO + 60_000,
    }, RECEIVED, "raw")
    publish(tmp_path, [record], arrow_schema(book.model))
    visible, = indicators.dashboard_indicators(tmp_path, START.date(), START.date(), venue=venue)
    assert visible["premium"] == pytest.approx(0.1)
    assert visible["mark_price"] == 108 and visible["index_price"] == 100
    assert visible["spot_spread_usdt"] == 1 and visible["spot_ask_depth_btc"] == 3
    point_in_time, = indicators.load_indicators(tmp_path, START.date(), START.date(), venue=venue)
    assert all(point_in_time[field] is None for field in ("premium", "mark_price", "spot_spread_usdt"))



def test_interrupted_archive_download_removes_part_file(tmp_path):
    asset = Asset(START.date(), False, "fixture.zip", "https://static.okx.com/fixture.zip", 6)
    response = lambda request: httpx.Response(
        200, stream=httpx.ByteStream(b"short"), headers={"Content-Length": "6"})
    with http_fixture(response)("") as client:
        with pytest.raises(ValueError, match="truncated"):
            with download(client, asset, tmp_path, Budget(10)):
                pytest.fail("Truncated download reached parser")
    assert not list(tmp_path.glob("*.part"))


def test_expired_okx_archive_url_is_refreshed(tmp_path, monkeypatch):
    funding = series("okx", "linear", "funding")
    original = Asset(START.date(), True, "fixture.zip", "https://static.okx.com/expired", 10)
    replacement = Asset(START.date(), True, "fixture.zip", "https://static.okx.com/fresh", 10)
    assets = iter([original, replacement])
    monkeypatch.setattr(history, "catalog", lambda *args: iter([next(assets)]))
    attempts = []

    def attempt(self, client, source, asset, start, end, mode):
        attempts.append(asset.url)
        if len(attempts) == 1:
            response = httpx.Response(403, request=httpx.Request("GET", asset.url))
            response.raise_for_status()

    monkeypatch.setattr(history.History, "import_asset", attempt)
    monkeypatch.setattr(history.History, "import_rest", lambda *args: None)
    assert history.main(["run", "--data-dir", str(tmp_path), "--exchange", funding.venue,
                         "--dataset", funding.dataset, "--to", "2024-01-02"]) == 0
    assert attempts == [original.url, replacement.url]


@pytest.mark.parametrize(("action", "stop", "exit_code"), [
    ("run", None, 0),
    ("update", BudgetExceeded("Download budget reached"), 1),
    ("run", KeyboardInterrupt(), 130),
    ("update", ValueError("Source failed"), 1),
])
def test_history_prints_total_time_as_the_last_line(tmp_path, monkeypatch, capsys, action, stop, exit_code):
    monotonic_times = iter((100.0, 4005.5))
    monkeypatch.setattr(history, "time", SimpleNamespace(monotonic=lambda: next(monotonic_times)))

    def import_rest(*_):
        print("Importing a partition")
        if stop is not None:
            raise stop

    monkeypatch.setattr(history.History, "import_rest", import_rest)
    assert history.main([action, "--data-dir", str(tmp_path), "--exchange", "bybit", "--market", "spot",
                         "--dataset", "candles", "--to", "2024-01-02"]) == exit_code
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Importing a partition"
    assert lines[-1] == "Total backfill time 1:05:05"
    assert sum(line.startswith("Total backfill time") for line in lines) == 1
    assert not (tmp_path / "_history/runs").exists()


