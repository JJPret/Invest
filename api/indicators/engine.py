"""Derive minute-aligned indicators from one venue's processed observations."""

import argparse
from bisect import bisect_right
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import pyarrow as pa

from repo import database
from repo.market_data import feed_paths, indicator_directory, partition_date, read_feed
from repo.storage import merge_parquet, write_parquet

from ..schema import BUNDLED_QUOTE_FEEDS
from ..venues import VENUES

MINUTE = timedelta(minutes=1)
FIVE_MINUTES = 5 * MINUTE
PUBLICATION_GRACE = MINUTE
VENUE = next(iter(VENUES))


class Series:
    def __init__(self, rows, timestamp):
        self.rows = sorted(rows, key=timestamp)
        self.times = [timestamp(row) for row in self.rows]

    def at(self, timestamp, max_age, available_at=None):
        index = bisect_right(self.times, timestamp) - 1
        while index >= 0 and timestamp - self.times[index] <= max_age:
            row = self.rows[index]
            if available_at is None or row["received_timestamp_utc"] <= available_at:
                return row
            index -= 1
        return {}


def exchange_time(row):
    return row["exchange_timestamp_utc"]


def ratio(numerator, denominator):
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator


def change(current, previous):
    value = ratio(current, previous)
    return None if value is None else value - 1


def book_metrics(book):
    bids, asks = book.get("bids", []), book.get("asks", [])
    if not bids or not asks or not 0 < bids[0]["price"] < asks[0]["price"]:
        return dict(spread_usdt=None, spread_bps=None, bid_depth_btc=None, ask_depth_btc=None)
    bid, ask = bids[0]["price"], asks[0]["price"]
    return dict(spread_usdt=ask - bid, spread_bps=10_000 * (ask - bid) / ((bid + ask) / 2),
                bid_depth_btc=sum(level["size_btc"] for level in bids),
                ask_depth_btc=sum(level["size_btc"] for level in asks))


def coverage_intervals(rows, max_interval=None):
    merged = []
    for start, end in sorted((row["coverage_start_utc"], exchange_time(row)) for row in rows):
        if end <= start or (max_interval is not None and end - start > max_interval):
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(merged[-1][1], end)
        else:
            merged.append((start, end))
    return merged


def calculate(feeds, *, quote_feeds=BUNDLED_QUOTE_FEEDS, retrospective=False, at=None):
    markets = ("spot", "linear")
    candles = {market: {exchange_time(row): row for row in feeds[market, "candles"]}
               for market in markets}
    timestamps = [timestamp for rows in candles.values() for timestamp in rows]
    if not timestamps:
        return
    books = {market: Series(feeds[market, "orderbook"], lambda row: row["sample_timestamp_utc"])
             for market in markets}
    ticker = Series(feeds["linear", "ticker"], exchange_time)
    separate_quotes = {dataset: Series(feeds.get(("linear", dataset), ()), exchange_time)
                       for dataset in set(quote_feeds.values()) - {"ticker"}}
    price_bars = {
        field: {exchange_time(row): row["close"] for row in feeds.get(("linear", dataset), ())}
        for field, dataset in (("mark_price", "mark_candles"), ("index_price", "index_candles"))
    } if retrospective else {}
    interest = Series(feeds["linear", "open_interest"], exchange_time)
    funding = Series(feeds["linear", "funding"], exchange_time)
    # Legacy samples may bridge a suspended host or delayed flush.
    # A coverage interval that spans the cutoff is known by the decision
    # because the sample is recorded at its end and lasts at most the grace.
    coverage = coverage_intervals(
        (row for row in feeds["linear", "liquidation_coverage"]
         if row["received_timestamp_utc"] <= exchange_time(row)),
        PUBLICATION_GRACE,
    )
    coverage_starts = [start for start, _ in coverage]
    events = defaultdict(list)
    for row in feeds["linear", "liquidations"]:
        events[exchange_time(row).replace(second=0, microsecond=0) + MINUTE].append(row)

    timestamp = min(timestamps) + MINUTE
    end = max(timestamps) + MINUTE
    if at is not None:
        timestamp, end = max(timestamp, at), min(end, at)
    while timestamp <= end:
        opening = timestamp - MINUTE
        decision_at = timestamp + PUBLICATION_GRACE
        rest_cutoff = None if retrospective else decision_at
        bars = {market: candles[market].get(opening, {}) for market in markets}
        known_bars = {
            market: bar if bar and (rest_cutoff is None or bar["received_timestamp_utc"] <= rest_cutoff) else {}
            for market, bar in bars.items()
        }
        coverage_index = bisect_right(coverage_starts, opening) - 1
        covered = coverage_index >= 0 and coverage[coverage_index][1] >= timestamp
        reports = [row for row in events[timestamp] if row["received_timestamp_utc"] <= decision_at]
        notional = sum(row["reported_notional_usdt"] for row in reports) if reports or covered else None
        quote_volume = known_bars["linear"].get("turnover_usdt")
        tick = ticker.at(timestamp, MINUTE, decision_at)
        quotes_by_feed = {dataset: series.at(timestamp, MINUTE, decision_at)
                          for dataset, series in separate_quotes.items()}
        quotes_by_feed["ticker"] = tick
        quotes = {field: quotes_by_feed[dataset].get(field) for field, dataset in quote_feeds.items()}
        premium = change(tick.get("last_price"), quotes["index_price"])
        if retrospective:
            for field, series in price_bars.items():
                if quotes[field] is None:
                    quotes[field] = series.get(opening)
            if premium is None:
                premium = change(known_bars["linear"].get("close"), price_bars["index_price"].get(opening))
        oi = interest.at(timestamp, 2 * FIVE_MINUTES - timedelta(milliseconds=1), rest_cutoff)
        prior_oi = {}
        if oi:
            observed_at = exchange_time(oi)
            slot = observed_at.replace(minute=observed_at.minute // 5 * 5, second=0, microsecond=0)
            prior_oi = interest.at(slot - timedelta(milliseconds=1),
                                   FIVE_MINUTES - timedelta(milliseconds=1), rest_cutoff)
        settled = funding.at(timestamp, timedelta(days=1), rest_cutoff)
        intensity = ratio(notional, quote_volume) if covered else None
        result = {
            "timestamp_utc": timestamp,
            "decision_timestamp_utc": decision_at,
            # Realized market close for scoring outcomes only.
            "realized_spot_close": bars["spot"].get("close"),
            "premium": premium,
            "perp_last_price": tick.get("last_price"),
            **quotes,
            "ticker_timestamp_utc": tick.get("exchange_timestamp_utc"),
            "open_interest_btc": oi.get("open_interest_btc"),
            "open_interest_change": change(oi.get("open_interest_btc"), prior_oi.get("open_interest_btc")),
            "open_interest_timestamp_utc": oi.get("exchange_timestamp_utc"),
            "settled_funding": settled.get("settled_funding"),
            "settlement_timestamp_utc": settled.get("exchange_timestamp_utc"),
            "liquidation_covered": covered,
            "reported_liquidations": len(reports) if reports or covered else None,
            "reported_notional_usdt": notional,
            "liquidation_intensity": intensity,
            "liquidation_intensity_complete": intensity is not None,
        }
        for market in markets:
            bar = known_bars[market]
            previous = candles[market].get(opening - MINUTE, {})
            if previous and rest_cutoff is not None and previous["received_timestamp_utc"] > rest_cutoff:
                previous = {}
            book = books[market].at(timestamp, timedelta(seconds=30), decision_at)
            if retrospective:
                archived = books[market].at(timestamp, timedelta(seconds=30))
                if archived.get("record_id", "").isdecimal() and (
                    not book or archived["sample_timestamp_utc"] > book["sample_timestamp_utc"]
                ):
                    book = archived
            if book and exchange_time(book) > timestamp:
                book = {}
            metrics = dict(close=bar.get("close"), volume_btc=bar.get("volume_btc"),
                           turnover_usdt=bar.get("turnover_usdt"),
                           return_1m=change(bar.get("close"), previous.get("close")),
                           candle_timestamp_utc=bar.get("exchange_timestamp_utc"),
                           book_timestamp_utc=book.get("exchange_timestamp_utc"),
                           **book_metrics(book))
            result.update({f"{market}_{key}": value for key, value in metrics.items()})
        indicator_values = (
            "premium", "open_interest_change", "indicative_funding", "settled_funding",
            "spot_spread_bps", "linear_spread_bps", "spot_bid_depth_btc", "spot_ask_depth_btc",
            "linear_bid_depth_btc", "linear_ask_depth_btc",
        )
        result.update({f"{key}_complete": result[key] is not None for key in indicator_values})
        yield result
        timestamp += MINUTE


def load_indicators(root, start=None, end=None, *, latest=False, retrospective=False, venue=VENUE, at=None):
    provider = VENUES[venue]
    first_day = start - timedelta(days=1) if start is not None else None
    last_day = end + timedelta(days=1) if end is not None else None
    if latest and start is None and end is None:
        candle_paths = [
            path for market in ("spot", "linear")
            for path in feed_paths(root, market, "candles", venue=venue, symbol=provider.SYMBOL)
        ]
        if candle_paths:
            first_day = max(map(partition_date, candle_paths)) - timedelta(days=2)
    with database.connection() as db:
        keys = {("spot", "candles"), ("spot", "orderbook"), ("linear", "candles"),
                ("linear", "orderbook"), ("linear", "ticker"), ("linear", "open_interest"),
                ("linear", "funding"), ("linear", "liquidation_coverage"), ("linear", "liquidations")}
        keys.update(("linear", feed) for feed in provider.QUOTE_FEEDS.values())
        if retrospective:
            keys.update({("linear", "mark_candles"), ("linear", "index_candles")})
        feeds = {}
        for key in sorted(keys):
            window = None
            if at is not None:
                lookback = timedelta(days=1) if key[1] == "funding" else 4 * FIVE_MINUTES
                window = (at - lookback, at + PUBLICATION_GRACE)
                first_day, last_day = (value.date() for value in window)
            feeds[key] = read_feed(db, root, *key, first_day, last_day, venue=venue,
                                   symbol=provider.SYMBOL, window=window)
        return list(calculate(feeds, quote_feeds=provider.QUOTE_FEEDS, retrospective=retrospective, at=at))


def indicator_schema(row):
    fields = []
    for key in row:
        if key.endswith("_utc"):
            kind = pa.timestamp("ms", tz="UTC")
        elif key == "liquidation_covered" or key.endswith("_complete"):
            kind = pa.bool_()
        elif key == "reported_liquidations":
            kind = pa.int64()
        else:
            kind = pa.float64()
        fields.append((key, kind))
    return pa.schema(fields)


def write_indicators(rows, destination):
    if not rows:
        raise ValueError("No closed candles available")
    write_parquet(destination, rows, indicator_schema(rows[0]))


def publish_minute(root, venue, minute):
    rows = load_indicators(root, venue=venue, at=minute)
    if not rows:
        return
    destination = indicator_directory(root, venue) / "live" / minute.date().isoformat() / "records.parquet"
    merge_parquet(destination, rows, indicator_schema(rows[0]), key="timestamp_utc", compare_fields=rows[0].keys())
    return destination


def export_indicators(root, *, venue=VENUE):
    rows = load_indicators(root, venue=venue)
    destination = indicator_directory(root, venue) / "historical.parquet"
    write_indicators(rows, destination)
    return destination, len(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--venue", choices=VENUES, default=VENUE)
    args = parser.parse_args(argv)
    destination, count = export_indicators(args.data_dir, venue=args.venue)
    print(f"Wrote {count} UTC observations to {destination}")


class DataUnavailable(Exception):
    """The indicator API could not read the requested dashboard data."""


def dashboard_indicators(root, start=None, end=None, *, venue=VENUE):
    try:
        return load_indicators(root, start, end, latest=True, retrospective=True, venue=venue)
    except (OSError, database.DatabaseError) as error:
        raise DataUnavailable("Market data temporarily unavailable.") from error
