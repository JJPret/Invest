"""Bybit public REST endpoints, defaults and response contracts."""

import logging
import math
import time

from api.client import request_json
from api.schema import from_ms

BASE_URL = "https://api.bybit.com"
LOG = logging.getLogger(__name__)
SYMBOL = "BTCUSDT"
FIELDS = {
    "candles": ("open", "high", "low", "close", "volume_btc", "turnover_usdt"),
    "ticker": ("last_price", "mark_price", "index_price", "indicative_funding"),
    "open_interest": ("open_interest_btc",),
    "funding": ("settled_funding",),
}
ENDPOINTS = (
    ("candles", "spot", "kline", {"interval": "1", "limit": 200}),
    ("candles", "linear", "kline", {"interval": "1", "limit": 200}),
    ("ticker", "linear", "tickers", {}),
    ("open_interest", "linear", "open-interest", {"intervalTime": "5min", "limit": 200}),
    ("funding", "linear", "funding/history", {"limit": 200}),
)

def parse_records(payload, dataset, market, *, source=None):
    server_ms = int(payload["time"])
    for item in payload["result"]["list"]:
        try:
            if dataset == "candles":
                timestamp = int(item[0])
                if timestamp + 60_000 > server_ms:
                    continue
                values = item[1:7]
            elif dataset == "ticker":
                if item["symbol"] != SYMBOL:
                    raise ValueError("unexpected ticker symbol")
                timestamp = server_ms
                values = [item[key] for key in ("lastPrice", "markPrice", "indexPrice", "fundingRate")]
            elif dataset == "open_interest":
                timestamp = int(item["timestamp"])
                values = [item["openInterest"]]
            else:
                if item["symbol"] != SYMBOL:
                    raise ValueError("unexpected funding symbol")
                timestamp = int(item["fundingRateTimestamp"])
                values = [item["fundingRate"]]
            measures = dict(zip(FIELDS[dataset], map(float, values), strict=True))
            if not all(map(math.isfinite, measures.values())):
                raise ValueError("nonfinite market value")
            exchange_at = from_ms(timestamp)
        except (KeyError, ValueError, TypeError, IndexError, OverflowError):
            LOG.exception("Invalid %s/%s record in %s", market, dataset, source)
            continue
        record_id = timestamp // 60_000 if dataset == "ticker" else timestamp
        yield exchange_at, str(record_id), measures


def fetch(client, feed, on_response):
    dataset, market, endpoint, options = feed
    params = {"category": market, "symbol": SYMBOL, **options}
    return request_json(
        client, f"/v5/market/{endpoint}", params,
        on_response=on_response, response_code=response_code, retry_codes=(10000, 10006, 10016),
        provider="Bybit", label=f"{market}/{dataset}",
    )


def response_code(payload):
    return payload.get("retCode") if isinstance(payload, dict) else None


def page_options(dataset, lower, upper, cursor):
    bounds = {"start": lower, "end": upper} if dataset == "candles" else {
        "startTime": lower, "endTime": upper,
    }
    if cursor:
        bounds["cursor"] = cursor
    return bounds


def next_page(dataset, payload, upper, seen_cursors):
    """Return the next upper bound and cursor, or None at the last page."""
    result = payload["result"]
    rows = result["list"]
    if not rows:
        return None
    if dataset == "open_interest":
        cursor = result.get("nextPageCursor")
        if not cursor:
            return None
        if cursor in seen_cursors:
            raise ValueError("Bybit returned a repeated open-interest page cursor")
        seen_cursors.add(cursor)
        return upper, cursor
    oldest = min(int(row[0] if dataset == "candles" else row["fundingRateTimestamp"]) for row in rows)
    if oldest > upper:
        raise ValueError(f"Bybit returned a nonadvancing {dataset} page")
    return oldest - 1, None


FEEDS = tuple((*endpoint, 300 if endpoint[0] == "open_interest" else 60) for endpoint in ENDPOINTS)
HISTORY_DATASETS = frozenset(("candles", "open_interest", "funding"))


def backfill(feed, start, end, collect_page):
    dataset, market, endpoint, options, cadence = feed
    lower, upper = (int(boundary.timestamp() * 1000) for boundary in (start, end))
    end_ms = upper - 1
    cursor = None
    cursors = set()
    total = 0
    while end_ms >= lower:
        bounds = page_options(dataset, lower, end_ms, cursor)
        page = (dataset, market, endpoint, {**options, **bounds}, cadence)
        payload, count = collect_page(page)
        total += count
        following = next_page(dataset, payload, end_ms, cursors)
        if following is None:
            break
        end_ms, cursor = following
        time.sleep(0.1)
    return total
