"""Bybit subscription state and decoding for one connection."""

import logging
from datetime import datetime

from . import websocket
from .schema import liquidation_rows, observation

LOG = logging.getLogger(__name__)
BASE_URL = websocket.BASE_URL
MARKETS = ("spot", "linear")
RAW_DATASET = "orderbook"


def endpoint(market, base_url=None):
    return f"{base_url or BASE_URL}/{market}"


def create(market, archive_metadata):
    return Stream(market)


class Stream:
    ping_interval = websocket.PING_INTERVAL
    silence_timeout = websocket.SILENCE_TIMEOUT

    def __init__(self, market):
        self.market = market
        self.book = websocket.OrderBook()
        self.coverage_start = None

    def subscribe(self, socket):
        return websocket.subscribe(socket, self.market)

    def receive(self, socket, timeout):
        return websocket.receive(socket, timeout)

    def ping(self, socket):
        websocket.ping(socket)

    def observe(self, message, received):
        subscribed = websocket.subscription_ack(message)
        if subscribed and self.market == "linear":
            self.coverage_start = received
        if message.get("topic") == websocket.BOOK:
            self.book.apply(message, received)
        return subscribed

    def decode_batch(self, batch, raw_ref):
        rows = []
        for entry in batch:
            message = entry["message"]
            if message.get("topic") == websocket.LIQUIDATIONS:
                try:
                    rows.extend(list(liquidation_rows(message, datetime.fromisoformat(entry["received"]), raw_ref)))
                except (KeyError, TypeError, ValueError, ArithmeticError):
                    self.coverage_start = None
                    LOG.exception("Invalid liquidation batch archived in %s", raw_ref)
        yield rows, "liquidations"

    def sample(self, sampled_at, raw_ref, cadence):
        book = self.book
        if book.update_id is not None and (sampled_at - book.received_at).total_seconds() <= cadence:
            row = observation(self.market, "orderbook", sampled_at.isoformat(),
                              book.exchange_at, book.received_at, raw_ref)
            row.update(book.levels(), update_id=book.update_id, sequence=book.sequence,
                       sample_timestamp_utc=sampled_at)
            yield [row], "orderbook"
        if self.coverage_start is not None:
            row = observation(self.market, "liquidation_coverage", sampled_at.isoformat(),
                              sampled_at, sampled_at, raw_ref)
            row["coverage_start_utc"] = self.coverage_start
            yield [row], "liquidation_coverage"
            self.coverage_start = sampled_at
