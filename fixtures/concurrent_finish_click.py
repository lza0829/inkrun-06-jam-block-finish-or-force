#!/usr/bin/env python3
"""完成飞行中再点一次（双击/并发收口）：不得双完成、不得无解释。

两轮真实并发（两个线程 + Barrier 同时发出同一个作业的收口 POST）：
- R1：force 档 + 卡纸灯亮 + 0.6s 服务端延迟缝，放大「第一次还在事务里」窗口；
- R2：block 档 + 已清卡的常规收口 + 同样延迟缝。

每轮断言：两个请求都拿到 HTTP 响应；恰有一个 2xx 完成（裁决码符合该轮路径），
另一个 409 且码为 JOB_ALREADY_FINISHED（有明确解释）；作业只有一个已完成终态；
机头页数只计一次、闩释放；该作业的完成事记恰一笔、重复驳回事记可查；合缝一致。

退出码：全部断言通过为 0，否则 1。
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _jamfin import (  # noqa: E402
    Check, Harness, mentions_job,
    FORCE_CODE, NORMAL_CODE, DUP_CODE,
)


def double_click_round(chk: Check, h: Harness, *, gear: str, title: str,
                       pages: int, jam: bool, expect_code: str) -> None:
    chk.section(f"并发双击 · gear={gear} jam={jam} · {title}")
    chk.expect(h.set_gear(gear).ok, f"拨档 {gear}", "")
    setup = h.setup(target_title=title, target_head="head-a", target_pages=pages,
                    gear=gear, jam=jam)
    chk.expect(setup.ok, "搭建场景", f"{setup.status} {setup.data}")
    jid = setup.data["target"]["id"]
    pages_before = next(x for x in h.heads().data if x["id"] == "head-a")["pages_done"]
    if not jam:
        cleared = h.clear_lamp()
        chk.expect(cleared.ok and h.paper().data["jammed"] == 0, "先清卡", "")

    barrier = threading.Barrier(2)
    results: list[tuple] = []

    def click(tag: str) -> None:
        barrier.wait()  # 两线程同时放行，模拟完成飞行中再点一次
        t0 = time.time()
        try:
            r = h.finish(jid, timeout=20)
            adj = (r.data or {}).get("裁决") or {}
            results.append((tag, r.status, r.code(), adj.get("code"), time.time() - t0, r.data))
        except Exception as e:  # 连接级异常也算一种结果，但本场景不应发生
            results.append((tag, "ERR", None, None, time.time() - t0, repr(e)))

    threads = [threading.Thread(target=click, args=(f"click{i+1}",), daemon=True)
               for i in range(2)]
    t_start = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=25)
    elapsed = time.time() - t_start
    chk.expect(all(not t.is_alive() for t in threads), f"两个点击线程均结束（耗时 {elapsed:.2f}s）", "")

    chk.save_artifact(f"concurrent_{title}", {"results": [
        {"tag": r[0], "status": r[1], "code": r[2], "adjudication_code": r[3],
         "elapsed": round(r[4], 3)} for r in results]})
    print("  双击响应：", [(r[0], r[1], r[2], r[3], f"{r[4]:.2f}s") for r in results])

    http_results = [r for r in results if isinstance(r[1], int)]
    chk.expect(len(http_results) == 2, "两次点击都拿到 HTTP 响应（无连接崩溃）", str(results))
    oks = [r for r in http_results if 200 <= r[1] < 300]
    conflicts = [r for r in http_results if r[1] == 409]
    chk.expect(len(oks) == 1, "恰有一次成功完成（不得双完成）",
              f"statuses={[r[1] for r in http_results]}")
    chk.expect(len(conflicts) == 1, "另一次被 409 明确拒绝（有解释，不是静默成功）",
              f"statuses={[r[1] for r in http_results]}")
    if oks:
        chk.expect(oks[0][3] == expect_code, f"成功点击裁决码={expect_code}",
                   f"实际={oks[0][3]}")
    if conflicts:
        chk.expect(conflicts[0][2] == DUP_CODE, f"重复点击失败码={DUP_CODE}",
                   f"实际 code={conflicts[0][2]} body={conflicts[0][5]}")

    job = h.job_by_id(jid)
    chk.expect(job is not None and job["status"] == "已完成",
               "作业只有一个终态：已完成", str(job and job["status"]))
    head_a = next(x for x in h.heads().data if x["id"] == "head-a")
    locks = {x["head_id"]: x for x in h.locks().data}
    chk.expect(head_a["state"] == "空闲", "head-a 释放空闲", head_a["state"])
    chk.expect(head_a["pages_done"] == pages_before + pages,
               f"页数只计一次（+{pages}，{pages_before}→{head_a['pages_done']}）",
               str(head_a["pages_done"]))
    chk.expect(locks["head-a"]["held"] == 0 and locks["head-a"]["job_id"] is None,
               "独占闩只释放一次", str(locks["head-a"]))

    events = h.events().data
    completion = [e for e in events if e["kind"] in ("收口", "强制收口")
                  and mentions_job(e["detail"], jid)]
    chk.expect(len(completion) == 1, "该作业完成事记恰一笔（无双完成事记）",
               str([(e["kind"], e["detail"][:60]) for e in completion]))
    dup_events = [e for e in events if e["kind"] == "收口驳回" and DUP_CODE in e["detail"]
                  and mentions_job(e["detail"], jid)]
    chk.expect(len(dup_events) >= 1, "重复点击有驳回事记解释（可核）",
               str([e["detail"][:80] for e in dup_events]))
    seam = h.seam().data
    chk.expect(seam.get("一致") is True, "合缝一致", str(seam.get("问题")))


def main() -> int:
    chk = Check("concurrent_finish_click")
    h = Harness(delay=0.6)  # 服务端测试缝：认领后事务内停留，放大飞行窗口
    try:
        double_click_round(chk, h, gear="force", title="jam-concurrent-force",
                           pages=4, jam=True, expect_code=FORCE_CODE)
        double_click_round(chk, h, gear="block", title="jam-concurrent-clear",
                           pages=3, jam=False, expect_code=NORMAL_CODE)
    finally:
        h.close()
    return chk.finish()


if __name__ == "__main__":
    sys.exit(main())
