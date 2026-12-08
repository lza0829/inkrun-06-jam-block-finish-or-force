#!/usr/bin/env python3
"""邻机头对照：甲（jam-block-jia，head-b）另有一笔开打中作业；
乙（jam-block-yi，head-a）做灯亮收口试验，试验前后各抄一份乙的记录，
并断言甲的作业/机头/独占/页数与事记全程不被误收口。

在两个独立临时环境里各跑一档：
- block：乙点完成被驳回，乙原样开打中；
- force：乙强制完成；
两种情况下邻机甲都必须分毫不动，且新增事记不得提及甲的作业号。

退出码：全部断言通过为 0，否则 1。
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _jamfin import (  # noqa: E402
    Check, Harness, YI, JIA_PEER, BLOCK_CODE, FORCE_CODE, mentions_job,
)


def _head(h: Harness, head_id: str) -> dict:
    return next(x for x in h.heads().data if x["id"] == head_id)


def _lock(h: Harness, head_id: str) -> dict:
    return next(x for x in h.locks().data if x["head_id"] == head_id)


def run_case(chk: Check, gear: str, expect_complete: bool) -> None:
    label = "强制档" if expect_complete else "禁止档"
    chk.section(f"邻机头不误收口 · {label}（乙={YI}@head-a，甲={JIA_PEER}@head-b）")
    h = Harness()
    try:
        chk.expect(h.set_gear(gear).ok, f"拨档 {gear}", "")
        setup = h.setup(target_title=YI, target_head="head-a", target_pages=4,
                        peer_title=JIA_PEER, peer_head="head-b", peer_pages=2,
                        gear=gear, jam=True)
        chk.expect(setup.ok, "搭建甲乙双开打中场景", f"{setup.status} {setup.data}")
        yi_id = setup.data["target"]["id"]
        jia_id = setup.data["peer"]["id"]

        # 乙试验前抄录；甲（邻机头）试验前全量快照。
        yi_before = copy.deepcopy(h.job_by_id(yi_id))
        jia_before = copy.deepcopy(h.job_by_id(jia_id))
        head_b_before = copy.deepcopy(_head(h, "head-b"))
        lock_b_before = copy.deepcopy(_lock(h, "head-b"))
        events_before = h.events().data
        max_event_id = max((e["id"] for e in events_before), default=0)
        print("  乙试验前抄录:", json.dumps(yi_before, ensure_ascii=False, sort_keys=True))
        print("  甲试验前抄录:", json.dumps(jia_before, ensure_ascii=False, sort_keys=True))

        # 对乙执行收口。
        resp = h.finish(yi_id)
        if expect_complete:
            chk.expect(resp.ok and resp.data.get("status") == "已完成",
                       f"{label}乙收口成功", f"status={resp.status} code={resp.code()}")
            chk.expect(resp.code() is None and (resp.data.get("裁决") or {}).get("code") == FORCE_CODE,
                       "乙裁决码 JAM_FINISH_FORCED", str(resp.data))
        else:
            chk.expect(resp.status == 409 and resp.code() == BLOCK_CODE,
                       f"{label}乙收口被驳回 {BLOCK_CODE}", f"status={resp.status} code={resp.code()}")

        # 乙试验后抄录（前后对照可核）。
        yi_after = h.job_by_id(yi_id)
        print("  乙试验后抄录:", json.dumps(yi_after, ensure_ascii=False, sort_keys=True))
        if expect_complete:
            chk.expect(yi_after["status"] == "已完成", "乙已完成（本档预期）", yi_after["status"])
        else:
            chk.expect(yi_after == yi_before, "禁止档乙前后记录完全一致（未被收口）",
                       f"before={yi_before} after={yi_after}")

        # 甲：作业行逐字段相等。
        jia_after = h.job_by_id(jia_id)
        chk.expect(jia_after == jia_before, "邻机甲作业行与试验前逐字段一致",
                    f"before={jia_before}\nafter ={jia_after}")
        chk.expect(jia_after["status"] == "开打中", "邻机甲仍开打中", jia_after["status"])

        # 甲的机头态 / 页数 / 独占闩。
        head_b_after = _head(h, "head-b")
        lock_b_after = _lock(h, "head-b")
        chk.expect(head_b_after["state"] == head_b_before["state"] == "开打中",
                   "邻机头 head-b 态仍开打中", f"{head_b_before['state']}→{head_b_after['state']}")
        chk.expect(head_b_after["pages_done"] == head_b_before["pages_done"] == 0,
                   "邻机头页数不变（乙的页数不得记到甲头上）",
                   f"{head_b_before['pages_done']}→{head_b_after['pages_done']}")
        chk.expect(lock_b_after == lock_b_before, "邻机头独占闩不变",
                   f"before={lock_b_before} after={lock_b_after}")
        chk.expect(lock_b_after["held"] == 1 and lock_b_after["job_id"] == jia_id,
                   "head-b 仍独占给甲", str(lock_b_after))

        # 事记：试验后新增事件只能谈乙，不得提及甲的作业号。
        new_events = [e for e in h.events().data if e["id"] > max_event_id]
        touching_jia = [e for e in new_events
                        if mentions_job(e["detail"], jia_id) or JIA_PEER in e["detail"]]
        chk.expect(not touching_jia, "试验新增事记无一提及邻机甲（禁误收口/误记）",
                   str([(e["kind"], e["detail"]) for e in touching_jia]))
        finish_like_jia = [e for e in h.events().data
                           if e["kind"] in ("收口", "强制收口", "取消", "已作废", "收口驳回")
                           and mentions_job(e["detail"], jia_id)]
        chk.expect(not finish_like_jia, "甲没有任何收口/取消/作废/驳回事记",
                   str([(e["kind"], e["detail"]) for e in finish_like_jia]))

        seam = h.seam().data
        chk.expect(seam.get("一致") is True, "合缝一致（双开打中+灯亮仍对账）", str(seam.get("问题")))
        chk.save_artifact(f"peer_case_{gear}", {
            "yi_before": yi_before, "yi_after": yi_after,
            "jia_before": jia_before, "jia_after": jia_after,
            "new_events": new_events, "finish_response": {"status": resp.status, "body": resp.data},
        })
    finally:
        h.close()


def main() -> int:
    chk = Check("peer_job_untouched")
    run_case(chk, "block", expect_complete=False)
    run_case(chk, "force", expect_complete=True)
    return chk.finish()


if __name__ == "__main__":
    sys.exit(main())
