"""Generic file storage with atomic publication and caller-defined keys."""

import gzip
import json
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


def read_parquet(path):
    with pq.ParquetFile(path) as source:
        return source.read().to_pylist()


def write_parquet(path, records, schema):
    with atomic_destination(path) as temporary:
        pq.write_table(pa.Table.from_pylist(list(records), schema=schema), temporary)


def merge_parquet(path, records, schema, *, key, compare_fields):
    """Upsert one partition. Its caller coordinates exclusive writers."""
    incoming = {row[key]: row for row in records}
    existing = read_parquet(path) if Path(path).exists() else []
    rows = {row[key]: row for row in existing}
    changed = {
        identity: row for identity, row in incoming.items()
        if identity not in rows or any(row.get(field) != rows[identity].get(field) for field in compare_fields)
    }
    if changed:
        rows.update(changed)
        write_parquet(path, rows.values(), schema)


