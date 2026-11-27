"""Public OKX V5 endpoints for BTC-USDT and BTC-USDT-SWAP."""

import time
from decimal import Decimal

from api.client import http_client, request_json

BASE_URL = "https://openapi.okx.com"
INSTRUMENTS = {"spot": "BTC-USDT", "linear": "BTC-USDT-SWAP"}
SWAP = {"instType": "SWAP", "instId": INSTRUMENTS["linear"]}
FEEDS = (
    *(("candles", market, "/api/v5/market/candles", {"instId": instrument, "bar": "1m", "limit": 200}, 60)
      for market, instrument in INSTRUMENTS.items()),
    *(("ticker", market, "/api/v5/market/ticker", {"instId": instrument}, 60)
      for market, instrument in INSTRUMENTS.items()),
    ("mark_price", "linear", "/api/v5/public/mark-price", SWAP, 60),
    ("index_price", "linear", "/api/v5/market/index-tickers", {"instId": INSTRUMENTS["spot"]}, 60),
    ("open_interest", "linear", "/api/v5/public/open-interest", SWAP, 300),
    ("indicative_funding", "linear", "/api/v5/public/funding-rate", {"instId": SWAP["instId"]}, 60),
    ("funding", "linear", "/api/v5/public/funding-rate-history", {"instId": SWAP["instId"], "limit": 100}, 60),
)
HISTORY_DATASETS = frozenset(("candles", "funding"))


def response_code(payload):
    if isinstance(payload, dict) and str(payload.get("code", "")).isdigit():
        return int(payload["code"])
    return None


def fetch(client, feed, on_response):
    dataset, market, path, params = feed
    return request_json(client, path, params, on_response=on_response, response_code=response_code,
                        retry_codes=(50011, 50013, 50040), provider="OKX", label=f"{market}/{dataset}")


def contract_size(on_response):
    """Load and verify the base BTC quantity per linear swap contract."""
    feed = ("instrument", "linear", "/api/v5/public/instruments", SWAP)
    with http_client(BASE_URL) as client:
        payload, _, _ = fetch(client, feed, on_response)
    row, = payload["data"]
    size = Decimal(row["ctVal"]) * Decimal(row["ctMult"] or "1")
    if (row["instId"] != SWAP["instId"] or row["ctType"] != "linear" or row["ctValCcy"] != "BTC"
            or row["settleCcy"] != "USDT" or not size.is_finite() or size <= 0):
        raise ValueError("Unusable BTC-USDT-SWAP contract specification")
    return size


def backfill(feed, start, end, collect_page):
    dataset, market, path, options, cadence = feed
    if dataset == "candles":
        path = "/api/v5/market/history-candles"
    lower = int(start.timestamp() * 1000)
    cursor = int(end.timestamp() * 1000)
    total = 0
    while cursor > lower:
        page = (dataset, market, path, {**options, "after": str(cursor)}, cadence)
        response, count = collect_page(page)
        total += count
        if not response["data"]:
            break
        previous = cursor
        cursor = min(int(item[0] if dataset == "candles" else item["fundingTime"]) for item in response["data"])
        if cursor >= previous:
            raise ValueError(f"OKX returned a nonadvancing {dataset} page")
        time.sleep(0.1)
    return total
