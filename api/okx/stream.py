"""OKX books, liquidation reports and connection-specific validation."""

import hashlib
import json
import logging
from collections import Counter
from datetime import datetime
from decimal import Decimal

from api.order_book import apply_levels, top_levels, validate_sides
from api.schema import from_ms

from .rest import INSTRUMENTS, contract_size
from .schema import observation

BASE_URL = "wss://ws.okx.com/ws/v5/public"
MARKETS = tuple(INSTRUMENTS)
RAW_DATASET = "orderbook"
LOG = logging.getLogger(__name__)


def endpoint(market, base_url=None):
    return base_url or BASE_URL


def create(market, archive_metadata):
    multiplier = contract_size(archive_metadata) if market == "linear" else Decimal(1)
    return Stream(market, multiplier)


class Stream:
    ping_interval = 15
    silence_timeout = 30

    def __init__(self, market, multiplier):
        self.market = market
        self.instrument = INSTRUMENTS[market]
        self.multiplier = multiplier
        self.coverage_start = None
        self.sequence = None
        self.bids = {}
        self.asks = {}

    def subscribe(self, socket):
        topics = [{"channel": "books", "instId": self.instrument}]
        if self.market == "linear":
            topics.append({"channel": "liquidation-orders", "instType": "SWAP"})
        socket.send(json.dumps({"op": "subscribe", "args": topics}))
        return topics

    def receive(self, socket, timeout):
        raw = socket.recv(timeout=timeout)
        return raw if raw == "pong" else json.loads(raw)

    def ping(self, socket):
        socket.send("ping")

    def observe(self, message, received):
        if not isinstance(message, dict):
            return False
        event = message.get("event")
        channel = message.get("arg", {}).get("channel")
        if event == "error":
            raise ValueError(f"OKX subscription error: {message}")
        if event == "subscribe":
            if channel == "liquidation-orders" and self.market == "linear":
                self.coverage_start = received
            return True
        if channel == "books" and message["arg"]["instId"] == self.instrument:
            for update in message["data"]:
                self._apply_book(message["action"], update, received)
        return False

    def _apply_book(self, action, update, received):
        sequence = int(update["seqId"])
        if action == "snapshot":
            self.bids.clear()
            self.asks.clear()
        elif action != "update" or self.sequence is None or int(update["prevSeqId"]) != self.sequence:
            raise ValueError("OKX order-book sequence gap")
        apply_levels(self.bids, update["bids"])
        apply_levels(self.asks, update["asks"])
        validate_sides(self.bids, self.asks)
        self.sequence = sequence
        self.exchange_at = from_ms(update["ts"])
        self.received_at = received

    def decode_batch(self, batch, raw_ref):
        rows = []
        for entry in batch:
            message = entry["message"]
            if not isinstance(message, dict) or message.get("arg", {}).get("channel") != "liquidation-orders":
                continue
            occurrences = Counter()
            for item in message.get("data", ()):
                if item.get("instId") != self.instrument:
                    continue
                for report in item["details"]:
                    try:
                        price, size = Decimal(report["bkPx"]), Decimal(report["sz"]) * self.multiplier
                        if not price.is_finite() or not size.is_finite() or price <= 0 or size <= 0:
                            raise ValueError("Invalid OKX liquidation price or quantity")
                        side = {"buy": "Buy", "sell": "Sell"}[report["side"]]
                        identity = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
                        key = f"{identity}:{occurrences[identity]}"
                        occurrences[identity] += 1
                        row = observation(self.market, "liquidations", key, from_ms(report["ts"]),
                                          datetime.fromisoformat(entry["received"]), raw_ref)
                        row.update(side=side, size_btc=float(size), bankruptcy_price=float(price),
                                   reported_notional_usdt=float(price * size))
                        rows.append(row)
                    except (KeyError, TypeError, ValueError, ArithmeticError, OSError):
                        self.coverage_start = None
                        LOG.exception("Skipping invalid OKX liquidation in %s", raw_ref)
        yield rows, "liquidations"

    def sample(self, sampled_at, raw_ref, cadence):
        if self.sequence is not None and (sampled_at - self.received_at).total_seconds() <= cadence:
            row = observation(self.market, "orderbook", sampled_at.isoformat(),
                              self.exchange_at, self.received_at, raw_ref)
            row.update(update_id=self.sequence, sequence=self.sequence, sample_timestamp_utc=sampled_at)
            row.update(top_levels(self.bids, self.asks, btc_per_unit=self.multiplier))
            yield [row], "orderbook"
        if self.coverage_start is not None:
            row = observation(self.market, "liquidation_coverage", sampled_at.isoformat(),
                              sampled_at, sampled_at, raw_ref)
            row["coverage_start_utc"] = self.coverage_start
            yield [row], "liquidation_coverage"
            self.coverage_start = sampled_at
