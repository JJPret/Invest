"""Public OKX BTC/USDT spot and USDT perpetual feeds."""

from . import rest, schema, stream
from .schema import SYMBOL, VENUE

QUOTE_FEEDS = {field: field for field in ("mark_price", "index_price", "indicative_funding")}
