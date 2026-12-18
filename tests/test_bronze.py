"""Raw -> bronze: complete, faithful, idempotent, and problems recorded rather than hidden."""

import json
import shutil

import pytest

from pipeline.ingest.bronze import ingest_bronze, load_splits
from pipeline.ingest.nuscenes_reader import TABLES, lidar_keyframes
from pipeline.storage.object_store import LocalObjectStore, sha256_hex
from pipeline.storage.parquet import read_table
from tests.conftest import FIXTURE_VERSION


@pytest.fixture
def lake(tmp_path):
    return LocalObjectStore(tmp_path / "lake")


def test_all_tables_land_with_same_row_counts(dataroot, tables, lake):
    report = ingest_bronze(dataroot, FIXTURE_VERSION, lake)
    for name in TABLES:
        df = read_table(lake, f"bronze/{name}.parquet")
        assert len(df) == len(tables[name]) == report.table_rows[name]
        assert set(tables[name][0]) <= set(df.columns)  # every source field kept
        assert df["_source_file"].eq(f"{FIXTURE_VERSION}/{name}.json").all()


def test_point_clouds_copied_byte_for_byte(dataroot, tables, lake):
    ingest_bronze(dataroot, FIXTURE_VERSION, lake)
    inv = read_table(lake, "bronze/point_cloud_files.parquet")
    assert len(inv) == len(lidar_keyframes(tables))
    for row in inv.itertuples():
        original = (dataroot / row.source_filename).read_bytes()
        assert lake.get_bytes(row.lidar_file_key) == original
        assert row.checksum_sha256 == sha256_hex(original)
        assert row.n_points == len(original) // 20


def test_rerun_is_idempotent(dataroot, lake):
    first = ingest_bronze(dataroot, FIXTURE_VERSION, lake)
    snapshot = {k: lake.checksum(k) for k in lake.list_keys()}
    second = ingest_bronze(dataroot, FIXTURE_VERSION, lake)
    assert first.objects_written > 0
    assert second.objects_written == 0
    assert second.objects_unchanged == first.objects_written
    assert {k: lake.checksum(k) for k in lake.list_keys()} == snapshot


def test_missing_and_truncated_point_clouds_are_recorded(dataroot, tables, tmp_path, lake):
    copy = tmp_path / "raw"
    shutil.copytree(dataroot, copy)
    files = sorted(sd["filename"] for sd in lidar_keyframes(tables))
    (copy / files[0]).unlink()  # missing
    (copy / files[1]).write_bytes(b"\x00" * 21)  # truncated

    report = ingest_bronze(copy, FIXTURE_VERSION, lake)
    inv = read_table(lake, "bronze/point_cloud_files.parquet").set_index("source_filename")
    assert report.point_clouds_missing == 1
    assert report.point_clouds_unreadable == 1
    assert not inv.loc[files[0], "file_exists"]
    assert "not a multiple" in inv.loc[files[1], "read_error"]
    assert str(copy) not in inv.loc[files[1], "read_error"]  # no local paths leak into data


def test_splits_and_manifest(dataroot, lake):
    ingest_bronze(dataroot, FIXTURE_VERSION, lake)
    splits = read_table(lake, "bronze/scene_split.parquet")
    assert dict(zip(splits.scene_name, splits.split, strict=True)) == {
        "scene-0001": "train",
        "scene-0002": "val",
    }
    manifest = json.loads(lake.get_bytes("bronze/_manifest.json"))
    assert manifest["version"] == FIXTURE_VERSION
    assert manifest["point_clouds"] == 6


def test_mini_split_config_has_ten_disjoint_scenes():
    splits = load_splits("v1.0-mini")
    assert len(splits) == 10
    assert splits["scene_name"].is_unique
