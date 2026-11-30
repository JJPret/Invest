"""Bounded UTC history requests and public file catalogs for Bybit."""

import re
import time
from datetime import date
from urllib.parse import urljoin

from ...venues import bybit as rest

PATHS = {
    "candles": "kline",
    "mark_candles": "mark-price-kline",
    "index_candles": "index-price-kline",
    "open_interest": "open-interest",
    "funding": "funding/history",
}
BOOK_BASE = "https://quote-saver.bycsi.com/orderbook/"
TRADE_BASE = "https://public.bybit.com/"
NAMES = {
    "orderbook": re.compile(r"(\d{4}-\d{2}-\d{2})_BTCUSDT_ob\d+\.data\.zip"),
    "trades": re.compile(r"BTCUSDT-?(\d{4}-\d{2}(?:-\d{2})?)\.csv\.gz"),
}


def page(client, series, lower, upper, limit, capture, cursor=None):
    dataset = series.dataset
    if dataset in ("open_interest", "funding"):
        bounds = rest.page_options(dataset, lower, upper - 1, cursor)
    else:
        bounds = {"start": lower, "end": upper - 1, "interval": "1"}
    if dataset == "open_interest":
        bounds["intervalTime"] = "5min"
    feed = (dataset, series.market, PATHS[dataset], {**bounds, "limit": limit})
    payload, received, ref = rest.fetch(client, feed, capture)
    result = payload["result"]
    if result.get("symbol", rest.SYMBOL) != rest.SYMBOL or result.get("category", series.market) != series.market:
        raise ValueError("Unexpected Bybit result instrument or market")
    return result["list"], received, ref, result.get("nextPageCursor"), int(payload["time"])


def timestamp(dataset, row):
    if dataset == "open_interest":
        return int(row["timestamp"])
    if dataset == "funding":
        return int(row["fundingRateTimestamp"])
    return int(row[0])


def values(series, row):
    dataset = series.dataset
    if dataset == "open_interest":
        return {"open_interest_btc": row["openInterest"]}
    if dataset == "funding":
        if row["symbol"] != rest.SYMBOL:
            raise ValueError("Unexpected Bybit funding symbol")
        return {"settled_funding": row["fundingRate"]}
    fields = rest.CANDLE_FIELDS if dataset == "candles" else ("open", "high", "low", "close")
    return dict(zip(fields, row[1:], strict=True))


def pages(client, series, lower, upper, capture, *, probe=False):
    dataset = series.dataset
    limit = 2 if probe else 200 if dataset in ("open_interest", "funding") else 1000
    cursor = None
    seen = set()
    oldest = upper
    while lower < upper:
        rows, received, ref, following, server = page(client, series, lower, upper, limit, capture, cursor)
        if not rows:
            break
        stamps = [timestamp(dataset, row) for row in rows]
        current = min(stamps)
        if current >= oldest:
            raise ValueError("Nonadvancing Bybit history page")
        oldest = current
        yield [(stamp, values(series, row)) for stamp, row in zip(stamps, rows)
               if lower <= stamp < upper and
               (dataset in ("open_interest", "funding") or stamp + 60_000 <= server)], received, ref
        if probe or oldest <= lower:
            break
        if dataset == "open_interest":
            if not following:
                break
            if following in seen:
                raise ValueError("Repeated Bybit open-interest cursor")
            seen.add(following)
            cursor = following
        else:
            if len(rows) < limit:
                break
            upper = oldest
        time.sleep(0.12)


def catalog(client, series):
    if series.dataset == "orderbook":
        base = f"{BOOK_BASE}{series.market}/BTCUSDT/"
    else:
        base = f"{TRADE_BASE}{'spot' if series.market == 'spot' else 'trading'}/BTCUSDT/"
    response = client.get(base)
    response.raise_for_status()
    for name in re.findall(r'href="([^"]+)"', response.text):
        if match := NAMES[series.dataset].fullmatch(name):
            key = match[1]
            yield date.fromisoformat(key if len(key) == 10 else f"{key}-01"), len(key) == 7, name, urljoin(base, name), None


def book_message(row, series):
    data = row["data"]
    depth = re.fullmatch(r"orderbook\.(\d+)\.BTCUSDT", row["topic"])
    if data["s"] != series.instrument or not depth or int(depth[1]) < 50:
        raise ValueError("Unexpected Bybit archive book instrument or depth")
    if row["type"] not in ("snapshot", "delta"):
        raise ValueError("Unexpected Bybit book action")
    return (int(row.get("cts", row["ts"])), row["type"] == "snapshot", data["b"], data["a"],
            int(data["u"]), int(data["seq"]), None)

