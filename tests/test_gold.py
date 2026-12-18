"""Silver -> gold with dbt: models build, tests pass on clean data, and leakage FAILS the build.

These are integration tests: they run the real pipeline (bronze, silver, dbt) on the fixture.
"""

import os
import shutil

import pandas as pd
import pytest

from pipeline.gold import read_gold, run_dbt, write_dq_summary
from pipeline.ingest.bronze import ingest_bronze
from pipeline.ingest.nuscenes_reader import lidar_keyframes, load_tables
from pipeline.storage.object_store import LocalObjectStore
from pipeline.transform.silver import build_silver
from tests.conftest import FIXTURE_VERSION


@pytest.fixture(autouse=True)
def _restore_env(monkeypatch):
    # run_dbt sets these; monkeypatch restores the original values after each test.
    monkeypatch.setenv("SILVER_DIR", "")
    monkeypatch.setenv("WAREHOUSE_PATH", "")


def pipeline(raw_root, tmp_path, splits=None):
    lake = LocalObjectStore(tmp_path / "lake")
    ingest_bronze(raw_root, FIXTURE_VERSION, lake, splits=splits)
    build_silver(lake)
    return run_dbt(tmp_path / "lake" / "silver", tmp_path / "warehouse.duckdb")


@pytest.fixture(scope="module")
def clean(tmp_path_factory, dataroot):
    tmp = tmp_path_factory.mktemp("clean")
    saved = {k: os.environ.get(k) for k in ("SILVER_DIR", "WAREHOUSE_PATH")}
    result = pipeline(dataroot, tmp)
    for k, v in saved.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return result


def test_clean_build_succeeds(clean):
    assert clean.success, clean.failures
    assert clean.models_built == 7
    assert clean.tests_failed == 0
    assert clean.tests_passed > 30


def test_no_leakage_on_clean_splits(clean):
    assert read_gold(clean.warehouse_path, "split_leakage_check").empty
    summary = read_gold(clean.warehouse_path, "split_summary").set_index("split")
    assert set(summary.index) == {"train", "val"}
    assert (summary.leakage_status == "clean").all()
    assert summary.n_frames.sum() == 6


def test_class_distribution_shares_sum_to_one(clean):
    dist = read_gold(clean.warehouse_path, "class_distribution")
    assert dist.groupby("split").share_of_split.sum().round(4).eq(1.0).all()


def test_distance_bands_cover_every_box(clean):
    bands = read_gold(clean.warehouse_path, "boxes_by_distance_band")
    assert bands.n_boxes.sum() == 12
    assert "outside bands" not in set(bands.distance_band)


def test_dq_report_merges_silver_and_gold_checks(clean, tmp_path):
    dq = read_gold(clean.warehouse_path, "data_quality_report")
    assert {"silver", "gold"} == set(dq.layer)
    assert "split_leakage" in set(dq.check_name)
    assert not (dq.status == "fail").any()
    text = write_dq_summary(clean.warehouse_path, FIXTURE_VERSION, tmp_path / "dq.md", clean)
    assert "Split leakage: **none**" in text


def test_injected_leaked_frame_fails_the_build(dataroot, tmp_path):
    """Copy a train frame's LiDAR sweep into a val frame: same bytes in two splits = leakage."""
    raw = tmp_path / "raw"
    shutil.copytree(dataroot, raw)
    tables = load_tables(raw / FIXTURE_VERSION)
    scene_name = {sc["token"]: sc["name"] for sc in tables["scene"]}
    scene_of = {s["token"]: scene_name[s["scene_token"]] for s in tables["sample"]}
    lidar = sorted(lidar_keyframes(tables), key=lambda r: r["filename"])
    train = next(sd for sd in lidar if scene_of[sd["sample_token"]] == "scene-0001")
    val = next(sd for sd in lidar if scene_of[sd["sample_token"]] == "scene-0002")
    (raw / val["filename"]).write_bytes((raw / train["filename"]).read_bytes())

    result = pipeline(raw, tmp_path)
    assert not result.success
    assert any("assert_no_split_leakage" in f for f in result.failures)
    leaks = read_gold(result.warehouse_path, "split_leakage_check")
    assert leaks.leak_type.tolist() == ["frame_in_multiple_splits"]
    assert leaks.splits.iloc[0] == "train, val"
    summary = read_gold(result.warehouse_path, "split_summary")
    assert (summary.leakage_status == "LEAK").all()


def test_scene_in_two_splits_fails_the_build(dataroot, tmp_path):
    leaky = pd.DataFrame(
        {"scene_name": ["scene-0001", "scene-0001", "scene-0002"], "split": ["train", "val", "val"]}
    )
    result = pipeline(dataroot, tmp_path, splits=leaky)
    assert not result.success
    leaks = read_gold(result.warehouse_path, "split_leakage_check")
    assert "scene_in_multiple_splits" in set(leaks.leak_type)
    dq = read_gold(result.warehouse_path, "data_quality_report").set_index("check_name")
    assert dq.loc["split_leakage", "status"] == "fail"
