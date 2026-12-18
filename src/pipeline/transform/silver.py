"""Bronze -> silver: reshape raw nuScenes tables into the clean data model, validate, quarantine.

Silver tables (see docs/data-model.md for the ER diagram):
    scenes, scene_splits, frames, sensors, calibrations, categories, annotations, point_cloud_files

Each table goes through its pandera schema (`pipeline.validate.schemas`). Rows that fail are
written to `silver/_quarantine/<table>.parquet` with the reasons, never silently dropped.
Children of quarantined rows are quarantined too (a frame whose point cloud is bad takes its
annotations with it), so every foreign key in silver points at a row that exists.

Per-check pass/fail counts go to `silver/_dq/python_checks.parquet`; the dbt gold layer merges
them into the `data_quality_report` table.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from pipeline.ingest.bronze import BRONZE, POINT_CLOUD_PREFIX
from pipeline.storage.object_store import ObjectStore
from pipeline.storage.parquet import read_table, write_table
from pipeline.validate import schemas
from pipeline.validate.quarantine import (
    REASON_COL,
    CheckResult,
    apply_schema,
    quarantine_orphans,
)

SILVER = "silver"
QUARANTINE = f"{SILVER}/_quarantine"
DQ_KEY = f"{SILVER}/_dq/python_checks.parquet"


def yaw_from_quaternion(q) -> float:
    """Heading (rotation about z) from a [w, x, y, z] quaternion, in [-pi, pi]."""
    w, x, y, z = q
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


@dataclass
class SilverReport:
    rows: dict[str, int] = field(default_factory=dict)
    quarantined: dict[str, int] = field(default_factory=dict)
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def failed_checks(self) -> list[CheckResult]:
        return [c for c in self.checks if not c.passed]


# ---------------------------------------------------------------- shaping (bronze -> model)


def _bronze(store: ObjectStore, name: str) -> pd.DataFrame:
    return read_table(store, f"{BRONZE}/{name}.parquet")


def shape_tables(store: ObjectStore, sensor_range_m: float) -> dict[str, pd.DataFrame]:
    """Build the silver data model from bronze, before validation."""
    b = {
        n: _bronze(store, n)
        for n in (
            "scene", "log", "sample", "sample_data", "ego_pose", "calibrated_sensor", "sensor",
            "category", "instance", "sample_annotation", "visibility", "point_cloud_files",
            "scene_split",
        )
    }  # fmt: skip

    splits = b["scene_split"][["scene_name", "split"]]
    one_split = splits.groupby("scene_name")["split"].agg(
        lambda s: s.iloc[0] if s.nunique() == 1 else None
    )
    scenes = b["scene"].merge(
        b["log"][["token", "location"]].rename(columns={"token": "log_token"}),
        on="log_token",
        how="left",
    )
    scenes = pd.DataFrame(
        {
            "scene_id": scenes["token"],
            "name": scenes["name"],
            "location": scenes["location"],
            "n_frames": scenes["nbr_samples"],
            "split": scenes["name"].map(one_split),
        }
    )

    sensor_of_calib = b["calibrated_sensor"].set_index("token")["sensor_token"]
    channel = b["sensor"].set_index("token")["channel"]
    sd = b["sample_data"][b["sample_data"]["is_key_frame"]].copy()
    sd["sensor_id"] = sd["calibrated_sensor_token"].map(sensor_of_calib)
    sd["channel"] = sd["sensor_id"].map(channel)

    lidar = sd[sd["channel"] == "LIDAR_TOP"]
    ego = b["ego_pose"].set_index("token")
    lidar_ego = ego.loc[lidar["ego_pose_token"]]
    lidar_by_sample = pd.DataFrame(
        {
            "frame_id": lidar["sample_token"].values,
            "lidar_file_key": (POINT_CLOUD_PREFIX + "/" + lidar["filename"]).values,
            "ego_x": [t[0] for t in lidar_ego["translation"]],
            "ego_y": [t[1] for t in lidar_ego["translation"]],
            "ego_z": [t[2] for t in lidar_ego["translation"]],
            "ego_yaw": [yaw_from_quaternion(q) for q in lidar_ego["rotation"]],
        }
    )
    frames = (
        b["sample"][["token", "scene_token", "timestamp"]]
        .rename(
            columns={"token": "frame_id", "scene_token": "scene_id", "timestamp": "timestamp_us"}
        )
        .merge(lidar_by_sample, on="frame_id", how="left")
    )

    sensors = b["sensor"].rename(columns={"token": "sensor_id"})[
        ["sensor_id", "channel", "modality"]
    ]

    calib = b["calibrated_sensor"].set_index("token").loc[sd["calibrated_sensor_token"]]
    calibrations = pd.DataFrame(
        {
            "sensor_id": sd["sensor_id"].values,
            "frame_id": sd["sample_token"].values,
            **{
                f"translation_{a}": [t[i] for t in calib["translation"]]
                for i, a in enumerate("xyz")
            },
            **{f"rotation_{a}": [q[i] for q in calib["rotation"]] for i, a in enumerate("wxyz")},
        }
    )

    categories = pd.DataFrame(
        {
            "category_id": b["category"]["token"],
            "name": b["category"]["name"],
            "super_category": b["category"]["name"].str.split(".").str[0],
        }
    )

    ann = b["sample_annotation"]
    cat_of_instance = (
        b["instance"]
        .set_index("token")["category_token"]
        .map(b["category"].set_index("token")["name"])
    )
    ego_by_frame = frames.set_index("frame_id")[["ego_x", "ego_y"]]
    ego_xy = ego_by_frame.reindex(ann["sample_token"])
    x = np.array([t[0] for t in ann["translation"]], dtype=float)
    y = np.array([t[1] for t in ann["translation"]], dtype=float)
    annotations = pd.DataFrame(
        {
            "annotation_id": ann["token"],
            "frame_id": ann["sample_token"],
            "instance_id": ann["instance_token"],
            "category": ann["instance_token"].map(cat_of_instance),
            "x": x,
            "y": y,
            "z": [t[2] for t in ann["translation"]],
            # nuScenes stores size as [width, length, height]
            "width": [s[0] for s in ann["size"]],
            "length": [s[1] for s in ann["size"]],
            "height": [s[2] for s in ann["size"]],
            "yaw": [yaw_from_quaternion(q) for q in ann["rotation"]],
            "num_lidar_pts": ann["num_lidar_pts"],
            "visibility": ann["visibility_token"].map(b["visibility"].set_index("token")["level"]),
            "distance_to_ego_m": np.hypot(x - ego_xy["ego_x"].values, y - ego_xy["ego_y"].values),
        }
    )

    pcf = b["point_cloud_files"]
    point_cloud_files = pd.DataFrame(
        {
            "lidar_file_key": pcf["lidar_file_key"],
            "frame_id": pcf["sample_token"],
            "n_points": pcf["n_points"],
            "bytes": pcf["bytes"],
            "checksum_sha256": pcf["checksum_sha256"],
        }
    )

    return {
        "scenes": scenes,
        "scene_splits": splits.reset_index(drop=True),
        "frames": frames,
        "sensors": sensors,
        "calibrations": calibrations,
        "categories": categories,
        "annotations": annotations,
        "point_cloud_files": point_cloud_files,
    }


# ---------------------------------------------------------------- validation + writing

SORT_KEYS = {
    "scenes": ["name"],
    "scene_splits": ["scene_name", "split"],
    "frames": ["scene_id", "timestamp_us", "frame_id"],
    "sensors": ["channel"],
    "calibrations": ["frame_id", "sensor_id"],
    "categories": ["name"],
    "annotations": ["frame_id", "annotation_id"],
    "point_cloud_files": ["lidar_file_key"],
}


def _checksum_drift(
    store: ObjectStore, pcf: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, CheckResult]:
    """Point clouds whose checksum changed since the previous silver run."""
    key = f"{SILVER}/point_cloud_files.parquet"
    reason = "checksum_sha256:stable_across_runs"
    if not store.exists(key):
        return (
            pcf,
            pcf.iloc[0:0].assign(**{REASON_COL: ""}),
            CheckResult("point_cloud_files", reason, len(pcf), 0),
        )
    previous = read_table(store, key).set_index("lidar_file_key")["checksum_sha256"]
    before = pcf["lidar_file_key"].map(previous)
    drift = before.notna() & (before != pcf["checksum_sha256"])
    return (
        pcf[~drift].reset_index(drop=True),
        pcf[drift].assign(**{REASON_COL: reason}),
        CheckResult("point_cloud_files", reason, len(pcf), int(drift.sum())),
    )


def build_silver(store: ObjectStore, sensor_range_m: float = 100.0) -> SilverReport:
    raw = shape_tables(store, sensor_range_m)
    report = SilverReport()
    valid: dict[str, pd.DataFrame] = {}
    quarantined: dict[str, list[pd.DataFrame]] = {name: [] for name in raw}

    def run_schema(name, schema):
        ok, bad, results = apply_schema(raw[name], schema, name)
        quarantined[name].append(bad)
        report.checks.extend(results)
        return ok

    def orphans(name, df, column, parents, reason):
        ok, bad, result = quarantine_orphans(df, column, parents, reason, name)
        quarantined[name].append(bad)
        report.checks.append(result)
        return ok

    # Parents first, so children can be checked against the rows that survived.
    valid["sensors"] = run_schema("sensors", schemas.SENSORS)
    valid["categories"] = run_schema("categories", schemas.CATEGORIES)
    valid["scenes"] = run_schema("scenes", schemas.SCENES)
    valid["scene_splits"] = run_schema("scene_splits", schemas.SCENE_SPLITS)

    pcf = run_schema("point_cloud_files", schemas.POINT_CLOUD_FILES)
    pcf, drifted, drift_result = _checksum_drift(store, pcf)
    quarantined["point_cloud_files"].append(drifted)
    report.checks.append(drift_result)
    valid["point_cloud_files"] = pcf

    frames = run_schema("frames", schemas.FRAMES)
    frames = orphans(
        "frames", frames, "scene_id", valid["scenes"]["scene_id"], "scene_id:parent_scene_valid"
    )
    frames = orphans(
        "frames",
        frames,
        "lidar_file_key",
        pcf["lidar_file_key"],
        "lidar_file_key:point_cloud_valid",
    )
    valid["frames"] = frames

    # A point cloud whose frame was quarantined has nothing to describe; drop it too.
    valid["point_cloud_files"] = orphans(
        "point_cloud_files", pcf, "frame_id", frames["frame_id"], "frame_id:parent_frame_valid"
    )

    ann = run_schema("annotations", schemas.annotations_schema(sensor_range_m))
    ann = orphans("annotations", ann, "frame_id", frames["frame_id"], "frame_id:parent_frame_valid")
    valid["annotations"] = orphans(
        "annotations", ann, "category", valid["categories"]["name"], "category:known_category"
    )

    cal = run_schema("calibrations", schemas.CALIBRATIONS)
    cal = orphans(
        "calibrations", cal, "frame_id", frames["frame_id"], "frame_id:parent_frame_valid"
    )
    valid["calibrations"] = orphans(
        "calibrations",
        cal,
        "sensor_id",
        valid["sensors"]["sensor_id"],
        "sensor_id:parent_sensor_valid",
    )

    for name, df in valid.items():
        df = df.sort_values(SORT_KEYS[name]).reset_index(drop=True)
        write_table(store, f"{SILVER}/{name}.parquet", df)
        report.rows[name] = len(df)

        bad = pd.concat([q for q in quarantined[name] if len(q)] or [quarantined[name][0]])
        bad = bad.astype({c: "string" for c in bad.columns if bad[c].dtype == object})
        write_table(store, f"{QUARANTINE}/{name}.parquet", bad.reset_index(drop=True))
        report.quarantined[name] = len(bad)

    dq = pd.DataFrame(
        [
            {
                "layer": "silver",
                "table_name": c.table,
                "check_name": c.check,
                "rows_checked": c.rows_checked,
                "rows_failed": c.rows_failed,
                "status": "pass" if c.passed else "fail",
            }
            for c in report.checks
        ]
    )
    write_table(store, DQ_KEY, dq)
    return report
