# 项目 B AutoDL / Linux 服务器独立部署流程

> 项目 B（化工采购寻源与智能标书生成 Agent）支持**完全独立部署**（无需与项目 A 共享代码）。需要实时行情时仅通过 `PROJECT_A_URL` 做单向 HTTP 调用；项目 A 未启动时，项目 B 自动降级到本地 `tenders.csv` 历史成交参考。

---

## 一、环境准备

- 推荐配置：Linux（Ubuntu 22.04+），2 核 4G 内存即可独立运行；若需本地部署 7B+ 开源大模型（如 vLLM + Qwen2.5-7B），建议使用 24GB 显存 GPU 实例（如 AutoDL RTX 4090）。
- 安装 Python 3.12 与 Node.js 20+（如使用 Docker 编排，可直接使用根目录 `deploy/docker-compose.yml`）。

## 二、独立部署步骤（非 Docker 方式）

```bash
cd project_b_sourcing_bidding
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

# 构建前端静态资源
cd frontend && npm ci && npm run build && cd ..

# 复制环境变量模板并按需填写（切勿把 .env 提交仓库）
cp .env.example .env
# 重点核对：PORT=8020、API_TOKEN、CORS_ORIGINS、MASK_SUPPLIER_CONTACT=true、PROJECT_A_URL

# 启动服务
uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8020 --proxy-headers
```

## 三、可选：AutoDL 本地 GPU 模型接入

若在 AutoDL 上通过 vLLM 启动 OpenAI 兼容服务（例如端口 `8001`）：
1. 在 `.env` 中配置：
   ```ini
   LLM_BASE_URL=http://127.0.0.1:8001/v1
   LLM_API_KEY=local-vllm
   LLM_MODEL=qwen2.5-7b
   ```
2. 启动后调用 `GET http://127.0.0.1:8020/api/agent/status` 确认 `llm.configured=true`。

## 四、部署后验收

```bash
curl http://127.0.0.1:8020/
curl http://127.0.0.1:8020/api/agent/status
python scripts/smoke_test.py
```

*(注：当前文档为 Linux/AutoDL 部署操作手册，实际云端真机部署与验证需在服务器环境就绪后由操作者亲手执行。)*
