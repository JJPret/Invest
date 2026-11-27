"""Bybit's supported instruments and collection adapters."""

from ..schema import BUNDLED_QUOTE_FEEDS
from . import rest, schema, stream
from .rest import SYMBOL
from .schema import VENUE

QUOTE_FEEDS = BUNDLED_QUOTE_FEEDS
