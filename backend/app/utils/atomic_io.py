"""
原子文件写入工具。

项目当前以 JSON / Markdown 文件作为主要持久化介质；在 Flask threaded
和后台生成线程同时运行时，直接 open(..., "w") 有机会留下半截文件。
这里统一用同目录临时文件 + os.replace 做最小侵入式加固。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from contextlib import contextmanager
from typing import Any, Iterator


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.RLock()


def _lock_for(path: str) -> threading.RLock:
    normalized = os.path.realpath(path)
    with _LOCKS_GUARD:
        lock = _LOCKS.get(normalized)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[normalized] = lock
        return lock


@contextmanager
def path_lock(path: str) -> Iterator[None]:
    """同进程内按路径串行化写入，避免后台线程互相踩文件。"""
    lock = _lock_for(path)
    with lock:
        yield


def atomic_write_text(path: str, content: str) -> None:
    """将文本原子写入目标路径。"""
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    basename = os.path.basename(path) or "atomic"
    tmp_path = ""
    with path_lock(path):
        fd, tmp_path = tempfile.mkstemp(prefix=f".{basename}.", suffix=".tmp", dir=directory or None)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise


def atomic_write_json(path: str, data: Any, **dump_kwargs: Any) -> None:
    """将 JSON 数据原子写入目标路径。"""
    kwargs = {
        "ensure_ascii": False,
        "indent": 2,
    }
    kwargs.update(dump_kwargs)
    atomic_write_text(path, json.dumps(data, **kwargs) + "\n")
