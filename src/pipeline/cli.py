"""Command-line entry points used by the Makefile:  python -m pipeline.cli <command>."""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import asdict
from pathlib import Path

from pipeline.config import Settings
from pipeline.storage.object_store import open_store


def cmd_ingest(settings: Settings) -> int:
    from pipeline.ingest.bronze import ingest_bronze

    if not settings.version_dir.is_dir():
        print(
            f"No nuScenes metadata at {settings.version_dir}. Run `make download` first, "
            "or `make demo` to run on the synthetic fixture.",
            file=sys.stderr,
        )
        return 1
    start = time.perf_counter()
    report = ingest_bronze(settings.dataroot, settings.version, open_store(settings.lake_uri))
    elapsed = time.perf_counter() - start
    print(f"Bronze ingest of {settings.version} into {settings.lake_uri} ({elapsed:.1f}s)")
    for key, value in asdict(report).items():
        print(f"  {key}: {value}")
    return 0


COMMANDS = {"ingest": cmd_ingest}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pipeline", description=__doc__)
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("--dataroot", type=Path, help="override DATAROOT")
    parser.add_argument("--version", help="override NUSCENES_VERSION")
    parser.add_argument("--lake", help="override LAKE_URI")
    args = parser.parse_args(argv)

    defaults = Settings()
    settings = Settings(
        dataroot=args.dataroot or defaults.dataroot,
        version=args.version or defaults.version,
        lake_uri=args.lake or defaults.lake_uri,
        warehouse_path=defaults.warehouse_path,
        sensor_range_m=defaults.sensor_range_m,
    )
    return COMMANDS[args.command](settings)


if __name__ == "__main__":
    sys.exit(main())
