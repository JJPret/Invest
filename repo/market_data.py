"""Store and query each venue's raw, processed, and indicator data separately."""

from collections import defaultdict
from datetime import date, timezone
from pathlib import Path

from . import database, storage


def archive(root, dataset, market, payload, received_at, *, venue, symbol):
    root = Path(root)
    received_at = received_at.astimezone(timezone.utc)
    directory = root / venue / "raw" / f"{market}-{symbol}" / dataset / received_at.date().isoformat()
    envelope = {"received_timestamp_utc": received_at.isoformat(), "payload": payload}
    return storage.append_json_gzip(directory, envelope).relative_to(root).as_posix()


def partition_path(day, venue, market, symbol, dataset):
    return Path(venue) / "processed" / f"{market}-{symbol}" / dataset / str(day) / "records.parquet"


def indicator_directory(root, venue):
    return Path(root) / venue / "indicators"


def publish(root, records, schema):
    partitions = defaultdict(list)
    for row in records:
        day = row["exchange_timestamp_utc"].astimezone(timezone.utc).date()
        path = partition_path(day, row["exchange"], row["market_type"], row["symbol"], row["dataset"])
        partitions[path].append(row)
    fields = set(schema.names) - {"received_timestamp_utc", "raw_ref"}
    for path, rows in partitions.items():
        storage.merge_parquet(Path(root) / path, rows, schema, key="record_id", compare_fields=fields)


def feed_pattern(market, dataset, *, venue, symbol):
    return partition_path("*", venue, market, symbol, dataset).as_posix()


def feed_paths(root, market, dataset, *, venue, symbol):
    return storage.find_files(root, feed_pattern(market, dataset, venue=venue, symbol=symbol))


def partition_date(path):
    return date.fromisoformat(path.parent.name)


def read_feed(db, root, market, dataset, first_day=None, last_day=None, *, venue, symbol, window=None):
    files = [
        str(path) for path in feed_paths(root, market, dataset, venue=venue, symbol=symbol)
        if (first_day is None or partition_date(path) >= first_day)
        and (last_day is None or partition_date(path) <= last_day)
    ]
    if not files:
        return []
    query = "SELECT * FROM read_parquet(?, hive_partitioning=false) WHERE complete"
    parameters = [files]
    if window is not None:
        query += " AND exchange_timestamp_utc BETWEEN ? AND ?"
        parameters.extend(window)
    return database.query_rows(db, query + " ORDER BY exchange_timestamp_utc, record_id", parameters)


def load_feed(root, market, dataset, first_day=None, last_day=None, *, venue, symbol):
    """Load an existing market dataset from Parquet."""
    with database.connection() as db:
        return read_feed(db, root, market, dataset, first_day, last_day, venue=venue, symbol=symbol)
