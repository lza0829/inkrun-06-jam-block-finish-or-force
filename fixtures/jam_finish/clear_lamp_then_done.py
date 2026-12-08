#!/usr/bin/env python3
"""清卡对照：先清卡、再收口，禁止档与强制档都必须走常规路径正常完成。

这是两档共同的对照组——证明裁决分歧只发生在「灯亮」当拍；灯灭之后：
- block / force 两档的收口都返回 200、作业已完成；
- 裁决码都是 JOB_FINISHED（不是 JAM_FINISH_BLOCKED，也不是 JAM_FINISH_FORCED）；
- 事记是普通「收口」，不得出现「强制收口」（强制档在灯灭时也不许冒充强制）；
- 灯码清空、纸道回到清空说明，机头释放、页数计一次。

退出码：全部断言通过为 0，否则 1。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _jamfin import Check, Harness, NORMAL_CODE, mentions_job  # noqa: E402


def run_phase(chk: Check, h: Harness, gear: str, title: str, pages: int) -> None:
    chk.section(f"清卡对照 · 档位={gear} · 作业={title}")
    g = h.set_gear(gear)
    chk.expect(g.ok and g.data.get("mode") == gear, f"拨档 → {gear}", str(g.data))

    setup = h.setup(target_title=title, target_head="head-a", target_pages=pages,
                    gear=gear, jam=True)
    chk.expect(setup.ok, "搭建灯亮场景", f"status={setup.status} body={setup.data}")
    jid = setup.data["target"]["id"]
    pages_before = next(x for x in h.heads().data if x["id"] == "head-a")["pages_done"]
    chk.expect(h.paper().data["jammed"] == 1, "搭建后灯亮", "")

    cleared = h.clear_lamp("操作员清卡（对照试验）")
    chk.expect(cleared.ok, "清卡请求 200", f"status={cleared.status} body={cleared.data}")
    paper = h.paper().data
    chk.expect(paper["jammed"] == 0 and not paper.get("lamp_code"),
               "清卡后 jammed=0 且灯码清空", str(paper))

    resp = h.finish(jid)
    chk.save_artifact(f"clear_{gear}_response", {"status": resp.status, "body": resp.data})
    chk.expect(resp.ok, f"{gear} 档清卡后收口 2xx（两档都须能正常完成）",
               f"status={resp.status} body={resp.data}")
    chk.expect(resp.data.get("status") == "已完成", "作业终态=已完成",
               str(resp.data.get("status")))
    adj = resp.data.get("裁决") or {}
    chk.expect(adj.get("code") == NORMAL_CODE, f"裁决码={NORMAL_CODE}（常规收口）",
               str(adj))
    chk.expect(adj.get("mode") == gear, "裁决记录的档位与拨档一致", str(adj))
    chk.expect(adj.get("lamp_jammed") is False, "裁决元数据记录灯已灭", str(adj))

    job = h.job_by_id(jid)
    chk.expect(job["status"] == "已完成" and "强制收口" not in (job["note"] or ""),
               "作业备注是常规收口，不带强制字样", job.get("note"))
    heads = {x["id"]: x for x in h.heads().data}
    locks = {x["head_id"]: x for x in h.locks().data}
    chk.expect(heads["head-a"]["state"] == "空闲", "head-a 空闲", heads["head-a"]["state"])
    chk.expect(heads["head-a"]["pages_done"] == pages_before + pages,
               f"head-a 计页恰好增加 {pages}（累计 {pages_before}→{heads['head-a']['pages_done']}）",
               str(heads["head-a"]["pages_done"]))
    chk.expect(locks["head-a"]["held"] == 0, "head-a 闩释放", str(locks["head-a"]))
    paper2 = h.paper().data
    chk.expect(paper2["sheet_in_path"] == 0, "纸道在途张归零", str(paper2))

    events = h.events().data
    normal = [e for e in events if e["kind"] == "收口" and mentions_job(e["detail"], jid)]
    forced = [e for e in events if e["kind"] == "强制收口" and mentions_job(e["detail"], jid)]
    blocked = [e for e in events if "JAM_FINISH_BLOCKED" in e["detail"] and mentions_job(e["detail"], jid)]
    chk.expect(len(normal) == 1, "恰有一笔普通「收口」事记", f"normal={len(normal)}")
    chk.expect(not forced, "灯灭后不得记「强制收口」", str([e["detail"] for e in forced]))
    chk.expect(not blocked, "清卡后不得出现禁止驳回码", "")
    seam = h.seam().data
    chk.expect(seam.get("一致") is True, "合缝一致", str(seam.get("问题")))


def main() -> int:
    chk = Check("clear_lamp_then_done")
    h = Harness()
    try:
        run_phase(chk, h, "block", "jam-clear-block", 3)
        run_phase(chk, h, "force", "jam-clear-force", 6)
    finally:
        h.close()
    return chk.finish()


if __name__ == "__main__":
    sys.exit(main())
