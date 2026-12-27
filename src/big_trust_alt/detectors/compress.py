"""Decompress small in-memory members (bounded output)."""

from __future__ import annotations

import gzip
import io
import lzma
from compression import zstd

MAX_OUTPUT = 32 << 20


class Bounded:
    """Read-only stream that refuses to give more than `limit` bytes in total."""

    def __init__(self, stream, limit: int) -> None:
        self.stream, self.left = stream, limit

    def read(self, n: int) -> bytes:
        data = self.stream.read(n)
        self.left -= len(data)
        if self.left < 0:
            raise ValueError("archive expands too much")
        return data


def open_compressed(name: str, raw: bytes) -> bytes:
    if name.endswith(".gz"):
        opener = gzip.open
    elif name.endswith(".xz"):
        opener = lzma.open
    elif name.endswith(".zst"):
        opener = zstd.open
    elif name.endswith(".tar"):
        return raw
    else:
        raise ValueError(f"unsupported compression in {name}")
    with opener(io.BytesIO(raw)) as stream:
        data = stream.read(MAX_OUTPUT + 1)
    if len(data) > MAX_OUTPUT:
        raise ValueError("member expands too much")
    return data
