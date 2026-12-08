# jam_finish_force —— 强制档收口裁决场景（已接线）

场景：`jam-block-bing` 在 `head-a` 上**开打中**，卡纸灯**仍亮**。
收口裁决拨在 **force（强制档）**，操作员在收口栏点「完成」。

## 裁决契约

灯亮时强制档允许完成，但必须留下可核解释，**不得假装灯从未亮**：

- `POST /api/作业/{id}/收口` → **200**，作业终态 `已完成`，
  返回 `裁决.code = JAM_FINISH_FORCED`、`mode = force`、`lamp_jammed = true`、
  `lamp_code = JAM_LAMP_ON`；
- `head-a` 释放为 `空闲`，`pages_done` 恰好加作业页数一次，独占闩清除；
- **卡纸灯保持点亮**（`jammed=1`、`lamp_code` 不清），纸道说明写入
  作业号 + `JAM_FINISH_FORCED` + 清卡/复位要求；
- 事记恰有一笔 `强制收口`（不是普通 `收口`，两档不串），
  且搭建灯亮的事记序号早于强制完成事记；
- 邻机头 `jam-block-jia`@`head-b` 全程开打中、独占与页数不变
  （见 [`../fixtures/jam_finish/peer_job_untouched.py`](../fixtures/jam_finish/peer_job_untouched.py)）；
- `GET /api/合缝` 一致。

灯如何熄：强制完成**不**替操作员熄灯；随后 `POST /api/纸道/卡纸 {"jammed": false}`
清卡，灯码清空、落「清卡」事记。先清卡再完成时，两档都走常规
`JOB_FINISHED` 路径（见 [`../fixtures/jam_finish/clear_lamp_then_done.py`](../fixtures/jam_finish/clear_lamp_then_done.py)）。

## 口拨对调

同一台 API 上先 block 对 `jam-block-yi`（驳回），再把拨档切到 force
对 `jam-block-bing`（强制完成），裁决必须随开关对调：

```bash
python3 ../fixtures/jam_finish/switch_swap_bing.py
```

## 运行

```bash
./run.sh
# 或：
python3 run.py
python3 ../fixtures/jam_finish/assert_force_complete.py
```

退出码 0/非零即验收结论。结构化结果在
`fixtures/.runs/assert_force_complete.json`。

裁决实现：[`../backend/app/services/closeout.py`](../backend/app/services/closeout.py)
