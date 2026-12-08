"""收口裁决（jam-finish adjudication）。

两档（口拨开关，持久化在 policy.jam_finish_mode）：

- ``block`` 禁止档：卡纸灯仍亮时点收口 → 必须失败（结构化失败码
  ``JAM_FINISH_BLOCKED``，HTTP 409），作业/机头/独占/纸道一律不动，
  只落一笔「收口驳回」事记。作业仍处开打中（或卡纸命运把它挂起/作废，
  那是 ``jam_fate`` 另一条轴，本模块不代裁）。
- ``force`` 强制档：灯亮时允许强制完成 → 作业到「已完成」，释放独占、
  计页数；但**不假装灯从未亮**：``paper_path.jammed`` 保持 1、灯码保留，
  纸道说明与「强制收口」事记携带 ``JAM_FINISH_FORCED`` 与原灯码，
  灯由后续「清卡」动作熄灭。

灯已灭（先清卡）时两档都走同一条常规收口路径（事件 kind=收口，
code=JOB_FINISHED），强制档不会把常规完成冒充强制完成。

并发/崩溃安全：收口在单个 SQLite 事务内完成，先用
``UPDATE ... WHERE status='开打中'`` 做原子认领（rowcount 守门），
双击/并发只有一次能完成；``INKRUN_FINISH_DELAY`` 是测试缝，
在认领后、提交前 sleep，供 kill API 演练事务原子性。
"""
from __future__ import annotations

import os
import re
import time

from app.db import db, one, rows, log
from app.services import spool

MODE_BLOCK = "block"
MODE_FORCE = "force"

BLOCK_CODE = "JAM_FINISH_BLOCKED"
FORCE_CODE = "JAM_FINISH_FORCED"
DUP_CODE = "JOB_ALREADY_FINISHED"
NORMAL_CODE = "JOB_FINISHED"

MODE_LABELS = {
    MODE_BLOCK: "禁止档：灯亮收口必须失败",
    MODE_FORCE: "强制档：灯亮强制完成并留痕",
}

# 接受英文码与中文拨档字样，避免调用方措辞差异导致串档。
_BLOCK_WORDS = {
    "block", "b", "0", "deny", "reject",
    "禁止", "禁止档", "禁止收口", "灯亮禁止", "必须失败", "jam-block",
}
_FORCE_WORDS = {
    "force", "f", "1", "allow",
    "强制", "强制档", "强制完成", "强制收口", "灯亮强制", "jam-force",
}


class CloseoutError(Exception):
    """裁决失败；router 映射为结构化 HTTP 错误。"""

    def __init__(self, message: str, *, code: str = "CLOSEOUT_ERROR",
                 status_code: int = 400, payload: dict | None = None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.payload = payload or {}


def normalize_mode(value) -> str | None:
    if value is None:
        return None
    s = str(value).strip().lower()
    if s in _BLOCK_WORDS:
        return MODE_BLOCK
    if s in _FORCE_WORDS:
        return MODE_FORCE
    raise CloseoutError(
        f"未知收口档位：{value!r}；只接受 {MODE_BLOCK}（禁止）或 {MODE_FORCE}（强制）",
        code="UNKNOWN_FINISH_MODE",
        status_code=400,
    )


def _dial_mode(con) -> str:
    pol = one(con, "SELECT jam_finish_mode FROM policy WHERE id=1")
    return normalize_mode((pol or {}).get("jam_finish_mode")) or MODE_BLOCK


def closeout_state() -> dict:
    """收口栏旁的拨档当前态 + 卡纸灯现状（六栏对账的入口快照）。"""
    with db() as con:
        pol = one(con, "SELECT * FROM policy WHERE id=1")
        paper = one(con, "SELECT * FROM paper_path WHERE id=1")
    mode = normalize_mode((pol or {}).get("jam_finish_mode")) or MODE_BLOCK
    return {
        "mode": mode,
        "label": MODE_LABELS[mode],
        "jam_lamp_on": bool(paper and paper["jammed"]),
        "lamp_code": (paper or {}).get("lamp_code") or ("JAM_LAMP_ON" if paper and paper["jammed"] else ""),
        "paper_note": (paper or {}).get("note") or "",
        "policy": pol,
    }


def set_closeout_mode(value) -> dict:
    mode = normalize_mode(value)
    with db() as con:
        con.execute("UPDATE policy SET jam_finish_mode=? WHERE id=1", (mode,))
        log(con, "收口拨档", f"未清卡收口选择拨到 {mode}（{MODE_LABELS[mode]}）")
    return closeout_state()


def _finish_delay() -> float:
    try:
        return max(0.0, float(os.environ.get("INKRUN_FINISH_DELAY", "0") or "0"))
    except ValueError:
        return 0.0


def finish_closeout(job_id: int, mode: str | None = None) -> dict:
    """对单个作业执行收口裁决。返回带「裁决」元数据的作业行；拒绝时抛 CloseoutError。"""
    override = normalize_mode(mode)
    delay = _finish_delay()

    with db() as con:
        # 立即拿写锁：并发收口在 SQLite 层串行化，配合下面的条件认领双保险。
        con.execute("BEGIN IMMEDIATE")

        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            raise CloseoutError(
                f"作业#{job_id} 不存在", code="JOB_NOT_FOUND", status_code=404,
                payload={"job_id": job_id},
            )

        if job["status"] != "开打中":
            already = job["status"] == "已完成"
            code = DUP_CODE if already else "JOB_NOT_PRINTING"
            log(
                con, "收口驳回",
                f"作业#{job_id}《{job['title']}》收口点击被拒 · code={code} · "
                f"当前状态={job['status']}（重复点击或非开打中作业）",
            )
            con.commit()  # 驳回事记必须落库，再向外抛错
            raise CloseoutError(
                f"作业#{job_id} 当前状态为「{job['status']}」，收口裁决只接受开打中作业；"
                + ("该作业已完成，本次点击不重复入账。" if already else "请先按其命运处理。"),
                code=code, status_code=409,
                payload={"job_id": job_id, "job_status": job["status"]},
            )

        paper = one(con, "SELECT * FROM paper_path WHERE id=1")
        lamp_on = bool(paper and paper["jammed"])
        lamp_code = (paper or {}).get("lamp_code") or ("JAM_LAMP_ON" if lamp_on else "")
        gear = override or _dial_mode(con)
        gear_source = "request" if override is not None else "dial"

        # ---- 禁止档 + 灯亮：认失败，绝不完成，不做任何状态改写 ----
        if lamp_on and gear == MODE_BLOCK:
            msg = (
                f"卡纸灯仍亮（灯码 {lamp_code}）：禁止档裁决作业#{job_id} 收口必须失败，"
                "作业保持开打中/卡纸类状态；请先清卡再收口，或在收口栏旁拨到强制档。"
            )
            log(
                con, "收口驳回",
                f"作业#{job_id}《{job['title']}》灯亮收口被禁止档驳回 · code={BLOCK_CODE} · "
                f"档位=block(来源={gear_source}) · 灯码={lamp_code} · 作业状态保持={job['status']}",
            )
            con.commit()
            raise CloseoutError(
                msg, code=BLOCK_CODE, status_code=409,
                payload={
                    "job_id": job_id,
                    "job_status": job["status"],
                    "lamp_jammed": True,
                    "lamp_code": lamp_code,
                    "mode": gear,
                    "mode_source": gear_source,
                    "next_actions": [
                        "POST /api/纸道/卡纸 {\"jammed\": false} 清卡后重新收口（两档均可正常完成）",
                        "PUT /api/收口裁决 {\"mode\": \"force\"} 拨到强制档后重新收口",
                    ],
                },
            )

        # ---- 可完成路径：原子认领，挡住飞行中的第二次点击 ----
        forced = lamp_on and gear == MODE_FORCE
        claim_note = (
            f"强制收口：卡纸灯亮仍完成（code={FORCE_CODE}；灯未灭、纸道与事记留痕，待清卡）"
            if forced else "假脱机收口"
        )
        claim = con.execute(
            "UPDATE jobs SET status='已完成', note=? WHERE id=? AND status='开打中'",
            (claim_note, job_id),
        )
        if claim.rowcount != 1:
            log(
                con, "收口驳回",
                f"作业#{job_id} 收口原子认领失败（已被并发请求终态化）· code={DUP_CODE}",
            )
            con.commit()
            raise CloseoutError(
                f"作业#{job_id} 已被另一次收口完成，本次点击不产生第二个完成",
                code=DUP_CODE, status_code=409, payload={"job_id": job_id},
            )

        if delay:
            # 测试缝：认领已写、事务未提交时被杀 API，重启后必须回滚成未完成。
            time.sleep(delay)

        con.execute(
            "UPDATE heads SET state='空闲', pages_done=pages_done+? WHERE id=?",
            (job["pages"], job["head_id"]),
        )
        con.execute(
            "UPDATE locks SET job_id=NULL, held=0, since=NULL WHERE head_id=?",
            (job["head_id"],),
        )

        remaining_printing = one(
            con, "SELECT COUNT(*) AS c FROM jobs WHERE status='开打中'"
        )["c"]
        sheet_keep = 1 if remaining_printing else 0

        if forced:
            paper_note = (
                f"强制收口作业#{job_id}《{job['title']}》时卡纸灯仍亮"
                f"（灯码={lamp_code}/{FORCE_CODE}）；灯保持点亮、纸道留此可核说明，"
                "须清卡复位，不得假装灯从未亮"
            )
            if remaining_printing:
                paper_note += f"；另有 {remaining_printing} 个开打中作业，纸道在途张保留"
            # 注意：jammed 不改、lamp_code 不清 —— 灯仍亮是事实。
            con.execute(
                "UPDATE paper_path SET sheet_in_path=?, note=? WHERE id=1",
                (sheet_keep, paper_note),
            )
            log(
                con, "强制收口",
                f"作业#{job_id}《{job['title']}》在卡纸灯亮下经强制档完成 · code={FORCE_CODE} · "
                f"档位={gear}(来源={gear_source}) · 灯仍亮(lamp_code={lamp_code}) · "
                f"纸道说明已落 · 释放机头 {job['head_id']} · 余开打中 {remaining_printing}",
            )
            finish_code = FORCE_CODE
            explanation = paper_note
        else:
            paper_note = (
                "纸道清空" if remaining_printing == 0
                else f"收口作业#{job_id} 后仍有 {remaining_printing} 个开打中作业，纸道在途张保留"
            )
            con.execute(
                "UPDATE paper_path SET sheet_in_path=?, note=? WHERE id=1",
                (sheet_keep, paper_note),
            )
            log(
                con, "收口",
                f"作业#{job_id} 完成，释放独占 {job['head_id']} · "
                f"灯亮={1 if lamp_on else 0} · 档位={gear}(来源={gear_source})",
            )
            finish_code = NORMAL_CODE
            explanation = (
                "卡纸灯已灭，按常规收口完成（两档同路径）"
                if not lamp_on else "灯亮但未走强制档（不应到达此分支）"
            )

        done = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        paper_after = one(con, "SELECT * FROM paper_path WHERE id=1")

    return {
        **done,
        "裁决": {
            "mode": gear,
            "mode_label": MODE_LABELS[gear],
            "mode_source": gear_source,
            "code": finish_code,
            "lamp_jammed": bool(paper_after["jammed"]),
            "lamp_code": paper_after.get("lamp_code") or "",
            "explanation": explanation,
            "paper_note": paper_after["note"],
        },
    }


# ---------------------------------------------------------------------------
# 试验场景搭建（fixtures 专用接线口；裁决本身仍走真实 finish_closeout）
# ---------------------------------------------------------------------------

def _insert_live_job(con, title: str, head_id: str, pages: int, note: str) -> dict:
    head = one(con, "SELECT * FROM heads WHERE id=?", (head_id,))
    if not head:
        raise CloseoutError(f"机头不存在：{head_id}", code="HEAD_NOT_FOUND", status_code=400)
    lock = one(con, "SELECT * FROM locks WHERE head_id=?", (head_id,))
    if lock and lock["held"] and lock["job_id"]:
        occupant = one(con, "SELECT title, status FROM jobs WHERE id=?", (lock["job_id"],))
        raise CloseoutError(
            f"机头 {head_id} 已被作业#{lock['job_id']}"
            f"《{(occupant or {}).get('title')}》({(occupant or {}).get('status')})独占，不能再搭场景",
            code="HEAD_OCCUPIED", status_code=409,
        )
    cur = con.execute(
        "INSERT INTO jobs(title, head_id, pages, status, queue_pos, note) "
        "VALUES (?,?,?,?,0,?)",
        (title, head_id, max(1, int(pages)), "开打中", note),
    )
    jid = cur.lastrowid
    con.execute(
        "INSERT INTO locks(head_id, job_id, held, since) VALUES (?,?,1,datetime('now')) "
        "ON CONFLICT(head_id) DO UPDATE SET job_id=excluded.job_id, held=1, since=datetime('now')",
        (head_id, jid),
    )
    con.execute("UPDATE heads SET state='开打中' WHERE id=?", (head_id,))
    return one(con, "SELECT * FROM jobs WHERE id=?", (jid,))


def build_jam_finish_scenario(body: dict) -> dict:
    """搭出「作业开打中 + 卡纸灯仍亮」的裁决前并置态。

    这是测试接线口：它只负责把六栏的初始事实摆好，之后点击收口仍经
    ``finish_closeout`` 真实裁决。``jam_fate`` 的挂起/作废是另一条轴，
    不在此代裁。
    """
    gear = normalize_mode(body.get("gear"))
    jam = bool(body.get("jam", True))
    target_title = body.get("target_title") or "jam-block-yi"
    target_head = body.get("target_head") or "head-a"
    target_pages = int(body.get("target_pages") or 4)
    peer_title = body.get("peer_title")
    peer_head = body.get("peer_head") or "head-b"
    peer_pages = int(body.get("peer_pages") or 2)
    jam_note = body.get("jam_note") or (
        "试验场景：卡纸灯亮、纸道未清（裁决前）" if jam else "试验场景：纸道畅通"
    )

    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        if gear:
            con.execute("UPDATE policy SET jam_finish_mode=? WHERE id=1", (gear,))
        con.execute(
            "UPDATE paper_path SET jammed=?, sheet_in_path=1, note=?, lamp_code=? WHERE id=1",
            (1 if jam else 0, jam_note, "JAM_LAMP_ON" if jam else ""),
        )
        target = _insert_live_job(
            con, target_title, target_head, target_pages,
            "试验搭建：开打中且卡纸灯亮（收口裁决前快照态）",
        )
        peer = None
        if peer_title:
            peer = _insert_live_job(
                con, peer_title, peer_head, peer_pages,
                "试验邻机头：另有一笔开打中作业，禁误收口",
            )
        pol = one(con, "SELECT * FROM policy WHERE id=1")
        paper = one(con, "SELECT * FROM paper_path WHERE id=1")
        heads = rows(con, "SELECT * FROM heads ORDER BY id")
        locks = rows(
            con,
            """SELECT l.head_id, l.job_id, l.held, l.since, h.name AS head_name, h.state AS head_state
               FROM locks l JOIN heads h ON h.id = l.head_id ORDER BY l.head_id""",
        )
        log(
            con, "试验搭建",
            f"收口场景 target={target_title}#{target['id']}@{target_head} "
            f"peer={peer_title or '-'}#{peer['id'] if peer else '-'}@{peer_head if peer else '-'} "
            f"jam={1 if jam else 0} gear={pol['jam_finish_mode']}",
        )
    return {
        "target": target,
        "peer": peer,
        "paper": paper,
        "policy": pol,
        "heads": heads,
        "locks": locks,
        "state": closeout_state(),
    }


def closeout_evidence(job_id: int) -> dict:
    """六栏并排证据：收口栏/卡纸灯/纸道旁读/作业终态/事记/合缝。"""
    with db() as con:
        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        paper = one(con, "SELECT * FROM paper_path WHERE id=1")
        policy = one(con, "SELECT * FROM policy WHERE id=1")
        recent = rows(con, "SELECT * FROM events ORDER BY id DESC LIMIT 200")
        # 精确匹配「#<job_id>」，避免 #1 误命中 #10/#11。
        job_pat = re.compile(rf"#{int(job_id)}(?!\d)")
        events = [e for e in recent if job_pat.search(e.get("detail") or "")][:40]
    seam = spool.verify_seam()
    return {
        "收口栏": {
            "job": job,
            "gear": (policy or {}).get("jam_finish_mode"),
            "gear_label": MODE_LABELS.get((policy or {}).get("jam_finish_mode") or MODE_BLOCK, ""),
        },
        "卡纸灯": {
            "jammed": bool(paper and paper["jammed"]),
            "lamp_code": (paper or {}).get("lamp_code") or "",
            "note": (paper or {}).get("note") or "",
        },
        "纸道旁读": {
            "jammed": bool(paper and paper["jammed"]),
            "sheet_in_path": int((paper or {}).get("sheet_in_path") or 0),
            "note": (paper or {}).get("note") or "",
        },
        "作业终态": job,
        "事记": events,
        "合缝": seam,
    }
