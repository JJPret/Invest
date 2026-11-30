"""Pydantic output contracts and compatible Parquet schemas for market data."""

from datetime import datetime, timezone
from functools import cache
from typing import Literal, get_args, get_origin

import pyarrow as pa
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

BUNDLED_QUOTE_FEEDS = dict.fromkeys(("mark_price", "index_price", "indicative_funding"), "ticker")


class MarketObservation(BaseModel):
    """Common identity, timestamps, and provenance for a normalized observation."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    exchange: str = Field(description="Provider identifier, such as bybit or okx.")
    market_type: Literal["spot", "linear"] = Field(description="Spot or USDT-margined perpetual market.")
    symbol: str = Field(description="Normalized instrument symbol, currently BTCUSDT.")
    dataset: str = Field(description="Dataset name used in the processed storage path.")
    exchange_timestamp_utc: AwareDatetime = Field(description="Exchange time in UTC, interpreted by dataset.")
    received_timestamp_utc: AwareDatetime = Field(description="Time the collector received the input, in UTC.")
    raw_ref: str = Field(description="Raw archive path relative to the collection data root.")
    record_id: str = Field(min_length=1, description="Upsert key within a venue, instrument, dataset, and UTC date.")
    schema_version: Literal[1] = Field(description="Version of the normalized record format.")
    complete: Literal[True] = Field(description="Observation passed the collector's completeness checks.")


class Candle(MarketObservation):
    """One closed one-minute bar. Exchange time is the bar's opening time."""

    dataset: Literal["candles"] = Field(description="Closed one-minute trade candles.")
    open: float = Field(description="Opening price in USDT per BTC.")
    high: float = Field(description="Highest price in USDT per BTC.")
    low: float = Field(description="Lowest price in USDT per BTC.")
    close: float = Field(description="Closing price in USDT per BTC.")
    volume_btc: float = Field(description="Traded quantity in BTC during the minute.")
    turnover_usdt: float = Field(description="Traded quote volume in USDT during the minute.")


class Ticker(MarketObservation):
    """Last traded price observed through a venue's ticker endpoint."""

    dataset: Literal["ticker"] = Field(description="Periodically polled ticker.")
    last_price: float = Field(description="Most recent traded price in USDT per BTC.")


class MarkPrice(MarketObservation):
    """Perpetual mark price observed at the exchange timestamp."""

    dataset: Literal["mark_price"] = Field(description="Standalone mark-price feed.")
    mark_price: float = Field(description="Venue's perpetual mark price in USDT per BTC.")


class IndexPrice(MarketObservation):
    """Underlying reference index observed at the exchange timestamp."""

    dataset: Literal["index_price"] = Field(description="Standalone price index feed.")
    index_price: float = Field(description="Underlying BTC/USDT index in USDT per BTC.")


class IndicativeFunding(MarketObservation):
    """Indicative perpetual funding rate observed at the exchange timestamp."""

    dataset: Literal["indicative_funding"] = Field(description="Standalone indicative funding feed.")
    indicative_funding: float = Field(description="Indicative funding as a decimal fraction, for example 0.0001 for 0.01%.")


class OpenInterest(MarketObservation):
    """Outstanding perpetual open interest at the exchange timestamp."""

    dataset: Literal["open_interest"] = Field(description="Open-interest observations for the perpetual.")
    open_interest_btc: float = Field(description="Outstanding open interest, expressed in BTC.")


class SettledFunding(MarketObservation):
    """Actual funding for a completed settlement. Exchange time is settlement time."""

    dataset: Literal["funding"] = Field(description="Settled perpetual funding history.")
    settled_funding: float = Field(description="Realized funding rate as a decimal fraction.")


class HistoricalPriceBar(MarketObservation):
    """Closed one-minute reference-price bar; exchange time is its opening."""

    dataset: Literal["mark_candles", "index_candles"]
    open: float
    high: float
    low: float
    close: float


class Trade(MarketObservation):
    """Exchange trade print, with native size and an explicit size unit."""

    dataset: Literal["trades"]
    price: float
    size: float
    size_unit: Literal["BTC", "contracts"]
    side: Literal["Buy", "Sell"]


class PriceLevel(BaseModel):
    """One price and displayed quantity in a book snapshot."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    price: float = Field(description="Price of this level in USDT per BTC.")
    size_btc: float = Field(description="Displayed quantity at this level in BTC.")


class OrderBook(MarketObservation):
    """Sampled order book. Exchange time belongs to the latest applied book update."""

    dataset: Literal["orderbook"] = Field(description="Reconstructed order-book samples.")
    bids: list[PriceLevel] = Field(description="Up to 50 displayed bid levels, highest price first.")
    asks: list[PriceLevel] = Field(description="Up to 50 displayed ask levels, lowest price first.")
    update_id: int = Field(description="Venue's book update identifier.")
    sequence: int = Field(description="Venue's book sequence identifier.")
    sample_timestamp_utc: AwareDatetime = Field(description="UTC time at which the collector sampled the book.")


class Liquidation(MarketObservation):
    """Reported liquidation for the perpetual. Exchange time is the report's event time."""

    dataset: Literal["liquidations"] = Field(description="Reported perpetual liquidation events.")
    side: Literal["Buy", "Sell"] = Field(description="Venue-specific side. See the provider's output model.")
    size_btc: float = Field(description="Reported liquidation quantity in BTC.")
    bankruptcy_price: float = Field(description="Venue's reported liquidation price in USDT per BTC.")
    reported_notional_usdt: float = Field(description="Reported liquidation quantity times the reported price, in USDT.")


class LiquidationCoverage(MarketObservation):
    """Collector-generated subscription interval. Exchange and receipt times are the interval end."""

    dataset: Literal["liquidation_coverage"] = Field(description="Intervals with an active liquidation subscription.")
    coverage_start_utc: AwareDatetime = Field(description="UTC start of the subscription interval.")


ARROW_TYPES = {
    str: pa.string(), float: pa.float64(), int: pa.int64(), bool: pa.bool_(),
    AwareDatetime: pa.timestamp("ms", tz="UTC"),
}


def arrow_type(annotation):
    origin = get_origin(annotation)
    if origin is Literal:
        return ARROW_TYPES[type(get_args(annotation)[0])]
    if origin is list:
        return pa.list_(arrow_type(get_args(annotation)[0]))
    if annotation in ARROW_TYPES:
        return ARROW_TYPES[annotation]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return pa.struct(list(arrow_schema(annotation)))
    raise TypeError(f"No Arrow type for {annotation}")


@cache
def arrow_schema(model):
    """Derive the stored columns from a model, preserving the existing version field width."""
    return pa.schema([
        (name, pa.int16() if name == "schema_version" else arrow_type(field.annotation))
        for name, field in model.model_fields.items()
    ])


def from_ms(value):
    """Convert an exchange timestamp in Unix milliseconds to UTC."""
    return datetime.fromtimestamp(int(value) / 1000, timezone.utc)


def market_row(venue, symbol, market, dataset, key, exchange_at, received, raw_ref):
    return dict(exchange=venue, market_type=market, symbol=symbol, dataset=dataset,
                record_id=str(key), exchange_timestamp_utc=exchange_at, received_timestamp_utc=received,
                raw_ref=raw_ref, schema_version=1, complete=True)
