# Local data

The data root holds exchange observations and generated results. Application code belongs in the [API](../api/README.md), [repository](../repo/README.md), or [UI](../ui/README.md). This README is the tracked guide. Local contents are Git-ignored.

| Path | Contents |
| --- | --- |
| `<venue>/raw/<market>-<symbol>/<dataset>/<UTC-receipt-date>/` | Compressed native REST payloads or WebSocket batches. |
| `<venue>/processed/<market>-<symbol>/<dataset>/<UTC-exchange-date>/records.parquet` | Normalized observations, including receipt time and a relative raw reference. |
| `<venue>/indicators/live/<UTC-minute-close-date>/records.parquet` | Automatically published minute rows. |
| `<venue>/indicators/historical.parquet` | Receipt-aware export from available normalized inputs. |
| `_history/` | Batch source discovery, per-partition manifests, UTC coverage reports, temporary archive staging and changed-day markers. |
| `<venue>/indicators/backfilled/<UTC-date>/records.parquet` | Retrospective indicators generated for changed history partitions. |
| `_runs/` | Isolated checks, saved diagnostics, and acceptance artifacts. |
| `_archive/` | Preserved older layouts and outputs. Older files may retain their original names and schemas. |

The default root is `data/`. Use `--data-dir` to run live checks, backfills, or exports separately from normal collection. Set the same root when using the dashboard. Keep one writer per venue and root. Preserve historical observations, archives, and research outputs, and check raw references when moving files.

Use the [provider contracts](../api/README.md) for field definitions and the [repository guide](../repo/README.md) for storage code. Query processed Parquet with DuckDB through the repository. Generated logs and archived evidence have no role in normal dashboard reads. Book history and connection coverage reflect the periods when a collector could receive messages.
