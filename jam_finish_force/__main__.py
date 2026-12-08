"""允许以 `python jam_finish_force`（目录形式）启动强制档验收。"""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).resolve().parent / "run.py"), run_name="__main__")
