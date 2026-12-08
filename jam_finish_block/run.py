#!/usr/bin/env python3
"""jam_finish_block 场景壳 —— 已接线到收口裁决禁止档验收。

等价于直接运行：
    python fixtures/jam_finish/assert_block_when_lamp.py
脚本会自管临时 API + 独立 SQLite（无需事先起服务）；
也可用 INKRUN_BASE_URL 指向已运行的 API（此时库需含同名场景由夹具搭建接口准备）。
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

TARGET = (
    Path(__file__).resolve().parent.parent
    / "fixtures" / "jam_finish" / "assert_block_when_lamp.py"
)

if __name__ == "__main__":
    try:
        runpy.run_path(str(TARGET), run_name="__main__")
    except SystemExit as exc:
        sys.exit(exc.code if isinstance(exc.code, int) else 1)
