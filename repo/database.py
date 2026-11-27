"""DuckDB connections and Parquet queries."""

import duckdb

DatabaseError = duckdb.Error


def connection(path=":memory:", *, read_only=False):
    db = duckdb.connect(str(path), read_only=read_only)
    try:
        db.execute("SET TimeZone = 'UTC'")
    except Exception:
        db.close()
        raise
    return db


def query_rows(db, query, parameters=()):
    cursor = db.execute(query, parameters)
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


