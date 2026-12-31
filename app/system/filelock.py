"""跨进程文件锁。

player 与 simple 可能同时写同一份统计文件，读改写必须在锁内完成。
Windows 用 ``msvcrt.locking``；其它平台退化为无锁（本程序只服务 Windows）。
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

#: 等待别的进程释放锁的最长时间（秒）。超时抛 ``OSError``，不再无限等。
LOCK_TIMEOUT_SECONDS = 10.0
_POLL_SECONDS = 0.02

if os.name == "nt":
    import msvcrt
else:  # pragma: no cover - 仅用于非 Windows 上跑单元测试
    msvcrt = None  # type: ignore[assignment]


@contextmanager
def exclusive(lock_path: Path) -> Iterator[None]:
    """对 ``lock_path`` 的第一字节加排他锁，离开时释放。

    用非阻塞尝试 + 短间隔轮询，等待超过 ``LOCK_TIMEOUT_SECONDS`` 才失败；
    没有真正拿到锁时不尝试解锁，避免掩盖原始异常。
    """
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, "a+b")
    locked = False
    try:
        if msvcrt is not None:
            deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(_POLL_SECONDS)
        yield
    finally:
        try:
            if msvcrt is not None and locked:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass  # 关闭句柄时系统也会释放锁，不拿它覆盖业务异常
        finally:
            handle.close()
