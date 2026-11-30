"""Bybit instrument identity and public request handling shared by both collectors."""

from ..client import request_json
from ..schema import BUNDLED_QUOTE_FEEDS

VENUE = "bybit"
SYMBOL = "BTCUSDT"
BASE_URL = "https://api.bybit.com"
QUOTE_FEEDS = BUNDLED_QUOTE_FEEDS
CANDLE_FIELDS = ("open", "high", "low", "close", "volume_btc", "turnover_usdt")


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
