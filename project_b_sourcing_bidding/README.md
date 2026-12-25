# 项目 B · 化工采购寻源与智能标书生成 Agent

> 由原单体项目 ChemProcure 拆分而来，只包含三项能力：**智能寻源**、**招标文件生成**、**智能评标**。
> 智能问答与价格预测在项目 A（`project_a_price_qa`）。项目 B 通过 HTTP 调用项目 A 获取行情；
> **项目 A 未启动时，项目 B 的三项功能照常可用**，只是没有行情参考。

## 一、目录结构

```
project_b_sourcing_bidding/
├── backend/            FastAPI 后端
│   ├── main.py         入口；启动时自动加载根目录 .env
│   ├── agents.py       智能寻源、招标文件生成（含行情参考）、智能评标
│   ├── tools.py        工具契约（search_suppliers、generate_tender_doc、evaluate_bids）
│   ├── price_client.py 调用项目 A 的行情客户端（超时 3 秒，失败降级）
│   ├── data_loader.py  只读 tenders / suppliers 两张表
│   ├── trace_log.py
│   └── requirements.txt
├── data/cleaned/       tenders.csv、suppliers.csv
├── data/golden.json    19 条接口评测用例
├── frontend/           单页前端（智能寻源、招标文件生成、智能评标、数据检索四页）
├── scripts/            smoke_test / run_all / eval / check_contract
├── tests/              test_price_client.py
├── .env.example        环境变量模板（复制为 .env）
├── start.py / start.bat 一键启动
└── requirements-dev.txt
```

## 二、环境要求

- Python 3.9 及以上（已在 3.12 上验证）
- 依赖版本已锁定在 `backend/requirements.txt`；本项目不使用大模型，不需要 numpy / jieba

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
| `API_TOKEN` | 空 | 设置后本项目 `/api/*` 需带 `X-API-Token` |
| `PROJECT_A_URL` | `http://127.0.0.1:8010` | **项目 A 的接口地址**；留空则不联行情 |
| `PROJECT_A_API_TOKEN` | 空 | 项目 A 设置了 `API_TOKEN` 时，这里填同一个值 |
| `PROJECT_A_TIMEOUT` | 3 | 调用项目 A 的超时（秒） |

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
| GET / POST | `/api/tools`、`/api/tools/{name}` | 工具契约清单与统一调用 |
| GET | `/api/trace/stats` | 留痕统计 |

字段说明见 [docs/接口契约.md](docs/接口契约.md)、[docs/工具契约.md](docs/工具契约.md) 与 [docs/二期Agent契约.md](docs/二期Agent契约.md)（原旧版 Vue 前端已归档至仓库根目录 `_archive/frontend_legacy_vue/`；`docs/screenshots/07-components.png` 等早期截图需人工确认是否替换为新版 React 界面截图）。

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

- 删除了智能问答、价格预测、成本归因相关端点和工具；不依赖大模型。
- `data_loader.py` 只加载 2 张表；`tools.py` 只保留 3 个工具；评测集只保留 19 条相关用例。
- 新增 `price_client.py` 与 `GET /api/market/{material}`。
- `GET /api/materials` 改为优先取项目 A，失败时回退本地数据（响应结构不变）。
- `POST /api/tender/generate` 响应仍是 3 个键；项目 A 可达时公告正文多一段行情参考，预算为空时按预测价估算参考预算。
- 新增 `.env` 支持（`python-dotenv`），依赖版本已锁定。
