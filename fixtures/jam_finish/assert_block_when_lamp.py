#!/usr/bin/env python3
"""验收：禁止档下，jam-block-yi 开打中且卡纸灯亮时点击收口，必须失败。

裁决期望（只认禁止档语义）：
- HTTP 409 + 稳定失败码 JAM_FINISH_BLOCKED（不是 200 包失败、不是 500）；
- 作业仍是「开打中」（或卡纸命运归入的挂起/卡纸类），绝不到已完成；
- 机头仍被该作业独占、机头态仍开打中；
- 卡纸灯仍亮（jammed=1 / lamp_code=JAM_LAMP_ON），纸道未被假装清空；
- 事记落一笔「收口驳回」且带失败码；不得出现该作业的「收口/强制收口」完成事记；
- 拨档仍是 block，合缝一致；六栏证据并排打印。

退出码：全部断言通过为 0，否则 1（退出非零不得收）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _jamfin import (  # noqa: E402
    Check, Harness, print_evidence_bundle, mentions_job,
    BLOCK_CODE, LAMP_CODE, YI, JIA_PEER,
)


def main() -> int:
    chk = Check("assert_block_when_lamp")
    h = Harness()
    try:
        chk.section("准备：拨到禁止档，搭 jam-block-yi（+邻机头 jam-block-jia）灯亮态")
        g = h.set_gear("block")
        chk.expect(g.ok and g.data.get("mode") == "block", "拨档 PUT /收口裁决 → block",
                   f"status={g.status} body={g.data}")

        setup = h.setup(target_title=YI, target_head="head-a", target_pages=4,
                        peer_title=JIA_PEER, peer_head="head-b", peer_pages=2,
                        gear="block", jam=True)
        chk.expect(setup.ok, "场景搭建接口 200", f"status={setup.status} body={setup.data}")
        target = setup.data["target"]
        peer = setup.data["peer"]
        yi_id, jia_id = target["id"], peer["id"]
        before_yi = h.job_by_id(yi_id)
        chk.expect(before_yi["status"] == "开打中", f"试验前 {YI} 为开打中", before_yi["status"])
        chk.expect(setup.data["paper"]["jammed"] == 1, "卡纸灯初始为亮", str(setup.data["paper"]))

        chk.section("动作：人在收口栏对 jam-block-yi 点完成（灯仍亮）")
        resp = h.finish(yi_id)
        chk.save_artifact("block_finish_response", {"status": resp.status, "body": resp.data})
        chk.expect(resp.status == 409, "收口请求返回 409（状态冲突/裁决拒绝）",
                   f"实际 {resp.status}")
        chk.expect(resp.code() == BLOCK_CODE, f"失败码为 {BLOCK_CODE}",
                   f"实际 code={resp.code()} body={resp.data}")
        detail = resp.detail() if isinstance(resp.detail(), dict) else {}
        chk.expect(detail.get("lamp_jammed") is True, "错误载荷带 lamp_jammed=true", str(detail))
        chk.expect(detail.get("mode") == "block", "错误载荷标明裁决档位=block", str(detail))
        chk.expect(bool(detail.get("next_actions")), "错误载荷给出可执行下一步（清卡/拨强制）", str(detail))

        chk.section("核对：作业终态 / 收口栏 / 独占 / 机头")
        after_yi = h.job_by_id(yi_id)
        chk.expect(after_yi is not None, "作业仍可读到")
        chk.expect(after_yi["status"] in ("开打中", "挂起"),
                   "禁止档点完成后作业仍在开打中/卡纸类，未到已完成",
                   f"status={after_yi['status']}")
        chk.expect(after_yi["status"] == "开打中", "本实现中作业保持开打中（裁决不改作业态）",
                   after_yi["status"])
        chk.expect(after_yi["note"] == before_yi["note"], "作业备注未被收口改写",
                   f"before={before_yi['note']!r} after={after_yi['note']!r}")

        heads = {x["id"]: x for x in h.heads().data}
        locks = {x["head_id"]: x for x in h.locks().data}
        chk.expect(heads["head-a"]["state"] == "开打中", "目标机头 head-a 仍为开打中",
                   heads["head-a"]["state"])
        chk.expect(locks["head-a"]["held"] == 1 and locks["head-a"]["job_id"] == yi_id,
                   "head-a 独占闩仍挂在 yi 上", str(locks["head-a"]))

        chk.section("核对：卡纸灯 / 纸道旁读（灯不得被悄悄熄灭）")
        paper = h.paper().data
        chk.expect(paper["jammed"] == 1, "卡纸灯仍亮 jammed=1", str(paper))
        chk.expect(paper.get("lamp_code") == LAMP_CODE, f"灯码仍为 {LAMP_CODE}",
                   paper.get("lamp_code"))
        chk.expect("未清" in paper["note"] or "卡纸" in paper["note"],
                   "纸道说明仍指向卡纸未清", paper.get("note"))

        chk.section("核对：事记（驳回有码，且无完成事记串档）")
        events = h.events().data
        rej = [e for e in events if e["kind"] == "收口驳回"
               and BLOCK_CODE in e["detail"] and mentions_job(e["detail"], yi_id)]
        chk.expect(len(rej) >= 1, "存在带失败码的「收口驳回」事记",
                   f"相关事件={[e['detail'] for e in events if mentions_job(e['detail'], yi_id)]}")
        done_events = [e for e in events
                       if e["kind"] in ("收口", "强制收口") and mentions_job(e["detail"], yi_id)]
        chk.expect(not done_events, "不得出现 yi 的收口/强制收口完成事记（禁止成功不能串）",
                   str([(e["kind"], e["detail"]) for e in done_events]))

        chk.section("核对：拨档未被翻转 + 合缝")
        g2 = h.gear()
        chk.expect(g2.ok and g2.data.get("mode") == "block", "裁决档位仍是 block（拒绝不改拨档）",
                   str(g2.data))
        seam = h.seam().data
        chk.expect(seam.get("一致") is True, "印程合缝一致", str(seam.get("问题")))
        chk.save_artifact("evidence", print_evidence_bundle(h, yi_id, YI))
        chk.save_artifact("peer_snapshot", {"before": peer, "after": h.job_by_id(jia_id)})
    finally:
        h.close()
    return chk.finish()


if __name__ == "__main__":
    sys.exit(main())
