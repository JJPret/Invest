"""Map Bybit messages into the provider's Pydantic output contracts."""

from typing import Literal

from pydantic import Field

from api.schema import (
    Candle, Liquidation, LiquidationCoverage, OpenInterest, OrderBook, SettledFunding, Ticker, market_row,
)
from api.venues.bybit import SYMBOL, VENUE

from .rest import parse_records as decode_rest_records
from .websocket import decode_liquidations



class BybitTicker(Ticker):
    """Bundled perpetual ticker. Exchange time is the Bybit response time."""

    mark_price: float = Field(description="Bybit markPrice, in USDT per BTC.")
    index_price: float = Field(description="Bybit indexPrice, in USDT per BTC.")
    indicative_funding: float = Field(description="Bybit ticker fundingRate as a decimal fraction.")


class BybitLiquidation(Liquidation):
    """A liquidation reported by Bybit's allLiquidation stream."""

    side: Literal["Buy", "Sell"] = Field(description="Bybit S, the liquidated position side. Buy denotes a long.")


OUTPUT_MODELS = {
    "candles": Candle,
    "ticker": BybitTicker,
    "open_interest": OpenInterest,
    "funding": SettledFunding,
    "orderbook": OrderBook,
    "liquidations": BybitLiquidation,
    "liquidation_coverage": LiquidationCoverage,
}


def observation(market, dataset, key, exchange_at, received, raw_ref):
    return market_row(VENUE, SYMBOL, market, dataset, key, exchange_at, received, raw_ref)


def parse_records(payload, dataset, market, received, raw_ref):
    for timestamp, key, fields in decode_rest_records(payload, dataset, market, source=raw_ref):
        yield {**observation(market, dataset, key, timestamp, received, raw_ref), **fields}


def liquidation_rows(message, received, raw_ref):
    for timestamp, key, fields in decode_liquidations(message):
        yield {**observation("linear", "liquidations", key, timestamp, received, raw_ref), **fields}
