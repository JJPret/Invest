"""Source inventory for the independent BTC history workflow."""

from dataclasses import dataclass

from ..schema import Candle, HistoricalPriceBar, OpenInterest, OrderBook, SettledFunding, Trade
from ..venues import bybit, okx


@dataclass(frozen=True)
class Series:
    venue: str
    market: str
    dataset: str
    seconds: int | None
    model: type | None = None
    rest: bool = False
    archive: str = ""
    limitation: str = ""

    @property
    def instrument(self):
        if self.venue == "bybit":
            return bybit.SYMBOL
        return okx.INSTRUMENTS[self.market]

    @property
    def label(self):
        return f"{self.venue}/{self.market}/{self.dataset}"


def inventory():
    for venue in ("bybit", "okx"):
        for market in ("spot", "linear"):
            yield Series(venue, market, "candles", 60, Candle, True, "2" if venue == "okx" else "")
        for dataset in ("mark_candles", "index_candles"):
            yield Series(venue, "linear", dataset, 60, HistoricalPriceBar, True)
        yield Series(venue, "linear", "open_interest", 300, OpenInterest, True,
                     limitation="Rolling 1,440 observations at 5m" if venue == "okx" else "")
        yield Series(venue, "linear", "funding", None, SettledFunding, True, "3" if venue == "okx" else "",
                     "Variable settlement interval; no fixed expected count")
        for market in ("spot", "linear"):
            yield Series(venue, market, "orderbook", 60, OrderBook, archive="6/4" if venue == "okx" else "books",
                         limitation="Sample coverage; legacy OKX files lack sequence IDs" if venue == "okx" else
                         "Sample coverage; spot listing starts in April 2025" if market == "spot" else "Sample coverage")
            yield Series(venue, market, "trades", None, Trade, archive="1" if venue == "okx" else "trades",
                         limitation="Optional tick prints; event count has no known denominator")
            yield Series(venue, market, "ticker", 60,
                         limitation="Historical exchange ticker snapshots have no verified free source")
        yield Series(venue, "linear", "indicative_funding", 60,
                     limitation="Only genuine locally captured observations are established")
        yield Series(venue, "linear", "liquidations", None,
                     limitation="Only local reported events and subscription coverage are established")


SERIES = tuple(inventory())
