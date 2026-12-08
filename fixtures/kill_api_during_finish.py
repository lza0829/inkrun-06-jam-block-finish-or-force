#!/usr/bin/env python3
"""完成请求未落时杀掉 API，重启后不得留下半截「已完成」事记。

流程（全部走真实 HTTP + 真实 SQLite）：
1. 自管 API（独立临时库），设 INKRUN_FINISH_DELAY=5 测试缝：收口在
   原子认领（作业改已完成）之后、提交之前 sleep；
2. force 档搭 jam-block-yi 灯亮态，在飞行中的收口请求上 SIGKILL 整个 API 进程组；
3. 直接打开库做崩溃恢复后核对：作业仍开打中、独占闩仍在、纸道仍卡纸、
   没有任何「收口/强制收口」完成事记（搭建等已提交事记保留）；
4. 同一库、同一端口重启 API（delay=0）：健康、读数正确；重新收口成功，
   且只有一笔强制收口事记、合缝一致、库未损坏。

退出码：全部断言通过为 0，否则 1。
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _jamfin import (  # noqa: E402
    Check, ManagedServer, http_request, free_port, mentions_job,
    FORCE_CODE, YI,
)


def main() -> int:
    chk = Check("kill_api_during_finish")
    run_dir = Path(tempfile.mkdtemp(prefix="inkrun-kill-"))
    db_path = run_dir / "inkrun.db"
    port = free_port()
    srv1: ManagedServer | None = None
    srv2: ManagedServer | None = None
    keep = bool(__import__("os").environ.get("INKRUN_KEEP_RUNS"))
    try:
        chk.section("1) 拉起带 5s 收口延迟缝的 API，搭 force + 灯亮场景")
        srv1 = ManagedServer(port=port, db_path=db_path, delay=5.0,
                             label="api-kill1", keep_dir=True)
        srv1.start()
        base = srv1.base
        g = http_request(base, "PUT", "/收口裁决", {"mode": "force"})
        chk.expect(g.ok and g.data.get("mode") == "force", "force 档生效", f"{g.status} {g.data}")
        setup = http_request(base, "POST", "/收口试验/搭建", {
            "target_title": YI, "target_head": "head-a", "target_pages": 4,
            "gear": "force", "jam": True})
        chk.expect(setup.ok, "场景搭建成功", f"{setup.status} {setup.data}")
        jid = setup.data["target"]["id"]

        chk.section("2) 收口请求飞行中（延迟事务内）SIGKILL API")
        outcome: dict = {}

        def do_finish() -> None:
            try:
                outcome["resp"] = http_request(
                    base, "POST", f"/作业/{jid}/收口", {}, timeout=30)
            except Exception as e:  # 连接随进程死亡而断
                outcome["err"] = f"{type(e).__name__}: {e}"

        worker = threading.Thread(target=do_finish, daemon=True)
        worker.start()
        time.sleep(2.0)  # 足够进入认领后的 5s sleep（事务未提交）
        srv1.kill_hard()
        srv1 = None
        worker.join(timeout=10)
        chk.expect(not worker.is_alive(), "飞行中的收口线程随连接断开而结束", "")
        chk.expect("err" in outcome or (outcome.get("resp") is not None and not outcome["resp"].ok),
                   "被杀请求没有拿到成功完成响应", f"outcome={outcome}")
        chk.expect(not (outcome.get("resp") is not None and outcome["resp"].ok),
                   "杀进程前收口不可能已 200 返回（延迟缝保证）", str(outcome.get("resp")))

        chk.section("3) 崩溃恢复后直接核库：无半截已完成、无完成事记")
        con = sqlite3.connect(db_path)  # 读写连接触发回滚日志恢复
        con.row_factory = sqlite3.Row
        try:
            job = dict(con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())
            lock = dict(con.execute("SELECT * FROM locks WHERE head_id='head-a'").fetchone())
            paper = dict(con.execute("SELECT * FROM paper_path WHERE id=1").fetchone())
            ev_rows = [dict(r) for r in con.execute(
                "SELECT id, kind, detail FROM events ORDER BY id")]
            evs = [e for e in ev_rows if mentions_job(e.get("detail"), jid)]
        finally:
            con.close()
        chk.expect(job["status"] == "开打中", "作业仍开打中（未提交的完成被回滚）",
                   f"status={job['status']} note={job['note']!r}")
        chk.expect(lock["held"] == 1 and lock["job_id"] == jid, "独占闩仍挂该作业", str(lock))
        chk.expect(paper["jammed"] == 1, "纸道仍卡纸（强制完成的纸道改写也一并回滚）",
                   str(paper["jammed"]))
        completion = [e for e in evs if e["kind"] in ("收口", "强制收口")]
        chk.expect(not completion, "事记中没有半截收口/强制收口记录", str(evs))
        chk.expect(any(e["kind"] == "试验搭建" for e in evs),
                   "此前已提交的搭建/拨档事记仍在", str([(e["kind"]) for e in evs]))

        chk.section("4) 同库同端口重启 API，验证可正常收口且只完成一次")
        srv2 = ManagedServer(port=port, db_path=db_path, delay=0.0,
                             label="api-restart", keep_dir=True)
        srv2.start()
        rj = http_request(srv2.base, "GET", "/作业")
        job2 = next(j for j in rj.data if j["id"] == jid)
        chk.expect(job2["status"] == "开打中", "重启后 API 读得作业仍开打中", job2["status"])
        rf = http_request(srv2.base, "POST", f"/作业/{jid}/收口", {}, timeout=15)
        chk.expect(rf.ok and rf.data.get("status") == "已完成",
                   "重启后重新收口成功（数据库可用）", f"{rf.status} {rf.data}")
        chk.expect((rf.data.get("裁决") or {}).get("code") == FORCE_CODE,
                   "重启后按 force 给出强制完成码", str(rf.data.get("裁决")))
        re_ = http_request(srv2.base, "GET", "/事记")
        force_evs = [e for e in re_.data if e["kind"] == "强制收口"
                     and mentions_job(e["detail"], jid)]
        chk.expect(len(force_evs) == 1, "重启后恰有一笔强制收口事记（无重复、无半截）",
                   f"count={len(force_evs)}")
        seam = http_request(srv2.base, "GET", "/合缝")
        chk.expect(seam.data.get("一致") is True, "重启后合缝一致", str(seam.data.get("问题")))
        chk.save_artifact("kill_run_dir", str(run_dir))
        print(f"\n[INFO] 崩溃演练目录：{run_dir}（日志见其中 api-kill1.log / api-restart.log）")
    finally:
        if srv1 is not None:
            srv1.stop()
        if srv2 is not None:
            srv2.stop()
        if keep:
            print(f"[INFO] INKRUN_KEEP_RUNS 已设，保留 {run_dir}")
        else:
            shutil.rmtree(run_dir, ignore_errors=True)
    return chk.finish()


if __name__ == "__main__":
    sys.exit(main())
