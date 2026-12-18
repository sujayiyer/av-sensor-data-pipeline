"""Read and write pandas DataFrames as Parquet objects in an ObjectStore.

Writes are deterministic (no timestamps in the file, fixed compression, no pandas index), so
writing the same DataFrame twice produces identical bytes and the store skips the second write.
"""

from __future__ import annotations

import io

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from pipeline.storage.object_store import ObjectStore


def to_parquet_bytes(df: pd.DataFrame, schema: pa.Schema | None = None) -> bytes:
    table = pa.Table.from_pandas(df, schema=schema, preserve_index=False)
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="zstd")
    return buf.getvalue()


def write_table(
    store: ObjectStore, key: str, df: pd.DataFrame, schema: pa.Schema | None = None
) -> bool:
    """Write `df` to `key`. Returns True if the object changed."""
    return store.put_bytes(key, to_parquet_bytes(df, schema))


def read_table(store: ObjectStore, key: str) -> pd.DataFrame:
    return pq.read_table(io.BytesIO(store.get_bytes(key))).to_pandas()
