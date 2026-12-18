"""Generate a tiny, fully synthetic dataset in nuScenes format for tests and CI.

Why synthetic: real nuScenes files are licensed and large (GBs). This fixture uses the
same folder layout, table names and fields, so code that reads it also reads the real
mini split, but it is small (~50 KB), free to commit, and fast in CI.

Contents: 2 scenes x 3 frames, 1 LiDAR + 1 camera sensor, 2 tracked objects per scene
(a car and a pedestrian), 128 LiDAR points per frame. Output is deterministic:
re-running produces byte-identical files (a test checks this).

Usage:  uv run python scripts/make_fixture.py [OUT_DIR]
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

VERSION = "v1.0-tiny"
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "nuscenes-tiny"
FRAMES_PER_SCENE = 3
POINTS_PER_FRAME = 128
FRAME_STEP_US = 500_000  # nuScenes keyframes are 2 Hz
SEED = 7


def token(*parts: object) -> str:
    """Deterministic 32-hex token, same shape as real nuScenes tokens."""
    return hashlib.md5("/".join(map(str, parts)).encode()).hexdigest()


def quat_from_yaw(yaw: float) -> list[float]:
    """Rotation about the z axis as a [w, x, y, z] quaternion (nuScenes convention)."""
    return [round(math.cos(yaw / 2), 6), 0.0, 0.0, round(math.sin(yaw / 2), 6)]


def link(rows: list[dict]) -> None:
    """Fill the prev/next linked-list fields nuScenes uses for sequences."""
    for i, row in enumerate(rows):
        row["prev"] = rows[i - 1]["token"] if i > 0 else ""
        row["next"] = rows[i + 1]["token"] if i + 1 < len(rows) else ""


def build(out_dir: Path) -> None:
    rng = np.random.default_rng(SEED)
    t: dict[str, list[dict]] = {name: [] for name in (
        "attribute", "calibrated_sensor", "category", "ego_pose", "instance", "log",
        "sample", "sample_annotation", "sample_data", "scene", "sensor", "visibility",
    )}  # fmt: skip

    t["attribute"] = [
        {"token": token("attr", n), "name": n, "description": ""}
        for n in ("vehicle.moving", "pedestrian.standing")
    ]
    categories = {
        "vehicle.car": ("vehicle.moving", [1.9, 4.6, 1.7]),  # size = [width, length, height]
        "human.pedestrian.adult": ("pedestrian.standing", [0.7, 0.7, 1.8]),
        "movable_object.barrier": (None, [2.5, 0.5, 1.0]),  # defined but never annotated
    }
    t["category"] = [{"token": token("cat", n), "name": n, "description": ""} for n in categories]
    t["visibility"] = [
        {"token": str(i), "level": lvl, "description": f"visibility of the instance is {lvl}"}
        for i, lvl in enumerate(("v0-40", "v40-60", "v60-80", "v80-100"), start=1)
    ]
    sensors = {"LIDAR_TOP": "lidar", "CAM_FRONT": "camera"}
    t["sensor"] = [
        {"token": token("sensor", ch), "channel": ch, "modality": m} for ch, m in sensors.items()
    ]

    scenes = [("scene-0001", "singapore-onenorth"), ("scene-0002", "boston-seaport")]
    for s_idx, (scene_name, location) in enumerate(scenes):
        log_tok = token("log", scene_name)
        t["log"].append({
            "token": log_tok, "logfile": f"synthetic-{scene_name}", "vehicle": "synthetic",
            "date_captured": "2018-07-24", "location": location,
        })  # fmt: skip
        calib = {}
        for ch, mount in (("LIDAR_TOP", [0.94, 0.0, 1.84]), ("CAM_FRONT", [1.70, 0.0, 1.51])):
            calib[ch] = token("calib", scene_name, ch)
            t["calibrated_sensor"].append({
                "token": calib[ch], "sensor_token": token("sensor", ch),
                "translation": mount, "rotation": quat_from_yaw(0.0),
                "camera_intrinsic": [] if ch == "LIDAR_TOP"
                else [[1266.4, 0.0, 816.3], [0.0, 1266.4, 491.5], [0.0, 0.0, 1.0]],
            })  # fmt: skip

        # Two tracked objects per scene, seen in every frame.
        objects = [
            ("vehicle.car", [12.0, 3.0, 0.9], 0.3),
            ("human.pedestrian.adult", [8.0, -4.0, 0.9], -1.2),
        ]
        instances = []
        for o_idx, (cat, _, _) in enumerate(objects):
            instances.append({
                "token": token("inst", scene_name, o_idx), "category_token": token("cat", cat),
                "nbr_annotations": FRAMES_PER_SCENE, "annotations": [],
            })  # fmt: skip

        samples, lidar_sd, cam_sd = [], [], []
        base_ts = 1_532_402_927_647_951 + s_idx * 10_000_000_000
        for f in range(FRAMES_PER_SCENE):
            ts = base_ts + f * FRAME_STEP_US
            sample_tok = token("sample", scene_name, f)
            samples.append(
                {"token": sample_tok, "timestamp": ts, "scene_token": token("scene", scene_name)}
            )
            ego_tok = token("ego", scene_name, f)
            ego_xy = [400.0 + 5.0 * f, 1100.0 + 0.5 * f]
            t["ego_pose"].append({
                "token": ego_tok, "timestamp": ts,
                "translation": [*ego_xy, 0.0], "rotation": quat_from_yaw(0.05 * f),
            })  # fmt: skip

            lidar_file = f"samples/LIDAR_TOP/{scene_name}__LIDAR_TOP__{ts}.pcd.bin"
            for ch, fname, fmt, rows in (
                ("LIDAR_TOP", lidar_file, "pcd", lidar_sd),
                (
                    "CAM_FRONT",
                    f"samples/CAM_FRONT/{scene_name}__CAM_FRONT__{ts}.jpg",
                    "jpg",
                    cam_sd,
                ),
            ):
                rows.append({
                    "token": token("sd", scene_name, f, ch), "sample_token": sample_tok,
                    "ego_pose_token": ego_tok, "calibrated_sensor_token": calib[ch],
                    "timestamp": ts, "fileformat": fmt, "is_key_frame": True,
                    "height": 900 if fmt == "jpg" else 0, "width": 1600 if fmt == "jpg" else 0,
                    "filename": fname,
                })  # fmt: skip

            # Point cloud: random points within 50 m, z in [-2, 3], intensity, ring 0..31.
            pts = np.column_stack([
                rng.uniform(-50, 50, POINTS_PER_FRAME), rng.uniform(-50, 50, POINTS_PER_FRAME),
                rng.uniform(-2, 3, POINTS_PER_FRAME), rng.uniform(0, 255, POINTS_PER_FRAME),
                rng.integers(0, 32, POINTS_PER_FRAME),
            ]).astype(np.float32)  # fmt: skip
            path = out_dir / lidar_file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pts.tobytes())

            for o_idx, (cat, pos, yaw) in enumerate(objects):
                attr, size = categories[cat]
                ann = {
                    "token": token("ann", scene_name, f, o_idx), "sample_token": sample_tok,
                    "instance_token": instances[o_idx]["token"], "visibility_token": "4",
                    "attribute_tokens": [token("attr", attr)],
                    "translation": [ego_xy[0] + pos[0] + f, ego_xy[1] + pos[1], pos[2]],
                    "size": size, "rotation": quat_from_yaw(yaw),
                    "num_lidar_pts": int(rng.integers(1, 60)), "num_radar_pts": 0,
                }  # fmt: skip
                instances[o_idx]["annotations"].append(ann)
                t["sample_annotation"].append(ann)

        for rows in (samples, lidar_sd, cam_sd):
            link(rows)
        for inst in instances:
            link(inst["annotations"])
            anns = inst.pop("annotations")
            inst["first_annotation_token"] = anns[0]["token"]
            inst["last_annotation_token"] = anns[-1]["token"]
        t["instance"].extend(instances)
        t["sample"].extend(samples)
        t["sample_data"].extend(lidar_sd + cam_sd)
        t["scene"].append({
            "token": token("scene", scene_name), "log_token": log_tok, "nbr_samples": len(samples),
            "first_sample_token": samples[0]["token"], "last_sample_token": samples[-1]["token"],
            "name": scene_name, "description": "Synthetic test scene (not real nuScenes data)",
        })  # fmt: skip

    meta = out_dir / VERSION
    meta.mkdir(parents=True, exist_ok=True)
    for name, rows in t.items():
        (meta / f"{name}.json").write_text(json.dumps(rows, indent=2) + "\n")


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    build(out)
    print(f"Wrote synthetic nuScenes fixture ({VERSION}) to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
