# 项目 B (8020) → 项目 A (8010) 跨服务联调验收报告

- 验收时间：2026-12-21 00:26:08
- 项目 A 地址：`http://127.0.0.1:8010`（在线原料 54 种）
- 项目 B 地址：`http://127.0.0.1:8020`（前端入口 `http://127.0.0.1:8020/app`）
- 实测标的：`甲醇`（项目 A 最新价 2523.9 元/吨，30 天预测价 2498.4 元/吨）
- 联调结果：**9/9 全部通过**

## 逐项验收明细

| 验收项 | 结果 | 耗时(ms) | 实测详情 |
|---|---|---:|---|
| 1.项目A直连探活(3接口) | PASS | 164.56 | A 原料=54 种；甲醇最新价=2523.9 下期预测=2498.4 元/吨 |
| 2.项目B状态与/app前端 | PASS | 694.83 | B 在线(HTTP 200)，project_a_configured=True，/app 前端可访问 |
| 3.B→A原料清单联动 | PASS | 1103.35 | B 与 A 返回完全一致的 54 种原料列表 |
| 4.B→A实时行情与预测 | PASS | 18.74 | source=project_a, predict_next=2498.4 |
| 5.未知原料404优雅降级 | PASS | 8.53 | HTTP 200 安全降级，error=unknown_material |
| 6.一期标书带实时行情 | PASS | 20.76 | 一期标书已写入「七、行情参考」及实时预测价 |
| 7.二期Agent同步行情任务 | PASS | 60.38 | task_type=market, source=project_a, history_count=30 |
| 8.二期Agent复合长任务 | PASS | 83.93 | task_type=sourcing_and_tender, suppliers=5, source=project_a |
| 9.SSE流式+跨服务留痕核验 | PASS | 889.98 | SSE 事件 9 条；留痕已核验 written=24，命中 A 接口 3/3 |

## 项目 B 本地留痕实测命中的项目 A 接口

- `project_a:/api/materials` (HTTP 200)
- `project_a:/api/materials/%E7%94%B2%E9%86%87` (HTTP 200)
- `project_a:/api/tools/predict_price` (HTTP 200)
