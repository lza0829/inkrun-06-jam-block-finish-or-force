"""jam-finish 验收夹具共享库（仅标准库）。

提供：
- ManagedServer：用仓库 .venv（或 INKRUN_PYTHON / 当前解释器）拉起真实 uvicorn，
  每个夹具用独立临时 SQLite，互不污染；也可用 INKRUN_BASE_URL 指向已在跑的 API。
- http 封装：返回状态码 + JSON，不抛异常，便于断言 409/错误码。
- Check 记账器：[PASS]/[FAIL] 汇总，失败即退出码 1（“退出非零不得收”）。
- 六栏证据打印与快照辅助（收口栏/卡纸灯/纸道旁读/作业终态/事记/合缝）。
"""
from __future__ import annotations

import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import quote
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
VENV_PY = REPO_ROOT / ".venv" / "bin" / "python"
RUNS_DIR = REPO_ROOT / "fixtures" / ".runs"

BLOCK_CODE = "JAM_FINISH_BLOCKED"
FORCE_CODE = "JAM_FINISH_FORCED"
DUP_CODE = "JOB_ALREADY_FINISHED"
NORMAL_CODE = "JOB_FINISHED"
LAMP_CODE = "JAM_LAMP_ON"

YI = "jam-block-yi"
BING = "jam-block-bing"
JIA_PEER = "jam-block-jia"


# --------------------------------------------------------------------------- #
# 进程 / HTTP
# --------------------------------------------------------------------------- #

def find_python() -> str:
    env = os.environ.get("INKRUN_PYTHON")
    if env and Path(env).exists():
        return env
    if VENV_PY.exists():
        return str(VENV_PY)
    return sys.executable


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Resp:
    def __init__(self, status: int, data):
        self.status = status
        self.data = data if data is not None else {}

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def detail(self):
        d = self.data.get("detail") if isinstance(self.data, dict) else None
        return d

    def code(self) -> str | None:
        d = self.detail()
        if isinstance(d, dict):
            return d.get("code")
        if isinstance(self.data, dict):
            return self.data.get("code")
        return None

    def message(self) -> str:
        d = self.detail()
        if isinstance(d, dict):
            return str(d.get("message") or d)
        return str(d if d is not None else self.data)


def http_request(base: str, method: str, path: str, body=None, timeout: float = 30.0):
    # 路由含中文（/api/健康、/api/收口裁决…），urllib 要求 URL 为 ASCII，先百分号编码。
    url = base.rstrip("/") + "/api" + quote(path, safe="/?&=")
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return Resp(r.status, json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            payload = {"detail": raw}
        return Resp(e.code, payload)
    except OSError as e:  # 连接被杀/拒绝/重置
        raise ConnectionError(f"{method} {path} -> {type(e).__name__}: {e}") from e


def wait_health(base: str, timeout: float = 45.0, proc: subprocess.Popen | None = None) -> None:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"API 进程提前退出 code={proc.returncode}")
        try:
            r = http_request(base, "GET", "/健康", timeout=3)
            if r.ok:
                return
            last = f"health status={r.status} body={r.data}"
        except Exception as e:  # 启动期连接拒绝/编码等都继续轮询
            last = f"{type(e).__name__}: {e}"
        time.sleep(0.25)
    raise TimeoutError(f"等待 API 健康超时：{last}")


class ManagedServer:
    """拉起一个独立 uvicorn；db_path 可与另一个实例共享（杀后重启演练）。"""

    def __init__(self, *, port: int | None = None, db_path: Path | str | None = None,
                 delay: float = 0.0, keep_dir: bool = False, label: str = "api"):
        self.port = port or free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        if db_path is None:
            self.dir = Path(tempfile.mkdtemp(prefix="inkrun-jf-"))
            self.db_path = self.dir / "inkrun.db"
        else:
            self.db_path = Path(db_path)
            self.dir = self.db_path.parent
        self.delay = delay
        self.keep_dir = keep_dir or bool(os.environ.get("INKRUN_KEEP_RUNS"))
        self.label = label
        self.proc: subprocess.Popen | None = None
        self.log_path = self.dir / f"{label}.log"

    def start(self) -> "ManagedServer":
        self.dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["INKRUN_DB"] = str(self.db_path)
        env["INKRUN_FINISH_DELAY"] = str(self.delay)
        extra = str(BACKEND_DIR)
        if env.get("PYTHONPATH"):
            env["PYTHONPATH"] = extra + os.pathsep + env["PYTHONPATH"]
        else:
            env["PYTHONPATH"] = extra
        logf = open(self.log_path, "ab")  # noqa: SIM115 - 进程生命周期内持有
        self._logf = logf
        self.proc = subprocess.Popen(
            [find_python(), "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(self.port)],
            cwd=str(BACKEND_DIR), env=env, stdout=logf, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            wait_health(self.base, proc=self.proc)
        except Exception:
            print(self.log_tail(), file=sys.stderr)
            self.stop(kill=True)  # 启动失败也要回收进程，避免孤儿 API
            raise
        return self

    def log_tail(self, n: int = 40) -> str:
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
            return "\n".join(text.splitlines()[-n:])
        except OSError:
            return f"(无日志 {self.log_path})"

    def stop(self, *, kill: bool = False) -> None:
        if self.proc is None:
            return
        pid = self.proc.pid
        try:
            if kill:
                try:
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.proc.wait(timeout=10)
            else:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(pid), signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    self.proc.wait(timeout=10)
        finally:
            self.proc = None
            try:
                self._logf.close()
            except Exception:
                pass
            if not self.keep_dir:
                import shutil
                shutil.rmtree(self.dir, ignore_errors=True)

    def kill_hard(self) -> None:
        self.stop(kill=True)


class Harness:
    """夹具主入口：默认自管 API + 临时库；设 INKRUN_BASE_URL 时改用外部服务。"""

    def __init__(self, *, delay: float = 0.0):
        external = os.environ.get("INKRUN_BASE_URL")
        self.external = bool(external)
        self.server: ManagedServer | None = None
        if external:
            self.base = external.rstrip("/")
            wait_health(self.base, timeout=10)
        else:
            self.server = ManagedServer(delay=delay).start()
            self.base = self.server.base

    def close(self) -> None:
        if self.server is not None:
            self.server.stop()

    # -- 便捷 API ----------------------------------------------------------- #
    def req(self, method: str, path: str, body=None, timeout: float = 30.0) -> Resp:
        return http_request(self.base, method, path, body, timeout=timeout)

    def health(self) -> Resp:
        return self.req("GET", "/健康")

    def gear(self) -> Resp:
        return self.req("GET", "/收口裁决")

    def set_gear(self, mode: str) -> Resp:
        return self.req("PUT", "/收口裁决", {"mode": mode})

    def setup(self, **body) -> Resp:
        return self.req("POST", "/收口试验/搭建", body)

    def finish(self, job_id: int, mode: str | None = None, timeout: float = 30.0) -> Resp:
        return self.req("POST", f"/作业/{job_id}/收口",
                        {"mode": mode} if mode is not None else {}, timeout=timeout)

    def paper(self) -> Resp:
        return self.req("GET", "/纸道")

    def jobs(self) -> Resp:
        return self.req("GET", "/作业")

    def heads(self) -> Resp:
        return self.req("GET", "/机头")

    def locks(self) -> Resp:
        return self.req("GET", "/独占")

    def events(self, limit: int = 120) -> Resp:
        return self.req("GET", "/事记")

    def seam(self) -> Resp:
        return self.req("GET", "/合缝")

    def evidence(self, job_id: int) -> Resp:
        return self.req("GET", f"/收口对账/{job_id}")

    def clear_lamp(self, note: str = "操作员清卡") -> Resp:
        return self.req("POST", "/纸道/卡纸", {"jammed": False, "note": note})

    def job_by_title(self, title: str) -> dict | None:
        r = self.jobs()
        for j in r.data:
            if j.get("title") == title:
                return j
        return None

    def job_by_id(self, job_id: int) -> dict | None:
        r = self.jobs()
        for j in r.data:
            if j.get("id") == job_id:
                return j
        return None


# --------------------------------------------------------------------------- #
# 断言记账 + 并排证据
# --------------------------------------------------------------------------- #

class Check:
    def __init__(self, script: str):
        self.script = script
        self.passes = 0
        self.failures: list[str] = []
        self.artifacts: dict = {}

    def section(self, title: str) -> None:
        print(f"\n── {title} ──────────────────────────────────────────────")

    def expect(self, cond: bool, label: str, detail: str = "") -> bool:
        if cond:
            self.passes += 1
            print(f"[PASS] {label}")
        else:
            self.failures.append(f"{label} {detail}".strip())
            print(f"[FAIL] {label} {detail}")
        return bool(cond)

    def check(self, cond: bool, label: str, detail: str = "") -> bool:
        return self.expect(cond, label, detail)

    def save_artifact(self, name: str, payload) -> None:
        self.artifacts[name] = payload

    def finish(self) -> int:
        print("\n════════════════════════════════════════════════════════")
        print(f"{self.script}: 通过 {self.passes} 项，失败 {len(self.failures)} 项")
        if self.failures:
            print("失败明细：")
            for f in self.failures:
                print(f"  - {f}")
            code = 1
        else:
            print("全部断言通过 ✔")
            code = 0
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        try:
            out = RUNS_DIR / f"{self.script}.json"
            out.write_text(json.dumps(
                {"script": self.script, "passes": self.passes,
                 "failures": self.failures, "artifacts": self.artifacts},
                ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        except OSError:
            pass
        return code


def print_evidence_bundle(h: Harness, job_id: int, title: str = "") -> dict:
    """把六栏读数并排打印；返回证据 JSON（供断言复用）。"""
    r = h.evidence(job_id)
    ev = r.data if r.ok else {}
    print(f"\n▌六栏并排可核 · 作业#{job_id}《{title}》")
    if not r.ok:
        print(f"  证据接口不可用：{r.status} {r.message()}")
        return ev
    bar = ev.get("收口栏", {})
    lamp = ev.get("卡纸灯", {})
    path = ev.get("纸道旁读", {})
    job = ev.get("作业终态") or {}
    seam = ev.get("合缝") or {}
    print("  ┌ 收口栏   : 档位=%s(%s) 作业状态=%s 备注=%s" % (
        bar.get("gear"), bar.get("gear_label"), job.get("status"), job.get("note")))
    print("  ├ 卡纸灯   : 亮=%s 灯码=%s 说明=%s" % (
        lamp.get("jammed"), lamp.get("lamp_code") or "—", lamp.get("note")))
    print("  ├ 纸道旁读 : 卡纸=%s 在途张=%s 说明=%s" % (
        path.get("jammed"), path.get("sheet_in_path"), path.get("note")))
    print("  ├ 作业终态 : #%s《%s》 head=%s status=%s pages=%s" % (
        job.get("id"), job.get("title"), job.get("head_id"),
        job.get("status"), job.get("pages")))
    evs = ev.get("事记") or []
    print("  ├ 事记     : 相关 %d 笔（新→旧）" % len(evs))
    for e in evs[:6]:
        print("  │   %s [%s] %s" % (e.get("at"), e.get("kind"), e.get("detail")))
    print("  └ 合缝     : 一致=%s 开打中=%s 卡纸=%s 问题=%s" % (
        seam.get("一致"), seam.get("开打中"), seam.get("纸道卡纸"), seam.get("问题")))
    return ev


def snapshot_job(h: Harness, title: str) -> dict | None:
    return h.job_by_title(title)


import re as _re

def mentions_job(detail: str | None, job_id: int) -> bool:
    """事记详情是否精确提到「作业#<id>」（#1 不得误匹配 #10/#11）。"""
    if not detail:
        return False
    return _re.search(rf"#{int(job_id)}(?!\d)", detail) is not None


def events_for_job(events: list[dict], job_id: int, kinds: tuple[str, ...] | None = None) -> list[dict]:
    out = [e for e in events if mentions_job(e.get("detail"), job_id)]
    if kinds is not None:
        out = [e for e in out if e.get("kind") in kinds]
    return out


def open_sqlite_ro(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con
