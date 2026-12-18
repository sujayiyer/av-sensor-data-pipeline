"""Check for and extract the nuScenes v1.0-mini archive into data/nuscenes/.

nuScenes needs a free account, so the archive cannot be fetched by a script.
The user downloads it once by hand; this module verifies and extracts it, and
does nothing if it is already extracted (safe to re-run).

Run with:  make download   (or: uv run python -m pipeline.ingest.download)
"""

from __future__ import annotations

import sys
import tarfile
from pathlib import Path

VERSION = "v1.0-mini"
DATA_DIR = Path("data")
ARCHIVE = DATA_DIR / f"{VERSION}.tgz"
DATAROOT = DATA_DIR / "nuscenes"

INSTRUCTIONS = f"""\
nuScenes {VERSION} not found.

1. Create a free account at https://www.nuscenes.org/sign-up and accept the terms of use
   (non-commercial use; read them before using the data).
2. Go to https://www.nuscenes.org/nuscenes#download, section "Full dataset (v1.0)",
   and download "Mini" (about 4 GB): {VERSION}.tgz
3. Move the file to: {ARCHIVE.resolve()}
4. Run `make download` again.
"""


class ArchiveError(RuntimeError):
    """The archive exists but is not a usable nuScenes archive."""


def is_extracted(dataroot: Path, version: str = VERSION) -> bool:
    """True when the metadata folder for `version` exists under `dataroot`."""
    return (dataroot / version / "scene.json").is_file()


def extract_archive(archive: Path, dataroot: Path, version: str = VERSION) -> None:
    """Extract `archive` into `dataroot`, after checking it holds `<version>/scene.json`.

    Uses tarfile's "data" filter, which rejects absolute paths, `..` and links that
    point outside the target folder (protection against malicious archives).
    """
    marker = f"{version}/scene.json"
    try:
        with tarfile.open(archive, "r:gz") as tar:
            names = tar.getnames()
            if not any(n.removeprefix("./") == marker for n in names):
                raise ArchiveError(f"{archive} does not contain {marker}; wrong file?")
            dataroot.mkdir(parents=True, exist_ok=True)
            tar.extractall(dataroot, filter="data")
    except tarfile.TarError as exc:
        raise ArchiveError(f"{archive} is not a readable .tgz archive: {exc}") from exc


def ensure_dataset(
    archive: Path = ARCHIVE, dataroot: Path = DATAROOT, version: str = VERSION
) -> str:
    """Make sure the dataset is extracted. Returns "present", "extracted" or "missing"."""
    if is_extracted(dataroot, version):
        return "present"
    if not archive.is_file():
        return "missing"
    extract_archive(archive, dataroot, version)
    return "extracted"


def main() -> int:
    try:
        status = ensure_dataset()
    except ArchiveError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if status == "missing":
        print(INSTRUCTIONS)
        return 1
    if status == "present":
        print(f"nuScenes {VERSION} already extracted in {DATAROOT}/ - nothing to do.")
    else:
        print(f"Extracted {ARCHIVE} into {DATAROOT}/.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
