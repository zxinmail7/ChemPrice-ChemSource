# -*- coding: utf-8 -*-
"""FastAPI 入口：项目 B（化工采购寻源与智能标书生成 Agent）后端 API

拆分自原单体项目 main.py：只保留智能寻源 / 招标文件生成 / 智能评标相关端点，
新增 GET /api/market/{material}（封装项目 A 的行情，A 不可达时降级）。
"""
import contextvars
import hmac
import json
import os
import re

from dotenv import load_dotenv

# 先加载项目根目录的 .env，再导入读取环境变量的模块
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"))

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Optional

import time

from data_loader import load_all
import agent_engine
import agents
import llm_client
import session_store
import trace_log
import price_client
import tools
import usage_meter
from tools import BidItem

app = FastAPI(title="化工采购寻源与智能标书生成 Agent")
_ROOT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
_DIST_DIR = os.path.join(_ROOT_DIR, "frontend", "dist")
_LEGACY_DIR = os.path.join(_ROOT_DIR, "frontend_legacy")
FRONTEND_DIR = _DIST_DIR if os.path.isdir(_DIST_DIR) else (
    _LEGACY_DIR if os.path.isdir(_LEGACY_DIR) else os.path.join(_ROOT_DIR, "frontend")
)

DEFAULT_CORS_ORIGINS = (
    "http://127.0.0.1:8020",
    "http://localhost:8020",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
)


def _parse_cors_origins(default_origins=DEFAULT_CORS_ORIGINS):
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if not raw:
        return list(default_origins)
    parsed = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    return parsed or list(default_origins)


CORS_ORIGINS = _parse_cors_origins()

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=("*" not in CORS_ORIGINS),
    allow_methods=["*"],
    allow_headers=["*"],
)


class _TraceASGI:
    """纯 ASGI 留痕中间件（旁路，不碰响应体）

    没有用 @app.middleware("http") / BaseHTTPMiddleware：那种写法每个请求都要
    构造 Request 对象、额外包一层 task，压测里是可见开销。
    这里直接处理 ASGI message，只多一次函数调用。

    - /api/chat 由处理器内部记录（需要带路由档位），此处跳过，避免重复
    - record() 只入队，非阻塞
    """

    def __init__(self, app):
        self.inner = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.inner(scope, receive, send)
        path = scope.get("path", "")
        if path == "/api/chat" or not path.startswith("/api/"):
            return await self.inner(scope, receive, send)

        started = time.perf_counter()
        status = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.inner(scope, receive, send_wrapper)
        finally:
            try:
                trace_log.record(path, status=status["code"],
                                 duration_ms=(time.perf_counter() - started) * 1000)
            except Exception:
                pass


API_TOKEN = os.getenv("API_TOKEN", "").strip()
ADMIN_API_TOKEN = os.getenv("ADMIN_API_TOKEN", "").strip()
_ADMIN_PATH_PREFIXES = ("/api/admin/", "/api/cost/reset")


def _active_api_token():
    return API_TOKEN.strip() or os.getenv("API_TOKEN", "").strip()


def _active_admin_token():
    return ADMIN_API_TOKEN.strip() or os.getenv("ADMIN_API_TOKEN", "").strip()


def _extract_token_from_headers(headers_map) -> str:
    auth = (headers_map.get("authorization") or "").strip()
    token = (headers_map.get("x-api-token") or "").strip()
    return (auth[7:] if auth[:7].lower() == "bearer " else token).strip()


class _AuthASGI:
    """可选 API 鉴权：设置了 API_TOKEN 时，/api/* 请求（OPTIONS 预检除外）必须带 Bearer 或 X-API-Token；
    若设置了 ADMIN_API_TOKEN，则管理接口（如 /api/cost/reset）强制使用 ADMIN_API_TOKEN 校验。"""

    def __init__(self, app):
        self.inner = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if (
            scope.get("type") != "http"
            or scope.get("method", "").upper() == "OPTIONS"
            or not path.startswith("/api/")
        ):
            return await self.inner(scope, receive, send)
        is_admin_path = any(path.startswith(p) for p in _ADMIN_PATH_PREFIXES)
        admin_tok = _active_admin_token()
        expected = admin_tok if (is_admin_path and admin_tok) else _active_api_token()
        if not expected:
            return await self.inner(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization", b"").decode("latin-1", errors="ignore").strip()
        token = headers.get(b"x-api-token", b"").decode("latin-1", errors="ignore").strip()
        supplied = (auth[7:] if auth[:7].lower() == "bearer " else token).strip()
        if not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
            body = json.dumps({"detail": "unauthorized"}).encode()
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.inner(scope, receive, send)


if trace_log.TRACE_ENABLED:
    app.add_middleware(_TraceASGI)
app.add_middleware(_AuthASGI)

DATA = load_all()


# ---------- 请求体 ----------
class SourcingReq(BaseModel):
    material: str = Field(..., min_length=1, max_length=64)
    top_k: int = Field(10, ge=1, le=50)

class TenderReq(BaseModel):
    material: str = Field("甲醇", min_length=1, max_length=64)
    quantity: str = "100"
    unit: str = "吨"
    purchaser: str = "XX化工有限公司"
    budget: str = ""
    method: str = "公开招标"
    deadline: str = "20"

class BidReq(BaseModel):
    bids: List[BidItem] = Field(..., max_length=200)

class AgentRunReq(BaseModel):
    query: str = Field(..., max_length=2000, description="自然语言采购需求")
    params: Dict[str, Any] = Field(default_factory=dict, description="可选结构化覆盖参数")
    enable_reflection: bool = Field(True, description="是否启用 Reflection 自检与自动修正")
    run_id: Optional[str] = Field(None, description="可选：指定任务 run_id（配合 resume 实现断点续跑）")
    session_id: Optional[str] = Field(None, description="可选：会话标识")
    resume: bool = Field(False, description="可选：是否从上次已完成步骤断点续跑")

# ---------- 路由 ----------
@app.get("/")
def root():
    return {"service": "化工采购寻源与智能标书生成 Agent", "status": "ok",
            "data_count": {k: len(v) for k, v in DATA.items()}}


@app.get("/api/materials")
def list_materials():
    """原料列表：优先取项目 A（价格表在 A）；A 未配置或不可达时回退本地的招标 / 供应商数据"""
    mats = price_client.materials()
    if mats is None:
        local = set(DATA["tenders"]["material"].dropna().astype(str))
        for products in DATA["suppliers"]["main_products"].dropna().astype(str):
            local.update(p.strip() for p in re.split("[、,，;；/]", products) if p.strip())
        mats = sorted(local)
    return {"materials": mats}


@app.get("/api/market/{material}")
def market(material: str, days: int = Query(30, ge=5, le=365)):
    """行情（拆分后新增）：封装项目 A 的原料参数与价格预测。

    始终返回 HTTP 200 与固定 7 个键；项目 A 不可达时 available=false，error 说明原因。
    """
    return price_client.market(material, days)


@app.post("/api/sourcing")
def sourcing(req: SourcingReq):
    return {"suppliers": agents.search_suppliers(req.material, req.top_k)}


@app.post("/api/tender/generate")
def tender_generate(req: TenderReq):
    return agents.generate_tender_doc(req.model_dump())


@app.post("/api/bid/evaluate")
def bid_evaluate(req: BidReq):
    payload = [{k: v for k, v in b.model_dump().items() if v is not None}
               for b in req.bids]
    return agents.evaluate_bids(payload)


@app.get("/api/tenders")
def list_tenders(material: Optional[str] = None, limit: int = Query(50, ge=1, le=200)):
    df = DATA["tenders"]
    if material:
        df = df[df["material"] == material]
    records = json.loads(df.head(limit).to_json(orient="records", force_ascii=False))
    return {"tenders": records, "total": len(df)}


@app.get("/api/suppliers")
def list_suppliers(limit: int = Query(50, ge=1, le=200)):
    records = json.loads(DATA["suppliers"].head(limit).to_json(orient="records", force_ascii=False))
    return {"suppliers": agents.mask_supplier_records(records)}


@app.get("/api/trace/stats")
def trace_stats():
    """留痕运行态统计：队列长度 / 已落盘 / 丢弃 / 落盘失败。"""
    return trace_log.stats()


@app.get("/api/tools")
def list_tools():
    """机器可读的工具契约清单（入参 schema / 输出字段 / 错误码枚举）"""
    return tools.describe()


@app.post("/api/tools/{name}")
def call_tool(name: str, payload: dict = Body(default={})):
    """统一工具网关：入参校验、出参校验都在 tools 层做，返回值形状恒定。

    失败时 HTTP 状态码按错误码返回（400/404/503/500），body 仍保持四键结构。
    """
    result = tools.call(name, payload)
    if result["ok"]:
        return result
    return JSONResponse(status_code=tools.ERROR_SPEC[result["error"]["code"]]["status"],
                        content=result)


@app.get("/api/agent/status")
def agent_status():
    """二期 Agent 运行模式与外部依赖配置状态（不返回任何密钥）。"""
    return {
        "llm": llm_client.status(),
        "project_a_configured": price_client.configured(),
    }


@app.get("/api/cost")
def cost():
    """成本归因汇总：离线规则模式 Token=0；真实 LLM 调用按实测/估算 Token 与单价折算。"""
    return usage_meter.snapshot()


@app.post("/api/cost/reset")
def cost_reset():
    """清零成本累计（演示前清场用）。"""
    usage_meter.reset()
    return {"reset": True}


@app.get("/api/agent/runs")
def list_agent_runs(request: Request, session_id: Optional[str] = None, limit: int = 20):
    """列出最近的长任务执行与断点状态摘要（非管理员必须传 session_id，禁止无条件拉取他人任务）。"""
    clean_sid = (session_id or "").strip()
    if clean_sid:
        return {"runs": session_store.list_runs(session_id=clean_sid, limit=limit)}

    admin_tok = _active_admin_token()
    supplied = _extract_token_from_headers({k.lower(): v for k, v in request.headers.items()})
    is_admin = bool(admin_tok and supplied and hmac.compare_digest(supplied.encode("utf-8"), admin_tok.encode("utf-8")))
    if is_admin:
        return {"runs": session_store.list_runs(session_id=None, limit=limit)}

    if _active_api_token() or admin_tok:
        raise HTTPException(
            status_code=400,
            detail={"code": "SESSION_ID_REQUIRED", "message": "非管理员查询必须传入 session_id"},
        )
    return {"runs": []}


@app.get("/api/agent/runs/{run_id}")
def get_agent_run(run_id: str):
    """查询单次长任务的步骤落盘与断点恢复状态。"""
    rec = session_store.get_run(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "run_id": run_id})
    return rec


@app.post("/api/agent/run")
def agent_run(req: AgentRunReq):
    """二期 Agent 同步编排入口（Plan-and-Solve + Reflection），返回固定 8 键结构。"""
    return agent_engine.run(
        req.query,
        params=req.params,
        enable_reflection=req.enable_reflection,
        run_id=req.run_id,
        session_id=req.session_id,
        resume=req.resume,
    )


def _context_stream(gen_factory):
    """为同步 SSE 生成器绑定独立 ContextVar 上下文，确保跨 yield 线程池切换不串账。"""
    ctx = contextvars.copy_context()
    it = ctx.run(gen_factory)
    try:
        while True:
            try:
                chunk = ctx.run(next, it)
            except StopIteration:
                break
            yield chunk
    finally:
        ctx.run(it.close)


@app.post("/api/agent/stream")
def agent_stream(req: AgentRunReq):
    """二期 Agent 流式推送入口（SSE），实时输出 plan / step_start / step_end / reflection / final。"""
    def event_gen():
        try:
            for evt, data in agent_engine.stream_run(
                req.query,
                params=req.params,
                enable_reflection=req.enable_reflection,
                run_id=req.run_id,
                session_id=req.session_id,
                resume=req.resume,
            ):
                yield f"event: {evt}\ndata: {json.dumps(data, ensure_ascii=False, allow_nan=False)}\n\n"
        except Exception as exc:  # noqa: BLE001
            err_body = {
                "ok": False,
                "code": "INTERNAL",
                "message": f"{type(exc).__name__}: {exc}",
            }
            yield f"event: error\ndata: {json.dumps(err_body, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _context_stream(event_gen),
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8020")))
