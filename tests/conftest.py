"""Shared test fixtures: paths to the tiny synthetic nuScenes dataset."""

from pathlib import Path

import pytest

from pipeline.ingest.nuscenes_reader import load_tables

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "nuscenes-tiny"
FIXTURE_VERSION = "v1.0-tiny"


@pytest.fixture(scope="session")
def dataroot() -> Path:
    return FIXTURE_ROOT


@pytest.fixture(scope="session")
def tables() -> dict[str, list[dict]]:
    return load_tables(FIXTURE_ROOT / FIXTURE_VERSION)
