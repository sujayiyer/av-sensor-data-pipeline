# Project spec: Sensor Data Pipeline (LiDAR / AV data engineering portfolio project)

## Purpose
A public, end-to-end data engineering project on real autonomous-driving sensor data.
It is meant to prove the skills a data engineer job needs (SQL, data modeling, orchestration,
data quality, Docker, cloud, CI) using the domain the author already knows (LiDAR, 3D boxes,
dataset splits, evaluation data).

Working title: `av-sensor-data-pipeline`

## Ground rules
- Public data only. No code, paths, data or results from any employer or research group.
- The author must be able to explain every file and design decision in an interview.
  Claude Code proposes and explains; the author reviews, runs and commits each step.
- Small, working increments. Every phase ends with passing tests and an updated README.
- Never commit raw data, credentials or `.env` files.

## Dataset
- Primary: **nuScenes v1.0-mini** (about 4 GB, 10 scenes, LiDAR + 3D box annotations).
  Free registration; non-commercial terms, fine for a portfolio. Check the current terms.
- Stretch: a V2X dataset (e.g. V2V4Real) to show multi-agent / cooperative data handling.
  Only if its licence and access allow it.
- Data lives in `./data/` (git-ignored). Add a `make download` target with instructions.

## Target architecture (medallion layout)
```
raw files (nuScenes JSON + .bin point clouds)
   │  ingest (Python)
   ▼
bronze  : raw metadata tables as Parquet, point clouds in object storage (MinIO locally, S3 in cloud)
   │  validate + transform (Python + pandera)
   ▼
silver  : clean, typed tables  -> scenes, samples(frames), sensors, calibrations,
          annotations(3D boxes), categories, point_cloud_files
   │  SQL models (dbt)
   ▼
gold    : analytics tables     -> points_per_frame, class_distribution, boxes_by_distance_band,
          split_summary, split_leakage_check, data_quality_report
   │
   ▼
dashboard (Streamlit or Metabase) + CSV/Parquet exports
```

## Tech stack
| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.11 | Author's strongest skill |
| Storage | Parquet + MinIO (local S3) | Industry-standard lake pattern |
| Warehouse | DuckDB locally, Postgres in Docker | SQL practice without cloud cost |
| Transforms | dbt (dbt-duckdb or dbt-postgres) | Most-requested DE tool in listings |
| Orchestration | Dagster (or Airflow) | Asset-based, easy to run locally |
| Data quality | pandera (Python) + dbt tests | Validation is the author's core strength |
| Packaging | Docker + docker-compose | One-command startup |
| CI | GitHub Actions: ruff, pytest, dbt build on a tiny sample | Shows engineering discipline |
| Cloud (phase 6) | AWS S3 + a small compute option, or GCP BigQuery sandbox | Cloud line on the CV; keep within free tier |
| Dashboard | Streamlit | Fast, Python-native |

## Data model (silver layer, minimum)
- `scenes(scene_id, name, location, n_frames, split)`
- `frames(frame_id, scene_id, timestamp_us, lidar_file_key, ego_x, ego_y, ego_z, ego_yaw)`
- `sensors(sensor_id, channel, modality)`
- `calibrations(sensor_id, frame_id, translation, rotation)`
- `annotations(annotation_id, frame_id, category, x, y, z, length, width, height, yaw, num_lidar_pts, visibility)`
- `categories(category_id, name, super_category)`
- `point_cloud_files(lidar_file_key, frame_id, n_points, bytes, checksum_sha256)`

Document the model with an ER diagram (Mermaid) in the README.

## Data quality checks (must have)
- Schema and type checks on every silver table (pandera).
- Uniqueness and not-null keys; foreign keys between frames, annotations and scenes (dbt tests).
- Point-cloud checks: file exists, point count > 0, checksum stable on re-ingest.
- Box sanity: positive dimensions, yaw in range, boxes inside a configurable sensor range.
- **Split leakage check**: no frame or scene appears in more than one split.
  Add a test that deliberately injects a leaked frame and confirms the check fails.
- Frame count check: expected count comes from the loader, never hard-coded.
- A generated `data_quality_report` table plus a short markdown summary per run.

## Gold-layer analytics (examples)
- Points per frame: distribution and outliers.
- Class distribution per split and per scene.
- Annotation counts by distance band (0-30 m, 30-50 m, 50-100 m).
- Boxes with too few LiDAR points (labeling quality signal).
- Split summary: frames, scenes and classes per split, plus leakage status.

## Repository structure
```
av-sensor-data-pipeline/
  README.md                 # problem, architecture diagram, how to run, results, lessons learned
  Makefile                  # make download | up | ingest | build | test | dashboard
  docker-compose.yml        # postgres, minio, dagster, streamlit
  pyproject.toml
  .github/workflows/ci.yml
  src/pipeline/
    ingest/                 # read nuScenes metadata + point clouds -> bronze
    validate/               # pandera schemas, point-cloud and box checks
    transform/              # bronze -> silver
    storage/                # MinIO/S3 + Parquet helpers
    orchestration/          # Dagster assets, jobs and schedules
  dbt/                      # silver -> gold models, tests, docs
  dashboard/                # Streamlit app
  tests/                    # unit + integration tests on a tiny fixture dataset
  docs/                     # ER diagram, design decisions (ADR-style notes)
```

## Phases (about 8 weeks at 8-10 h/week)
| # | Phase | Done when |
|---|---|---|
| 1 | Repo setup, Docker, download script, tiny test fixture | `make up` works; CI runs lint + tests |
| 2 | Ingest -> bronze (Parquet + MinIO) | All mini scenes ingested; re-run is idempotent |
| 3 | Validate + transform -> silver | pandera checks pass; failing data is quarantined and logged |
| 4 | dbt gold models + tests, incl. split leakage | `dbt build` green; leakage test proven to fail on injected leak |
| 5 | Orchestration (Dagster) + Streamlit dashboard | One command runs the whole pipeline; dashboard shows gold tables |
| 6 | Cloud deployment (S3 + warehouse or BigQuery) + final README | Runs in the cloud on the free tier; README has architecture, screenshots, results |
| 7 (stretch) | Second dataset (V2X / multi-agent) through the same pipeline | Shows the pipeline generalises |

## Definition of done (portfolio quality)
- Fresh clone + `make up && make ingest && make build` works on another machine.
- CI green on every commit.
- README answers: what problem, architecture diagram, data model, quality checks,
  how to run, what the dashboard shows, trade-offs and what he would do next.
- 3-5 CV bullets with numbers (frames processed, tables, tests, run time, checks).

## How to work with Claude Code
- Start each session by reading this file.
- One phase at a time. At the start of a phase, propose a short plan and wait for approval.
- Explain new concepts (dbt, Dagster assets, pandera) briefly before writing code.
- Write tests alongside code. Run them before saying a step is done.
- Keep commits small, with clear messages written by the author.
