"""Map OKX messages into the provider's Pydantic output contracts."""

import logging
import math
from typing import Literal

from pydantic import Field

from api.schema import (
    Candle, IndexPrice, IndicativeFunding, Liquidation, LiquidationCoverage, MarkPrice, OpenInterest,
    OrderBook, SettledFunding, Ticker, from_ms, market_row,
)
from .rest import INSTRUMENTS

VENUE = "okx"
SYMBOL = "BTCUSDT"
LOG = logging.getLogger(__name__)
FIELDS = {
    "candles": ("open", "high", "low", "close", "volume_btc", "turnover_usdt"),
    "ticker": ("last_price",),
    "mark_price": ("mark_price",),
    "index_price": ("index_price",),
    "indicative_funding": ("indicative_funding",),
    "open_interest": ("open_interest_btc",),
    "funding": ("settled_funding",),
}
REST_VALUES = {
    "ticker": ("ts", "last"),
    "mark_price": ("ts", "markPx"),
    "index_price": ("ts", "idxPx"),
    "indicative_funding": ("ts", "fundingRate"),
    "open_interest": ("ts", "oiCcy"),
    "funding": ("fundingTime", "realizedRate"),
}


class OkxLiquidation(Liquidation):
    """A reported BTC-USDT-SWAP event from OKX's limited liquidation feed."""

    side: Literal["Buy", "Sell"] = Field(description="The reported order side, from OKX side. Position side is in raw posSide.")
    size_btc: float = Field(description="OKX sz in contracts multiplied by the instrument's BTC per contract.")
    bankruptcy_price: float = Field(description="OKX bkPx, the liquidation mark price in USDT per BTC.")


OUTPUT_MODELS = {
    "candles": Candle,
    "ticker": Ticker,
    "mark_price": MarkPrice,
    "index_price": IndexPrice,
    "indicative_funding": IndicativeFunding,
    "open_interest": OpenInterest,
    "funding": SettledFunding,
    "orderbook": OrderBook,
    "liquidations": OkxLiquidation,
    "liquidation_coverage": LiquidationCoverage,
}


def observation(market, dataset, key, exchange_at, received, raw_ref):
    return market_row(VENUE, SYMBOL, market, dataset, key, exchange_at, received, raw_ref)


def parse_records(payload, dataset, market, received, raw_ref):
    for row in payload["data"]:
        try:
            if dataset == "candles":
                timestamp, opening, high, low, close, volume, volume_currency, turnover, complete = row
                if complete != "1":
                    continue
                values = (opening, high, low, close, volume if market == "spot" else volume_currency, turnover)
            else:
                instrument = INSTRUMENTS["spot" if dataset == "index_price" else market]
                if row["instId"] != instrument:
                    raise ValueError("Unexpected OKX instrument")
                clock, field = REST_VALUES[dataset]
                timestamp, values = row[clock], (row[field],)
            measures = dict(zip(FIELDS[dataset], map(float, values), strict=True))
            if not all(map(math.isfinite, measures.values())):
                raise ValueError("Nonfinite OKX measure")
            exchange_at = from_ms(timestamp)
        except (TypeError, ValueError, KeyError, OverflowError, OSError):
            LOG.exception("Skipping invalid OKX %s/%s record in %s", market, dataset, raw_ref)
            continue
        key = int(timestamp)
        yield {**observation(market, dataset, key, exchange_at, received, raw_ref), **measures}
