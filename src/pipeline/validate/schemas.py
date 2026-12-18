"""pandera schemas: the data contract for every silver table.

pandera checks a DataFrame against a declared schema (columns, types, nullability, uniqueness,
value ranges) and, with `lazy=True`, reports *every* failing row instead of stopping at the first.
We use that row-level report to quarantine bad rows instead of failing the whole run (see
`pipeline.validate.quarantine`).

Box conventions (nuScenes): sizes are metres; yaw is the heading around the z axis in radians,
normalised to [-pi, pi]; positions are in the global map frame.
"""

from __future__ import annotations

import math

import numpy as np
import pandera.pandas as pa
from pandera.pandas import Check, Column, DataFrameSchema

YAW_RANGE = Check.in_range(-math.pi, math.pi, error="yaw_in_[-pi,pi]")
POSITIVE = Check.gt(0, error="positive")
FINITE = Check(lambda s: np.isfinite(s), element_wise=False, error="finite")
SHA256 = Check.str_matches(r"^[0-9a-f]{64}$", error="sha256_hex")
TOKEN = Check.str_length(min_value=1, error="non_empty")
VISIBILITY_LEVELS = ("v0-40", "v40-60", "v60-80", "v80-100")
SPLITS = ("train", "val", "test")


def _key(**kw) -> Column:
    """A primary-key column: string, required, unique."""
    return Column(str, TOKEN, nullable=False, unique=True, **kw)


def _fk() -> Column:
    """A foreign-key column: string, required (existence is checked by dbt relationship tests)."""
    return Column(str, TOKEN, nullable=False)


def _unit_quaternion(df) -> pa.typing.Series[bool]:
    norm = np.sqrt(df.rotation_w**2 + df.rotation_x**2 + df.rotation_y**2 + df.rotation_z**2)
    return (norm - 1.0).abs() < 1e-3


SCENES = DataFrameSchema(
    {
        "scene_id": _key(),
        "name": Column(str, nullable=False, unique=True),
        "location": Column(str, nullable=False),
        "n_frames": Column(int, POSITIVE, nullable=False),
        # NULL when the scene is assigned to zero or several splits; the gold-layer leakage
        # check reports those, so they are deliberately not quarantined here.
        "split": Column(str, Check.isin(SPLITS, error="known_split"), nullable=True),
    },
    strict=True,
    coerce=True,
)

SCENE_SPLITS = DataFrameSchema(
    {
        "scene_name": Column(str, TOKEN, nullable=False),
        "split": Column(str, Check.isin(SPLITS, error="known_split"), nullable=False),
    },
    strict=True,
    coerce=True,
)

FRAMES = DataFrameSchema(
    {
        "frame_id": _key(),
        "scene_id": _fk(),
        "timestamp_us": Column(int, POSITIVE, nullable=False),
        "lidar_file_key": Column(str, TOKEN, nullable=False, unique=True),
        "ego_x": Column(float, FINITE, nullable=False),
        "ego_y": Column(float, FINITE, nullable=False),
        "ego_z": Column(float, FINITE, nullable=False),
        "ego_yaw": Column(float, YAW_RANGE, nullable=False),
    },
    strict=True,
    coerce=True,
)

SENSORS = DataFrameSchema(
    {
        "sensor_id": _key(),
        "channel": Column(str, nullable=False, unique=True),
        "modality": Column(str, Check.isin(("lidar", "camera", "radar")), nullable=False),
    },
    strict=True,
    coerce=True,
)

CALIBRATIONS = DataFrameSchema(
    {
        "sensor_id": _fk(),
        "frame_id": _fk(),
        "translation_x": Column(float, FINITE, nullable=False),
        "translation_y": Column(float, FINITE, nullable=False),
        "translation_z": Column(float, FINITE, nullable=False),
        "rotation_w": Column(float, nullable=False),
        "rotation_x": Column(float, nullable=False),
        "rotation_y": Column(float, nullable=False),
        "rotation_z": Column(float, nullable=False),
    },
    checks=[Check(_unit_quaternion, error="unit_quaternion")],
    unique=["sensor_id", "frame_id"],
    strict=True,
    coerce=True,
)

CATEGORIES = DataFrameSchema(
    {
        "category_id": _key(),
        "name": Column(str, nullable=False, unique=True),
        "super_category": Column(str, nullable=False),
    },
    strict=True,
    coerce=True,
)


def annotations_schema(sensor_range_m: float) -> DataFrameSchema:
    """Built per run because the sensor range is configurable (SENSOR_RANGE_M)."""
    return DataFrameSchema(
        {
            "annotation_id": _key(),
            "frame_id": _fk(),
            "instance_id": _fk(),
            "category": Column(str, nullable=False),
            "x": Column(float, FINITE, nullable=False),
            "y": Column(float, FINITE, nullable=False),
            "z": Column(float, FINITE, nullable=False),
            "length": Column(float, POSITIVE, nullable=False),
            "width": Column(float, POSITIVE, nullable=False),
            "height": Column(float, POSITIVE, nullable=False),
            "yaw": Column(float, YAW_RANGE, nullable=False),
            "num_lidar_pts": Column(int, Check.ge(0), nullable=False),
            "visibility": Column(str, Check.isin(VISIBILITY_LEVELS), nullable=True),
            "distance_to_ego_m": Column(
                float,
                Check.in_range(0, sensor_range_m, error=f"within_sensor_range_{sensor_range_m:g}m"),
                nullable=False,
            ),
        },
        strict=True,
        coerce=True,
    )


POINT_CLOUD_FILES = DataFrameSchema(
    {
        "lidar_file_key": _key(),
        "frame_id": Column(str, TOKEN, nullable=False, unique=True),
        # Nullable "Int64" so a missing file (NULL count) fails `not_nullable` and is
        # quarantined, instead of crashing the int conversion.
        "n_points": Column("Int64", POSITIVE, nullable=False),
        "bytes": Column("Int64", POSITIVE, nullable=False),
        "checksum_sha256": Column(str, SHA256, nullable=False),
    },
    strict=True,
    coerce=True,
)
