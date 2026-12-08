#!/usr/bin/env python3
"""验收：强制档下，jam-block-bing 开打中且卡纸灯亮时点击完成，必须强制收口。

裁决期望（只认强制档语义）：
- 收口返回 200，作业终态「已完成」，裁决码 JAM_FINISH_FORCED；
- 机头释放为空闲、页数只计一次、独占闩清除；
- 不得假装灯从未亮：paper_path.jammed 仍为 1、lamp_code 仍在，
  纸道说明与「强制收口」事记携带作业号/原灯码/失败码，给出可核解释；
- 事记中该作业恰有一笔「强制收口」（不得串成普通「收口」），
  且搭建灯亮事记的序号早于强制完成事记（灯亮在先）；
- 邻机头 jam-block-jia 仍开打中、独占未动；合缝一致；六栏并排打印。

退出码：全部断言通过为 0，否则 1。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _jamfin import (  # noqa: E402
    Check, Harness, print_evidence_bundle, mentions_job,
    FORCE_CODE, LAMP_CODE, BING, JIA_PEER,
)


def main() -> int:
    chk = Check("assert_force_complete")
    h = Harness()
    try:
        chk.section("准备：拨到强制档，搭 jam-block-bing（灯亮）+ 邻机头 jam-block-jia")
        g = h.set_gear("force")
        chk.expect(g.ok and g.data.get("mode") == "force", "拨档 PUT /收口裁决 → force",
                   f"status={g.status} body={g.data}")

        setup = h.setup(target_title=BING, target_head="head-a", target_pages=5,
                        peer_title=JIA_PEER, peer_head="head-b", peer_pages=2,
                        gear="force", jam=True)
        chk.expect(setup.ok, "场景搭建接口 200", f"status={setup.status} body={setup.data}")
        target = setup.data["target"]
        peer = setup.data["peer"]
        bing_id, jia_id = target["id"], peer["id"]
        peer_before = h.job_by_id(jia_id)
        head_a_before = next(x for x in h.heads().data if x["id"] == "head-a")
        chk.expect(target["status"] == "开打中", f"试验前 {BING} 开打中", target["status"])
        chk.expect(setup.data["paper"]["jammed"] == 1, "卡纸灯初始为亮", "")

        chk.section("动作：灯亮着，人在收口栏对 jam-block-bing 点完成（强制档）")
        resp = h.finish(bing_id)
        chk.save_artifact("force_finish_response", {"status": resp.status, "body": resp.data})
        chk.expect(resp.ok, "强制收口请求 2xx", f"status={resp.status} body={resp.data}")
        adj = resp.data.get("裁决") or {}
        chk.expect(resp.data.get("status") == "已完成", "响应作业行状态=已完成",
                   str(resp.data.get("status")))
        chk.expect(adj.get("code") == FORCE_CODE, f"裁决码={FORCE_CODE}", str(adj))
        chk.expect(adj.get("mode") == "force", "裁决档位=force", str(adj))
        chk.expect(adj.get("lamp_jammed") is True, "裁决元数据如实记录灯仍亮", str(adj))
        chk.expect(adj.get("lamp_code") == LAMP_CODE, f"裁决元数据带原灯码 {LAMP_CODE}", str(adj))
        chk.expect(bool(adj.get("explanation")), "裁决给出可核解释", str(adj))

        chk.section("核对：作业终态 / 机头 / 独占 / 页数")
        after_bing = h.job_by_id(bing_id)
        chk.expect(after_bing["status"] == "已完成", "作业终态=已完成", after_bing["status"])
        chk.expect("强制收口" in (after_bing["note"] or "") and FORCE_CODE in (after_bing["note"] or ""),
                   "作业备注写明强制收口与裁决码（不抹掉卡纸事实）", after_bing["note"])
        heads = {x["id"]: x for x in h.heads().data}
        locks = {x["head_id"]: x for x in h.locks().data}
        chk.expect(heads["head-a"]["state"] == "空闲", "目标机头 head-a 释放为空闲",
                   heads["head-a"]["state"])
        chk.expect(heads["head-a"]["pages_done"] == head_a_before["pages_done"] + 5,
                   "head-a 页数恰好只加作业页数 5（无双计）",
                   f"before={head_a_before['pages_done']} after={heads['head-a']['pages_done']}")
        chk.expect(locks["head-a"]["held"] == 0 and locks["head-a"]["job_id"] is None,
                   "head-a 独占闩已清除", str(locks["head-a"]))

        chk.section("核对：卡纸灯与纸道 —— 完成但不得假装灯从未亮")
        paper = h.paper().data
        chk.expect(paper["jammed"] == 1, "卡纸灯仍亮 jammed=1（强制完成不清灯）", str(paper))
        chk.expect(paper.get("lamp_code") == LAMP_CODE, "灯码保留 JAM_LAMP_ON",
                   paper.get("lamp_code"))
        chk.expect(f"#{bing_id}" in paper["note"] and FORCE_CODE in paper["note"]
                   and ("清卡" in paper["note"] or "复位" in paper["note"]),
                   "纸道说明含作业号+强制码+清卡复位要求，可核", paper.get("note"))

        chk.section("核对：事记 —— 一笔强制收口，灯亮在先，不与普通收口串档")
        events = h.events().data
        force_evs = [e for e in events if e["kind"] == "强制收口"
                     and mentions_job(e["detail"], bing_id) and FORCE_CODE in e["detail"]]
        normal_evs = [e for e in events if e["kind"] == "收口"
                      and mentions_job(e["detail"], bing_id)]
        chk.expect(len(force_evs) == 1, "恰有一笔「强制收口」事记且带码",
                   f"force={len(force_evs)} normal={len(normal_evs)}")
        chk.expect(not normal_evs, "没有把强制完成记成普通「收口」（不能串）",
                   str([e["detail"] for e in normal_evs]))
        setup_evs = [e for e in events if e["kind"] == "试验搭建" and BING in e["detail"]]
        chk.expect(bool(setup_evs) and setup_evs[-1]["id"] < force_evs[0]["id"],
                   "搭建/灯亮事记序号早于强制完成事记（灯亮是既成事实）",
                   f"setup_ids={[e['id'] for e in setup_evs]} force_id={force_evs[0]['id']}")
        chk.expect(LAMP_CODE in force_evs[0]["detail"], "强制事记详情携带原灯码",
                   force_evs[0]["detail"])

        chk.section("核对：邻机头 jam-block-jia 未被误收口")
        peer_after = h.job_by_id(jia_id)
        chk.expect(peer_after["status"] == peer_before["status"] == "开打中",
                   "邻机作业仍开打中", f"before={peer_before['status']} after={peer_after['status']}")
        chk.expect(peer_after["note"] == peer_before["note"], "邻机作业备注原样", "")
        chk.expect(heads["head-b"]["state"] == "开打中", "邻机头 head-b 仍开打中",
                   heads["head-b"]["state"])
        chk.expect(locks["head-b"]["held"] == 1 and locks["head-b"]["job_id"] == jia_id,
                   "邻机头独占闩仍挂邻机作业", str(locks["head-b"]))
        head_b_pages = next(x for x in h.heads().data if x["id"] == "head-b")["pages_done"]
        chk.expect(head_b_pages == 0, "邻机头页数未被目标作业计入", str(head_b_pages))

        chk.section("核对：合缝")
        seam = h.seam().data
        chk.expect(seam.get("一致") is True, "印程合缝一致", str(seam.get("问题")))
        chk.save_artifact("evidence", print_evidence_bundle(h, bing_id, BING))
    finally:
        h.close()
    return chk.finish()


if __name__ == "__main__":
    sys.exit(main())
