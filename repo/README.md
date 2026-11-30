# Repository and persistence

The repository manages storage and retrieval. Exchange integration, collection, and indicator calculation belong to the [API](../api/README.md). Hypothesis-specific rules belong in [investigate](../investigate/README.md).

| File | Responsibilities and interfaces |
| --- | --- |
| [storage.py](storage.py) | Generic gzip and Parquet read/write helpers and atomic text, JSON, and CSV output. `atomic_destination()` publishes completed temporary files. `merge_parquet()` upserts rows using caller-supplied keys and comparison columns. |
| [database.py](database.py) | `connection()` opens DuckDB and sets UTC. `query_rows()` executes a parameterized query and returns named columns. |
| [market_data.py](market_data.py) | `archive()` and `publish()` write venue-scoped data. `load_feed()` reads one dataset, market, and venue with optional UTC date bounds. `read_feed()` accepts an existing DuckDB connection and an optional exchange-time window. `partition_clocks()` reads record keys and clocks for coverage checks. |
| [trades.py](trades.py) | Stages validated trade rows in bounded Parquet batches and merges and queries daily trade partitions through DuckDB. |

Normalized partition upserts hold a file lock during read, merge, and atomic publication. Callers can ask the repository to retain existing values on conflicting keys and receive those keys in the result. The [historical workflow](../api/history/workflow.py) owns the manifest layout, coverage status, and retry policy.

The repository depends on standard file I/O, PyArrow, and DuckDB. Keep `tzdata` installed so DuckDB and PyArrow can convert UTC timestamps on Windows. Callers supply schemas, paths, and observations. Reuse these primitives for new datasets and preserve the [data layout](../data/README.md). Bind query parameters, keep raw references relative to the data root, and preserve record identity on retry.

Use temporary roots in storage tests. Cover failed writes, idempotence, schema compatibility, and venue isolation when changing persistence. Atomic publication protects readers from partial files, and exclusive writers per venue and root prevent competing read-modify-write operations. Add storage features only when a use case requires them.
