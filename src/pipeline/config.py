"""Runtime settings, read from environment variables (and `.env` via the Makefile).

One place for every knob, so the same code runs on a laptop, in Docker and in the cloud:

| Variable           | Default          | Meaning                                                  |
|--------------------|------------------|----------------------------------------------------------|
| DATAROOT           | data/nuscenes    | Folder holding the raw nuScenes files                    |
| NUSCENES_VERSION   | v1.0-mini        | Metadata folder name inside DATAROOT                     |
| LAKE_URI           | data/lake        | Where bronze/silver live: a folder or s3://bucket/prefix |
| WAREHOUSE_PATH     | data/warehouse.duckdb | DuckDB file that dbt builds gold tables into        |
| S3_ENDPOINT_URL    | (unset)          | Set to http://localhost:9000 for MinIO; unset for AWS    |
| SENSOR_RANGE_M     | 100              | Boxes farther than this from the ego vehicle are flagged |
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str) -> str:
    value = os.environ.get(name, "").strip()
    return value or default


@dataclass(frozen=True)
class Settings:
    dataroot: Path = field(default_factory=lambda: Path(_env("DATAROOT", "data/nuscenes")))
    version: str = field(default_factory=lambda: _env("NUSCENES_VERSION", "v1.0-mini"))
    lake_uri: str = field(default_factory=lambda: _env("LAKE_URI", "data/lake"))
    warehouse_path: Path = field(
        default_factory=lambda: Path(_env("WAREHOUSE_PATH", "data/warehouse.duckdb"))
    )
    sensor_range_m: float = field(default_factory=lambda: float(_env("SENSOR_RANGE_M", "100")))

    @property
    def version_dir(self) -> Path:
        return self.dataroot / self.version


# Where the repo keeps versioned config (split definitions).
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
