#!/usr/bin/env python3
"""口拨对调验收：同一台 API、同一个卡纸灯亮的并置态下——

1. 拨档在 block（禁止）：对 jam-block-yi 点完成 → 必须失败 JAM_FINISH_BLOCKED，
   yi 仍开打中；
2. 把收口选择「口拨对面」到 force（强制）并确认持久化；
3. 再对 jam-block-bing（同样开打中 + 灯亮）点完成 → 必须对调为成功：
   bing 已完成 + JAM_FINISH_FORCED + 灯与纸道留可核解释；
4. 全程 yi 不被后续操作误收口。

这证明裁决跟随拨档而不是写死在作业名上；永远只禁止则本脚本第 3 步必失败。
退出码：全部断言通过为 0，否则 1。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _jamfin import (  # noqa: E402
    Check, Harness, print_evidence_bundle,
    BLOCK_CODE, FORCE_CODE, YI, BING,
)


def main() -> int:
    chk = Check("switch_swap_bing")
    h = Harness()
    verdicts = []
    try:
        chk.section("第一步：拨档=禁止（block），搭 jam-block-yi@head-a 灯亮态")
        g0 = h.gear()
        chk.expect(g0.ok and g0.data.get("mode") == "block",
                   "全新库默认拨档为 block（安全默认）", str(g0.data))
        chk.expect(h.set_gear("block").data.get("mode") == "block", "明确拨到 block", "")
        s1 = h.setup(target_title=YI, target_head="head-a", target_pages=4, gear="block", jam=True)
        yi_id = s1.data["target"]["id"]

        r1 = h.finish(yi_id)
        v1 = {"job": YI, "gear": "block", "status": r1.status, "code": r1.code()}
        verdicts.append(v1)
        chk.expect(r1.status == 409 and r1.code() == BLOCK_CODE,
                   f"block 档对 {YI}：驳回 {BLOCK_CODE}", f"实际 {r1.status}/{r1.code()}")
        yi_after_block = h.job_by_id(yi_id)
        chk.expect(yi_after_block["status"] == "开打中", f"{YI} 仍开打中（未完成）",
                    yi_after_block["status"])
        print_evidence_bundle(h, yi_id, YI)

        chk.section("第二步：口拨对面 → force，并确认开关状态持久")
        gf = h.set_gear("force")
        chk.expect(gf.ok and gf.data.get("mode") == "force", "拨到对面 force 且读回一致",
                   str(gf.data))
        g_read = h.gear()
        chk.expect(g_read.data.get("mode") == "force", "GET /收口裁决 读回 force（开关真的拨了）",
                   str(g_read.data))

        chk.section("第三步：同构场景 jam-block-bing@head-b（head-a 的 yi 仍占）灯亮")
        s2 = h.setup(target_title=BING, target_head="head-b", target_pages=7, gear="force", jam=True)
        chk.expect(s2.ok, "搭建 bing 场景（head-b 邻位）", f"{s2.status} {s2.data}")
        bing_id = s2.data["target"]["id"]
        chk.expect(h.paper().data["jammed"] == 1, "卡纸灯仍亮（同一纸道）", "")

        r2 = h.finish(bing_id)
        adj2 = (r2.data or {}).get("裁决") or {}
        v2 = {"job": BING, "gear": "force", "status": r2.status,
              "code": adj2.get("code") or r2.code()}
        verdicts.append(v2)
        chk.expect(r2.ok and r2.data.get("status") == "已完成",
                   f"对面档对 {BING}：完成（与 yi 的驳回对调）",
                   f"实际 {r2.status} body={r2.data}")
        chk.expect(adj2.get("code") == FORCE_CODE and adj2.get("lamp_jammed") is True,
                   f"bing 裁决码 {FORCE_CODE} 且如实记灯亮", str(adj2))
        bing_after = h.job_by_id(bing_id)
        chk.expect(bing_after["status"] == "已完成" and "强制收口" in bing_after["note"],
                   "bing 终态已完成且备注留强制解释", str(bing_after))
        paper = h.paper().data
        chk.expect(paper["jammed"] == 1 and FORCE_CODE in paper["note"] and f"#{bing_id}" in paper["note"],
                   "灯未假装熄灭，纸道并排可核", paper.get("note"))
        print_evidence_bundle(h, bing_id, BING)

        chk.section("第四步：对调总核对 + yi 未被连带收口 + 合缝")
        chk.expect(v1["code"] == BLOCK_CODE and v2["code"] == FORCE_CODE,
                   "两档裁决确实对调：yi@block→失败，bing@force→强制完成",
                   json_verdicts(verdicts))
        yi_final = h.job_by_id(yi_id)
        chk.expect(yi_final["status"] == "开打中",
                   f"拨档与 bing 试验全程未误伤 {YI}（仍开打中）", yi_final["status"])
        locks = {x["head_id"]: x for x in h.locks().data}
        chk.expect(locks["head-a"]["held"] == 1 and locks["head-a"]["job_id"] == yi_id,
                   "yi 的 head-a 独占仍在", str(locks["head-a"]))
        chk.expect(locks["head-b"]["held"] == 0 and locks["head-b"]["job_id"] is None,
                   "bing 的 head-b 已释放", str(locks["head-b"]))
        seam = h.seam().data
        chk.expect(seam.get("一致") is True, "合缝一致", str(seam.get("问题")))
        chk.save_artifact("verdicts", verdicts)
    finally:
        h.close()
    return chk.finish()


def json_verdicts(v):
    import json
    return json.dumps(v, ensure_ascii=False)


if __name__ == "__main__":
    sys.exit(main())
