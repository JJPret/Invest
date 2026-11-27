"""Price-level mechanics shared by exchange stream adapters."""

from decimal import Decimal


def apply_levels(levels, changes):
    """Apply absolute sizes, where a zero size removes the price level."""
    for price, size, *_ in changes:
        price, size = Decimal(price), Decimal(size)
        if not price.is_finite() or not size.is_finite() or price <= 0 or size < 0:
            raise ValueError("invalid order book level")
        if size:
            levels[price] = size
        else:
            levels.pop(price, None)


def validate_sides(bids, asks):
    if not bids or not asks or max(bids) >= min(asks):
        raise ValueError("empty or crossed order book")


def top_levels(bids, asks, *, btc_per_unit=1):
    """Return the sorted best 50 levels on each side, with sizes in BTC."""
    return {
        side: [{"price": float(price), "size_btc": float(levels[price] * btc_per_unit)}
               for price in sorted(levels, reverse=side == "bids")[:50]]
        for side, levels in (("bids", bids), ("asks", asks))
    }
