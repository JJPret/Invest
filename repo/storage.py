"""Generic file storage with atomic publication and caller-defined keys."""

import csv
import gzip
import json
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq


def find_files(root, pattern):
    return sorted(path for path in Path(root).glob(pattern) if path.is_file())


@contextmanager
def atomic_destination(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{uuid4().hex}.tmp")
    try:
        yield temporary
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def append_json_gzip(directory, value):
    path = Path(directory) / f"{uuid4().hex}.jsonl.gz"
    with atomic_destination(path) as temporary:
        with gzip.open(temporary, "wt", encoding="utf-8") as file:
            file.write(json.dumps(value, separators=(",", ":")) + "\n")
    return path


def read_json_gzip(path):
    with gzip.open(path, "rt", encoding="utf-8") as file:
        return json.load(file)


def write_text(path, content):
    with atomic_destination(path) as temporary:
        temporary.write_text(content, encoding="utf-8")


def write_json(path, value):
    write_text(path, json.dumps(value, default=str, separators=(",", ":")) + "\n")


def load_json(path):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write_csv(path, rows):
    with atomic_destination(path) as temporary:
        with temporary.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)


def read_parquet(path, *, columns=None):
    with pq.ParquetFile(path) as source:
        return source.read(columns=columns).to_pylist()


def write_parquet(path, records, schema):
    with atomic_destination(path) as temporary:
        pq.write_table(pa.Table.from_pylist(list(records), schema=schema), temporary)


@contextmanager
def partition_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(".writer.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield


def merge_parquet(path, records, schema, *, key, compare_fields, preserve_existing=False):
    """Upsert one partition under an exclusive lock and return changes and conflicts."""
    incoming = {row[key]: row for row in records}
    with partition_lock(path):
        existing = read_parquet(path) if Path(path).exists() else []
        rows = {row[key]: row for row in existing}
        changed = {
            identity: row for identity, row in incoming.items()
            if identity not in rows or any(row.get(field) != rows[identity].get(field) for field in compare_fields)
        }
        conflicts = [identity for identity in changed if identity in rows]
        if preserve_existing:
            for identity in conflicts:
                del changed[identity]
        if changed:
            rows.update(changed)
            values = rows.values()
            if preserve_existing:
                values = sorted(values, key=lambda row: (row["exchange_timestamp_utc"], row[key]))
            write_parquet(path, values, schema)
    return len(changed), conflicts


