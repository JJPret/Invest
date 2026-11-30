"""Start market-data collection or export stored indicators."""

import sys

from . import indicators
from .live import collection


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "history":
        from . import history

        raise SystemExit(history.main(args[1:]))
    if args and args[0] == "indicators":
        raise SystemExit(indicators.main(args[1:]))
    raise SystemExit(collection.main(args))
