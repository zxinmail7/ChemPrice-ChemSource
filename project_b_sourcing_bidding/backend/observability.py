# -*- coding: utf-8 -*-
"""全链路可观测性模块：Langfuse 追踪 + 本地 JSONL 自动降级。

职责：
  1. 将每次 Agent 对话串成一条完整 Trace，记录：
     - 走了哪些节点（plan / solve:<tool> / rag_retrieve / reflection）
     - 工具入参/出参摘要、每步耗时（duration_ms）
     - 大模型完整 Prompt（messages）、模型回复与 Token 消耗（usage）
  2. 双轨兜底：
     - 配齐 LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY 且安装 langfuse SDK 时，同步上报远程；
     - 未配置 Key、未装 SDK 或远程上报异常时，静默降级写入本地 JSONL，绝不阻塞或弄崩业务。
"""
import contextvars
import importlib.util
import json
import os
import time
import uuid

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TRACE_DIR = os.path.join(BASE_DIR, "..", "data", "trace")

_CURRENT_TRACE = contextvars.ContextVar("chemprocure_current_trace", default=None)


def _config():
    enabled = os.getenv("LANGFUSE_ENABLED", "1").strip().lower() not in (
        "0", "false", "no", "off"
    )
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    host = os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com").strip() or "https://cloud.langfuse.com"
    log_dir = (
        os.getenv("OBSERVABILITY_DIR", "").strip()
        or os.getenv("TRACE_DIR", "").strip()
        or DEFAULT_TRACE_DIR
    )
    max_bytes = int(float(os.getenv("TRACE_MAX_MB", "20") or 20) * 1024 * 1024)
    return {
        "enabled": enabled,
        "public_key": public_key,
        "secret_key": secret_key,
        "host": host,
        "log_dir": log_dir,
        "max_bytes": max_bytes,
    }


def _create_langfuse_client(cfg):
    """延迟创建 Langfuse 客户端，未安装 SDK 或初始化失败返回 None。"""
    try:
        from langfuse import Langfuse  # type: ignore

        return Langfuse(
            public_key=cfg["public_key"],
            secret_key=cfg["secret_key"],
            host=cfg["host"],
        )
    except Exception:
        return None


def status():
    """返回可观测性配置与就绪状态（严禁暴露任何密钥）。"""
    cfg = _config()
    sdk_installed = importlib.util.find_spec("langfuse") is not None
    return {
        "enabled": cfg["enabled"],
        "langfuse_configured": bool(cfg["public_key"] and cfg["secret_key"]),
        "sdk_installed": sdk_installed,
        "host": cfg["host"],
        "local_log_dir": cfg["log_dir"],
    }


class TraceSession:
    """单次 Agent 对话的全链路追踪会话。"""

    def __init__(self, name, input_data=None, metadata=None):
        self.trace_id = uuid.uuid4().hex
        self.name = name
        self.input_data = input_data
        self.metadata = dict(metadata or {})
        self.started_at = time.perf_counter()
        self.started_epoch = time.time()
        self.nodes = []
        self.tokens = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
        self._cfg = _config()
        self._lf_client = None
        self._lf_trace = None
        self.backend = "disabled" if not self._cfg["enabled"] else "local_fallback"
        self._finished = False
        self._ctx_token = _CURRENT_TRACE.set(self)

        if self._cfg["enabled"] and self._cfg["public_key"] and self._cfg["secret_key"]:
            try:
                client = _create_langfuse_client(self._cfg)
                if client is not None:
                    lf_trace = client.trace(
                        id=self.trace_id,
                        name=self.name,
                        input=self.input_data,
                        metadata=self.metadata,
                    )
                    self._lf_client = client
                    self._lf_trace = lf_trace
                    self.backend = "langfuse"
            except Exception:
                self._lf_client = None
                self._lf_trace = None
                self.backend = "local_fallback"

    def span(
        self,
        name,
        input_data=None,
        output_data=None,
        duration_ms=None,
        status="ok",
        node_type="span",
        metadata=None,
    ):
        if not self._cfg["enabled"]:
            return
        node = {
            "type": node_type,
            "name": name,
            "status": status,
            "duration_ms": round(float(duration_ms), 2) if duration_ms is not None else None,
            "input": input_data,
            "output": output_data,
            "metadata": metadata or {},
        }
        self.nodes.append(node)
        if self._lf_trace is not None:
            try:
                span_meta = dict(metadata or {})
                span_meta["node_type"] = node_type
                span_meta["status"] = status
                if duration_ms is not None:
                    span_meta["duration_ms"] = node["duration_ms"]
                self._lf_trace.span(
                    name=name,
                    input=input_data,
                    output=output_data,
                    metadata=span_meta,
                )
            except Exception:
                pass

    def generation(
        self,
        name,
        model,
        messages,
        output=None,
        usage=None,
        duration_ms=None,
        status="ok",
        error=None,
        metadata=None,
    ):
        if not self._cfg["enabled"]:
            return
        clean_usage = None
        if isinstance(usage, dict):
            pt = int(usage.get("prompt_tokens") or 0)
            ct = int(usage.get("completion_tokens") or 0)
            tt = int(usage.get("total_tokens") or (pt + ct))
            clean_usage = {
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "total_tokens": tt,
            }
            self.tokens["prompt_tokens"] += pt
            self.tokens["completion_tokens"] += ct
            self.tokens["total_tokens"] += tt

        node = {
            "type": "generation",
            "name": name,
            "model": model,
            "status": status,
            "duration_ms": round(float(duration_ms), 2) if duration_ms is not None else None,
            "input": messages,
            "output": output,
            "usage": clean_usage,
            "error": error,
            "metadata": metadata or {},
        }
        self.nodes.append(node)

        if self._lf_trace is not None:
            try:
                gen_kwargs = {
                    "name": name,
                    "model": model,
                    "input": messages,
                    "output": output,
                    "metadata": dict(metadata or {}, status=status, error=error),
                }
                if clean_usage:
                    gen_kwargs["usage"] = {
                        "input": clean_usage["prompt_tokens"],
                        "output": clean_usage["completion_tokens"],
                        "total": clean_usage["total_tokens"],
                    }
                self._lf_trace.generation(**gen_kwargs)
            except Exception:
                pass

    def finish(self, output=None, metadata=None):
        if self._finished:
            return
        self._finished = True
        try:
            _CURRENT_TRACE.reset(self._ctx_token)
        except Exception:
            pass

        if not self._cfg["enabled"]:
            return

        total_ms = round((time.perf_counter() - self.started_at) * 1000, 2)
        merged_meta = dict(self.metadata)
        if metadata:
            merged_meta.update(metadata)

        if self._lf_trace is not None and self._lf_client is not None:
            try:
                self._lf_trace.update(output=output, metadata=merged_meta)
                self._lf_client.flush()
            except Exception:
                self.backend = "local_fallback"

        record = {
            "trace_id": self.trace_id,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.started_epoch)),
            "name": self.name,
            "backend": self.backend,
            "duration_ms": total_ms,
            "tokens": dict(self.tokens),
            "input": self.input_data,
            "output": output,
            "nodes": self.nodes,
            "metadata": merged_meta,
        }
        try:
            os.makedirs(self._cfg["log_dir"], exist_ok=True)
            path = os.path.join(
                self._cfg["log_dir"],
                f"observability-{time.strftime('%Y%m%d')}.jsonl",
            )
            max_bytes = int(self._cfg.get("max_bytes") or 0)
            if max_bytes > 0 and os.path.isfile(path) and os.path.getsize(path) >= max_bytes:
                base, ext = os.path.splitext(path)
                os.replace(path, f"{base}.{time.strftime('%H%M%S')}{ext}")
            with open(path, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        except Exception:
            pass


def start_trace(name, input_data=None, metadata=None):
    """开启一次全链路 Trace 并绑定当前上下文。"""
    return TraceSession(name, input_data=input_data, metadata=metadata)


def record_span(
    name,
    input_data=None,
    output_data=None,
    duration_ms=None,
    status="ok",
    node_type="span",
    metadata=None,
):
    """往当前活跃 Trace 记录普通节点或工具节点。"""
    sess = _CURRENT_TRACE.get()
    if sess is not None:
        sess.span(
            name=name,
            input_data=input_data,
            output_data=output_data,
            duration_ms=duration_ms,
            status=status,
            node_type=node_type,
            metadata=metadata,
        )


def record_rag_span(query, filters=None, docs=None, duration_ms=None, metadata=None):
    """专用于 RAG / 知识检索节点的标准化 Span。"""
    doc_list = docs if isinstance(docs, list) else []
    previews = []
    for d in doc_list[:5]:
        if isinstance(d, dict):
            item = {
                k: d.get(k)
                for k in ("id", "title", "material", "doc_type", "score", "company_name", "tender_no")
                if k in d
            }
            if "content" in d and d.get("content"):
                item["snippet"] = str(d["content"])[:80]
            previews.append(item)
        else:
            previews.append(str(d)[:120])
    record_span(
        name="rag_retrieve",
        input_data={"query": query, "filters": filters or {}},
        output_data={"doc_count": len(doc_list), "docs_preview": previews},
        duration_ms=duration_ms,
        status="ok",
        node_type="rag_retrieve",
        metadata=metadata,
    )


def record_generation(
    name,
    model,
    messages,
    output=None,
    usage=None,
    duration_ms=None,
    status="ok",
    error=None,
    metadata=None,
):
    """往当前活跃 Trace 记录大模型 Prompt、输出与 Token 消耗。"""
    sess = _CURRENT_TRACE.get()
    if sess is not None:
        sess.generation(
            name=name,
            model=model,
            messages=messages,
            output=output,
            usage=usage,
            duration_ms=duration_ms,
            status=status,
            error=error,
            metadata=metadata,
        )
