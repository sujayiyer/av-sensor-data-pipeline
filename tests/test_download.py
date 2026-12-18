"""The nuScenes download helper: idempotent, and refuses wrong or unsafe archives."""

import io
import tarfile

import pytest

from pipeline.ingest.download import ArchiveError, ensure_dataset


def make_tgz(path, files: dict[str, bytes]) -> None:
    with tarfile.open(path, "w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def test_missing_archive(tmp_path):
    assert ensure_dataset(tmp_path / "nope.tgz", tmp_path / "out", "v1.0-mini") == "missing"


def test_extracts_then_is_idempotent(tmp_path):
    archive, out = tmp_path / "mini.tgz", tmp_path / "out"
    make_tgz(archive, {"v1.0-mini/scene.json": b"[]", "samples/LIDAR_TOP/a.pcd.bin": b""})
    assert ensure_dataset(archive, out, "v1.0-mini") == "extracted"
    assert (out / "v1.0-mini" / "scene.json").is_file()
    assert ensure_dataset(archive, out, "v1.0-mini") == "present"


def test_wrong_archive_is_rejected(tmp_path):
    archive = tmp_path / "other.tgz"
    make_tgz(archive, {"something/else.txt": b"hi"})
    with pytest.raises(ArchiveError, match="does not contain"):
        ensure_dataset(archive, tmp_path / "out", "v1.0-mini")


def test_not_a_tarball_is_rejected(tmp_path):
    archive = tmp_path / "broken.tgz"
    archive.write_bytes(b"definitely not gzip")
    with pytest.raises(ArchiveError, match="not a readable"):
        ensure_dataset(archive, tmp_path / "out", "v1.0-mini")


def test_path_traversal_is_blocked(tmp_path):
    archive = tmp_path / "evil.tgz"
    make_tgz(archive, {"v1.0-mini/scene.json": b"[]", "../escaped.txt": b"x"})
    with pytest.raises(ArchiveError):
        ensure_dataset(archive, tmp_path / "out", "v1.0-mini")
    assert not (tmp_path / "escaped.txt").exists()
