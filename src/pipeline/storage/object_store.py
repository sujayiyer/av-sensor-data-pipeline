"""A tiny object-store interface with two backends: a local folder and S3 (AWS or MinIO).

The rest of the pipeline only calls `put_bytes / get_bytes / exists / list_keys`, so moving
from a laptop folder to MinIO to AWS S3 is a change of `LAKE_URI`, not of code.

Idempotency: every object carries its SHA-256. `put_bytes` compares checksums first and skips
the write when the content is unchanged, so re-running an ingest uploads nothing new.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Protocol


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ObjectStore(Protocol):
    uri: str

    def put_bytes(self, key: str, data: bytes) -> bool:
        """Store `data` at `key`. Returns True if written, False if identical content existed."""
        ...

    def get_bytes(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...

    def checksum(self, key: str) -> str | None:
        """SHA-256 of the stored object, or None if it does not exist."""
        ...

    def list_keys(self, prefix: str = "") -> list[str]: ...

    def local_path(self, key: str) -> str:
        """A path or URL that DuckDB can read directly (for dbt sources)."""
        ...


class LocalObjectStore:
    """Objects are files under `root`; keys are relative POSIX paths."""

    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.uri = str(self.root)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError(f"key escapes the store root: {key!r}")
        return path

    def put_bytes(self, key: str, data: bytes) -> bool:
        if self.checksum(key) == sha256_hex(data):
            return False
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)  # atomic: readers never see a half-written file
        return True

    def get_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def checksum(self, key: str) -> str | None:
        path = self._path(key)
        return sha256_hex(path.read_bytes()) if path.is_file() else None

    def list_keys(self, prefix: str = "") -> list[str]:
        base = self.root / prefix
        if not base.exists():
            return []
        return sorted(
            p.relative_to(self.root).as_posix()
            for p in base.rglob("*")
            if p.is_file() and not p.name.endswith(".tmp")
        )

    def local_path(self, key: str) -> str:
        return str(self._path(key))


class S3ObjectStore:
    """Objects in an S3 bucket under an optional prefix. Works with AWS S3 and MinIO."""

    def __init__(self, bucket: str, prefix: str = "", client=None):
        if client is None:
            client = make_s3_client()
        self.client = client
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.uri = f"s3://{bucket}/{self.prefix}".rstrip("/")

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def ensure_bucket(self) -> None:
        from botocore.exceptions import ClientError

        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self.client.create_bucket(Bucket=self.bucket)

    def put_bytes(self, key: str, data: bytes) -> bool:
        digest = sha256_hex(data)
        if self.checksum(key) == digest:
            return False
        self.client.put_object(
            Bucket=self.bucket, Key=self._key(key), Body=data, Metadata={"sha256": digest}
        )
        return True

    def get_bytes(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=self._key(key))["Body"].read()

    def _head(self, key: str) -> dict | None:
        from botocore.exceptions import ClientError

        try:
            return self.client.head_object(Bucket=self.bucket, Key=self._key(key))
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    def exists(self, key: str) -> bool:
        return self._head(key) is not None

    def checksum(self, key: str) -> str | None:
        head = self._head(key)
        return None if head is None else head.get("Metadata", {}).get("sha256")

    def list_keys(self, prefix: str = "") -> list[str]:
        full = self._key(prefix)
        keys: list[str] = []
        for page in self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=full
        ):
            keys.extend(obj["Key"] for obj in page.get("Contents", []))
        strip = len(self.prefix) + 1 if self.prefix else 0
        return sorted(k[strip:] for k in keys)

    def local_path(self, key: str) -> str:
        return f"s3://{self.bucket}/{self._key(key)}"


def make_s3_client():
    """boto3 S3 client. Uses S3_ENDPOINT_URL for MinIO; standard AWS env/credentials otherwise."""
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("S3_ENDPOINT_URL") or None,
        region_name=os.environ.get("AWS_REGION", "us-east-1"),
    )


def open_store(uri: str) -> ObjectStore:
    """`s3://bucket/prefix` -> S3ObjectStore (bucket created if missing); else a local folder."""
    if uri.startswith("s3://"):
        bucket, _, prefix = uri.removeprefix("s3://").partition("/")
        store = S3ObjectStore(bucket, prefix)
        store.ensure_bucket()
        return store
    return LocalObjectStore(uri)
