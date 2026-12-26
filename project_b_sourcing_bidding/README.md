# 项目 B · 化工采购寻源与智能标书生成 Agent

> 由原单体项目 ChemProcure 拆分而来，只包含三项能力：**智能寻源**、**招标文件生成**、**智能评标**。
> 智能问答与价格预测在项目 A（`project_a_price_qa`）。项目 B 通过 HTTP 调用项目 A 获取行情；
> **项目 A 未启动时，项目 B 的三项功能照常可用**，只是没有行情参考。

## 一、目录结构

```
project_b_sourcing_bidding/
├── backend/            FastAPI 后端
│   ├── main.py         入口；启动时自动加载根目录 .env，支持 API_TOKEN / ADMIN_API_TOKEN 与 CORS 白名单
│   ├── agents.py       智能寻源（联系方式脱敏）、招标文件生成（含行情参考）、智能评标（资格初审否决）
│   ├── agent_planner.py / planner_extractors.py  Plan-and-Solve 规划与化工参数抽取
│   ├── agent_engine.py / engine_handlers.py      流式编排引擎（SSE）与 SQLite 断点续跑
│   ├── agent_reflector.py                        双层 Reflection 合规自检（危化/易制毒/资格否决）
│   ├── rag_kb.py       生产级化工合规知识库检索（rag_sample_kb.json）
│   ├── session_store.py / usage_meter.py / observability.py / trace_log.py
│   ├── tools.py        工具契约（search_suppliers、generate_tender_doc、evaluate_bids）
│   ├── price_client.py 调用项目 A 的行情客户端（超时/5xx 熔断降级）
│   ├── llm_client.py   OpenAI 兼容大模型双轨适配层（未配 Key 自动离线规则兜底）
│   ├── data_loader.py  只读 tenders / suppliers 两张表
│   └── requirements.txt
├── data/cleaned/       tenders.csv、suppliers.csv（已清洗规范）
├── data/rag_sample_kb.json  生产知识库（化工合规与招投标标准切片）
├── data/golden.json    19 条接口评测用例
├── frontend/           React + Vite 三栏工作台（浅色/暗黑双主题、供应商比选、标书预览、联调与断点）
├── scripts/            smoke_test / run_all / eval / eval_rag_agent / check_contract / cost_report
├── tests/              62 项自动化单测（conftest 自动隔离离线模式与临时目录）
├── .env.example        环境变量模板（复制为 .env）
├── start.py / start.bat 一键启动
└── requirements-dev.txt
```

## 二、环境要求

- Python 3.9 及以上（已在 3.12 上验证）
- 依赖版本已锁定在 `backend/requirements.txt`；支持**双轨运行**：未配置 `LLM_API_KEY` 时零依赖离线规则引擎立即可用，配置 OpenAI 兼容 API Key 后自动开启 LLM 增强规划与语义复核

## 三、安装与启动

```powershell
cd project_b_sourcing_bidding
python -m venv .venv
.\.venv\Scripts\pip install -r backend\requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env

# 方式一：一键启动（会自动打开浏览器）
.\.venv\Scripts\python start.py

# 方式二：手动启动
cd backend
..\.venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8020
```

- 前端页面：http://127.0.0.1:8020/app/
- 自动接口文档：http://127.0.0.1:8020/docs

## 四、环境变量（`.env`）

| 变量 | 默认 | 说明 |
|---|---|---|
| `PORT` | 8020 | 服务端口 |
| `API_TOKEN` | 空 | 设置后本项目 `/api/*` 需带 `X-API-Token` 或 `Bearer` |
| `ADMIN_API_TOKEN` | 空 | 保护 `/api/cost/reset`、`/api/admin/*` 与全库 `/api/agent/runs` |
| `CORS_ORIGINS` | 本机白名单 | 逗号分隔的允许跨域前端域名白名单（不再使用 `*`） |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | 空 | 可选：配置 OpenAI 兼容大模型开启双轨增强，留空自动走离线规则模式 |
| `PROJECT_A_URL` | `http://127.0.0.1:8010` | **项目 A 的接口地址**；留空则不联行情 |
| `PROJECT_A_API_TOKEN` | 空 | 项目 A 设置了 `API_TOKEN` 时，这里填同一个值 |
| `PROJECT_A_TIMEOUT` | 3 | 调用项目 A 的超时（秒） |
| `MASK_SUPPLIER_CONTACT` | true | 默认开启供应商联系方式脱敏 |

## 五、对外接口

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/` | 健康检查 |
| GET | `/api/materials` | 原料列表（优先取项目 A，失败回退本地） |
| GET | `/api/market/{material}?days=30` | 行情（新增）：封装项目 A 的原料参数与价格预测，A 不可达时 `available=false` |
| POST | `/api/sourcing` | 智能寻源 |
| POST | `/api/tender/generate` | 招标公告生成（项目 A 可达时，正文追加"七、行情参考"） |
| POST | `/api/bid/evaluate` | 智能评标 |
| GET | `/api/tenders`、`/api/suppliers` | 数据检索 |
| GET | `/api/agent/status` | 二期 Agent 运行模式与项目 A 联调配置状态 |
| POST | `/api/agent/run` / `/api/agent/stream` | 二期 Plan-and-Solve + Reflection 同步 / SSE 流式编排（含断点续跑与单次 `turn_usage`） |
| GET | `/api/agent/runs` / `/api/agent/runs/{run_id}` | 会话级长任务断点状态查询（非管理员须传 `session_id`） |
| GET / POST | `/api/cost`、`/api/cost/reset` | 成本归因与 Token 计量（离线规则模式 Token=0） |
| GET / POST | `/api/tools`、`/api/tools/{name}` | 工具契约清单与统一调用 |
| GET | `/api/trace/stats` | 留痕统计 |

字段说明见 [docs/接口契约.md](docs/接口契约.md)、[docs/工具契约.md](docs/工具契约.md) 与 [docs/二期Agent契约.md](docs/二期Agent契约.md)（原旧版 Vue 前端已归档至仓库根目录 `_archive/frontend_legacy_vue/`；最新浅色/暗黑双主题 React 界面截图见 `docs/screenshots/react-b-debug-composite.png` 与 `docs/screenshots/react-b-tender-dark.png`）。

## 六、测试

```powershell
# 1. 离线冒烟：语法、数据量
.\.venv\Scripts\python scripts\smoke_test.py

# 2. 一键全量验收：自动拉起服务并执行 冒烟 + pytest + eval + 契约检查
.\.venv\Scripts\python scripts\run_all.py

# 3. 启动服务后手测（不需要项目 A）
curl http://127.0.0.1:8020/
curl -X POST http://127.0.0.1:8020/api/sourcing -H "Content-Type: application/json" -d '{\"material\":\"甲醇\",\"top_k\":10}'
curl -X POST http://127.0.0.1:8020/api/tender/generate -H "Content-Type: application/json" -d '{\"material\":\"甲醇\",\"quantity\":\"100\"}'

# 4. 启动项目 A 后验证联动
curl "http://127.0.0.1:8020/api/market/甲醇"     # 期望 "available": true
```

## 七、与原项目的差异

- 聚焦寻源、招标文件生成、综合评标三大核心采购链路，并升级为二期 Plan-and-Solve + Reflection 双轨智能体（含生产级 RAG 合规知识库检索、SQLite 断点续跑与成本归因）。
- `data_loader.py` 只加载 2 张清洗后业务表（`suppliers.csv`、`tenders.csv`）；`tools.py` 保留 3 个核心工具；评测集含 19 条一期接口用例 + 32 条二期 RAG/Agent 严格门禁用例。
- 新增 `price_client.py` 与 `GET /api/market/{material}`（跨服务超时/5xx 熔断并自动降级为本地历史标案均价）。
- `GET /api/materials` 改为优先取项目 A，失败时回退本地数据（响应结构不变）。
- `POST /api/tender/generate` 响应仍是 3 个键；项目 A 可达时公告正文多一段行情参考，预算为空时按预测价估算参考预算。
- 补齐生产安全治理：`API_TOKEN` / `ADMIN_API_TOKEN` 鉴权、CORS 白名单、联系方式默认脱敏、评标无资质否决与标书导出人工复核闸门。
