# ChemPrice & ChemSource

> 面向化工原料采购全链路的**双服务协作 AI Agent 系统**——由两个完全独立、零跨目录代码耦合的微服务构成，支持离线确定性规则与云端 LLM 双轨运行、Docker Compose + Nginx 一键部署与全链路本地免注册追踪。

| 子项目 | 英文品牌名 | 核心职责 | 默认端口 | 前端主色调 |
| :--- | :--- | :--- | :---: | :---: |
| [`project_a_price_qa/`](project_a_price_qa/) | **ChemPrice** | 化工原料智能问价、趋势预测、多原料预算测算与采购法规混合检索 RAG | `8010` | 深钴蓝（行情分析） |
| [`project_b_sourcing_bidding/`](project_b_sourcing_bidding/) | **ChemSource** | 多条件供应商寻源、智能招标文件起草、合规自检（Reflection）与确定性综合评标 | `8020` | 工业青绿（寻源合规） |
| [`deploy/`](deploy/) | **Docker + Nginx** | 三容器生产编排、流式防缓冲反向代理、日志轮转、会话持久化与可选 PostgreSQL (`pgvector`) | `8081` / `8082` | — |

---

## 系统架构

```mermaid
flowchart LR
    Browser["浏览器前端 (React + Vite)"] --> Nginx["Nginx 反向代理 (:8081 / :8082)<br/>关闭缓冲支持 NDJSON / SSE 流式"]
    Nginx --> A["ChemPrice (project_a_price_qa :8010)<br/>ReAct + Tool Calling + RRF 混合 RAG + ReviewAgent"]
    Nginx --> B["ChemSource (project_b_sourcing_bidding :8020)<br/>Plan-and-Solve + Reflection + SQLite 断点续跑"]
    B -->|"单向 HTTP + 30s 熔断降级"| A
    A --> DataA[("prices / policies / qa + sessions.db")]
    B --> DataB[("suppliers / tenders + b_sessions.db")]
```

---

## 核心工程亮点（全部有自动化测试与实测支撑）

- **严格单向微服务解耦与熔断降级**：仅 `ChemSource → ChemPrice` 单向 HTTP 通信。实测终止 `ChemPrice` 进程后，`ChemSource` 仍返回 HTTP 200 并自动回退至本地历史标案成交均价；第 2 次请求命中 30 秒熔断冷静期，响应耗时由 `2274 ms` 降至 `229 ms`。
- **双轨兜底与数值防幻觉**：
  - `ChemPrice` 采用词级 TF-IDF + 字符 Bigram/Skipgram **RRF 混合检索**与元数据过滤，配合 `ReviewAgent` 核对回答中的价格/百分比忠实度，杜绝大模型编造报价；
  - `ChemSource` 采用 `Plan-and-Solve + Reflection`，自动补全危化品 MSDS/运输资质、验收条款与《招标投标法》20 日截止期合规检查，评标打分全部由确定性公式计算。
- **长任务断点续跑与成本归因**：`ChemSource` 内置 SQLite `task_runs` / `task_steps` 持久化，单步失败后可携 `run_id + resume=true` 跳过已完成步骤；双端支持离线规则模式（Token=0）与云端 API 实测 Token 成本归因。
- **架构扩展对照**：提供 `ChemPrice` 最小 **MCP Server**（`backend/mcp_server.py`）、`ChemSource` 最小 **LangGraph** 状态图对照编排（`backend/langgraph_workflow.py`）以及双端 **PostgreSQL + 窗口函数实战 SQL** 迁移脚本。
- **工程质量与测试门禁**：双端共计 **112 项自动化单元测试全绿**（`ChemPrice` 49 + `ChemSource` 63），配齐工具契约校验、跨项目协议漂移检查（`scripts/check_shared_drift.py`）、GitHub Actions CI 全绿门禁与一键干净打包脚本（`scripts/package_clean.py`）。

---

## 界面预览（浅色 / 暗黑双主题工作台）

| ChemPrice · 浅色模式（行情走势与单点预测） | ChemPrice · 暗黑模式（钴蓝双主题自适应） |
| :---: | :---: |
| ![ChemPrice Light](project_a_price_qa/docs/screenshots/react-a-price-demo.png) | ![ChemPrice Dark](project_a_price_qa/docs/screenshots/react-a-price-dark.png) |

| ChemSource · 浅色调试视角（供应商比选 + Plan-and-Solve） | ChemSource · 暗黑模式（结构化标书预览与 Reflection 自检） |
| :---: | :---: |
| ![ChemSource Light](project_b_sourcing_bidding/docs/screenshots/react-b-debug-composite.png) | ![ChemSource Dark](project_b_sourcing_bidding/docs/screenshots/react-b-tender-dark.png) |

---

## 快速启动

### 方式一：本地独立启动（零外部依赖，免注册）

```bash
# 1. 启动 ChemPrice (8010)
cd project_a_price_qa
python -m venv .venv && .venv/Scripts/pip install -r backend/requirements.txt
cp .env.example .env
.venv/Scripts/python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8010

# 2. 启动 ChemSource (8020)
cd project_b_sourcing_bidding
python -m venv .venv && .venv/Scripts/pip install -r backend/requirements.txt
cp .env.example .env
.venv/Scripts/python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8020
```

### 方式二：Docker Compose + Nginx 一键部署

```bash
cd deploy
cp .env.prod.example .env.prod   # 填写 API_TOKEN 与 CORS_ORIGINS
mkdir -p certs
docker compose --env-file .env.prod up -d --build
```

详细部署、每日行情热刷新与可选 PostgreSQL 启用见 [deploy/上线部署手册.md](deploy/上线部署手册.md)。
