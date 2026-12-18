"""Raw nuScenes files -> bronze layer.

Bronze is a faithful, queryable copy of the source, with *no* cleaning:
  - every metadata table      -> bronze/<table>.parquet   (same rows and fields as the JSON,
                                 plus `_source_file` and `_source_sha256` for lineage)
  - every LiDAR keyframe file -> bronze/point_clouds/<original filename>  (bytes unchanged)
  - one inventory table       -> bronze/point_cloud_files.parquet (key, size, checksum, ...)
  - the scene/split mapping   -> bronze/scene_split.parquet   (from config/splits.json)
  - a run manifest            -> bronze/_manifest.json

Problems are *recorded*, not fixed: a missing or truncated point cloud becomes a row with
`file_exists = False` or `read_error` set, so Phase 3 validation can quarantine it.

Idempotent: outputs are deterministic and the object store skips unchanged objects, so a
second run writes 0 objects.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd

from pipeline.config import CONFIG_DIR
from pipeline.ingest.nuscenes_reader import (
    TABLES,
    NuScenesFormatError,
    lidar_keyframes,
    load_tables,
    read_lidar_points,
)
from pipeline.storage.object_store import ObjectStore, sha256_hex
from pipeline.storage.parquet import write_table

BRONZE = "bronze"
POINT_CLOUD_PREFIX = f"{BRONZE}/point_clouds"


@dataclass
class IngestReport:
    version: str
    table_rows: dict[str, int] = field(default_factory=dict)
    point_clouds: int = 0
    point_clouds_missing: int = 0
    point_clouds_unreadable: int = 0
    objects_written: int = 0
    objects_unchanged: int = 0

    def record(self, written: bool) -> None:
        if written:
            self.objects_written += 1
        else:
            self.objects_unchanged += 1


def load_splits(version: str, path: Path = CONFIG_DIR / "splits.json") -> pd.DataFrame:
    """Scene-name -> split table for `version`. A scene listed twice is kept twice on purpose:
    bronze stays faithful, and the gold-layer leakage check is what catches it."""
    config = json.loads(path.read_text())
    if version not in config:
        raise KeyError(f"no split definition for {version!r} in {path}")
    rows = [
        {"scene_name": scene, "split": split}
        for split, scenes in config[version].items()
        for scene in scenes
    ]
    return pd.DataFrame(rows, columns=["scene_name", "split"])


def _table_frame(rows: list[dict], source_file: str, source_sha: str) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df["_source_file"] = source_file
    df["_source_sha256"] = source_sha
    return df


def ingest_bronze(
    dataroot: Path,
    version: str,
    store: ObjectStore,
    splits: pd.DataFrame | None = None,
) -> IngestReport:
    version_dir = dataroot / version
    tables = load_tables(version_dir, TABLES)
    report = IngestReport(version=version)

    # 1. Metadata tables, one Parquet file each.
    for name, rows in tables.items():
        source = version_dir / f"{name}.json"
        df = _table_frame(rows, f"{version}/{name}.json", sha256_hex(source.read_bytes()))
        report.record(write_table(store, f"{BRONZE}/{name}.parquet", df))
        report.table_rows[name] = len(rows)

    # 2. LiDAR point clouds: copy bytes to object storage and build an inventory.
    inventory = []
    for sd in sorted(lidar_keyframes(tables), key=lambda r: r["filename"]):
        key = f"{POINT_CLOUD_PREFIX}/{sd['filename']}"
        path = dataroot / sd["filename"]
        row = {
            "lidar_file_key": key,
            "sample_data_token": sd["token"],
            "sample_token": sd["sample_token"],
            "source_filename": sd["filename"],
            "file_exists": path.is_file(),
            "bytes": None,
            "checksum_sha256": None,
            "n_points": None,
            "read_error": None,
        }
        report.point_clouds += 1
        if not row["file_exists"]:
            report.point_clouds_missing += 1
        else:
            data = path.read_bytes()
            row["bytes"] = len(data)
            row["checksum_sha256"] = sha256_hex(data)
            try:
                row["n_points"] = int(read_lidar_points(path).shape[0])
            except NuScenesFormatError as exc:
                row["read_error"] = str(exc).replace(str(dataroot), "<dataroot>")
                report.point_clouds_unreadable += 1
            report.record(store.put_bytes(key, data))
        inventory.append(row)
    inv = pd.DataFrame(inventory).astype(
        {"bytes": "Int64", "n_points": "Int64", "file_exists": "bool"}
    )
    report.record(write_table(store, f"{BRONZE}/point_cloud_files.parquet", inv))

    # 3. Split assignment (it is part of the dataset definition, so it is data too).
    if splits is None:
        splits = load_splits(version)
    report.record(write_table(store, f"{BRONZE}/scene_split.parquet", splits))

    # 4. Manifest: what this run produced (no timestamps, so it is deterministic too).
    manifest = {k: v for k, v in asdict(report).items() if not k.startswith("objects_")}
    report.record(
        store.put_bytes(
            f"{BRONZE}/_manifest.json", (json.dumps(manifest, indent=2) + "\n").encode()
        )
    )
    return report
