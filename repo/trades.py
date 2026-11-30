"""Storage and memory-bounded queries for normalized trade partitions."""

from collections import defaultdict
from contextlib import ExitStack, contextmanager
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from . import database
from .market_data import feed_paths, partition_date, partition_path
from .storage import atomic_destination, partition_lock


@contextmanager
def stage_trades(root, venue, market, schema, *, symbol, staging):
    """Stage validated rows in bounded batches before publishing trade partitions."""
    staging.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=staging) as directory:
        yield TradePartitions(root, venue, market, schema, Path(directory), symbol=symbol)


class TradePartitions:
    def __init__(self, root, venue, market, schema, directory, *, symbol):
        self.root, self.venue, self.market = root, venue, market
        self.symbol = symbol
        self.schema, self.directory = schema, directory
        self.actual = 0

    def load(self, rows):
        writers = {}
        pending = defaultdict(list)
        with ExitStack() as stack:
            while batch := list(islice(rows, 16_384)):
                self.actual += len(batch)
                for row in batch:
                    pending[row["exchange_timestamp_utc"].date()].append(row)
                for day, records in pending.items():
                    if day not in writers:
                        writers[day] = stack.enter_context(pq.ParquetWriter(self.directory / f"{day}.parquet", self.schema))
                    writers[day].write_table(pa.Table.from_pylist(records, schema=self.schema))
                pending.clear()

    def commit(self):
        unique, conflicts = 0, 0
        first = last = None
        with database.connection() as db:
            db.execute("SET memory_limit = '256MB'")
            db.execute("SET preserve_insertion_order = false")
            db.execute("SET temp_directory = ?", [str(self.directory / "spill")])
            for source in sorted(self.directory.glob("*.parquet")):
                expression = "read_parquet(?)"
                measure = "struct_pack(t := exchange_timestamp_utc, p := price, q := size, u := size_unit, s := side)"
                count, low, high = db.execute(
                    "SELECT count(DISTINCT record_id), min(exchange_timestamp_utc), max(exchange_timestamp_utc) "
                    f"FROM {expression}", [str(source)]).fetchone()
                duplicate_conflict = db.execute(
                    f"SELECT record_id FROM {expression} GROUP BY record_id HAVING count(DISTINCT {measure}) > 1 LIMIT 1",
                    [str(source)]).fetchone()
                if duplicate_conflict:
                    raise ValueError(f"Conflicting values for trade ID {duplicate_conflict[0]}")
                unique += count
                first = low if first is None else min(first, low)
                last = high if last is None else max(last, high)
                destination = self.root / partition_path(source.stem, self.venue, self.market, self.symbol, "trades")
                with partition_lock(destination):
                    paths = [str(source)]
                    query = f"SELECT *, 1 AS priority FROM {expression}"
                    if destination.exists():
                        paths.insert(0, str(destination))
                        conflicts += db.execute(
                            "SELECT count(DISTINCT incoming.record_id) FROM read_parquet(?) AS incoming "
                            "JOIN read_parquet(?) AS original USING (record_id) "
                            "WHERE (incoming.exchange_timestamp_utc, incoming.price, incoming.size, incoming.size_unit, incoming.side) "
                            "IS DISTINCT FROM (original.exchange_timestamp_utc, original.price, original.size, original.size_unit, original.side)",
                            [str(source), str(destination)]).fetchone()[0]
                        new = db.execute("SELECT 1 FROM read_parquet(?) ANTI JOIN read_parquet(?) USING (record_id) LIMIT 1",
                                         [str(source), str(destination)]).fetchone()
                        if not new:
                            continue
                        query = f"SELECT *, 0 AS priority FROM {expression} UNION ALL BY NAME {query}"
                    with atomic_destination(destination) as temporary:
                        db.execute(
                            "COPY (SELECT * EXCLUDE (priority) FROM (" + query + ") "
                            "QUALIFY row_number() OVER (PARTITION BY record_id ORDER BY priority) = 1 "
                            "ORDER BY exchange_timestamp_utc, record_id) TO ? (FORMAT PARQUET)",
                            [*paths, str(temporary)])
        return self.actual, unique, first, last, conflicts


def trade_counts(root, venue, market, start, end, *, symbol):
    """Count trade keys and timestamps without materializing tick archives in Python."""
    paths = [str(path) for path in feed_paths(root, market, "trades", venue=venue, symbol=symbol)
             if start.date() <= partition_date(path) <= end.date()]
    count = duplicates = 0
    first = last = None
    if paths:
        with database.connection() as db:
            db.execute("SET memory_limit = '256MB'")
            for path in paths:
                actual, distinct, lower, upper = db.execute(
                    "SELECT count(*), count(DISTINCT record_id), min(exchange_timestamp_utc), max(exchange_timestamp_utc) "
                    "FROM read_parquet(?) WHERE complete AND exchange_timestamp_utc >= ? AND exchange_timestamp_utc < ?",
                    [path, start, end],
                ).fetchone()
                count += actual
                duplicates += actual - distinct
                if actual:
                    first = lower if first is None else min(first, lower)
                    last = upper if last is None else max(last, upper)
    return count, duplicates, first, last
