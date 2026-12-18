# Silver data model

Built by `src/pipeline/transform/silver.py`, validated by `src/pipeline/validate/schemas.py`.
Every foreign key below holds in silver: rows whose parent was quarantined are quarantined too.

```mermaid
erDiagram
    scenes ||--o{ frames : "has"
    scenes ||--o{ scene_splits : "assigned to (by name)"
    frames ||--|| point_cloud_files : "LiDAR sweep"
    frames ||--o{ annotations : "3D boxes"
    frames ||--o{ calibrations : "per sensor"
    sensors ||--o{ calibrations : "mounted as"
    categories ||--o{ annotations : "label (by name)"

    scenes {
        string scene_id PK
        string name UK
        string location
        int n_frames "expected count, from the loader"
        string split "NULL if in 0 or 2+ splits"
    }
    scene_splits {
        string scene_name FK
        string split "train | val | test"
    }
    frames {
        string frame_id PK "nuScenes sample token"
        string scene_id FK
        bigint timestamp_us
        string lidar_file_key FK
        double ego_x
        double ego_y
        double ego_z
        double ego_yaw "radians, [-pi, pi]"
    }
    point_cloud_files {
        string lidar_file_key PK "object-store key"
        string frame_id FK
        bigint n_points "> 0"
        bigint bytes
        string checksum_sha256 "stable across runs"
    }
    annotations {
        string annotation_id PK
        string frame_id FK
        string instance_id "tracked object"
        string category FK
        double x
        double y
        double z
        double length "> 0"
        double width "> 0"
        double height "> 0"
        double yaw "radians, [-pi, pi]"
        int num_lidar_pts
        string visibility "v0-40 ... v80-100"
        double distance_to_ego_m "<= SENSOR_RANGE_M"
    }
    calibrations {
        string sensor_id FK
        string frame_id FK
        double translation_x
        double translation_y
        double translation_z
        double rotation_w "unit quaternion"
        double rotation_x
        double rotation_y
        double rotation_z
    }
    sensors {
        string sensor_id PK
        string channel UK "LIDAR_TOP, CAM_FRONT, ..."
        string modality
    }
    categories {
        string category_id PK
        string name UK "e.g. vehicle.car"
        string super_category "e.g. vehicle"
    }
```

## Mapping from nuScenes
| Silver | nuScenes source | Note |
|---|---|---|
| `frames` | `sample` + LIDAR_TOP keyframe `sample_data` + `ego_pose` | one frame = one annotated keyframe (2 Hz) |
| `annotations.width/length/height` | `sample_annotation.size` | nuScenes order is **[width, length, height]** |
| `*.yaw` | `rotation` quaternion [w, x, y, z] | `atan2(2(wz + xy), 1 - 2(y² + z²))` |
| `annotations.category` | `sample_annotation -> instance -> category` | boxes inherit the tracked instance's class |
| `annotations.distance_to_ego_m` | box centre vs. frame's ego pose | horizontal (x, y) distance |
| `calibrations` | `calibrated_sensor` per keyframe `sample_data` | one row per (sensor, frame) |
| `scene_splits` | `config/splits.json` | official devkit lists for v1.0-mini |
