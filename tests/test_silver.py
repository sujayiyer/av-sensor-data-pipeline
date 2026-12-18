"""Bronze -> silver: correct reshaping, and every kind of bad data ends up in quarantine."""

import json
import math
import shutil

import pandas as pd
import pandera.pandas as pa
import pytest

from pipeline.ingest.bronze import ingest_bronze
from pipeline.ingest.nuscenes_reader import lidar_keyframes, load_tables
from pipeline.storage.object_store import LocalObjectStore
from pipeline.storage.parquet import read_table
from pipeline.transform.silver import DQ_KEY, build_silver, yaw_from_quaternion
from pipeline.validate.quarantine import REASON_COL, SchemaBreak, apply_schema
from tests.conftest import FIXTURE_VERSION


def run(raw_root, lake_root, sensor_range_m=100.0, splits=None):
    lake = LocalObjectStore(lake_root)
    ingest_bronze(raw_root, FIXTURE_VERSION, lake, splits=splits)
    return lake, build_silver(lake, sensor_range_m)


def raw_copy(dataroot, tmp_path, mutate=None):
    """Copy the fixture and optionally edit its JSON tables with `mutate(tables)`."""
    root = tmp_path / "raw"
    shutil.copytree(dataroot, root)
    if mutate:
        meta = root / FIXTURE_VERSION
        tables = load_tables(meta)
        mutate(tables)
        for name, rows in tables.items():
            (meta / f"{name}.json").write_text(json.dumps(rows))
    return root


def silver(lake, name):
    return read_table(lake, f"silver/{name}.parquet")


def quarantine(lake, name):
    return read_table(lake, f"silver/_quarantine/{name}.parquet")


# ------------------------------------------------------------------ clean data


def test_clean_fixture_passes_everything(dataroot, tables, tmp_path):
    lake, report = run(dataroot, tmp_path / "lake")
    assert report.failed_checks == []
    assert all(n == 0 for n in report.quarantined.values())
    assert report.rows["frames"] == len(tables["sample"])
    assert report.rows["annotations"] == len(tables["sample_annotation"])


def test_silver_foreign_keys_hold(dataroot, tmp_path):
    lake, _ = run(dataroot, tmp_path / "lake")
    frames, scenes = silver(lake, "frames"), silver(lake, "scenes")
    assert set(frames.scene_id) <= set(scenes.scene_id)
    assert set(silver(lake, "annotations").frame_id) <= set(frames.frame_id)
    assert set(frames.lidar_file_key) == set(silver(lake, "point_cloud_files").lidar_file_key)
    assert set(silver(lake, "calibrations").sensor_id) <= set(silver(lake, "sensors").sensor_id)


def test_box_fields_mapped_from_nuscenes_conventions(dataroot, tables, tmp_path):
    lake, _ = run(dataroot, tmp_path / "lake")
    ann = silver(lake, "annotations").set_index("annotation_id")
    raw = tables["sample_annotation"][0]
    row = ann.loc[raw["token"]]
    width, length, height = raw["size"]  # nuScenes order is width, length, height
    assert (row.width, row.length, row.height) == (width, length, height)
    assert row.yaw == pytest.approx(yaw_from_quaternion(raw["rotation"]))
    assert row.distance_to_ego_m > 0


def test_scene_split_and_super_category(dataroot, tmp_path):
    lake, _ = run(dataroot, tmp_path / "lake")
    scenes = silver(lake, "scenes").set_index("name")
    assert scenes.loc["scene-0001", "split"] == "train"
    assert scenes.loc["scene-0002", "split"] == "val"
    cats = silver(lake, "categories").set_index("name")
    assert cats.loc["human.pedestrian.adult", "super_category"] == "human"


@pytest.mark.parametrize(
    ("quat", "expected"),
    [([1, 0, 0, 0], 0.0), ([math.cos(0.5), 0, 0, math.sin(0.5)], 1.0), ([0, 0, 0, 1], math.pi)],
)
def test_yaw_from_quaternion(quat, expected):
    assert abs(yaw_from_quaternion(quat)) == pytest.approx(abs(expected))


def test_silver_rebuild_is_idempotent(dataroot, tmp_path):
    lake, _ = run(dataroot, tmp_path / "lake")
    before = {k: lake.checksum(k) for k in lake.list_keys("silver")}
    build_silver(lake)
    assert {k: lake.checksum(k) for k in lake.list_keys("silver")} == before


# ------------------------------------------------------------------ bad data -> quarantine


def test_impossible_box_is_quarantined(dataroot, tmp_path):
    def negative_width(t):
        t["sample_annotation"][0]["size"][0] = -1.0

    root = raw_copy(dataroot, tmp_path, negative_width)
    lake, report = run(root, tmp_path / "lake")
    q = quarantine(lake, "annotations")
    assert len(q) == 1
    assert "width:positive" in q[REASON_COL].iloc[0]
    assert report.rows["annotations"] == 11  # the other 11 boxes are kept


def test_missing_point_cloud_cascades_to_frame_and_children(dataroot, tables, tmp_path):
    root = raw_copy(dataroot, tmp_path)
    victim = sorted(lidar_keyframes(tables), key=lambda r: r["filename"])[0]
    (root / victim["filename"]).unlink()

    lake, _ = run(root, tmp_path / "lake")
    frame = victim["sample_token"]
    pcf_q = quarantine(lake, "point_cloud_files")
    assert "n_points:not_nullable" in pcf_q[REASON_COL].iloc[0]
    assert frame in set(quarantine(lake, "frames").frame_id)
    assert set(quarantine(lake, "annotations").frame_id) == {frame}
    assert set(quarantine(lake, "calibrations").frame_id) == {frame}
    assert frame not in set(silver(lake, "frames").frame_id)


def test_boxes_beyond_sensor_range_are_quarantined(dataroot, tmp_path):
    lake, _ = run(dataroot, tmp_path / "lake", sensor_range_m=10.0)
    kept, q = silver(lake, "annotations"), quarantine(lake, "annotations")
    assert len(q) > 0
    assert (kept.distance_to_ego_m <= 10.0).all()
    assert q[REASON_COL].str.contains("within_sensor_range_10m").all()


def test_non_unit_quaternion_in_calibration_is_quarantined(dataroot, tmp_path):
    def bad_rotation(t):
        t["calibrated_sensor"][0]["rotation"] = [2.0, 0.0, 0.0, 0.0]

    root = raw_copy(dataroot, tmp_path, bad_rotation)
    lake, _ = run(root, tmp_path / "lake")
    q = quarantine(lake, "calibrations")
    assert len(q) > 0
    assert q[REASON_COL].str.contains("unit_quaternion").all()


def test_checksum_change_between_runs_is_quarantined(dataroot, tables, tmp_path):
    root = raw_copy(dataroot, tmp_path)
    lake, _ = run(root, tmp_path / "lake")
    victim = root / sorted(sd["filename"] for sd in lidar_keyframes(tables))[0]
    data = bytearray(victim.read_bytes())
    data[0] ^= 0xFF  # same size, different content
    victim.write_bytes(bytes(data))

    _, report = run(root, tmp_path / "lake")
    q = quarantine(lake, "point_cloud_files")
    assert q[REASON_COL].tolist() == ["checksum_sha256:stable_across_runs"]


def test_scene_in_two_splits_is_left_for_the_leakage_check(dataroot, tmp_path):
    leaky = pd.DataFrame(
        {"scene_name": ["scene-0001", "scene-0001", "scene-0002"], "split": ["train", "val", "val"]}
    )
    lake, report = run(dataroot, tmp_path / "lake", splits=leaky)
    scenes = silver(lake, "scenes").set_index("name")
    assert pd.isna(scenes.loc["scene-0001", "split"])  # ambiguous -> NULL, not quarantined
    assert len(silver(lake, "scene_splits")) == 3


def test_dq_results_written(dataroot, tmp_path):
    lake, report = run(dataroot, tmp_path / "lake")
    dq = read_table(lake, DQ_KEY)
    assert len(dq) == len(report.checks)
    assert set(dq.status) == {"pass"}
    assert {"table_name", "check_name", "rows_checked", "rows_failed"} <= set(dq.columns)


def test_missing_column_stops_the_run():
    schema = pa.DataFrameSchema({"a": pa.Column(int), "b": pa.Column(int)}, strict=True)
    with pytest.raises(SchemaBreak, match="b"):
        apply_schema(pd.DataFrame({"a": [1, 2]}), schema, "t")
