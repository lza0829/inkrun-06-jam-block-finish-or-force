#!/usr/bin/env python3
"""顶层兼容入口：规范实现位于 fixtures/concurrent_finish_click.py。

任务文书中该脚本以裸名出现；此处委托给 fixtures 下的权威实现，
保证在仓库根目录直接 `python concurrent_finish_click.py` 也跑同一套断言。
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "fixtures" / "concurrent_finish_click.py"

if __name__ == "__main__":
    try:
        runpy.run_path(str(TARGET), run_name="__main__")
    except SystemExit as exc:
        sys.exit(exc.code if isinstance(exc.code, int) else 1)
