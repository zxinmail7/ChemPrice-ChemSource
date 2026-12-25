# 项目 B 二期 RAG + Agent 评测基线报告

- 生成时间：2026-12-19 02:30:04
- 大模型模式：LLM 增强 (qwen2.5-1.5b-instruct)
- 项目 A 联调：开启 (http://127.0.0.1:8010，含显式断连降级对照用例)
- 本地追踪日志：`C:\Users\A\Desktop\项目文件ChemProcure\Antigravity_项目文件\project_b_sourcing_bidding\backend\..\data\trace\observability-20261219.jsonl`（本轮新增 32 条 Trace，LLM 调用 36 次，累计 Token 21680 = prompt 14664 + completion 7016）

## 一、RAG 评测基线

| 指标 | 基线结果 |
|---|---:|
| 用例总数 | 16（可答 13 / 超纲拒答 3） |
| 可答题检索命中率 (Hit@3) | 100.0% |
| 可答题检索召回率 (Recall@3) | 100.0% |
| 可答题回答忠实度 | 72.4% |
| 超纲题防胡编拒答率 | 100.0% |
| 综合检索命中率 / 召回率 / 忠实度 | 93.8% / 93.8% / 77.6% |
| 平均耗时 | 4334.69 ms |

| 用例 | 命中文档与得分 (score) | Hit | Recall | Faithfulness | 耗时(ms) |
|---|---|---:|---:|---:|---:|
| RAG01 | `kb_01:1.575` | True | 1.0 | 1.0 | 6192.89 |
| RAG02 | `kb_04:1.6, kb_11:0.5` | True | 1.0 | 1.0 | 4314.66 |
| RAG03 | `kb_07:0.95` | True | 1.0 | 1.0 | 6223.83 |
| RAG04 | `kb_09:1.9769` | True | 1.0 | 1.0 | 3599.03 |
| RAG05 | `kb_08:1.0636, kb_10:0.9273, kb_07:0.4864` | True | 1.0 | 0.75 | 6277.85 |
| RAG06 | `[]` | True | 1.0 | 1.0 | 1.74 |
| RAG07 | `kb_03:0.9222` | True | 1.0 | 0.333 | 3475.48 |
| RAG08 | `kb_05:1.1417` | True | 1.0 | 0.333 | 3510.78 |
| RAG09 | `kb_02:1.0722` | True | 1.0 | 1.0 | 3935.38 |
| RAG10 | `kb_13:1.1543` | True | 1.0 | 0.667 | 9850.83 |
| RAG11 | `kb_14:1.6167, kb_10:0.5167` | True | 1.0 | 1.0 | 5931.16 |
| RAG12 | `kb_16:1.5571, kb_17:0.8786` | True | 1.0 | 0.333 | 4322.09 |
| RAG13 | `kb_07:0.9214` | True | 1.0 | 1.0 | 5235.82 |
| RAG14 | `kb_12:0.8339` | True | 1.0 | 0.0 | 3330.6 |
| RAG15 | `[]` | True | 1.0 | 1.0 | 1.72 |
| RAG16 | `kb_09:0.479` | False | 0.0 | 1.0 | 3151.18 |

## 二、Agent 评测基线

| 指标 | 基线结果 |
|---|---:|
| 用例总数 | 16 |
| 工具选对率 | 100.0% |
| 参数准确率 | 98.4% |
| 任务完成率 | 93.8% |
| 平均端到端耗时 | 20426.17 ms |

| 用例 | 执行模式 | 任务类型 | 工具选对 | 参数准确率 | 任务完成 | 耗时(ms) | 失败原因/备注 |
|---|---|---|---:|---:|---:|---:|---|
| AG01 | `llm` | `sourcing` | True | 1.0 | True | 15942.89 | — |
| AG02 | `llm` | `sourcing` | True | 1.0 | True | 12745.95 | — |
| AG03 | `llm` | `tender` | True | 1.0 | True | 27577.24 | — |
| AG04 | `llm` | `sourcing_and_tender` | True | 1.0 | True | 28721.89 | — |
| AG05 | `llm` | `market` | True | 1.0 | True | 11323.38 | — |
| AG06 | `llm` | `bid_evaluate` | True | 1.0 | True | 14592.79 | — |
| AG07 | `llm` | `bid_evaluate` | True | 1.0 | True | 22651.99 | — |
| AG08 | `llm` | `sourcing` | True | 1.0 | True | 12090.35 | — |
| AG09 | `llm` | `sourcing` | True | 0.75 | True | 10653.67 | — |
| AG10 | `llm` | `tender` | True | 1.0 | True | 27244.39 | — |
| AG11 | `llm` | `bid_evaluate` | True | 1.0 | True | 19684.24 | — |
| AG12 | `llm` | `sourcing_and_tender` | True | 1.0 | True | 30949.9 | — |
| AG13 | `llm` | `sourcing` | True | 1.0 | False | 20452.87 | task_type=sourcing!=bid_evaluate; 缺少自检码BID_EVAL_INCOMPLETE; 预期自检未通过拦截 |
| AG14 | `llm` | `bid_evaluate` | True | 1.0 | True | 19722.44 | — |
| AG15 | `llm` | `tender` | True | 1.0 | True | 30221.78 | — |
| AG16 | `llm` | `tender` | True | 1.0 | True | 22243.03 | — |
