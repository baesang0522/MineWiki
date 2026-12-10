"""Workspace-wide exclusion between weekly work and HTTP cache maintenance."""

import errno
import os
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from paper_review.storage.json_store import StorageError, resolve_in_workspace

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


@contextmanager
def weekly_lock(root: Path) -> Iterator[bool]:
    """Hold the weekly lock or report contention without waiting."""
    relative = Path(".local/weekly.lock")
    path = root.resolve() / relative
    if (
        resolve_in_workspace(root, relative) != path
        or path.is_symlink()
        or path.parent.is_symlink()
    ):
        raise StorageError(f"주간 잠금 경로에 심볼릭 링크를 사용할 수 없습니다: {relative}")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise StorageError(f"주간 잠금 경로는 일반 파일이어야 합니다: {relative}")
        locked = True
        try:
            if sys.platform == "win32":
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                raise
            locked = False
        yield locked
    finally:
        os.close(descriptor)
