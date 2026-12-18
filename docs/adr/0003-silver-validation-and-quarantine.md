# ADR 0003: Silver validation and quarantine (Phase 3)

Status: accepted

## pandera schemas are the data contract
Each silver table has a pandera `DataFrameSchema` (`src/pipeline/validate/schemas.py`): column
types, not-null, uniqueness, and value checks (positive box sizes, yaw in [-pi, pi], unit
quaternions, SHA-256 format, boxes within `SENSOR_RANGE_M`). `strict=True` rejects unexpected
columns, so the contract cannot drift silently.

## Quarantine rows, stop on broken tables
- **Row-level failure** (one box with a negative width): that row goes to
  `silver/_quarantine/<table>.parquet` with a `_failed_checks` column such as
  `width:positive`. The other rows continue. One bad label should not block a training set.
- **Table-level failure** (a missing column, wrong type for the whole column): `SchemaBreak` is
  raised and the run stops. Dropping rows cannot fix it; the input or the code is wrong.

## Cascade to keep referential integrity
Parents are validated first. A frame whose point cloud is missing is quarantined
(`lidar_file_key:point_cloud_valid`), and its annotations and calibrations follow
(`frame_id:parent_frame_valid`). Every foreign key in silver points at a row that exists, which
dbt then re-checks with relationship tests in gold.

## Checks that need history: checksum stability
Before overwriting `silver/point_cloud_files`, the new checksums are compared with the previous
run's. A changed file under the same key (corruption, a silent re-export) is quarantined as
`checksum_sha256:stable_across_runs`.

## What is *not* quarantined: split conflicts
A scene listed in two splits gets `split = NULL` in `scenes` but stays in silver. Leakage is a
property of the whole dataset, not of one row, so it is detected in gold by
`split_leakage_check`, where a dbt test fails the build.

## Every check is reported, including the ones that pass
`silver/_dq/python_checks.parquet` holds one row per check (table, check, rows checked, rows
failed). The gold `data_quality_report` builds on it. A report that only lists failures cannot
show *what was verified*.
