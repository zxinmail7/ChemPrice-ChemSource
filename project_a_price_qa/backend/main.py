# -*- coding: utf-8 -*-
"""FastAPI 入口：项目 A（化工原料智能问价与行情分析 Agent）后端 API

拆分自原单体项目 main.py：只保留智能问答与价格预测相关端点，
并新增 GET /api/materials/{material}（原料参数，供项目 B 调用）。
"""
import contextvars
import hmac
import json
import os

from dotenv import load_dotenv

# 先加载项目根目录的 .env，再导入读取环境变量的模块
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"))

from fastapi import Body, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import List, Optional

import time

from data_loader import load_all
import agents
import agent_runtime
import router
import session_store
import trace_log
import usage_meter
import tools
import observability

app = FastAPI(title="化工原料智能问价与行情分析 Agent")
_FRONTEND_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend")
_FRONTEND_DIST = os.path.join(_FRONTEND_ROOT, "dist")
FRONTEND_DIR = _FRONTEND_DIST if os.path.isdir(_FRONTEND_DIST) else _FRONTEND_ROOT

DEFAULT_CORS_ORIGINS = (
    "http://127.0.0.1:8010",
    "http://localhost:8010",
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
_ADMIN_PATH_PREFIXES = ("/api/admin/", "/api/cost/reset", "/api/observability/traces")


def _active_api_token():
    return API_TOKEN.strip() or os.getenv("API_TOKEN", "").strip()


def _active_admin_token():
    return ADMIN_API_TOKEN.strip() or os.getenv("ADMIN_API_TOKEN", "").strip()


class _AuthASGI:
    """可选 API 鉴权：设置了 API_TOKEN 时，/api/* 请求（OPTIONS 预检除外）必须带 Bearer 或 X-API-Token。
    若额外设置了 ADMIN_API_TOKEN，则管理与隐私追踪接口强制使用 ADMIN_API_TOKEN 校验。"""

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
class ChatReq(BaseModel):
    question: str = Field(..., max_length=2000)
    history: Optional[List[str]] = None
    session_id: Optional[str] = None

class PriceReq(BaseModel):
    material: str = Field("甲醇", min_length=1, max_length=64)
    days: int = Field(30, ge=5, le=365)


def _resolve_history(req):
    if req.session_id:
        stored = [m["text"] for m in session_store.get_history(req.session_id)]
        if stored:
            return stored
    return list(req.history or [])


def _resolve_history_turns(req):
    if req.session_id:
        stored = session_store.get_history(req.session_id)
        if stored:
            return [
                {"role": "assistant" if m.get("role") == "bot" else "user",
                 "text": m.get("text") or ""}
                for m in stored
            ]
    return [{"role": "user", "text": str(h)} for h in (req.history or [])]


# ---------- 路由 ----------
@app.get("/")
def root():
    return {"service": "化工原料智能问价与行情分析 Agent", "status": "ok",
            "data_count": {k: len(v) for k, v in DATA.items()}}


@app.get("/api/materials")
def list_materials():
    """原料列表（去重）"""
    mats = sorted(DATA["prices"]["material"].unique().tolist())
    return {"materials": mats}


@app.post("/api/admin/prices/reload")
def admin_reload_prices():
    """热刷新行情数据缓存（受 API_TOKEN 鉴权保护，免重启生效）。"""
    try:
        summary = agents.refresh_price_cache()
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, **summary}


@app.get("/api/materials/{material}")
def material_profile(material: str):
    """原料参数（拆分后新增，供项目 B 调用）：规格 / 价格单位 / 市场 / 来源 / 最新价"""
    profile = agents.material_profile(material)
    if profile is None:
        raise HTTPException(status_code=404,
                            detail={"code": "NOT_FOUND", "message": "unknown material",
                                    "material": material})
    return profile


@app.post("/api/chat")
def chat(req: ChatReq):
    """返回结构与改造前完全一致：{answer, sources, mode}。

    路由判定与成本计量只写入留痕，不进入响应体，也不改变实际使用的模型。
    """
    history = _resolve_history(req)

    started = time.perf_counter()
    decision = router.route(req.question, history=history)
    usage_meter.begin("POST /api/chat")
    observability.start_trace("POST /api/chat", input_data={"question": req.question}, session_id=req.session_id)
    try:
        result = agents.answer_question(req.question, history=history)
    finally:
        cost = usage_meter.end(tier=decision["tier"])
        observability.end_trace(
            output_data={"answer": result.get("answer") if "result" in locals() else None,
                         "mode": result.get("mode") if "result" in locals() else None},
            metadata={"tier": decision["tier"]},
        )
    if req.session_id:
        session_store.append(req.session_id, "user", req.question)
        session_store.append(req.session_id, "bot", result.get("answer") or "")
    try:
        trace_log.record(
            "/api/chat", status=200,
            duration_ms=(time.perf_counter() - started) * 1000,
            tier=decision["tier"], reason=decision["reason"],
            question=req.question,
            extra={"mode": result.get("mode"),
                   "model": decision["model"],
                   "model_switched": decision["switched"],
                   "n_sources": len(result.get("sources") or []),
                   "llm_calls": cost["calls"],
                   "tokens_in": cost["tokens_in"],
                   "tokens_out": cost["tokens_out"],
                   "cost_cny": cost["cost_cny"],
                   "cost_estimated": cost["estimated"],
                   "llm_errors": ",".join(sorted(cost["errors"])) or None},
        )
    except Exception:
        pass
    return result


@app.post("/api/price/predict")
def price_predict(req: PriceReq):
    return agents.predict_price(req.material, req.days)


# ---------- 以下为 v1.2 新增端点（响应结构与原项目一致）----------
@app.get("/api/cost")
def cost():
    """成本归因汇总：token 实测、金额按配置单价折算、失败按分类计数"""
    return usage_meter.snapshot()


@app.get("/api/trace/stats")
def trace_stats():
    """留痕运行态统计：队列长度 / 已落盘 / 丢弃 / 落盘失败。"""
    return trace_log.stats()


@app.get("/api/observability/status")
def observability_status():
    """可观测性运行态状态（本地落盘 + 可选 Langfuse，不影响主流程）。"""
    return observability.status()


@app.get("/api/observability/traces")
def observability_traces(limit: int = 10):
    """查看最近 N 条本地全链路追踪记录（logs/traces.jsonl）。"""
    safe_limit = max(1, min(100, int(limit or 10)))
    return {
        "file": observability.local_trace_path(),
        "traces": observability.read_local_traces(limit=safe_limit),
    }


@app.post("/api/cost/reset")
def cost_reset():
    """清零累计（演示前清场用）"""
    usage_meter.reset()
    return {"reset": True}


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


@app.post("/api/agent/run")
def agent_run(req: ChatReq):
    """Agent 运行时编排端点：Tool Calling + ReAct。"""
    history_turns = _resolve_history_turns(req)
    usage_meter.begin("POST /api/agent/run")
    observability.start_trace("POST /api/agent/run", input_data={"question": req.question}, session_id=req.session_id)
    result = None
    try:
        result = agent_runtime.orchestrator.run(req.question, history=history_turns)
    finally:
        usage_meter.end(tier="agent")
        observability.end_trace(
            output_data={"answer": (result or {}).get("answer"), "mode": (result or {}).get("mode")},
            metadata={"plan_reason": (result or {}).get("plan_reason")},
        )
    if req.session_id:
        session_store.append(req.session_id, "user", req.question)
        session_store.append(req.session_id, "bot", result.get("answer") or "")
    return result


def _build_turn_usage(cost_rec):
    tin = int((cost_rec or {}).get("tokens_in") or 0)
    tout = int((cost_rec or {}).get("tokens_out") or 0)
    return {
        "tokens_in": tin,
        "tokens_out": tout,
        "total_tokens": tin + tout,
        "calls": int((cost_rec or {}).get("calls") or 0),
        "cost_cny": float((cost_rec or {}).get("cost_cny") or 0.0),
        "priced": usage_meter.priced(),
    }


def _context_stream(gen_factory):
    """为同步流式生成器绑定独立 ContextVar 上下文，确保跨 yield 线程池切换不丢不串账。"""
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
def agent_stream(req: ChatReq):
    """Agent 运行时流式端点（NDJSON）：实时输出 thought / tool_call / tool_result / answer。"""
    history_turns = _resolve_history_turns(req)

    def gen():
        final_event = None
        usage_ended = False
        usage_meter.begin("POST /api/agent/stream")
        observability.start_trace("POST /api/agent/stream", input_data={"question": req.question}, session_id=req.session_id)
        try:
            for event in agent_runtime.orchestrator.stream_run(req.question, history=history_turns):
                if event.get("type") == "answer":
                    cost_rec = usage_meter.end(tier="agent")
                    usage_ended = True
                    event = dict(event)
                    event["turn_usage"] = _build_turn_usage(cost_rec)
                    final_event = event
                yield json.dumps(event, ensure_ascii=False) + "\n"
        finally:
            if not usage_ended:
                usage_meter.end(tier="agent")
            observability.end_trace(
                output_data={"answer": (final_event or {}).get("answer"),
                             "mode": (final_event or {}).get("mode"),
                             "needs_clarification": (final_event or {}).get("needs_clarification")},
                metadata={"plan_reason": (final_event or {}).get("plan_reason")},
            )
        if req.session_id:
            session_store.append(req.session_id, "user", req.question)
            session_store.append(req.session_id, "bot", (final_event or {}).get("answer") or "")

    return StreamingResponse(_context_stream(gen), media_type="application/x-ndjson")


@app.post("/api/agent/sse")
def agent_sse(req: ChatReq):
    """Agent 运行时标准 SSE 流式端点（text/event-stream），与 /api/agent/stream 同源、互不干扰。"""
    history_turns = _resolve_history_turns(req)

    def event_gen():
        final_event = None
        usage_ended = False
        usage_meter.begin("POST /api/agent/sse")
        observability.start_trace("POST /api/agent/sse", input_data={"question": req.question}, session_id=req.session_id)
        try:
            for event in agent_runtime.orchestrator.stream_run(req.question, history=history_turns):
                evt_type = event.get("type") or "message"
                if evt_type == "answer":
                    cost_rec = usage_meter.end(tier="agent")
                    usage_ended = True
                    event = dict(event)
                    event["turn_usage"] = _build_turn_usage(cost_rec)
                    final_event = event
                yield f"event: {evt_type}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            if not usage_ended:
                usage_meter.end(tier="agent")
            observability.end_trace(
                output_data={"answer": (final_event or {}).get("answer"),
                             "mode": (final_event or {}).get("mode"),
                             "needs_clarification": (final_event or {}).get("needs_clarification")},
                metadata={"plan_reason": (final_event or {}).get("plan_reason")},
            )
        if req.session_id:
            session_store.append(req.session_id, "user", req.question)
            session_store.append(req.session_id, "bot", (final_event or {}).get("answer") or "")

    return StreamingResponse(
        _context_stream(event_gen),
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/chat/stream")
def chat_stream(req: ChatReq):
    """流式问答（NDJSON）：token 事件 + 最终 answer 事件（附带当次 turn_usage）。"""
    history = _resolve_history(req)

    def gen():
        final_answer = None
        usage_ended = False
        usage_meter.begin("POST /api/chat/stream")
        observability.start_trace("POST /api/chat/stream", input_data={"question": req.question}, session_id=req.session_id)
        try:
            for event in agents.stream_answer(req.question, history=history):
                if event.get("type") == "answer":
                    cost_rec = usage_meter.end(tier="chat_stream")
                    usage_ended = True
                    event = dict(event)
                    event["turn_usage"] = _build_turn_usage(cost_rec)
                    final_answer = event.get("answer") or ""
                yield json.dumps(event, ensure_ascii=False) + "\n"
        finally:
            if not usage_ended:
                usage_meter.end(tier="chat_stream")
            observability.end_trace(output_data={"answer": final_answer})
        if req.session_id:
            session_store.append(req.session_id, "user", req.question)
            session_store.append(req.session_id, "bot", final_answer or "")

    return StreamingResponse(_context_stream(gen), media_type="application/x-ndjson")


app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8010")))
