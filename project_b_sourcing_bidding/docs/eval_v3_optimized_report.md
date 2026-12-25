# 项目 B 二期 RAG + Agent 评测基线报告

- 生成时间：2026-12-19 03:19:31
- 大模型模式：LLM 增强 (qwen2.5-1.5b-instruct)
- 项目 A 联调：开启 (http://127.0.0.1:8010，含显式断连降级对照用例)
- 本地追踪日志：`C:\Users\A\Desktop\项目文件ChemProcure\Antigravity_项目文件\project_b_sourcing_bidding\backend\..\data\trace\observability-20261219.jsonl`（本轮新增 32 条 Trace，LLM 调用 35 次，累计 Token 19777 = prompt 13656 + completion 6121）

## 一、RAG 评测基线

| 指标 | 基线结果 |
|---|---:|
| 用例总数 | 16（可答 13 / 超纲拒答 3） |
| 可答题检索命中率 (Hit@3) | 100.0% |
| 可答题检索召回率 (Recall@3) | 100.0% |
| 可答题回答忠实度 | 85.9% |
| 超纲题防胡编拒答率 | 100.0% |
| 综合检索命中率 / 召回率 / 忠实度 | 100.0% / 100.0% / 88.5% |
| 平均耗时 | 3711.34 ms |

| 用例 | 命中文档与得分 (score) | Hit | Recall | Faithfulness | 耗时(ms) |
|---|---|---:|---:|---:|---:|
| RAG01 | `kb_01:1.575` | True | 1.0 | 1.0 | 4996.3 |
| RAG02 | `kb_04:1.33, kb_11:0.5` | True | 1.0 | 1.0 | 2454.76 |
| RAG03 | `kb_07:0.95` | True | 1.0 | 1.0 | 5624.98 |
| RAG04 | `kb_09:1.9769` | True | 1.0 | 1.0 | 3671.34 |
| RAG05 | `kb_08:1.0636, kb_10:0.9273, kb_07:0.4864` | True | 1.0 | 0.5 | 4467.7 |
| RAG06 | `[]` | True | 1.0 | 1.0 | 1.8 |
| RAG07 | `kb_03:0.9222` | True | 1.0 | 0.333 | 2383.13 |
| RAG08 | `kb_05:1.1417` | True | 1.0 | 0.667 | 3635.85 |
| RAG09 | `kb_02:1.0722` | True | 1.0 | 1.0 | 4989.0 |
| RAG10 | `kb_13:1.1543` | True | 1.0 | 1.0 | 5222.11 |
| RAG11 | `kb_14:1.6167, kb_10:0.5167` | True | 1.0 | 1.0 | 5014.27 |
| RAG12 | `kb_16:1.5571, kb_17:0.8786` | True | 1.0 | 0.667 | 5802.86 |
| RAG13 | `kb_07:0.9214` | True | 1.0 | 1.0 | 6565.51 |
| RAG14 | `kb_12:0.8339` | True | 1.0 | 1.0 | 4548.06 |
| RAG15 | `[]` | True | 1.0 | 1.0 | 1.98 |
| RAG16 | `[]` | True | 1.0 | 1.0 | 1.77 |

## 二、Agent 评测基线

| 指标 | 基线结果 |
|---|---:|
| 用例总数 | 16 |
| 工具选对率 | 100.0% |
| 参数准确率 | 100.0% |
| 任务完成率 | 100.0% |
| 平均端到端耗时 | 23429.93 ms |

| 用例 | 执行模式 | 任务类型 | 工具选对 | 参数准确率 | 任务完成 | 耗时(ms) | 失败原因/备注 |
|---|---|---|---:|---:|---:|---:|---|
| AG01 | `llm` | `sourcing` | True | 1.0 | True | 22275.62 | — |
| AG02 | `llm` | `sourcing` | True | 1.0 | True | 12483.32 | — |
| AG03 | `llm` | `tender` | True | 1.0 | True | 33801.23 | — |
| AG04 | `llm` | `sourcing_and_tender` | True | 1.0 | True | 30392.06 | — |
| AG05 | `llm` | `market` | True | 1.0 | True | 15329.79 | — |
| AG06 | `llm` | `bid_evaluate` | True | 1.0 | True | 17712.3 | — |
| AG07 | `llm` | `bid_evaluate` | True | 1.0 | True | 20295.09 | — |
| AG08 | `llm` | `sourcing` | True | 1.0 | True | 14102.34 | — |
| AG09 | `llm` | `sourcing` | True | 1.0 | True | 16789.51 | — |
| AG10 | `llm` | `tender` | True | 1.0 | True | 40006.12 | — |
| AG11 | `llm` | `bid_evaluate` | True | 1.0 | True | 23346.3 | — |
| AG12 | `llm` | `sourcing_and_tender` | True | 1.0 | True | 38996.08 | — |
| AG13 | `llm` | `bid_evaluate` | True | 1.0 | True | 13803.05 | — |
| AG14 | `llm` | `bid_evaluate` | True | 1.0 | True | 17506.98 | — |
| AG15 | `llm` | `tender` | True | 1.0 | True | 30123.47 | — |
| AG16 | `llm` | `tender` | True | 1.0 | True | 27915.64 | — |
