"""Public archive discovery, bounded downloads, and streaming validation."""

import codecs
import csv
import gzip
import hashlib
import io
import json
import re
import shutil
import struct
import tarfile
import time
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from ..order_book import apply_levels, top_levels, validate_sides
from .sources import bybit, okx

DAY = timedelta(days=1)
UTC = timezone.utc
ARCHIVE_HOSTS = {"quote-saver.bycsi.com", "public.bybit.com", "static.okx.com", "www.okx.com"}
PARSER_VERSION = 1


@dataclass(frozen=True)
class Asset:
    date: date
    monthly: bool
    name: str
    url: str
    size: int | None

    def span(self, series):
        clock = okx.UTC8 if series.venue == "okx" and series.dataset != "orderbook" else UTC
        start = datetime.combine(self.date, datetime.min.time(), clock)
        next_day = ((self.date.replace(day=28) + 4 * DAY).replace(day=1) if self.monthly else self.date + DAY)
        end = datetime.combine(next_day, datetime.min.time(), clock)
        return start.astimezone(UTC), end.astimezone(UTC)


def check_url(url):
    parsed = urlsplit(str(url))
    if parsed.scheme != "https" or parsed.hostname not in ARCHIVE_HOSTS or parsed.username or parsed.password:
        raise ValueError(f"Unexpected public archive host: {parsed.hostname}")
    return str(url)


def catalog(client, series, start, end):
    if series.venue == "bybit":
        for item in bybit.catalog(client, series):
            asset = Asset(*item)
            lower, upper = asset.span(series)
            if lower < end and start < upper:
                yield asset
        return
    clock = UTC if series.dataset == "orderbook" else okx.UTC8
    first = start.astimezone(clock).date()
    last = (end - timedelta(microseconds=1)).astimezone(clock).date()
    window = 8 * DAY
    if series.archive == "3":
        first, last = first.replace(day=1), last.replace(day=1)
        window = 90 * DAY
    while first <= last:
        boundary = min(first + window, last)
        assets = {}
        for module in series.archive.split("/"):
            if len(assets) >= (boundary - first).days + 1:
                break
            for item in okx.catalog(client, series, module, first, boundary):
                asset = Asset(*item)
                if first <= asset.date <= boundary:
                    assets.setdefault(asset.date, asset)
            time.sleep(0.42)
        yield from sorted(assets.values(), key=lambda asset: asset.date)
        first = boundary + DAY
        if series.archive == "3":
            first = (boundary.replace(day=28) + 4 * DAY).replace(day=1)


class BudgetExceeded(ValueError):
    pass


class Budget:
    def __init__(self, limit):
        self.limit = limit
        self.used = 0

    def check(self, size):
        if size > self.limit - self.used:
            raise BudgetExceeded(f"Download budget exhausted ({self.used:,} bytes consumed, {size:,} needed)")

    def charge(self, size):
        self.check(size)
        self.used += size


@contextmanager
def download(client, asset, directory, budget):
    directory.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with NamedTemporaryFile(dir=directory, prefix="archive-", suffix=".part", delete=False) as file:
        path = Path(file.name)
    digest = hashlib.sha256()
    size = 0
    try:
        with client.stream("GET", check_url(asset.url), headers={"Accept-Encoding": "identity"},
                           follow_redirects=True) as response:
            response.raise_for_status()
            check_url(response.url)
            length = response.headers.get("content-length")
            expected = int(length) if length is not None else asset.size
            if response.status_code != 200:
                raise ValueError(f"Expected full archive response, got HTTP {response.status_code}")
            if expected is not None:
                budget.check(expected)
                if expected + 64 * 1024**2 > shutil.disk_usage(directory).free:
                    raise BudgetExceeded("Insufficient free disk space for archive and output")
            with path.open("wb") as file:
                for chunk in response.iter_raw(chunk_size=256 * 1024):
                    budget.charge(len(chunk))
                    size += len(chunk)
                    if shutil.disk_usage(directory).free < 64 * 1024**2:
                        raise BudgetExceeded("Disk space reserve reached during download")
                    file.write(chunk)
                    digest.update(chunk)
            if not size or (length is not None and size != int(length)):
                raise ValueError("Empty or truncated archive response")
        yield path, {"bytes": size, "sha256": digest.hexdigest(), "download_seconds": round(time.monotonic() - started, 3)}
    finally:
        path.unlink(missing_ok=True)


def member_name(name, asset):
    if Path(name).name != name or not name.endswith((".csv", ".data", ".jsonl")):
        raise ValueError(f"Unexpected archive member {name!r} in {asset.name}")


@contextmanager
def archive_lines(path, asset):
    with path.open("rb") as file:
        magic = file.read(4)
    if asset.name.endswith(".zip") and magic == b"PK\x03\x04":
        with zipfile.ZipFile(path) as archive:
            item, = archive.infolist()
            member_name(item.filename, asset)
            with archive.open(item) as source:
                yield io.TextIOWrapper(source, encoding="utf-8-sig"), item.file_size
    elif asset.name.endswith(".tar.gz") and magic[:2] == b"\x1f\x8b":
        with gzip.open(path, "rb") as expanded:
            with tarfile.open(fileobj=expanded, mode="r|") as archive:
                item = archive.next()
                if not item or not item.isfile():
                    raise ValueError("Expected a regular file in the order-book archive")
                member_name(item.name, asset)
                with archive.extractfile(item) as source:
                    yield codecs.iterdecode(source, "utf-8-sig"), item.size
                if archive.next() is not None:
                    raise ValueError("Unexpected extra tar member")
            while expanded.read(256 * 1024):
                pass  # Check the gzip trailer even after the end of the tar.
    elif asset.name.endswith(".csv.gz") and magic[:2] == b"\x1f\x8b":
        with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as source:
            yield source, None
    else:
        raise ValueError(f"Invalid archive magic in {asset.name}")


def csv_rows(lines, series, stats):
    reader = csv.DictReader(lines)
    if not reader.fieldnames:
        raise ValueError("Missing CSV header")
    reader.fieldnames = [re.split(r"[\s(（/\u4e00-\u9fff]", name.strip())[0] for name in reader.fieldnames]
    for row in reader:
        stats["source_rows"] += 1
        if series.venue == "okx" and row["instrument_name"] != series.instrument:
            raise ValueError("Wrong instrument in OKX archive")
        if series.dataset == "candles":
            stamp = int(row["open_time"])
            if row["vol"] and series.market == "linear" and Decimal(row["vol"]) > 0:
                ratios = stats.setdefault("contract_ratios", set())
                ratios.add(str((Decimal(row["vol_ccy"]) / Decimal(row["vol"])).normalize()))
            if row["confirm"] != "1":
                stats["unconfirmed"] = stats.get("unconfirmed", 0) + 1
                continue
            yield stamp, str(stamp), {**{key: row[key] for key in ("open", "high", "low", "close")},
                                     "volume_btc": row["vol" if series.market == "spot" else "vol_ccy"],
                                     "turnover_usdt": row["vol_quote"]}
        elif series.dataset == "funding":
            stamp = int(row["funding_time"])
            yield stamp, str(stamp), {"settled_funding": row["funding_rate"]}
        elif series.venue == "okx":
            stamp = int(row["created_time"])
            yield stamp, row["trade_id"], {"price": row["price"], "size": row["size"],
                                           "side": row["side"].title(),
                                           "size_unit": "BTC" if series.market == "spot" else "contracts"}
        else:
            if row.get("symbol", "BTCUSDT") != "BTCUSDT":
                raise ValueError("Wrong instrument in Bybit trades archive")
            raw = Decimal(row.get("timestamp") or row["time"])
            stamp = int(raw * 1000 if raw < 10**11 else raw)
            identity = row.get("trdMatchID") or row.get("tradeId") or row.get("trade_id") or row.get("id")
            if not identity:
                raise ValueError("Bybit trade ID missing")
            if series.market == "spot" and "id" in row:
                # Monthly CSV IDs can be file-local. Combine the ID with its trade time.
                identity = f"{stamp}:{identity}"
            yield stamp, identity, {"price": row["price"], "size": row.get("size") or row.get("volume") or row["qty"],
                                    "side": row["side"].title(), "size_unit": "BTC"}


def book_rows(lines, series, start, end, seconds, multiplier, stats):
    decode = bybit.book_message if series.venue == "bybit" else okx.book_message
    interval = seconds * 1000
    sample = (start // interval + 1) * interval
    previous = previous_id = previous_seq = None
    bids, asks = {}, {}
    valid = False

    def snapshot():
        nonlocal valid
        if valid and previous is not None and 0 <= sample - previous <= 30_000:
            try:
                validate_sides(bids, asks)
                levels = top_levels(bids, asks, btc_per_unit=multiplier)
                if len(levels["bids"]) == len(levels["asks"]) == 50:
                    return previous, str(sample), {
                        **levels, "update_id": previous_id if previous_id is not None else -1,
                        "sequence": previous_seq if previous_seq is not None else -1, "sample_ms": sample,
                    }
                stats["shallow_samples"] = stats.get("shallow_samples", 0) + 1
            except ValueError:
                stats["invalid_books"] = stats.get("invalid_books", 0) + 1
                valid = False
        return None

    for line in lines:
        if not line.strip():
            continue
        stamp, fresh, bid, ask, update, sequence, link = decode(json.loads(line), series)
        stats["source_rows"] += 1
        if sequence is None or (series.venue == "okx" and not fresh and link is None):
            stats["no_sequence"] = True
        regressed = previous is not None and stamp < previous
        gap = previous is not None and (
            regressed or stamp - previous > 30_000 or (not fresh and valid and
            ((series.venue == "bybit" and (update != previous_id + 1 or sequence <= previous_seq))
             or (link is not None and link != previous_seq))))
        if gap:
            valid = False
            stats["sequence_or_time_gaps"] = stats.get("sequence_or_time_gaps", 0) + 1
        while sample <= min(stamp, end):
            if row := snapshot():
                yield row
            sample += interval
        if fresh and not regressed:
            bids.clear()
            asks.clear()
            valid = True
        if valid:
            try:
                apply_levels(bids, bid)
                apply_levels(asks, ask)
            except (ValueError, InvalidOperation):
                valid = False
                stats["invalid_books"] = stats.get("invalid_books", 0) + 1
        previous = max(previous, stamp) if previous is not None else stamp
        previous_id, previous_seq = update, sequence
    while sample <= end and previous is not None and sample <= previous + 30_000:
        if row := snapshot():
            yield row
        sample += interval


def probe_prefix(client, asset, series, limit=256 * 1024):
    """Read a bounded prefix for schema and size inspection, never for durable imports."""
    started = time.monotonic()
    with client.stream("GET", check_url(asset.url),
                       headers={"Range": f"bytes=0-{limit - 1}", "Accept-Encoding": "identity"},
                       follow_redirects=True) as response:
        response.raise_for_status()
        check_url(response.url)
        blocks = []
        remaining = limit
        for chunk in response.iter_raw(chunk_size=min(32 * 1024, limit)):
            blocks.append(chunk[:remaining])
            remaining -= len(blocks[-1])
            if remaining <= 0:
                break
        data = b"".join(blocks)
        size = response.headers.get("content-range", "").rpartition("/")[2]
        size = int(size) if size.isdigit() else int(response.headers.get("content-length", "0")) or asset.size
    if data.startswith(b"PK\x03\x04"):
        header = struct.unpack("<4s5H3L2H", data[:30])
        offset = 30 + header[-2] + header[-1]
        if header[3] == 8:
            prefix = zlib.decompressobj(-15).decompress(data[offset:], 8 * 1024**2)
        elif header[3] == 0:
            prefix = data[offset:]
        else:
            raise ValueError("Unsupported ZIP prefix compression")
    elif data.startswith(b"\x1f\x8b"):
        prefix = zlib.decompressobj(31).decompress(data, 8 * 1024**2)
        if asset.name.endswith(".tar.gz") and prefix[257:262] == b"ustar":
            prefix = prefix[512:]
    else:
        raise ValueError("Unknown archive prefix")
    lines = prefix.decode("utf-8-sig", errors="replace").splitlines()[:-1]
    if not lines:
        raise ValueError("No complete rows in archive prefix")
    result = {"file": asset.name, "archive_bytes": size, "prefix_bytes": len(data),
              "expanded_prefix_bytes": len(prefix), "prefix_lines": len(lines),
              "prefix_seconds": round(time.monotonic() - started, 3)}
    if series.dataset != "orderbook":
        result["header"] = next(csv.reader(lines[:1]))
        stats = {"source_rows": 0}
        sample = list(csv_rows(lines[:6], series, stats))
        result["validated_prefix_rows"] = len(sample)
        result["unconfirmed_prefix_rows"] = stats.get("unconfirmed", 0)
    else:
        stamp, fresh, bid, ask, _, sequence, _ = (bybit if series.venue == "bybit" else okx).book_message(
            json.loads(lines[0]), series)
        bids, asks = {}, {}
        apply_levels(bids, bid)
        apply_levels(asks, ask)
        validate_sides(bids, asks)
        if not fresh or min(len(bids), len(asks)) < 50:
            raise ValueError("Archive prefix has no valid initial 50-level snapshot")
        start, end = asset.span(series)
        stats = {"source_rows": 0}
        started_replay = time.monotonic()
        book = list(book_rows(lines, series, int(start.timestamp() * 1000),
                              min(int(end.timestamp() * 1000), stamp + 300_000), 10, 1, stats))
        result.update(initial_snapshot_ms=stamp, sequence_exposed=sequence is not None,
                      validated_prefix_samples=len(book), prefix_book_gaps=stats.get("sequence_or_time_gaps", 0),
                      prefix_parse_seconds=round(time.monotonic() - started_replay, 4))
    return result

