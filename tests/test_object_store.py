"""Both object-store backends behave the same; S3 is tested against moto's in-memory S3."""

import boto3
import pytest
from moto import mock_aws

from pipeline.storage.object_store import LocalObjectStore, S3ObjectStore, open_store


@pytest.fixture(params=["local", "s3"])
def store(request, tmp_path, monkeypatch):
    if request.param == "local":
        yield LocalObjectStore(tmp_path / "lake")
        return
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.delenv("S3_ENDPOINT_URL", raising=False)
    with mock_aws():
        s3 = S3ObjectStore(
            "test-bucket", "lake", client=boto3.client("s3", region_name="us-east-1")
        )
        s3.ensure_bucket()
        yield s3


def test_put_get_roundtrip(store):
    assert store.put_bytes("a/b.bin", b"hello") is True
    assert store.get_bytes("a/b.bin") == b"hello"
    assert store.exists("a/b.bin")
    assert not store.exists("a/missing.bin")


def test_put_is_idempotent(store):
    assert store.put_bytes("x.bin", b"same") is True
    assert store.put_bytes("x.bin", b"same") is False  # unchanged -> skipped
    assert store.put_bytes("x.bin", b"different") is True
    assert store.get_bytes("x.bin") == b"different"


def test_checksum_and_listing(store):
    store.put_bytes("p/1.bin", b"1")
    store.put_bytes("p/2.bin", b"2")
    store.put_bytes("q/3.bin", b"3")
    assert store.list_keys("p/") == ["p/1.bin", "p/2.bin"]
    assert store.checksum("p/1.bin") is not None
    assert store.checksum("nope") is None


def test_local_store_rejects_path_escape(tmp_path):
    with pytest.raises(ValueError):
        LocalObjectStore(tmp_path).put_bytes("../outside.bin", b"x")


def test_open_store_local(tmp_path):
    assert isinstance(open_store(str(tmp_path)), LocalObjectStore)
