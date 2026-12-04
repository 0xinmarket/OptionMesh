"""Small cross-platform inter-process lock used by local cache writers."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import BinaryIO


def replace_snapshot(temporary: Path, target: Path) -> bool:
    """Bounded Windows sharing-violation retry; never remove the old target."""
    for attempt in range(5):
        try:
            temporary.replace(target)
            return True
        except PermissionError:
            time.sleep(0.025 * (attempt + 1))
    return False


class InterProcessFileLock:
    """Own one byte in a lock file until released.

    The lock is advisory and intentionally project-local. It prevents two
    launchers from running independent collectors and serialises atomic cache
    alias updates without introducing another service.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle: BinaryIO | None = None

    def acquire(self, timeout: float = 0.5) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b"0")
            handle.flush()
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._handle = handle
                return True
            except (BlockingIOError, OSError):
                if time.monotonic() >= deadline:
                    handle.close()
                    return False
                time.sleep(0.05)

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    def __enter__(self) -> "InterProcessFileLock":
        if not self.acquire(timeout=0.5):
            raise TimeoutError(f"Could not acquire cache lock: {self.path}")
        return self

    def __exit__(self, *_: object) -> None:
        self.release()
