"""The test fixture must be a valid nuScenes-shaped dataset, or every later test is meaningless.

These checks also preview the Phase 3/4 data-quality rules (keys, foreign keys, counts).
"""

import pytest

from pipeline.ingest.nuscenes_reader import TABLES


def test_all_tables_present_and_non_empty(tables):
    assert set(tables) == set(TABLES)
    for name, rows in tables.items():
        assert rows, f"table {name} is empty"


@pytest.mark.parametrize("name", TABLES)
def test_tokens_are_unique(tables, name):
    tokens = [row["token"] for row in tables[name]]
    assert len(tokens) == len(set(tokens)), f"duplicate tokens in {name}"


@pytest.mark.parametrize(
    ("child", "fk", "parent"),
    [
        ("scene", "log_token", "log"),
        ("sample", "scene_token", "scene"),
        ("sample_data", "sample_token", "sample"),
        ("sample_data", "ego_pose_token", "ego_pose"),
        ("sample_data", "calibrated_sensor_token", "calibrated_sensor"),
        ("calibrated_sensor", "sensor_token", "sensor"),
        ("sample_annotation", "sample_token", "sample"),
        ("sample_annotation", "instance_token", "instance"),
        ("sample_annotation", "visibility_token", "visibility"),
        ("instance", "category_token", "category"),
    ],
)
def test_foreign_keys_resolve(tables, child, fk, parent):
    parent_tokens = {row["token"] for row in tables[parent]}
    dangling = [row["token"] for row in tables[child] if row[fk] not in parent_tokens]
    assert not dangling, f"{child}.{fk} -> {parent}: {len(dangling)} dangling references"


def test_scene_frame_count_matches_samples(tables):
    """nbr_samples is the loader's expected count; never hard-code frame counts."""
    for scene in tables["scene"]:
        actual = sum(1 for s in tables["sample"] if s["scene_token"] == scene["token"])
        assert actual == scene["nbr_samples"], scene["name"]


def test_sample_chain_is_ordered(tables):
    """prev/next links walk each scene's frames in strictly increasing time."""
    by_token = {s["token"]: s for s in tables["sample"]}
    for scene in tables["scene"]:
        tok, seen, last_ts = scene["first_sample_token"], 0, -1
        while tok:
            sample = by_token[tok]
            assert sample["timestamp"] > last_ts
            last_ts, tok, seen = sample["timestamp"], sample["next"], seen + 1
        assert seen == scene["nbr_samples"]


def test_box_sizes_positive(tables):
    for ann in tables["sample_annotation"]:
        assert all(d > 0 for d in ann["size"]), ann["token"]
