# -*- coding: utf-8 -*-
"""本地全链路追踪 + 可选 Langfuse 上报（旁路，不改动任何业务返回结构）。

特性：
  - 默认免注册本地落盘：每次请求结束后将完整追踪树（节点、思考、RAG 检索、工具入参/出参、
    完整 Prompt、耗时、Token 消耗）追加写入 `logs/traces.jsonl`；
  - 默认 `LANGFUSE_TRACING_ENABLED=false`，不连网、不依赖账号；开启且填 Key 时再同步上报；
  - 保留内存缓冲（_RECENT_EVENTS / _RECENT_TRACES），任何落盘或上报失败均静默兜底。
"""
import atexit
import base64
from collections import deque
from datetime import datetime, timezone
import json
import os
import queue
import threading
import time
from typing import Any, Dict, List, Optional
import uuid

import httpx

_BASE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_BASE)

_LOCK = threading.Lock()
_FILE_LOCK = threading.Lock()
_LOCAL = threading.local()
_RECENT_EVENTS: deque = deque(maxlen=300)
_RECENT_TRACES: deque = deque(maxlen=100)
_QUEUE: queue.Queue = queue.Queue(maxsize=2000)

_STARTED = False
_STOP = threading.Event()
_STATS = {"sent": 0, "failed": 0, "dropped": 0, "local_written": 0, "local_failed": 0}

_CFG: Dict[str, Any] = {}


def reload_config() -> None:
    """从环境变量加载配置（供启动及单元测试动态刷新）。"""
    raw_lf = os.getenv("LANGFUSE_TRACING_ENABLED")
    if raw_lf is None:
        raw_lf = os.getenv("LANGFUSE_ENABLED", "false")
    _CFG["enabled"] = raw_lf.strip().lower() in ("1", "true", "yes", "on")
    _CFG["public_key"] = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    _CFG["secret_key"] = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    host = (
        os.getenv("LANGFUSE_HOST", "").strip()
        or os.getenv("LANGFUSE_BASE_URL", "").strip()
        or "https://cloud.langfuse.com"
    )
    _CFG["host"] = host.rstrip("/")
    _CFG["timeout"] = float(os.getenv("LANGFUSE_TIMEOUT", "5.0") or 5.0)

    local_raw = os.getenv("LOCAL_TRACE_ENABLED", "true").strip().lower()
    _CFG["local_trace_enabled"] = local_raw not in ("0", "false", "no", "off")
    default_trace = os.path.join(os.getenv("TRACE_DIR", os.path.join("data", "trace")), "traces.jsonl")
    local_file = os.getenv("LOCAL_TRACE_FILE", default_trace).strip() or default_trace
    _CFG["local_trace_file"] = local_file if os.path.isabs(local_file) else os.path.join(_ROOT, local_file)
    _CFG["max_bytes"] = int(float(os.getenv("TRACE_MAX_MB", "20") or 20) * 1024 * 1024)


reload_config()


def local_trace_path() -> str:
    return _CFG.get("local_trace_file") or os.path.join(_ROOT, "logs", "traces.jsonl")


def is_configured() -> bool:
    return bool(_CFG.get("public_key") and _CFG.get("secret_key"))


def is_enabled() -> bool:
    return bool(_CFG.get("enabled") and is_configured())


def _iso_utc(ts: Optional[float] = None) -> str:
    dt = datetime.fromtimestamp(ts if ts is not None else time.time(), tz=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def _auth_header() -> str:
    raw = f"{_CFG.get('public_key', '')}:{_CFG.get('secret_key', '')}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


def _flush_batch(batch: List[Dict[str, Any]]) -> None:
    if not batch or not is_enabled():
        return
    url = f"{_CFG['host']}/api/public/ingestion"
    try:
        resp = httpx.post(
            url,
            json={"batch": batch},
            headers={
                "Authorization": _auth_header(),
                "Content-Type": "application/json",
            },
            timeout=_CFG.get("timeout", 5.0),
        )
        if 200 <= resp.status_code < 300:
            with _LOCK:
                _STATS["sent"] += len(batch)
        else:
            with _LOCK:
                _STATS["failed"] += len(batch)
    except Exception:  # noqa: BLE001
        with _LOCK:
            _STATS["failed"] += len(batch)


def _worker() -> None:
    while not _STOP.is_set():
        batch: List[Dict[str, Any]] = []
        try:
            item = _QUEUE.get(timeout=0.5)
            batch.append(item)
            while len(batch) < 32:
                try:
                    batch.append(_QUEUE.get_nowait())
                except queue.Empty:
                    break
        except queue.Empty:
            continue
        _flush_batch(batch)


def _shutdown() -> None:
    _STOP.set()
    rest: List[Dict[str, Any]] = []
    while True:
        try:
            rest.append(_QUEUE.get_nowait())
        except queue.Empty:
            break
    if rest:
        _flush_batch(rest)


def _ensure_started() -> None:
    global _STARTED
    with _LOCK:
        if _STARTED:
            return
        _STARTED = True
    t = threading.Thread(target=_worker, name="langfuse-ingestor", daemon=True)
    t.start()
    atexit.register(_shutdown)


def _safe_json_obj(obj: Any) -> Any:
    return json.loads(json.dumps(obj, ensure_ascii=False, default=str))


def _emit(event_type: str, body: Dict[str, Any]) -> None:
    try:
        ev = _safe_json_obj({
            "id": uuid.uuid4().hex,
            "type": event_type,
            "timestamp": _iso_utc(),
            "body": body,
        })
        with _LOCK:
            _RECENT_EVENTS.append(ev)
        if not is_enabled():
            return
        if not _STARTED:
            _ensure_started()
        try:
            _QUEUE.put_nowait(ev)
        except queue.Full:
            with _LOCK:
                _STATS["dropped"] += 1
    except Exception:  # noqa: BLE001
        pass


def _write_local_trace(record: Dict[str, Any]) -> None:
    try:
        safe_rec = _safe_json_obj(record)
        with _LOCK:
            _RECENT_TRACES.append(safe_rec)
        if not _CFG.get("local_trace_enabled", True):
            return
        path = local_trace_path()
        line = json.dumps(safe_rec, ensure_ascii=False) + "\n"
        with _FILE_LOCK:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            max_bytes = int(_CFG.get("max_bytes") or 0)
            if max_bytes > 0 and os.path.isfile(path) and os.path.getsize(path) >= max_bytes:
                base, ext = os.path.splitext(path)
                os.replace(path, f"{base}.{time.strftime('%Y%m%d_%H%M%S')}{ext}")
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
        with _LOCK:
            _STATS["local_written"] += 1
    except Exception:  # noqa: BLE001
        with _LOCK:
            _STATS["local_failed"] += 1


def current_trace_id() -> Optional[str]:
    return getattr(_LOCAL, "trace_id", None)


def start_trace(
    name: str,
    input_data: Any = None,
    session_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> str:
    trace_id = uuid.uuid4().hex
    try:
        _LOCAL.trace_id = trace_id
        _LOCAL.trace_name = name
        _LOCAL.trace_start = time.time()
        _LOCAL.trace_input = input_data
        _LOCAL.session_id = session_id
        _LOCAL.trace_meta = dict(metadata or {})
        _LOCAL.spans = []
        _LOCAL.generations = []
        body: Dict[str, Any] = {
            "id": trace_id,
            "name": name,
            "timestamp": _iso_utc(_LOCAL.trace_start),
        }
        if input_data is not None:
            body["input"] = input_data
        if session_id:
            body["sessionId"] = session_id
        if metadata:
            body["metadata"] = metadata
        _emit("trace-create", body)
    except Exception:  # noqa: BLE001
        pass
    return trace_id


def end_trace(
    output_data: Any = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    try:
        trace_id = getattr(_LOCAL, "trace_id", None)
        if not trace_id:
            return
        started = getattr(_LOCAL, "trace_start", None)
        duration_ms = round((time.time() - started) * 1000, 2) if started else None
        meta = dict(getattr(_LOCAL, "trace_meta", None) or {})
        meta.update(metadata or {})
        if duration_ms is not None:
            meta["duration_ms"] = duration_ms

        spans = list(getattr(_LOCAL, "spans", None) or [])
        generations = list(getattr(_LOCAL, "generations", None) or [])
        tok_in = sum(int((g.get("usage") or {}).get("input") or 0) for g in generations)
        tok_out = sum(int((g.get("usage") or {}).get("output") or 0) for g in generations)

        local_record = {
            "trace_id": trace_id,
            "timestamp": _iso_utc(),
            "name": getattr(_LOCAL, "trace_name", "agent_request"),
            "session_id": getattr(_LOCAL, "session_id", None),
            "duration_ms": duration_ms,
            "input": getattr(_LOCAL, "trace_input", None),
            "output": output_data,
            "metadata": meta,
            "nodes": [s["name"] for s in spans] + [g["name"] for g in generations],
            "spans": spans,
            "generations": generations,
            "token_usage": {"input": tok_in, "output": tok_out, "total": tok_in + tok_out},
        }
        _write_local_trace(local_record)

        body: Dict[str, Any] = {
            "id": trace_id,
            "name": getattr(_LOCAL, "trace_name", "agent_request"),
            "timestamp": _iso_utc(),
            "metadata": meta,
        }
        if output_data is not None:
            body["output"] = output_data
        _emit("trace-create", body)
    except Exception:  # noqa: BLE001
        pass
    finally:
        _LOCAL.trace_id = None
        _LOCAL.trace_name = None
        _LOCAL.trace_start = None
        _LOCAL.trace_input = None
        _LOCAL.session_id = None
        _LOCAL.trace_meta = None
        _LOCAL.spans = None
        _LOCAL.generations = None


def record_span(
    name: str,
    input_data: Any = None,
    output_data: Any = None,
    start_time: Optional[float] = None,
    end_time: Optional[float] = None,
    metadata: Optional[Dict[str, Any]] = None,
    level: str = "DEFAULT",
    status_message: Optional[str] = None,
) -> None:
    try:
        trace_id = current_trace_id()
        if not trace_id:
            return
        t0 = start_time if start_time is not None else time.time()
        t1 = end_time if end_time is not None else t0
        dur_ms = round(max(0.0, t1 - t0) * 1000, 2)
        meta = dict(metadata or {})
        meta["duration_ms"] = dur_ms

        spans = getattr(_LOCAL, "spans", None)
        if isinstance(spans, list):
            spans.append({
                "name": name,
                "input": input_data,
                "output": output_data,
                "duration_ms": dur_ms,
                "level": level,
                "status_message": status_message,
                "start_time": _iso_utc(t0),
                "end_time": _iso_utc(t1),
            })

        body: Dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "traceId": trace_id,
            "name": name,
            "startTime": _iso_utc(t0),
            "endTime": _iso_utc(t1),
            "level": level,
            "metadata": meta,
        }
        if input_data is not None:
            body["input"] = input_data
        if output_data is not None:
            body["output"] = output_data
        if status_message:
            body["statusMessage"] = status_message
        _emit("span-create", body)
    except Exception:  # noqa: BLE001
        pass


def record_generation(
    name: str,
    model: str,
    prompt_input: Any,
    output_data: Any = None,
    usage: Optional[Dict[str, Any]] = None,
    start_time: Optional[float] = None,
    end_time: Optional[float] = None,
    metadata: Optional[Dict[str, Any]] = None,
    level: str = "DEFAULT",
    status_message: Optional[str] = None,
) -> None:
    try:
        trace_id = current_trace_id()
        if not trace_id:
            return
        t0 = start_time if start_time is not None else time.time()
        t1 = end_time if end_time is not None else t0
        dur_ms = round(max(0.0, t1 - t0) * 1000, 2)
        meta = dict(metadata or {})
        meta["duration_ms"] = dur_ms

        usage_obj = None
        if usage:
            tin = int(usage.get("input") or 0)
            tout = int(usage.get("output") or 0)
            usage_obj = {
                "input": tin,
                "output": tout,
                "total": int(usage.get("total") or (tin + tout)),
                "unit": "TOKENS",
            }

        generations = getattr(_LOCAL, "generations", None)
        if isinstance(generations, list):
            generations.append({
                "name": name,
                "model": model,
                "input": prompt_input,
                "output": output_data,
                "usage": usage_obj,
                "duration_ms": dur_ms,
                "level": level,
                "status_message": status_message,
                "start_time": _iso_utc(t0),
                "end_time": _iso_utc(t1),
            })

        body: Dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "traceId": trace_id,
            "name": name,
            "model": model,
            "startTime": _iso_utc(t0),
            "endTime": _iso_utc(t1),
            "input": prompt_input,
            "level": level,
            "metadata": meta,
        }
        if output_data is not None:
            body["output"] = output_data
        if usage_obj:
            body["usage"] = usage_obj
        if status_message:
            body["statusMessage"] = status_message
        _emit("generation-create", body)
    except Exception:  # noqa: BLE001
        pass


def read_local_traces(limit: int = 10) -> List[Dict[str, Any]]:
    """读取最近 N 条本地全链路追踪记录（按时间倒序，最新在前）。"""
    path = local_trace_path()
    if os.path.isfile(path):
        rows: List[Dict[str, Any]] = []
        with _FILE_LOCK:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except Exception:
                        continue
        return list(reversed(rows[-limit:]))
    with _LOCK:
        return list(reversed(list(_RECENT_TRACES)[-limit:]))


def recent_events(trace_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    with _LOCK:
        items = list(_RECENT_EVENTS)
    if trace_id:
        items = [
            ev for ev in items
            if (ev.get("body") or {}).get("traceId") == trace_id
            or (ev.get("body") or {}).get("id") == trace_id
        ]
    return items[-limit:]


def clear_recent() -> None:
    with _LOCK:
        _RECENT_EVENTS.clear()
        _RECENT_TRACES.clear()


def status() -> Dict[str, Any]:
    with _LOCK:
        return {
            "enabled": is_enabled(),
            "langfuse_enabled": is_enabled(),
            "configured": is_configured(),
            "host": _CFG.get("host", ""),
            "queued": _QUEUE.qsize(),
            "sent": _STATS["sent"],
            "failed": _STATS["failed"],
            "dropped": _STATS["dropped"],
            "recent_count": len(_RECENT_EVENTS),
            "local_trace_enabled": bool(_CFG.get("local_trace_enabled", True)),
            "local_trace_file": local_trace_path(),
            "local_written": _STATS["local_written"],
            "local_failed": _STATS["local_failed"],
        }
