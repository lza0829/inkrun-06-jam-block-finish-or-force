# jam_finish_block —— 禁止档收口裁决场景（已接线）

场景：`jam-block-yi` 在 `head-a` 上**开打中**，全局卡纸灯**仍亮**
（`paper_path.jammed=1`，灯码 `JAM_LAMP_ON`）。操作员在**收口栏**点「完成」，
收口裁决拨在 **block（禁止档）**。

## 裁决契约

灯亮时禁止档只认失败：

- `POST /api/作业/{id}/收口` → **HTTP 409**，错误体
  `detail.code = JAM_FINISH_BLOCKED`，并带 `lamp_jammed / lamp_code / mode / next_actions`；
- 作业保持 `开打中`（或卡纸命运 `jam_fate` 把它归入挂起/卡纸类——那条轴另裁），
  **绝不到已完成**；
- `head-a` 仍 `开打中`，独占闩仍挂该作业；卡纸灯仍亮、纸道说明不改写为清空；
- 事记落一笔 `收口驳回`（带失败码），**不**产生该作业的 `收口/强制收口` 完成事记；
- 拨档持久化为 `block`，`GET /api/合缝` 一致。

## 运行

```bash
./run.sh                 # 用仓库 .venv 的 Python 自管 API + 临时库跑全部断言
# 或：
python3 run.py
python3 ../fixtures/jam_finish/assert_block_when_lamp.py
```

脚本退出码即验收结论：**全部断言通过退出 0，任一失败退出非零**。
证据（收口栏/卡纸灯/纸道旁读/作业终态/事记/合缝六栏并排）打印在 stdout，
结构化结果写到 `fixtures/.runs/assert_block_when_lamp.json`，运行日志在
`fixtures/.runs/logs/`（经 `fixtures/run_all.sh`）。

也可对已在 `http://127.0.0.1:14000` 运行的栈执行：

```bash
INKRUN_BASE_URL=http://127.0.0.1:14000 python3 ../fixtures/jam_finish/assert_block_when_lamp.py
```

对应断言实现：[`../fixtures/jam_finish/assert_block_when_lamp.py`](../fixtures/jam_finish/assert_block_when_lamp.py)
裁决实现：[`../backend/app/services/closeout.py`](../backend/app/services/closeout.py)
