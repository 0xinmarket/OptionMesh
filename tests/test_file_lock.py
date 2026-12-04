from __future__ import annotations

from app.data.file_lock import InterProcessFileLock


def test_interprocess_file_lock_is_exclusive_and_reusable(tmp_path) -> None:
    path = tmp_path / "writer.lock"
    first = InterProcessFileLock(path)
    second = InterProcessFileLock(path)

    assert first.acquire(timeout=0.0) is True
    assert second.acquire(timeout=0.0) is False
    first.release()
    assert second.acquire(timeout=0.0) is True
    second.release()
