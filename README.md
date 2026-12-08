# 印程（inkrun）

假脱机作业队列 · 机头独占开打 · 卡纸/取消/重排队命运控制台。

- 前端 http://127.0.0.1:9000
- API http://127.0.0.1:14000

```bash
docker compose up -d --build
```

本地无 Docker 时：

```bash
python -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
(cd backend && INKRUN_DB=/tmp/inkrun.db ../.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 14000)
(cd frontend && npm install && npm run dev)   # vite 已代理 /api → 127.0.0.1:14000
```

## 卡纸灯亮时的收口裁决（jam-finish）

收口栏（「开打手 · 收口栏」与「收口裁决」页）旁有一个持久化的两档口拨开关
`policy.jam_finish_mode`（`GET/PUT /api/收口裁决`）：

- **禁止档 `block`**：`jam-block-yi` 开打中且卡纸灯仍亮时点完成 →
  `POST /api/作业/{id}/收口` 返回 `409 JAM_FINISH_BLOCKED`，
  作业保持开打中/卡纸类，机头独占与卡纸灯不动，只落「收口驳回」事记。
- **强制档 `force`**：灯亮时允许强制完成 → `200`、作业「已完成」、
  裁决码 `JAM_FINISH_FORCED`；但**不假装灯从未亮**：灯保持点亮、
  `paper_path.lamp_code=JAM_LAMP_ON`，纸道说明与「强制收口」事记携带
  作业号/灯码/裁决码并要求清卡复位；清卡（`POST /api/纸道/卡纸 {"jammed": false}`）
  才熄灯。先清卡再完成时两档都走常规 `JOB_FINISHED` 路径。

两档同一时刻只有一个拨档当真；裁决在单事务内用
`UPDATE jobs ... WHERE status='开打中'` 原子认领，双击/并发只完成一次；
`INKRUN_FINISH_DELAY` 是崩溃演练测试缝。

## 验收夹具（退出非零不得收）

```bash
bash fixtures/run_all.sh          # 九项全跑，任一失败整体退出非零
```

| 路径 | 作用 |
| --- | --- |
| `fixtures/jam_finish/assert_block_when_lamp.py` | 禁止档 + `jam-block-yi` 灯亮必须失败（22 项断言） |
| `fixtures/jam_finish/assert_force_complete.py` | 强制档 + `jam-block-bing` 灯亮强制完成且留痕（29 项） |
| `fixtures/jam_finish/clear_lamp_then_done.py` | 清卡对照：两档先清卡都正常完成 |
| `fixtures/jam_finish/peer_job_untouched.py` | 邻机头 `jam-block-jia` 与乙前后抄录，禁误收口 |
| `fixtures/jam_finish/switch_swap_bing.py` | 口拨对面后 yi(block 驳回) ↔ bing(force 完成) 对调 |
| `fixtures/kill_api_during_finish.py` | 完成未落时 SIGKILL API，重启无半截已完成事记 |
| `fixtures/concurrent_finish_click.py` | 完成飞行中双点击：一次成功、一次 `JOB_ALREADY_FINISHED` |
| `jam_finish_block/`（`run.sh`/`run.py`/`__main__.py`/`scenario.json`） | 禁止档场景壳，已接线到对应断言 |
| `jam_finish_force/`（同上） | 强制档场景壳，已接线到对应断言 |

夹具默认自管临时 API + 独立 SQLite（用 `.venv` 解释器，可用 `INKRUN_PYTHON`
覆盖）；也支持 `INKRUN_BASE_URL=http://127.0.0.1:14000` 对已运行栈执行。
六栏证据（收口栏/卡纸灯/纸道旁读/作业终态/事记/合缝）在每个脚本输出中并排打印，
结构化结果落 `fixtures/.runs/*.json`，日志落 `fixtures/.runs/logs/`。
