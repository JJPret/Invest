"""OKX instrument identity and public request handling shared by both collectors."""

from ..client import request_json

VENUE = "okx"
SYMBOL = "BTCUSDT"
BASE_URL = "https://openapi.okx.com"
INSTRUMENTS = {"spot": "BTC-USDT", "linear": "BTC-USDT-SWAP"}
SWAP = {"instType": "SWAP", "instId": INSTRUMENTS["linear"]}
QUOTE_FEEDS = {field: field for field in ("mark_price", "index_price", "indicative_funding")}


def response_code(payload):
    if isinstance(payload, dict) and str(payload.get("code", "")).isdigit():
        return int(payload["code"])
    return None


def fetch(client, feed, on_response):
    dataset, market, path, params = feed
    return request_json(client, path, params, on_response=on_response, response_code=response_code,
                        retry_codes=(50011, 50013, 50040), provider="OKX", label=f"{market}/{dataset}")
