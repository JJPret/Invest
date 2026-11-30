"""Public imports for market data collection."""

import sys

from .live import collection
from .live.sources import PROVIDERS, bybit, okx

# Keep the original Python import paths pointing to the relocated modules.
sys.modules[f"{__name__}.collection"] = collection
for _provider in PROVIDERS:
    _prefix = f"{__name__}.{_provider.VENUE}"
    sys.modules[_prefix] = _provider
    for _name in ("rest", "schema", "stream", "websocket"):
        if hasattr(_provider, _name):
            sys.modules[f"{_prefix}.{_name}"] = getattr(_provider, _name)
