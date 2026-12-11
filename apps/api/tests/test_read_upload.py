"""read_upload refuses an oversized file before loading it (security review M3)."""

import io

import pytest
from fastapi import HTTPException, UploadFile

from app.files.service import MAX_UPLOAD_BYTES, read_upload


class _Spy(io.BytesIO):
    def __init__(self, data: bytes):
        super().__init__(data)
        self.read_sizes: list[int] = []

    def read(self, size: int | None = -1) -> bytes:
        self.read_sizes.append(size)
        return super().read(size)


async def test_small_file_is_read_whole():
    up = UploadFile(io.BytesIO(b"%PDF-1.7 hello"), size=14)
    assert await read_upload(up, max_bytes=100) == b"%PDF-1.7 hello"


async def test_declared_size_over_limit_is_413_without_reading():
    spy = _Spy(b"x" * 10)
    up = UploadFile(spy, size=101)
    with pytest.raises(HTTPException) as exc:
        await read_upload(up, max_bytes=100)
    assert exc.value.status_code == 413
    assert spy.read_sizes == []


async def test_unknown_size_reads_at_most_one_byte_past_the_limit():
    spy = _Spy(b"x" * 500)
    up = UploadFile(spy, size=None)
    with pytest.raises(HTTPException) as exc:
        await read_upload(up, max_bytes=100)
    assert exc.value.status_code == 413
    assert spy.read_sizes == [101]


def test_default_limit_is_the_largest_stage_limit():
    assert MAX_UPLOAD_BYTES == 50 * 1024 * 1024
