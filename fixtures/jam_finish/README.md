# fixtures/jam_finish —— 收口裁决验收夹具

每个脚本都**自管一个真实 uvicorn + 独立临时 SQLite**（用仓库 `.venv` 的 Python，
可用 `INKRUN_PYTHON` 覆盖），也支持 `INKRUN_BASE_URL` 指向已运行的 API。
脚本只通过 HTTP（外加杀进程/直读库的可靠性演练）驱动，断言覆盖
**收口栏、卡纸灯、纸道旁读、作业终态、事记、合缝** 六栏并排证据。
任一断言失败即 `exit 1`。

| 脚本 | 验收点 |
| --- | --- |
| `assert_block_when_lamp.py` | 禁止档 + `jam-block-yi` 灯亮：点完成必须 409 `JAM_FINISH_BLOCKED`，作业仍开打中/卡纸类，灯仍亮，驳回事记带码，无完成事记，合缝一致 |
| `assert_force_complete.py` | 强制档 + `jam-block-bing` 灯亮：200 已完成 `JAM_FINISH_FORCED`，灯不灭、纸道/事记留可核解释，页数一次，邻机不动，合缝一致 |
| `clear_lamp_then_done.py` | 清卡对照：先清卡再完成，block/force 两档都正常完成且都是常规码 `JOB_FINISHED`（不串强制） |
| `peer_job_untouched.py` | 邻机头 `jam-block-jia` 另有开打中笔；乙 `jam-block-yi` 试验前后各抄，两档下甲的作业/机头/闩/页数/事记全不动 |
| `switch_swap_bing.py` | 一口拨对面：block 对 yi 驳回 → 切 force 对 bing 必须对调为强制完成；yi 不被连带收口 |

上层可靠性夹具（在 `fixtures/` 下）：

| 脚本 | 验收点 |
| --- | --- |
| `../kill_api_during_finish.py` | 完成请求事务未提交时 SIGKILL API，重启后无半截已完成事记，可重新收口且只完成一次 |
| `../concurrent_finish_click.py` | 完成飞行中 Barrier 双点击：恰一次成功、另一次 409 `JOB_ALREADY_FINISHED`，无双完成/双计页，重复有驳回解释 |

一键全跑：

```bash
../run_all.sh
```

共享库：[`../_jamfin.py`](../_jamfin.py)（HTTP/进程/记账/证据打印，仅标准库）。
场景搭建接线口：`POST /api/收口试验/搭建`；拨档：`GET/PUT /api/收口裁决`；
六栏证据：`GET /api/收口对账/{job_id}`。
