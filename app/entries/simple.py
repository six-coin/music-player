"""轻量音乐播放器入口（控制台）。

由 ``simple.bat`` 用虚拟环境里的 ``python.exe`` 执行本文件。``.bat`` 是唯一
合法的启动方式：直接双击本文件、或用命令行 ``python app/entries/simple.py``，
用哪个解释器是不确定的，不保证装上依赖。这个入口没有窗口，所以不设任务栏身份。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def _run() -> None:
    from app.cli.simple import main

    sys.exit(main())


if __name__ == "__main__":
    _run()
