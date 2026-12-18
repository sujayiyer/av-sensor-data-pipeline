"""Silver -> gold: run dbt against the silver Parquet files, then write the DQ summary.

dbt-duckdb reads silver Parquet in place. For a local lake that is the lake folder itself; for an
S3 lake the small silver tables are first copied to a local cache (point clouds stay in S3), which
keeps credentials and network settings out of dbt.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import duckdb

from pipeline.storage.object_store import LocalObjectStore, ObjectStore

DBT_DIR = Path(__file__).resolve().parents[2] / "dbt"
GOLD_TABLES = (
    "points_per_frame",
    "class_distribution",
    "boxes_by_distance_band",
    "sparse_boxes",
    "split_leakage_check",
    "split_summary",
    "data_quality_report",
)


@dataclass
class GoldResult:
    success: bool
    warehouse_path: Path
    tests_passed: int
    tests_warned: int
    tests_failed: int
    models_built: int
    failures: list[str]


def stage_silver(store: ObjectStore, cache_dir: Path) -> Path:
    """Directory holding silver/*.parquet that DuckDB can read."""
    if isinstance(store, LocalObjectStore):
        return Path(store.local_path("silver"))
    for key in store.list_keys("silver/"):
        if "/_quarantine/" in key:
            continue
        target = cache_dir / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(store.get_bytes(key))
    return cache_dir / "silver"


def run_dbt(silver_dir: Path, warehouse_path: Path) -> GoldResult:
    """`dbt run` (build every gold table), then `dbt test` (judge them).

    Deliberately two steps instead of `dbt build`: `build` skips models downstream of a failing
    test, so a leak would hide the very `split_leakage_check` table that explains it. Here the
    tables always exist for the report and dashboard, and failing tests still fail the run.
    """
    from dbt.cli.main import dbtRunner

    warehouse_path.parent.mkdir(parents=True, exist_ok=True)
    os.environ["SILVER_DIR"] = str(silver_dir.resolve())
    os.environ["WAREHOUSE_PATH"] = str(warehouse_path.resolve())
    runner = dbtRunner()
    args = ["--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR), "--quiet"]

    passed = warned = failed = models = 0
    failures: list[str] = []
    success = True
    for command in ("run", "test"):
        res = runner.invoke([command, *args])
        success = success and res.success
        if res.exception is not None:
            failures.append(f"dbt {command} raised: {res.exception}")
        for r in getattr(res.result, "results", None) or []:
            status = str(r.status).lower()
            if r.node.resource_type == "model":
                if status == "success":
                    models += 1
                else:
                    failures.append(f"{r.node.name}: {status} - {r.message}")
            elif status == "pass":
                passed += 1
            elif status == "warn":
                warned += 1
            else:
                failed += 1
                failures.append(f"{r.node.name}: {status} ({r.failures} rows)")
        if command == "run" and not res.success:
            break  # no point testing tables that did not build
    return GoldResult(success, warehouse_path, passed, warned, failed, models, failures)


def read_gold(warehouse_path: Path, table: str):
    # Same settings as dbt-duckdb's own connection (it may still be open in this process).
    with duckdb.connect(str(warehouse_path)) as con:
        return con.execute(f"select * from gold.{table}").df()  # noqa: S608 - fixed table names


def _md_table(df) -> str:
    if df.empty:
        return "_(no rows)_\n"
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines) + "\n"


def write_dq_summary(warehouse_path: Path, version: str, out_path: Path, dbt: GoldResult) -> str:
    """Short markdown summary of the run: splits, leaks, and every check that did not pass."""
    dq = read_gold(warehouse_path, "data_quality_report")
    splits = read_gold(warehouse_path, "split_summary")
    leaks = read_gold(warehouse_path, "split_leakage_check")
    counts = dq["status"].value_counts().to_dict()
    not_passing = dq[dq["status"] != "pass"]

    text = "\n".join(
        [
            f"# Data quality summary: {version}",
            "",
            f"- Checks: **{len(dq)}** total, {counts.get('pass', 0)} pass, "
            f"{counts.get('warn', 0)} warn, {counts.get('fail', 0)} fail",
            f"- dbt: {dbt.models_built} models built, {dbt.tests_passed} tests passed, "
            f"{dbt.tests_warned} warned, {dbt.tests_failed} failed",
            f"- Split leakage: **{'none' if leaks.empty else f'{len(leaks)} leak(s)'}**",
            "",
            "## Splits",
            _md_table(splits),
            "## Checks that did not pass",
            _md_table(not_passing[["layer", "table_name", "check_name", "rows_failed", "status"]]),
        ]
    )
    if not leaks.empty:
        text += "\n## Leaks\n" + _md_table(leaks)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text)
    return text
