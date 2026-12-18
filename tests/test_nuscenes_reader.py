"""Reading raw nuScenes files: metadata tables and LiDAR point clouds."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from pipeline.ingest.nuscenes_reader import (
    LIDAR_FIELDS,
    NuScenesFormatError,
    lidar_keyframes,
    load_table,
    read_lidar_points,
)

REPO = Path(__file__).resolve().parents[1]


def test_one_lidar_keyframe_per_sample(tables):
    keyframes = lidar_keyframes(tables)
    assert len(keyframes) == len(tables["sample"])
    assert {sd["sample_token"] for sd in keyframes} == {s["token"] for s in tables["sample"]}


def test_lidar_files_exist_and_have_points(tables, dataroot):
    for sd in lidar_keyframes(tables):
        points = read_lidar_points(dataroot / sd["filename"])
        assert points.shape[0] > 0
        assert points.shape[1] == len(LIDAR_FIELDS)
        assert points.dtype == np.float32
        assert np.isfinite(points).all()


def test_truncated_point_cloud_is_rejected(tmp_path):
    bad = tmp_path / "bad.pcd.bin"
    bad.write_bytes(b"\x00" * 21)  # one byte more than a single 20-byte point
    with pytest.raises(NuScenesFormatError, match="not a multiple"):
        read_lidar_points(bad)


def test_missing_table_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_table(tmp_path, "scene")


def test_table_must_be_a_list(tmp_path):
    (tmp_path / "scene.json").write_text(json.dumps({"not": "a list"}))
    with pytest.raises(NuScenesFormatError):
        load_table(tmp_path, "scene")


def test_fixture_generator_is_deterministic(tmp_path, dataroot):
    """Regenerating the fixture gives byte-identical files to the committed copy."""
    subprocess.run(
        [sys.executable, str(REPO / "scripts" / "make_fixture.py"), str(tmp_path)], check=True
    )
    committed = sorted(p.relative_to(dataroot) for p in dataroot.rglob("*") if p.is_file())
    fresh = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file())
    assert committed == fresh
    for rel in committed:
        assert (dataroot / rel).read_bytes() == (tmp_path / rel).read_bytes(), rel
