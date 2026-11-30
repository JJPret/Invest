"""Bybit public subscription protocol and market-message decoding."""

import hashlib
import json
from decimal import Decimal

from api.order_book import apply_levels, top_levels, validate_sides
from api.schema import from_ms

from .rest import SYMBOL

BASE_URL = "wss://stream.bybit.com/v5/public"
PING_INTERVAL = 15
SILENCE_TIMEOUT = 30
BOOK = f"orderbook.50.{SYMBOL}"
LIQUIDATIONS = f"allLiquidation.{SYMBOL}"

class OrderBook:
    def __init__(self):
        self.bids = {}
        self.asks = {}
        self.update_id = None
        self.sequence = None
        self.exchange_at = None
        self.received_at = None

    def apply(self, message, received):
        data = message["data"]
        update_id, sequence = int(data["u"]), int(data["seq"])
        if message["type"] == "snapshot":
            self.bids.clear()
            self.asks.clear()
        elif message["type"] != "delta" or self.update_id is None or update_id == 1:
            raise ValueError("order book requires a fresh snapshot")
        elif (update_id, sequence) == (self.update_id, self.sequence):
            return
        elif update_id <= self.update_id or sequence < self.sequence:
            raise ValueError("order book update regressed")
        apply_levels(self.bids, data["b"])
        apply_levels(self.asks, data["a"])
        validate_sides(self.bids, self.asks)
        self.update_id, self.sequence = update_id, sequence
        self.exchange_at = from_ms(message.get("cts", message["ts"]))
        self.received_at = received

    def levels(self):
        return top_levels(self.bids, self.asks)


def decode_liquidations(message):
    serialized = json.dumps(message, sort_keys=True, separators=(",", ":")).encode()
    batch_id = hashlib.sha256(serialized).hexdigest()
    for index, event in enumerate(message["data"]):
        size, price = Decimal(event["v"]), Decimal(event["p"])
        if (event["s"] != SYMBOL or event["S"] not in ("Buy", "Sell")
                or not size.is_finite() or not price.is_finite() or min(size, price) <= 0):
            raise ValueError("invalid liquidation")
        yield from_ms(event["T"]), f"{batch_id}:{index}", {
            "side": event["S"],
            "size_btc": float(size),
            "bankruptcy_price": float(price),
            "reported_notional_usdt": float(size * price),
        }


def subscribe(socket, market):
    topics = [BOOK, LIQUIDATIONS] if market == "linear" else [BOOK]
    socket.send(json.dumps({"op": "subscribe", "args": topics}))
    return topics


def ping(socket):
    socket.send('{"op":"ping"}')


def receive(socket, timeout):
    return json.loads(socket.recv(timeout=timeout))


def subscription_ack(message):
    if message.get("op") != "subscribe":
        return False
    if not message.get("success"):
        raise ValueError(f"subscription rejected: {message}")
    return True
