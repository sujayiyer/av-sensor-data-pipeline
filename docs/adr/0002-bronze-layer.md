# ADR 0002: Bronze layer design (Phase 2)

Status: accepted

## Bronze = faithful copy, no cleaning
Every nuScenes JSON table becomes `bronze/<table>.parquet` with the same rows and fields
(nested lists such as `translation` stay as Parquet list columns), plus two lineage columns:
`_source_file` and `_source_sha256`. Cleaning happens in silver, so we can always re-derive
silver from bronze when the rules change, without re-reading raw files.

## Point clouds go to object storage, unchanged
LiDAR `.pcd.bin` files are copied byte-for-byte to `bronze/point_clouds/...`. An inventory table,
`bronze/point_cloud_files.parquet`, records key, size, SHA-256 and point count per file.
Tables describe the binary data. Nobody has to open a binary file to ask "how many points".

## Record problems, don't drop them
A missing or truncated file still gets an inventory row (`file_exists = false`,
`read_error = ...`). Dropping it in ingest would hide the problem. Recording it lets
Phase 3 quarantine it and the data-quality report count it.

## Idempotency through checksums, not timestamps
Writes are deterministic (fixed Parquet compression, no index, no timestamps in outputs), and the
object store compares SHA-256 before writing. A re-run writes 0 objects; a test enforces it.
The run manifest deliberately has no timestamp for the same reason.

## One storage interface, three places
`ObjectStore` has two backends: a local folder and S3. `LAKE_URI` picks one:
`data/lake` (laptop, no Docker), `s3://av-lake` with `S3_ENDPOINT_URL` (MinIO from `make up`), or
`s3://<bucket>` (AWS). S3 behaviour is tested against moto's in-memory S3, so CI needs no
credentials or containers.

## Splits are data
The scene -> split assignment (`config/splits.json`, from the official nuScenes devkit lists for
v1.0-mini) is ingested as `bronze/scene_split.parquet`. The leakage check in gold is then
ordinary SQL over ordinary tables.
