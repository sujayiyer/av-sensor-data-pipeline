# ADR 0004: Gold layer with dbt on DuckDB (Phase 4)

Status: accepted

## dbt-duckdb, reading silver Parquet in place
DuckDB is an in-process analytical database: no server, one file (`data/warehouse.duckdb`), fast
on Parquet. dbt-duckdb's `external_location` lets dbt sources point straight at
`silver/<table>.parquet`, so there is no separate load step. For an S3 lake the CLI copies the
small silver tables to a local cache first; point clouds never leave object storage.

**dbt version:** dbt Core 1.x. dbt v2 exists, but dbt-duckdb is a v1 adapter, and the v1 line is
what most job listings mean by "dbt". Migrating is a contained change later.

## Tests live in three places, each catching a different failure
| Where | Examples | Catches |
|---|---|---|
| pandera (silver, Python) | positive sizes, yaw range, unit quaternions | bad individual rows -> quarantine |
| dbt source tests | `unique`, `not_null`, `relationships` on silver keys | broken keys/joins that slipped through |
| dbt singular tests | `assert_no_split_leakage`, frame counts vs. loader | dataset-level properties no row check can see |

## Split leakage is checked by content, not only by ID
`split_leakage_check` reports (1) scenes listed in more than one split and (2) byte-identical
LiDAR sweeps (same SHA-256) in frames of different splits. The second catches copied or
re-exported frames that got new tokens. `assert_no_split_leakage` fails when the table has rows.
`tests/test_gold.py` proves it: it copies a train sweep into a val frame and asserts the run fails.

## `dbt run` then `dbt test`, not `dbt build`
`dbt build` skips models downstream of a failing test. A leak would then *hide*
`split_leakage_check`, the table that explains it. Running all models first and then all tests
keeps every gold table available for the report and dashboard, while failing tests still fail
the run (exit code 1).

## Severity: fail vs. warn
- **error:** leakage, broken keys, a scene without exactly one split. These make a dataset unusable.
- **warn:** frame count below the loader's count (frames were quarantined; already visible in the
  report), sparse boxes, point-count outliers. These are quality signals to look at, not blockers.

## data_quality_report + markdown summary
`data_quality_report` unions every silver check (from `silver/_dq/python_checks.parquet`) with the
gold dataset checks: one table answers "what was checked, and what failed". After each run the CLI
writes `reports/data_quality_<version>.md` next to the warehouse. CI uploads it as an artifact.
