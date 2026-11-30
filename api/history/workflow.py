"""Discover, import, update, and audit public BTC market history."""

import argparse
import json
import logging
import math
import struct
import tarfile
import time
import zlib
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from zipfile import BadZipFile

import httpx

from repo.database import DatabaseError
from repo.market_data import archive, indicator_directory, partition_clocks, partition_path, publish
from repo.storage import load_json, partition_lock, write_csv, write_json, write_text
from repo.trades import stage_trades, trade_counts

from .. import indicators
from ..client import http_client, utc_now
from ..schema import arrow_schema, from_ms, market_row
from .archives import (
    PARSER_VERSION, Budget, BudgetExceeded, archive_lines, book_rows, catalog, csv_rows, download, probe_prefix,
)
from .coverage import (
    DAY, Observed, audit_row, day_windows, funding_gaps, intervals, midnight, millis, missing_slots, uncovered,
)
from .inventory import SERIES
from .sources import bybit, okx

LOG = logging.getLogger(__name__)
START = "2024-01-01"
UTC = timezone.utc
ADAPTERS = {"bybit": bybit, "okx": okx}
ERRORS = (ValueError, OSError, EOFError, TypeError, KeyError, IndexError, InvalidOperation, BadZipFile,
          httpx.HTTPError, DatabaseError, struct.error, tarfile.TarError, zlib.error)
OVERLAP = 3 * DAY


def parse_date(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        result = result.replace(tzinfo=UTC)
    if result.utcoffset() != timedelta(0) or result.second or result.microsecond:
        raise ValueError("Use whole-minute UTC boundaries")
    return result


def observation(series, stamp, key, values, received, reference):
    values = dict(values)
    if "sample_ms" in values:
        values["sample_timestamp_utc"] = from_ms(values.pop("sample_ms"))
    row = series.model.model_validate({
        **market_row(series.venue, "BTCUSDT", series.market, series.dataset, key, from_ms(stamp), received, reference),
        **values,
    }).model_dump()
    if "open" in row and (stamp % 60_000 or not 0 < row["low"] <= min(row["open"], row["close"])
                          <= max(row["open"], row["close"]) <= row["high"]):
        raise ValueError(f"Invalid OHLC bar at {stamp}")
    if any(row.get(field, 0) < 0 for field in ("open_interest_btc", "volume_btc", "turnover_usdt", "size")):
        raise ValueError(f"Negative market quantity at {stamp}")
    if "price" in row and (row["price"] <= 0 or row["size"] <= 0):
        raise ValueError(f"Invalid trade price or size at {stamp}")
    if series.dataset == "open_interest" and stamp % 300_000:
        raise ValueError(f"Open interest is off the 5-minute grid at {stamp}")
    return row


def observed(root, series, start, end):
    result = Observed()
    if series.dataset == "trades":
        result.count, result.duplicates, result.first, result.last = trade_counts(
            root, series.venue, series.market, start, end, symbol="BTCUSDT")
        return result
    dataset = "ticker" if series.venue == "bybit" and series.dataset == "indicative_funding" else series.dataset
    column = "sample_timestamp_utc" if dataset == "orderbook" else "exchange_timestamp_utc"
    for day, clocks in partition_clocks(root, series.market, dataset, start.date(), end.date(),
                                       venue=series.venue, symbol="BTCUSDT", column=column):
        result.add(day, clocks, start, end, dataset)
    if dataset == "liquidations":
        for day, clocks in partition_clocks(root, series.market, "liquidation_coverage", start.date(),
                                           (end + DAY).date(), venue=series.venue, symbol="BTCUSDT",
                                           column="coverage_start_utc"):
            result.add(day, clocks, start, end, "liquidation_coverage")
    return result


def scrub_url(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def rest_uri(series):
    adapter = ADAPTERS[series.venue]
    prefix = "/v5/market/" if series.venue == "bybit" else ""
    return adapter.rest.BASE_URL + prefix + adapter.PATHS[series.dataset]


class History:
    def __init__(self, args, start, end, now):
        self.args = args
        self.root = Path(args.data_dir)
        self.start, self.end, self.now = start, end, now
        self.directory = self.root / "_history"
        self.budget = Budget(int(args.budget_gb * 10**9))
        self.discovery_path = self.directory / "sources.json"
        self.discovery = load_json(self.discovery_path)
        self.selected = [s for s in SERIES if (not args.exchange or s.venue in args.exchange)
                         and (not args.market or s.market in args.market)
                         and (not args.dataset or s.dataset in args.dataset)]
        if not self.selected:
            raise ValueError("Filters selected no history series")

    def manifests(self, series, source):
        return (self.directory / "manifest" / series.venue / series.market /
                series.instrument / series.dataset / source)

    def entries(self, series):
        base = self.manifests(series, "rest_history").parent
        entries = []
        for path in sorted(base.glob("*/*.json")):
            entry = load_json(path)
            if not self.archive_partitions_present(series, entry):
                entry = {**entry, "status": "error", "error": "Manifest references missing canonical Parquet"}
            entries.append(entry)
        return entries

    def archive_partitions_present(self, series, entry):
        return all((self.root / partition_path(day, series.venue, series.market, "BTCUSDT", series.dataset)).exists()
                   for day in entry.get("stored_partitions", ()))

    def record(self, series, source, key, start, end, *, status, **values):
        path = self.manifests(series, source) / f"{key}.json"
        previous = load_json(path)
        entry = {"source_type": source, "partition": key, "requested_start": start.isoformat(),
                 "requested_end": end.isoformat(), "last_attempt": self.now.isoformat(), "status": status,
                 "attempts": previous.get("attempts", 0) + 1, "parser_version": PARSER_VERSION, **values}
        if status in ("complete_verified", "partial") and values.get("actual_records"):
            entry["last_success"] = self.now.isoformat()
        elif "last_success" in previous:
            entry["last_success"] = previous["last_success"]
        if status in ("error", "unavailable", "awaiting_publication", "partial"):
            entry["next_retry"] = (self.now + DAY).isoformat()
        write_json(path, entry)

    def capture(self, series, uri, received, payload):
        self.budget.charge(len(json.dumps(payload, separators=(",", ":")).encode("utf-8")))
        return archive(self.root, series.dataset, series.market, {
            "source_type": "rest_history", "source_uri": uri, "parser_version": PARSER_VERSION, "response": payload,
        }, received, venue=series.venue, symbol="BTCUSDT")

    def probe_rest(self, client, series, start, end, *, short=True):
        adapter = ADAPTERS[series.venue]
        stamps = [stamp for rows, _, _ in adapter.pages(
            client, series, millis(start), millis(end), lambda p, _: p.get("retMsg") or p.get("msg"), probe=short)
                  for stamp, _ in rows]
        return {"status": "available" if stamps else "empty", "earliest": from_ms(min(stamps)) if stamps else None,
                "latest": from_ms(max(stamps)) if stamps else None}

    def bounds(self, client, series):
        if series.venue != "okx" or series.dataset != "open_interest":
            return self.start
        latest = self.now.replace(second=0, microsecond=0) + timedelta(minutes=1)
        recent = latest - timedelta(minutes=5 * 1441)
        probe = self.probe_rest(client, series, recent, latest, short=False)
        self.discovery.setdefault(series.label, {})["rest_retention_probe"] = probe
        oldest = probe["earliest"]
        if oldest and oldest > self.start and not self.probe_rest(client, series, recent - DAY, oldest)["earliest"]:
            return max(self.start, oldest)
        return self.start

    def discover(self, *, plan=False):
        for series in self.selected:
            LOG.info("Checking public sources for %s", series.label)
            details = {"dataset": series.label, "inventory_note": series.limitation, "checked": self.now}
            if series.rest:
                details["rest_uri"] = rest_uri(series)
                with http_client(ADAPTERS[series.venue].rest.BASE_URL) as client:
                    opening_window = timedelta(seconds=2 * series.seconds) if series.seconds else DAY
                    for key, lower, upper in (("start_probe", self.start, min(self.start + opening_window, self.end)),
                                              ("end_probe", max(self.start, self.end - DAY), self.end)):
                        try:
                            details[key] = self.probe_rest(client, series, lower, upper)
                        except ERRORS as error:
                            details[key] = {"status": "error", "error": str(error)}
                    if series.venue == "okx" and series.dataset == "open_interest":
                        try:
                            self.bounds(client, series)
                            details["rest_retention_probe"] = self.discovery[series.label]["rest_retention_probe"]
                        except ERRORS as error:
                            details["retention_error"] = str(error)
            if series.archive:
                with http_client("", timeout=30) as client:
                    try:
                        self.discover_archive(client, series, details, plan)
                    except ERRORS as error:
                        details["archive_error"] = str(error)
            self.discovery[series.label] = details
            print(json.dumps(details, default=str), flush=True)
        write_json(self.discovery_path, self.discovery)

    def discover_archive(self, client, series, details, plan):
        spans = [(self.start, self.end)]
        if series.venue == "okx" and not plan and self.end - self.start > 14 * DAY:
            spans = [(max(self.start, datetime(year, 1, 1, tzinfo=UTC)),
                      min(self.end, datetime(year, 1, 10, tzinfo=UTC)))
                     for year in range(self.start.year, self.end.year + 1)]
            spans.append((max(self.start, self.end - 7 * DAY), self.end))
        files = {a.name: a for lo, hi in spans if lo < hi for a in catalog(client, series, lo, hi)}
        assets = sorted(files.values(), key=lambda a: a.date)
        samples = self.samples(client, series, assets, all_years=series.dataset == "orderbook")
        self.describe_catalog(details, assets, samples, spans == [(self.start, self.end)])

    def samples(self, client, series, assets, *, all_years):
        representatives = {}
        for asset in assets:
            representatives.setdefault(asset.date.year if all_years else 0, asset)
        results = []
        for asset in representatives.values():
            try:
                results.append(probe_prefix(client, asset, series))
            except ERRORS as error:
                results.append({"file": asset.name, "error": str(error)})
        return results

    def describe_catalog(self, details, assets, samples, full_range):
        sizes = [s["archive_bytes"] for s in samples if s.get("archive_bytes")]
        known = sum(asset.size or 0 for asset in assets)
        unknown = sum(asset.size is None for asset in assets)
        estimate = (int(known + unknown * sum(sizes) / len(sizes)) if unknown and sizes else
                    known if not unknown else None)
        details.update(files=len(assets), first=assets[0].date if assets else None,
                       last=assets[-1].date if assets else None, catalog_range_complete=full_range,
                       estimated_bytes=estimate, archive_samples=samples)
        expanded = [s["expanded_prefix_bytes"] / s["prefix_bytes"] for s in samples if s.get("prefix_bytes")]
        rates = [s["prefix_bytes"] / s["prefix_seconds"] for s in samples if s.get("prefix_seconds")]
        if estimate and expanded:
            details.update(estimated_expanded_bytes=int(estimate * sum(expanded) / len(expanded)),
                           estimated_transfer_seconds=int(estimate / (sum(rates) / len(rates))) if rates else None)
        processing = [s["prefix_bytes"] / s["prefix_parse_seconds"] for s in samples if s.get("prefix_parse_seconds")]
        if estimate and processing:
            details.update(estimated_replay_seconds=int(estimate / (sum(processing) / len(processing))),
                           estimated_daily_samples=86_400 // self.args.cadence)

    def commit(self, series, rows):
        if not rows:
            return 0, []
        dirty = self.directory / "dirty" / series.venue
        new_markers = {}
        for day in {r["exchange_timestamp_utc"].date().isoformat() for r in rows}:
            marker = dirty / f"{day}.json"
            if not marker.exists():
                write_json(marker, {"changed": self.now})
                new_markers[day] = marker
        results = publish(self.root, rows, arrow_schema(series.model), preserve_existing=True)
        for day, marker in new_markers.items():
            if not results[day][0]:
                marker.unlink()
        added = sum(value[0] for value in results.values())
        conflicts = [key for value in results.values() for key in value[1]]
        if conflicts:
            LOG.warning("%s retained %d pre-existing canonical values; IDs in manifest", series.label, len(conflicts))
        return added, conflicts

    def import_rest(self, client, series):
        before = observed(self.root, series, self.start, self.end)
        start = self.bounds(client, series)
        if start > self.start:
            self.record(series, "rest_history", "retention", self.start, min(start, self.end),
                        status="unavailable", explanation="Rolling retention; earlier boundary returned no observations")
        # The archive is the primary OKX funding source; REST covers the rolling tail.
        if series.venue == "okx" and series.dataset == "funding":
            if not self.probe_rest(client, series, self.start, min(self.start + DAY, self.end))["earliest"]:
                start = max(start, self.now.replace(second=0, microsecond=0) - 90 * DAY)
        windows = []
        for day, lower, upper in day_windows(start, self.end):
            slots = before.slots.get(day, set())
            overlap = before.last and before.last - OVERLAP < upper and lower <= before.last
            recheck = self.args.force_recheck or (
                self.args.action == "update" and (upper > self.end - OVERLAP or overlap))
            gaps = (missing_slots(lower, upper, slots, series.seconds)[2] if series.seconds else
                    funding_gaps(lower, upper, slots))
            if gaps or recheck:
                windows.append((millis(lower), millis(upper)))
        requests = [(from_ms(a), from_ms(b)) for a, b in windows]
        if series.dataset == "funding":
            requests = []
            for a, b in intervals(windows):
                lower, upper = from_ms(a), from_ms(b)
                while lower < upper:
                    end = min(upper, lower + 30 * DAY)
                    requests.append((lower, end))
                    lower = end
        for lower, upper in requests:
            slots = set().union(*(before.slots.get(day, set()) for day, _, _ in day_windows(lower, upper)))
            expected = missing_slots(lower, upper, slots, series.seconds)[0] if series.seconds else None
            key = lower.strftime("%Y%m%dT%H%M")
            if upper - lower > DAY:
                key += upper.strftime("-%Y%m%dT%H%M")
            try:
                self.rest_partition(client, series, key, lower, upper, slots, expected)
            except BudgetExceeded:
                raise
            except ERRORS as error:
                LOG.warning("%s %s: %s", series.label, key, error)
                if isinstance(error, httpx.TransportError) or (
                        isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (403, 429)):
                    break

    def rest_partition(self, client, series, key, lower, upper, slots, expected):
        references = []
        used = self.budget.used
        uri = rest_uri(series)

        def capture(body, received):
            reference = self.capture(series, uri, received, body)
            references.append(reference)
            return reference

        rows = {}
        actual = 0
        try:
            provider = ADAPTERS[series.venue]
            for page, received, ref in provider.pages(client, series, millis(lower), millis(upper), capture):
                for stamp, values in page:
                    row = observation(series, stamp, str(stamp), values, received, ref)
                    if stamp in rows and any(rows[stamp][k] != row[k] for k in values):
                        raise ValueError(f"Conflicting values from the endpoint at {stamp}")
                    rows[stamp] = row
                    actual += 1
            added, conflicts = self.commit(series, list(rows.values()))
        except ERRORS as error:
            self.record(series, "rest_history", key, lower, upper, status="error", error=str(error),
                        source_uri=uri, raw_references=references, bytes=self.budget.used - used)
            raise
        gaps = (funding_gaps(lower, upper, set(rows) | slots) if expected is None
                else missing_slots(lower, upper, slots | set(rows), series.seconds)[2])
        status = "complete_verified" if rows and not gaps and not conflicts else "partial" if rows else "unavailable"
        self.record(series, "rest_history", key, lower, upper, status=status, expected_records=expected,
                    actual_records=actual, unique_records=len(rows), added=added, conflicts=conflicts,
                    first=from_ms(min(rows)) if rows else None, last=from_ms(max(rows)) if rows else None,
                    gap_count=len(gaps), gaps_ms=gaps, bytes=self.budget.used - used, source_uri=uri,
                    raw_references=references, explanation="Source returned no observations" if not rows else "")
        if rows:
            LOG.info("%s %s read %s, added %s, %s", series.label, key, len(rows), added, status)

    def archive_needed(self, series, asset, start, end, mode):
        if self.args.force_recheck:
            return True
        state = load_json(self.manifests(series, "exchange_archive") / f"{asset.name}.json")
        covers = (state and datetime.fromisoformat(state["requested_start"]) <= start
                  and end <= datetime.fromisoformat(state["requested_end"]))
        if (not covers or state.get("status") not in ("complete_verified", "partial")
                or not self.archive_partitions_present(series, state)):
            return True
        if series.dataset == "orderbook":
            return (state.get("cadence") != self.args.cadence or (mode == "full" and not state.get("retained"))
                    or (self.args.action == "update" and state["status"] == "partial" and end > self.end - OVERLAP))
        return series.dataset == "candles" and state["status"] == "partial" and end > self.end - OVERLAP

    def import_archives(self, client, series, mode):
        before = observed(self.root, series, self.start, self.end)
        ranges = []
        for day, start, end in day_windows(self.start, self.end):
            slots = before.slots.get(day, set())
            if not self.args.force_recheck:
                if series.dataset == "candles" and not missing_slots(start, end, slots, 60)[2]:
                    continue
                if series.dataset == "funding" and not funding_gaps(start, end, slots):
                    continue
                if (series.dataset == "orderbook" and mode == "features"
                        and not missing_slots(start, end, slots, 60)[2]):
                    continue
            ranges.append((millis(start), millis(end)))
        ranges = intervals(ranges)
        files = {a.name: a for lo, hi in ranges for a in catalog(client, series, from_ms(lo), from_ms(hi))}
        assets = sorted(files.values(), key=lambda a: a.date)
        pending = []
        covered = []
        for asset in assets:
            lo, hi = asset.span(series)
            start, end = max(lo, self.start), min(hi, self.end)
            if start < end:
                covered.append((millis(start), millis(end)))
                if self.archive_needed(series, asset, start, end, mode):
                    pending.append((asset, start, end))
        if series.dataset == "orderbook" and pending:
            samples = self.samples(client, series, [item[0] for item in pending], all_years=True)
            details = self.discovery.setdefault(series.label, {})
            self.describe_catalog(details, assets, samples, ranges == [(millis(self.start), millis(self.end))])
            LOG.info("%s estimated compressed transfer %s bytes across %d catalog files",
                     series.label, details["estimated_bytes"], len(assets))
            if not any("archive_bytes" in sample for sample in samples):
                raise ValueError(f"No valid representative book samples: {samples}")
        for asset, start, end in pending:
            try:
                try:
                    self.import_asset(client, series, asset, start, end, mode)
                except httpx.HTTPStatusError as error:
                    if series.venue != "okx" or error.response.status_code not in (403, 404):
                        raise
                    latest = next((a for a in catalog(client, series, start, end) if a.name == asset.name), None)
                    if latest is None:
                        raise
                    self.import_asset(client, series, latest, start, end, mode)
            except BudgetExceeded:
                raise
            except ERRORS as error:
                self.record(series, "exchange_archive", asset.name, start, end, status="error",
                            source_uri=scrub_url(asset.url), error=str(error))
                LOG.warning("%s %s: %s", series.label, asset.name, error)
        for lo, hi in ranges:
            for a, b in uncovered(lo, hi, covered):
                start, end = from_ms(a), from_ms(b)
                lag = 3 * DAY if series.dataset == "orderbook" else 2 * DAY
                published_by = self.now - lag
                if series.archive == "3" or (series.venue, series.market, series.dataset) == ("bybit", "spot", "trades"):
                    clock = okx.UTC8 if series.venue == "okx" else UTC
                    published_by = published_by.astimezone(clock).replace(
                        day=1, hour=0, minute=0, second=0, microsecond=0)
                cutoff = max(start, min(end, published_by))
                for lower, upper, status in ((start, cutoff, "unavailable"), (cutoff, end, "awaiting_publication")):
                    if lower < upper:
                        self.record(series, "catalog", f"{lower:%Y%m%dT%H%M}-{upper:%Y%m%dT%H%M}", lower, upper,
                                    status=status, explanation="No matching file in the public catalog")

    def contract_multiplier(self, client, series, start, end):
        if series.venue != "okx" or series.market != "linear":
            return Decimal(1), []
        candle = replace(series, dataset="candles")
        handles = []
        ratios = set()
        for boundary in (start + timedelta(minutes=5), start + (end - start) / 2, end):
            payload, received, _ = okx.rest.fetch(
                client, ("candles", "linear", rest_uri(candle),
                         {"instId": series.instrument, "bar": "1m", "after": millis(boundary), "limit": 5}),
                lambda p, _: p.get("msg"),
            )
            handles.append(self.capture(candle, rest_uri(candle), received, payload))
            for row in payload["data"]:
                if millis(start) <= int(row[0]) < millis(end) and row[-1] == "1" and Decimal(row[5]) > 0:
                    ratios.add(Decimal(row[6]) / Decimal(row[5]))
        if len(ratios) != 1 or min(ratios) <= 0:
            raise ValueError(f"Historical BTC per contract missing or inconsistent: {sorted(ratios)}")
        return next(iter(ratios)), handles

    def import_asset(self, client, series, asset, start, end, mode):
        stats = {"source_rows": 0}
        uri = scrub_url(asset.url)
        multiplier, evidence = (self.contract_multiplier(client, series, *asset.span(series))
                                if series.dataset == "orderbook" else (Decimal(1), []))
        with download(client, asset, self.directory / "staging", self.budget) as (path, sizes):
            received = utc_now()
            raw = {"source_type": "exchange_archive", "source_uri": uri, "source_file": asset.name,
                   "parser_version": PARSER_VERSION, "historical_unit_evidence": evidence,
                   "btc_per_size_unit": str(multiplier), **sizes}
            if series.dataset == "trades":
                return self.import_trades(path, asset, series, start, end, received, raw, sizes, stats)
            started = time.monotonic()
            with archive_lines(path, asset) as (lines, expanded):
                if series.dataset == "orderbook":
                    stream = book_rows(lines, series, millis(start), millis(end), self.args.cadence, multiplier, stats)
                else:
                    stream = csv_rows(lines, series, stats)
                rows = [(stamp, key, values) for stamp, key, values in stream if millis(start) <= stamp < millis(end)]
            stats["parse_seconds"] = round(time.monotonic() - started, 3)
            if not stats["source_rows"]:
                raise ValueError("Archive contains no market rows")
            if mode == "full":
                target = self.root / series.venue / "raw" / f"{series.market}-BTCUSDT" / series.dataset / "historical"
                target.mkdir(parents=True, exist_ok=True)
                kept = target / f"{sizes['sha256']}-{asset.name}"
                if not kept.exists():
                    path.replace(kept)
                raw["retained_archive"] = kept.relative_to(self.root).as_posix()
            reference = archive(self.root, series.dataset, series.market, raw, received, venue=series.venue, symbol="BTCUSDT")
            unique = {}
            for stamp, key, fields in rows:
                row = observation(series, stamp, key, fields, received, reference)
                if key in unique and unique[key] != row:
                    raise ValueError(f"Conflicting records for {key} in {asset.name}")
                unique[key] = row
            added, conflicts = self.commit(series, list(unique.values()))
        if "contract_ratios" in stats:
            stats["contract_ratios"] = sorted(stats["contract_ratios"])
        expected = None
        if series.dataset == "orderbook":
            stats["cadence"] = self.args.cadence
            sample_starts = {int(key) - self.args.cadence * 1000 for key in unique}
            expected, _, gaps = missing_slots(start, end, sample_starts, self.args.cadence)
        elif series.dataset == "candles":
            expected, _, gaps = missing_slots(start, end, {stamp for stamp, _, _ in rows}, 60)
        else:
            gaps = funding_gaps(start, end, {stamp for stamp, _, _ in rows})
        status = ("complete_verified" if rows and not gaps and not conflicts and not stats.get("no_sequence")
                  and not stats.get("sequence_or_time_gaps") and not stats.get("invalid_books") else "partial")
        self.record(series, "exchange_archive", asset.name, start, end, status=status, **sizes, **stats,
                    expanded_bytes=expanded, actual_records=len(rows), unique_records=len(unique), raw_reference=reference,
                    source_uri=uri, retained="retained_archive" in raw, added=added, conflicts=conflicts,
                    stored_partitions=sorted({str(row["exchange_timestamp_utc"].date()) for row in unique.values()}),
                    expected_records=expected, gap_count=len(gaps), gaps_ms=gaps,
                    first=from_ms(min(stamp for stamp, _, _ in rows)) if rows else None,
                    last=from_ms(max(stamp for stamp, _, _ in rows)) if rows else None)
        LOG.info("%s %s read %d source rows, added %d, %s", series.label, asset.name, stats["source_rows"], added, status)

    def import_trades(self, path, asset, series, start, end, received, raw, sizes, stats):
        reference = archive(self.root, series.dataset, series.market, raw, received, venue=series.venue, symbol="BTCUSDT")
        with stage_trades(self.root, series.venue, series.market, arrow_schema(series.model),
                          symbol="BTCUSDT", staging=self.directory / "staging") as staged:
            with archive_lines(path, asset) as (lines, expanded):
                rows = (observation(series, stamp, key, values, received, reference)
                        for stamp, key, values in csv_rows(lines, series, stats)
                        if millis(start) <= stamp < millis(end))
                staged.load(rows)
            if not stats["source_rows"]:
                raise ValueError("Empty trade archive")
            actual, unique, first, last, conflicts = staged.commit()
            stored_partitions = sorted(path.stem for path in staged.directory.glob("*.parquet"))
        self.record(series, "exchange_archive", asset.name, start, end, status="partial" if conflicts else "complete_verified",
                    expanded_bytes=expanded, actual_records=actual, unique_records=unique, first=first, last=last,
                    conflicts=conflicts, source_uri=raw["source_uri"], raw_reference=reference,
                    stored_partitions=stored_partitions, **sizes, **stats)

    def run(self):
        jobs = []
        for series in self.selected:
            if series.archive and series.dataset == "funding":
                jobs.append((series, "archive"))
            if series.rest:
                jobs.append((series, "rest"))
        for series in self.selected:
            if series.dataset == "candles" and series.archive:
                jobs.append((series, "archive"))
            if series.dataset == "orderbook" and self.args.l2_mode != "off":
                jobs.append((series, "archive"))
            if series.dataset == "trades" and (self.args.include_trades or "trades" in (self.args.dataset or [])):
                jobs.append((series, "archive"))
        self.directory.mkdir(parents=True, exist_ok=True)
        failed = False
        with partition_lock(self.directory / "workflow"):
            for partial in (self.directory / "staging").glob("archive-*.part"):
                partial.unlink(missing_ok=True)
            for series, kind in jobs:
                LOG.info("Checking missing partitions for %s via %s", series.label, kind)
                try:
                    base = ADAPTERS[series.venue].rest.BASE_URL if kind == "rest" else ""
                    with http_client(base, timeout=45) as client:
                        if kind == "rest":
                            self.import_rest(client, series)
                        else:
                            self.import_archives(client, series, self.args.l2_mode if series.dataset == "orderbook" else "features")
                except BudgetExceeded as error:
                    source = "rest_history" if kind == "rest" else "exchange_archive"
                    self.record(series, source, "budget", self.start, self.end, status="unverified",
                                explanation=str(error))
                    LOG.warning("%s. Rerun to resume missing partitions.", error)
                    failed = True
                    break
                except ERRORS as error:
                    source = "rest_history" if kind == "rest" else "exchange_archive"
                    self.record(series, source, "workflow", self.start, self.end, status="error", error=str(error))
                    LOG.warning("%s: %s", series.label, error)
                    failed = True
            write_json(self.discovery_path, self.discovery)
            LOG.info("Accounted download volume: %s bytes", f"{self.budget.used:,}")
            rows = self.audit()
        return int(failed or any(row["status"] == "error" for row in rows))

    def audit(self):
        rows = [audit_row(series, self.start, self.end, observed(self.root, series, self.start, self.end),
                          self.entries(series), self.discovery.get(series.label, {}), self.args.cadence)
                for series in self.selected]
        self.directory.mkdir(parents=True, exist_ok=True)
        write_csv(self.directory / "coverage.csv", rows)
        header = ["# BTC historical coverage", "", f"UTC range [{self.start.isoformat()}, {self.end.isoformat()})",
                  "", "Exact missing intervals, source attempts and estimates are in coverage.csv and the manifest.", "",
                  "| Series | Status | First UTC | Last UTC | Rows | Gaps | Verified archive files | Notes |",
                  "| --- | --- | --- | --- | ---: | ---: | ---: | --- |"]
        table = [f"| {r['exchange']}/{r['market']}/{r['dataset']} | {r['status']} | {r['earliest']} | "
                 f"{r['latest']} | {r['records']:,} | {r['gap_count']} | {r['source_files_validated']} | {r['notes']} |"
                 for r in rows]
        write_text(self.directory / "DATA_COVERAGE.md", "\n".join(header + table) + "\n")
        print(f"Coverage written to {self.directory / 'DATA_COVERAGE.md'}", flush=True)
        return rows

    def regenerate(self):
        for venue in sorted({s.venue for s in self.selected}):
            dirty = self.directory / "dirty" / venue
            with partition_lock(self.directory / "workflow"):
                markers = sorted(dirty.glob("*.json"))
                days = {date.fromisoformat(path.stem) for path in markers}
                targets = {value + delta for value in days for delta in (timedelta(0), DAY)}
                if not self.args.changed_only:
                    targets.update(day for day, _, _ in day_windows(self.start, self.end))
                for day in sorted(targets):
                    lower = midnight(day)
                    rows = indicators.load_indicators(self.root, day, day, retrospective=True, venue=venue)
                    rows = [row for row in rows if lower <= row["timestamp_utc"] < lower + DAY]
                    if rows:
                        destination = indicator_directory(self.root, venue) / "backfilled" / str(day) / "records.parquet"
                        indicators.write_indicators(rows, destination)
                for path in markers:
                    path.unlink(missing_ok=True)
            print(f"{venue}: refreshed {len(targets)} retrospective indicator partitions")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("discover", "plan", "run", "update", "audit", "indicators"))
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--exchange", "--venue", choices=ADAPTERS, action="append")
    parser.add_argument("--market", choices=("spot", "linear"), action="append")
    parser.add_argument("--dataset", choices=sorted({s.dataset for s in SERIES}), action="append")
    parser.add_argument("--from", dest="start", default=START)
    parser.add_argument("--to", dest="end", default="latest")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true", help="Resume missing partitions (the default)")
    parser.add_argument("--budget-gb", "--max-download-gb", type=float)
    parser.add_argument("--l2-mode", choices=("off", "features", "snapshots", "full"), default="off")
    parser.add_argument("--snapshot-seconds", type=int, choices=(10, 20, 30), default=20)
    parser.add_argument("--include-trades", action="store_true")
    parser.add_argument("--force-recheck", action="store_true")
    parser.add_argument("--changed-only", action="store_true")
    args = parser.parse_args(argv)
    started = time.monotonic()
    now = utc_now()
    latest = now.replace(second=0, microsecond=0)
    try:
        start = parse_date(args.start)
        end = latest if args.end == "latest" else min(parse_date(args.end), latest)
    except ValueError as error:
        parser.error(str(error))
    if not parse_date(START) <= start < end:
        parser.error("Select an ordered UTC range beginning on or after 2024-01-01")
    if args.l2_mode == "full" and args.budget_gb is None and args.action in ("run", "update") and not args.dry_run:
        parser.error("Full L2 retention requires an explicit download budget")
    args.budget_gb = 2 if args.budget_gb is None else args.budget_gb
    if not math.isfinite(args.budget_gb) or args.budget_gb <= 0:
        parser.error("Download budget must be finite and positive")
    args.cadence = args.snapshot_seconds if args.l2_mode == "snapshots" else 60
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        job = History(args, start, end, now)
        if args.action in ("discover", "plan") or args.dry_run:
            job.discover(plan=args.action != "discover")
            job.audit()
        elif args.action == "audit":
            job.audit()
        elif args.action == "indicators":
            job.regenerate()
        else:
            return job.run()
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as error:
        LOG.error("%s", error)
        return 1
    finally:
        if args.action in ("run", "update") and not args.dry_run:
            elapsed = timedelta(seconds=int(time.monotonic() - started))
            print(f"Total backfill time {elapsed}", flush=True)
    return 0

