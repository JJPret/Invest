"""Run continuous market-data collection for all configured providers."""

import argparse
import logging
import math
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime
from pathlib import Path
from threading import Event

from pydantic import ValidationError

from repo import database
from repo.market_data import archive, publish

from .. import indicators
from ..client import HTTPError, http_client, stream_with_reconnect, utc_now
from ..schema import arrow_schema
from .sources import PROVIDERS

LOG = logging.getLogger(__name__)


def next_poll(utc_seconds, cadence, offset=5):
    """Return the next scheduled UTC slot after the given publication offset."""
    return ((utc_seconds - offset) // cadence + 1) * cadence + offset


class MarketCollector:
    """Archive provider payloads and publish normalized records as they arrive."""

    def __init__(self, root, providers=PROVIDERS):
        self.root = Path(root)
        self.providers = tuple(providers)

    def _archive(self, provider, dataset, market, payload, received):
        return archive(self.root, dataset, market, payload, received,
                       venue=provider.VENUE, symbol=provider.SYMBOL)

    def _publish(self, provider, market, rows, dataset, reference):
        model = provider.schema.OUTPUT_MODELS[dataset]
        valid = []
        for row in rows:
            try:
                record = model.model_validate(row)
            except ValidationError as error:
                LOG.error("Skipped invalid %s %s/%s row in %s: %s", provider.VENUE, market, dataset,
                          reference, error.errors(include_input=False, include_url=False))
                continue
            if (record.exchange, record.symbol, record.market_type, record.raw_ref) != (
                provider.VENUE, provider.SYMBOL, market, reference
            ):
                LOG.error("Skipped inconsistent %s %s/%s row in %s", provider.VENUE, market, dataset, reference)
                continue
            valid.append(record.model_dump())
        publish(self.root, valid, arrow_schema(model))
        return valid

    def collect_rest(self, provider, client, feed, start=None, end=None):
        dataset, market, *_ = feed
        payload, received, reference = provider.rest.fetch(
            client, feed[:4], lambda body, timestamp: self._archive(
                provider, dataset, market, body, timestamp
            )
        )
        rows = list(provider.schema.parse_records(payload, dataset, market, received, reference))
        if start is not None:
            rows = [row for row in rows if start <= row["exchange_timestamp_utc"] < end]
        rows = self._publish(provider, market, rows, dataset, reference)
        if not rows and start is None:
            LOG.warning("No valid %s %s/%s observations in %s", provider.VENUE, market, dataset, reference)
        LOG.info("%s %s/%s stored %d observations", provider.VENUE, market, dataset, len(rows))
        return payload, rows

    def backfill(self, provider, client, feed, start, end):
        def collect_page(page):
            payload, rows = self.collect_rest(provider, client, page, start, end)
            return payload, len(rows)

        return provider.rest.backfill(feed, start, end, collect_page)

    def _poll_rest(self, provider, stop, deadline, *, once, base_url):
        feeds = provider.rest.FEEDS
        due = [0.0] * len(feeds)
        failed = False
        with http_client(base_url or provider.rest.BASE_URL) as client:
            while not stop.is_set() and time.monotonic() < deadline:
                for index, feed in enumerate(feeds):
                    now = time.time()
                    if now < due[index]:
                        continue
                    if stop.is_set() or time.monotonic() >= deadline:
                        break
                    due[index] = next_poll(now, feed[-1])
                    try:
                        self.collect_rest(provider, client, feed)
                    except (HTTPError, ValueError, KeyError, TypeError, OSError):
                        failed = True
                        LOG.exception("Collection failed for %s %s/%s", provider.VENUE, feed[1], feed[0])
                if once:
                    return not failed
                stop.wait(max(0, min(min(due) - time.time(), deadline - time.monotonic())))
        return not failed if once else True

    def collect_stream(self, provider, base_url, market, cadence, deadline, stop):
        return stream_with_reconnect(
            provider.stream.endpoint(market, base_url),
            lambda socket: self._consume(provider, socket, market, cadence, deadline, stop),
            deadline, stop, label=f"{provider.VENUE}/{market}",
        )

    def _calculate_live(self, stop, deadline):
        # Let stream workers flush messages received before the decision cutoff.
        next_run = next_poll(time.time(), 60, offset=35)
        while not stop.wait(max(0, min(next_run - time.time(), deadline - time.monotonic()))):
            if time.monotonic() >= deadline:
                break
            minute = utc_now().replace(second=0, microsecond=0) - indicators.PUBLICATION_GRACE
            for provider in self.providers:
                try:
                    if indicators.publish_minute(self.root, provider.VENUE, minute) is not None:
                        LOG.info("%s indicators stored for %s", provider.VENUE, minute.isoformat())
                except (OSError, ValueError, database.DatabaseError):
                    LOG.exception("Could not publish %s indicators for %s", provider.VENUE, minute)
            next_run = next_poll(time.time(), 60, offset=35)
        return True

    def _consume(self, provider, socket, market, cadence, deadline, stop):
        stream = provider.stream.create(market, lambda payload, received: self._archive(
            provider, "instrument", market, payload, received
        ))
        topics = stream.subscribe(socket)
        batch = []
        last_reference = None
        now = time.monotonic()
        next_sample = now + cadence
        next_ping = now + stream.ping_interval
        last_response = now
        last_loop_utc = utc_now()

        def flush(sampled_at=None):
            nonlocal last_reference
            if batch:
                last_reference = self._archive(provider, provider.stream.RAW_DATASET, market, batch, utc_now())
                for rows, dataset in stream.decode_batch(batch, last_reference):
                    self._publish(provider, market, rows, dataset, last_reference)
                batch.clear()
            if sampled_at is not None:
                for rows, dataset in stream.sample(sampled_at, last_reference, cadence):
                    self._publish(provider, market, rows, dataset, last_reference)

        try:
            while not stop.is_set() and (now := time.monotonic()) < deadline:
                loop_utc = utc_now()
                if (loop_utc - last_loop_utc).total_seconds() > cadence:
                    raise TimeoutError("WebSocket reader paused; coverage is uncertain")
                last_loop_utc = loop_utc
                if now - last_response > stream.silence_timeout:
                    raise TimeoutError("WebSocket stream is silent")
                if now >= next_ping:
                    stream.ping(socket)
                    next_ping = now + stream.ping_interval
                if now >= next_sample:
                    flush(loop_utc)
                    next_sample += cadence
                try:
                    timeout = max(0, min(1, min(next_sample, next_ping, deadline) - now))
                    message = stream.receive(socket, timeout)
                except TimeoutError:
                    continue
                received = utc_now()
                last_response = time.monotonic()
                batch.append({"received": received.isoformat(), "message": message})
                if stream.observe(message, received):
                    LOG.info("%s %s subscribed to %s", provider.VENUE, market, topics)
        finally:
            flush()

    def run(self, *, mode="all", cadence=20, duration=math.inf, once=False, base_url=None):
        if once and mode == "websocket":
            raise ValueError("One-off runs are only supported for REST polling")
        if once:
            mode = "rest"
        stop = Event()
        deadline = time.monotonic() + duration
        worker_count = sum(
            int(mode != "websocket" and bool(provider.rest.FEEDS))
            + (len(provider.stream.MARKETS) if mode != "rest" else 0)
            for provider in self.providers
        )
        if not worker_count:
            raise ValueError("No collection feeds configured")
        with ThreadPoolExecutor(max_workers=worker_count + (mode == "all")) as pool:
            jobs = set()
            for provider in self.providers:
                if mode != "websocket" and provider.rest.FEEDS:
                    jobs.add(pool.submit(self._poll_rest, provider, stop, deadline, once=once, base_url=base_url))
                if mode != "rest":
                    for market in provider.stream.MARKETS:
                        jobs.add(pool.submit(self.collect_stream, provider, base_url, market, cadence, deadline, stop))
            if mode == "all":
                jobs.add(pool.submit(self._calculate_live, stop, deadline))
            ok = True
            try:
                while jobs:
                    done, jobs = wait(jobs, timeout=1, return_when=FIRST_COMPLETED)
                    for job in done:
                        ok = job.result() and ok
            except KeyboardInterrupt:
                return 130
            finally:
                stop.set()
        return int(not ok)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="Use 'python -m api history --help' for batch backfill or 'python -m api indicators --help' for exports.")
    parser.add_argument("mode", choices=("all", "rest", "websocket"), default="all", nargs="?")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--venue", choices=[provider.VENUE for provider in PROVIDERS], action="append",
                        help="Limit collection to a venue. Repeat to select multiple venues.")
    parser.add_argument("--base-url", help="Override the endpoint in REST-only or WebSocket-only mode")
    parser.add_argument("--cadence", type=int, choices=range(10, 31), default=20)
    parser.add_argument("--duration", type=float, default=math.inf, help="Limit runtime in seconds for a smoke test")
    parser.add_argument("--once", action="store_true", help="Poll every REST feed once")
    parser.add_argument("--backfill-start", type=datetime.fromisoformat)
    parser.add_argument("--backfill-end", type=datetime.fromisoformat)
    args = parser.parse_args(argv)
    start, end = args.backfill_start, args.backfill_end
    history = start is not None or end is not None
    if history and (args.once or args.mode == "websocket" or start is None or end is None
                    or any(value.utcoffset() is None or value.utcoffset().total_seconds() != 0
                           for value in (start, end)) or not start < end <= utc_now()):
        parser.error("Backfill requires two ordered past UTC timestamps and cannot use --once or WebSocket mode")
    if args.once and args.mode == "websocket":
        parser.error("--once is for REST polling")
    if not args.duration > 0:
        parser.error("--duration must be positive")
    mode = "rest" if args.once or history else args.mode
    providers = [provider for provider in PROVIDERS if not args.venue or provider.VENUE in args.venue]
    if args.base_url and (mode == "all" or len(providers) != 1):
        parser.error("--base-url requires a single provider and a single transport")

    logging.Formatter.converter = time.gmtime
    logging.basicConfig(level=logging.INFO, format="%(asctime)sZ %(levelname)s %(message)s")
    collector = MarketCollector(args.data_dir, providers)
    if history:
        for provider in collector.providers:
            with http_client(args.base_url or provider.rest.BASE_URL) as client:
                for feed in provider.rest.FEEDS:
                    if feed[0] in provider.rest.HISTORY_DATASETS:
                        count = collector.backfill(provider, client, feed, start, end)
                        LOG.info("Backfilled %s %s/%s with %d observations", provider.VENUE, feed[1], feed[0], count)
        return 0
    return collector.run(mode=mode, cadence=args.cadence, duration=args.duration,
                         once=args.once, base_url=args.base_url)
