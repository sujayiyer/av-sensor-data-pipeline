"""Read nuScenes metadata tables and LiDAR point clouds, without the nuscenes-devkit.

A nuScenes "dataroot" looks like:

    <dataroot>/
      <version>/                    e.g. v1.0-mini/: one JSON file per table (scene.json, ...)
      samples/LIDAR_TOP/*.pcd.bin   keyframe LiDAR sweeps (float32, 5 values per point)

Every row has a 32-hex-character `token` (primary key); other tables point to it
with `<table>_token` fields (foreign keys).

Reading the raw format ourselves keeps the dependency list small and makes every
step explainable; the devkit is a research tool, not a pipeline library.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

# The tables the pipeline uses. (nuScenes also has `map`, which we do not need.)
TABLES: tuple[str, ...] = (
    "attribute",
    "calibrated_sensor",
    "category",
    "ego_pose",
    "instance",
    "log",
    "sample",
    "sample_annotation",
    "sample_data",
    "scene",
    "sensor",
    "visibility",
)

# nuScenes LiDAR .pcd.bin: x, y, z, intensity, ring_index, each float32.
LIDAR_FIELDS: tuple[str, ...] = ("x", "y", "z", "intensity", "ring_index")
_BYTES_PER_POINT = len(LIDAR_FIELDS) * np.dtype(np.float32).itemsize  # 20


class NuScenesFormatError(ValueError):
    """Raw files do not match the nuScenes format."""


def load_table(version_dir: Path, name: str) -> list[dict]:
    """Load one metadata table (`<version_dir>/<name>.json`) as a list of row dicts."""
    path = version_dir / f"{name}.json"
    if not path.is_file():
        raise FileNotFoundError(f"missing nuScenes table: {path}")
    rows = json.loads(path.read_text())
    if not isinstance(rows, list):
        raise NuScenesFormatError(f"{path} should hold a JSON list, got {type(rows).__name__}")
    return rows


def load_tables(version_dir: Path, names: tuple[str, ...] = TABLES) -> dict[str, list[dict]]:
    """Load several tables; returns {table_name: rows}."""
    return {name: load_table(version_dir, name) for name in names}


def read_lidar_points(path: Path) -> np.ndarray:
    """Read a LiDAR .pcd.bin file into an (N, 5) float32 array (see LIDAR_FIELDS)."""
    raw = Path(path).read_bytes()
    if len(raw) % _BYTES_PER_POINT:
        raise NuScenesFormatError(
            f"{path}: {len(raw)} bytes is not a multiple of {_BYTES_PER_POINT} bytes per point"
        )
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, len(LIDAR_FIELDS))


def lidar_keyframes(tables: dict[str, list[dict]]) -> list[dict]:
    """The `sample_data` rows that are LIDAR_TOP keyframes (one per sample/frame)."""
    calib_to_sensor = {c["token"]: c["sensor_token"] for c in tables["calibrated_sensor"]}
    channel = {s["token"]: s["channel"] for s in tables["sensor"]}
    return [
        sd
        for sd in tables["sample_data"]
        if sd["is_key_frame"]
        and channel[calib_to_sensor[sd["calibrated_sensor_token"]]] == "LIDAR_TOP"
    ]
