# 项目 A · 化工原料智能问价与行情分析 Agent

> 由原单体项目 ChemProcure 拆分而来，只包含两项能力：**智能问答**、**价格预测**。
> 寻源 / 招标文件生成 / 评标在项目 B（`project_b_sourcing_bidding`），本项目不依赖项目 B。

## 一、目录结构

```
project_a_price_qa/
├── backend/            FastAPI 后端
│   ├── main.py         入口；启动时自动加载根目录 .env
│   ├── agents.py       智能问答、价格预测、原料参数
│   ├── tools.py        工具契约（ask_question、predict_price）
│   ├── rag.py / llm.py / router.py / agent_runtime.py
│   ├── session_store.py / usage_meter.py / trace_log.py
│   ├── data_loader.py  只读 prices / qa / policies 三张表
│   └── requirements.txt
├── data/cleaned/       prices.csv、qa.csv、policies.csv
├── data/golden.json    18 条接口评测用例
├── frontend/           React + Vite 三栏工作台（浅色/暗黑双主题、行情趋势图、RAG 引用、成本追踪）
├── scripts/            smoke_test / run_all / eval / check_contract / cost_report / update_prices
├── tests/              49 项自动化单测（conftest 自动隔离离线模式与临时目录）
├── .env.example        环境变量模板（复制为 .env）
├── start.py / start.bat 一键启动
└── requirements-dev.txt
```

## 二、环境要求

- Python 3.9 及以上（已在 3.12 上验证）
- 依赖版本已锁定在 `backend/requirements.txt`

## 三、安装与启动

```powershell
cd project_a_price_qa
python -m venv .venv
.\.venv\Scripts\pip install -r backend\requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env

# 方式一：一键启动（会自动打开浏览器）
.\.venv\Scripts\python start.py

# 方式二：手动启动
cd backend
..\.venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8010
```

- 前端页面：http://127.0.0.1:8010/app/
- 自动接口文档：http://127.0.0.1:8010/docs

## 四、对外接口

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/` | 健康检查 |
| GET | `/api/materials` | 原料列表（54 种） |
| GET | `/api/materials/{material}` | 原料参数：规格 / 单位 / 市场 / 最新价（供项目 B 调用） |
| POST | `/api/chat` | 智能问答 |
| POST | `/api/chat/stream` | 流式问答（NDJSON） |
| POST | `/api/agent/run` | Agent 编排问答（ReAct + Tool Calling + 数值自检） |
| POST | `/api/agent/stream` | 流式 Agent 编排（NDJSON，含单次 `turn_usage`） |
| POST | `/api/agent/sse` | 标准 SSE 流式 Agent 编排 |
| POST | `/api/price/predict` | 价格预测（支持可选 `spec` 规格过滤） |
| POST | `/api/admin/prices/reload` | 零停机热刷新行情缓存（受 `ADMIN_API_TOKEN` 保护） |
| POST | `/api/tools/predict_price` | 价格预测（工具网关，返回结构固定，供项目 B 调用） |
| GET / POST | `/api/tools`、`/api/tools/{name}` | 工具契约清单与统一调用 |
| GET / POST | `/api/cost`、`/api/cost/reset` | 成本归因（reset 受 `ADMIN_API_TOKEN` 保护） |
| GET | `/api/trace/stats` | 留痕统计 |

字段说明见 [docs/接口契约.md](docs/接口契约.md) 与 [docs/工具契约.md](docs/工具契约.md)（历史过程评测稿已归档至 `docs/eval_history/`；最新浅色/暗黑双主题 React 界面截图见 `docs/screenshots/react-a-price-demo.png` 与 `docs/screenshots/react-a-price-dark.png`）。

## 五、测试

```powershell
# 1. 离线冒烟：语法、数据量、RAG 闸门
.\.venv\Scripts\python scripts\smoke_test.py

# 2. 一键全量验收：自动拉起服务并执行 冒烟 + pytest + eval + 契约检查
.\.venv\Scripts\python scripts\run_all.py

# 3. 启动服务后手测接口
curl http://127.0.0.1:8010/
curl http://127.0.0.1:8010/api/materials
curl "http://127.0.0.1:8010/api/materials/甲醇"
curl -X POST http://127.0.0.1:8010/api/chat -H "Content-Type: application/json" -d '{\"question\":\"甲醇目前什么价格？\"}'
curl -X POST http://127.0.0.1:8010/api/tools/predict_price -H "Content-Type: application/json" -d '{\"material\":\"甲醇\",\"days\":30}'
```

## 六、环境变量（`.env`）

| 变量 | 默认 | 说明 |
|---|---|---|
| `PORT` | 8010 | 服务端口 |
| `API_TOKEN` | 空 | 设置后 `/api/*` 需带 `X-API-Token` 或 `Bearer` |
| `ADMIN_API_TOKEN` | 空 | 保护 `/api/admin/*`、`/api/cost/reset`、`/api/observability/traces` |
| `CORS_ORIGINS` | 本机白名单 | 逗号分隔的允许跨域前端域名白名单（不再使用 `*`） |
| `LLM_MODE` | rule | rule = 检索兜底；api = 调用模型 |
| `LLM_PROVIDER` | deepseek | deepseek / openai / 其他 OpenAI 兼容服务 |
| `LLM_BASE_URL` `LLM_API_KEY` `LLM_MODEL` | 空 | 模型服务配置 |
| `RAG_MIN_SCORE` `RAG_MIN_OVERLAP` | 0.30 / 0.35 | RAG 相关性闸门，0 关闭 |

## 七、与原项目的差异

- 删除了寻源、招标文件生成、评标三个能力及其端点；在对话框里问这类问题会提示"该能力在项目 B"。
- `data_loader.py` 只加载 3 张表；`tools.py` 只保留 2 个工具；评测集只保留 18 条相关用例。
- 新增 `GET /api/materials/{material}`。
- 新增 `.env` 支持（`python-dotenv`），依赖版本已锁定。
- 其余端点的请求与响应字段与原项目完全一致。
