"""Single-instance protection before opening SQLite or starting camera workers.

The application intentionally operates in one local process. A second Python
process importing app.py from the same folder must not mark the first process's
running sessions as interrupted during its own startup.
"""
from __future__ import annotations

import os
from pathlib import Path


class AlreadyRunningError(RuntimeError):
    pass


def claim_instance(root: str | Path):
    """Hold a nonblocking file lock for the process lifetime.

    Returns an open file object; the caller must retain it. OS automatically
    releases its lock on process termination, including an unexpected crash.
    """
    path = Path(root) / '.behaviorvision.instance.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        file = open(path, 'r+b') if path.exists() else open(path, 'w+b')
    except OSError as exc:
        raise AlreadyRunningError(f'Không thể tạo khóa ứng dụng tại {path}: {exc}') from exc
    try:
        if file.seek(0, os.SEEK_END) == 0:
            file.write(b'0')
            file.flush()
        file.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return file
    except OSError as exc:
        file.close()
        raise AlreadyRunningError(
            'BehaviorVision có thể đang chạy từ cùng thư mục. '
            'Hãy dùng cửa sổ chương trình đã mở; không chạy thêm bản thứ hai.'
        ) from exc
    except Exception:
        file.close()
        raise
