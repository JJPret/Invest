"""Start market-data collection or export stored indicators."""

import sys

from . import collection, indicators


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "indicators":
        raise SystemExit(indicators.main(args[1:]))
    raise SystemExit(collection.main(args))
