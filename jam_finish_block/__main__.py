"""允许以 `python jam_finish_block`（目录形式）启动禁止档验收。"""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).resolve().parent / "run.py"), run_name="__main__")
