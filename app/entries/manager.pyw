"""音乐库管理器入口。

由 ``manager.bat`` 用虚拟环境里的 ``pythonw.exe`` 执行本文件。``.bat`` 是唯一
合法的启动方式：直接双击本文件、或用命令行 ``python app/entries/manager.pyw``，
用哪个解释器是不确定的，不保证装上依赖。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.system.appid import claim

claim("manager")


def _run() -> None:
    from app import bootstrap

    # 传模块名而不是函数：界面库缺失这类导入错误也要落到 guard 里。
    bootstrap.guard("app.ui.manager.app", "manager")


if __name__ == "__main__":
    _run()
