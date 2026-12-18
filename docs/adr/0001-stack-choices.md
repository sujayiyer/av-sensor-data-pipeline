# ADR 0001: Phase 1 stack and repository choices

Status: accepted (Phase 1)

Short records of *why*, so every choice can be defended in an interview.

## uv for Python and dependencies
- One tool installs Python 3.11, creates `.venv` and locks exact versions in `uv.lock`.
- `uv sync --locked` in CI fails if `pyproject.toml` and the lock file disagree, so local and CI
  environments cannot drift.
- Alternative considered: pip + venv + pip-tools. Works, but three tools and slower.

## Python 3.11 pinned
- The spec targets 3.11, and dbt and Dagster (later phases) support it well.
- `requires-python = ">=3.11,<3.12"` makes the pin explicit.

## Read the raw nuScenes format directly (no nuscenes-devkit)
- The devkit is built for research (rendering, evaluation), pulls in heavy dependencies and hides
  the file format. A pipeline only needs JSON tables and `.pcd.bin` files, which are simple.
- Writing `nuscenes_reader.py` ourselves makes the data contract visible: tokens are primary keys,
  `<table>_token` fields are foreign keys, LiDAR files are float32 with 5 values per point.

## A synthetic fixture instead of real data in tests
- The nuScenes licence does not allow redistributing the data, and even the mini split is ~4 GB.
- `scripts/make_fixture.py` writes 2 scenes x 3 frames in the real layout (~80 KB). Tests and CI
  run in under a second with no download and no secrets.
- The generator is seeded and a test checks it is byte-for-byte reproducible.

## Docker Compose: Postgres + MinIO now, Dagster + Streamlit in Phase 5
- Add services only when they have something to run; fewer moving parts to debug.
- **MinIO image:** MinIO stopped publishing the official community `minio/minio` image in
  October 2025. We use Chainguard's free, maintained build `cgr.dev/chainguard/minio`.
  The image is set by `MINIO_IMAGE` in `.env`, so it can be swapped (e.g. for another
  S3-compatible server) without code changes. The code only talks the S3 API, which is what
  makes the later move to AWS S3 a configuration change.
- That image has no shell or curl, so `make up` checks MinIO's health endpoint from the host.

## `make` as the single entry point
- `make help` lists every task. Targets for later phases exist already and say which phase adds
  them, so the README's "how to run" never changes shape.

## macOS note: `PYTHONPATH=src`
- On macOS, files in some folders (e.g. an iCloud-synced Desktop) get the "hidden" flag, and
  recent Python patch releases (3.11.17 here) skip hidden `.pth` files, which breaks editable installs. pytest
  (`pythonpath = ["src"]`) and the Makefile (`PYTHONPATH`) import from `src/` directly, so this
  does not matter.
