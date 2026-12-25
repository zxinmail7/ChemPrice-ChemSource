# -*- coding: utf-8 -*-
"""项目 B 成本归因与 Token 计量模块（独立存在于项目 B 内）。

口径说明：
  1. 离线规则模式（rule_fallback）不调用大模型，prompt_tokens=0、completion_tokens=0、金额=0；
  2. 真实 LLM 模式优先使用 API 返回的 usage（prompt_tokens / completion_tokens），
     拿不到 usage 时按经验公式估算并标记 estimated=True；
  3. 单价必须由环境变量配置（LLM_PRICE_IN_PER_M / LLM_PRICE_OUT_PER_M 或 GPU_PRICE_PER_HOUR），
     未配置时金额恒为 0 并标 priced=False，绝不虚构账单。
"""
from contextvars import ContextVar
import os
import threading
import time

_LOCK = threading.Lock()
_BUCKET_VAR: ContextVar = ContextVar("b_usage_bucket", default=None)
_LABEL_VAR: ContextVar = ContextVar("b_usage_label", default="unknown")


def _looks_local(url: str) -> bool:
    u = (url or "").lower()
    if not u:
        return True
    for host in ("127.0.0.1", "localhost", "::1", "0.0.0.0"):
        if host in u:
            return True
    for prefix in ("10.", "192.168.", "172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31."):
        if f"//{prefix}" in u or f"@{prefix}" in u:
            return True
    return False


def basis() -> str:
    mode = os.getenv("LLM_COST_MODE", "auto").strip().lower()
    if mode in ("token", "gpu"):
        return mode
    raw_url = os.getenv("LLM_BASE_URL", "").strip()
    if not raw_url:
        try:
            import llm_client
            raw_url = (llm_client._config().get("base_url") or "").strip()
        except Exception:
            raw_url = ""
    return "gpu" if _looks_local(raw_url) else "token"


def pricing() -> dict:
    return {
        "basis": basis(),
        "price_in_per_m": float(os.getenv("LLM_PRICE_IN_PER_M", "0") or 0),
        "price_out_per_m": float(os.getenv("LLM_PRICE_OUT_PER_M", "0") or 0),
        "gpu_price_per_hour": float(os.getenv("GPU_PRICE_PER_HOUR", "0") or 0),
    }


def priced() -> bool:
    p = pricing()
    if p["basis"] == "gpu":
        return p["gpu_price_per_hour"] > 0
    return p["price_in_per_m"] > 0 or p["price_out_per_m"] > 0


def estimate_tokens(text) -> int:
    if not text:
        return 0
    s = str(text)
    cjk = sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")
    other = len(s) - cjk
    return max(int(round(cjk / 1.5 + other / 4.0)), 1)


def compute_cost_cny(prompt_tokens: int, completion_tokens: int, latency_ms=None) -> float:
    p = pricing()
    if p["basis"] == "gpu":
        if p["gpu_price_per_hour"] <= 0 or latency_ms is None:
            return 0.0
        return round(float(latency_ms) / 1000.0 / 3600.0 * p["gpu_price_per_hour"], 8)
    cost = (
        prompt_tokens / 1e6 * p["price_in_per_m"]
        + completion_tokens / 1e6 * p["price_out_per_m"]
    )
    return round(cost, 8)


def _blank() -> dict:
    return {
        "requests": 0,
        "requests_with_model": 0,
        "offline_rule_requests": 0,
        "calls": 0,
        "ok": 0,
        "failed": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "cost_cny": 0.0,
        "latency_ms": 0.0,
        "estimated": False,
        "errors": {},
        "models": {},
    }


_GLOBAL = _blank()
_GLOBAL_BY_LABEL = {}
_STARTED_AT = time.time()


def _merge(dst: dict, src: dict) -> None:
    for k in (
        "requests", "requests_with_model", "offline_rule_requests",
        "calls", "ok", "failed",
        "prompt_tokens", "completion_tokens", "total_tokens", "latency_ms",
    ):
        dst[k] += src[k]
    dst["cost_cny"] = round(dst["cost_cny"] + src["cost_cny"], 8)
    dst["estimated"] = dst["estimated"] or src["estimated"]
    for e, n in src["errors"].items():
        dst["errors"][e] = dst["errors"].get(e, 0) + n
    for m, n in src["models"].items():
        dst["models"][m] = dst["models"].get(m, 0) + n


def begin(label: str = "unknown") -> None:
    """开始一次请求/任务级计量（ContextVar 隔离，支持异步/流式并发不串账）。"""
    _BUCKET_VAR.set(_blank())
    _LABEL_VAR.set(label)
    with _LOCK:
        _GLOBAL["requests"] += 1
        _GLOBAL_BY_LABEL.setdefault(label, _blank())["requests"] += 1


def observe(
    prompt=None,
    completion=None,
    usage=None,
    model=None,
    latency_ms=None,
    error=None,
) -> dict:
    """记录一次真实 LLM 调用（支持同一任务内规划+自检多次调用）。"""
    b = _BUCKET_VAR.get()
    if b is None:
        b = _blank()
        _BUCKET_VAR.set(b)
        _LABEL_VAR.set("unknown")

    b["calls"] += 1
    first_call = b["calls"] == 1
    est = False
    if isinstance(usage, dict) and (usage.get("prompt_tokens") or usage.get("completion_tokens")):
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
    else:
        pt = estimate_tokens(prompt)
        ct = estimate_tokens(completion)
        est = True
    tt = pt + ct
    cost = compute_cost_cny(pt, ct, latency_ms)

    b["prompt_tokens"] += pt
    b["completion_tokens"] += ct
    b["total_tokens"] += tt
    if latency_ms is not None:
        b["latency_ms"] += float(latency_ms)
    b["cost_cny"] = round(b["cost_cny"] + cost, 8)
    b["estimated"] = b["estimated"] or est
    if model:
        b["models"][model] = b["models"].get(model, 0) + 1
    if error:
        b["failed"] += 1
        b["errors"][error] = b["errors"].get(error, 0) + 1
    else:
        b["ok"] += 1

    delta = _blank()
    delta["calls"] = 1
    if first_call:
        delta["requests_with_model"] = 1
    delta["ok" if not error else "failed"] = 1
    delta["prompt_tokens"] = pt
    delta["completion_tokens"] = ct
    delta["total_tokens"] = tt
    delta["latency_ms"] = float(latency_ms or 0)
    delta["cost_cny"] = cost
    delta["estimated"] = est
    if error:
        delta["errors"][error] = 1
    if model:
        delta["models"][model] = 1

    label = _LABEL_VAR.get() or "unknown"
    with _LOCK:
        _merge(_GLOBAL, delta)
        _merge(_GLOBAL_BY_LABEL.setdefault(label, _blank()), delta)

    return {
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "total_tokens": tt,
        "cost_cny": cost,
        "estimated": est,
    }


def end(tier: str = None) -> dict:
    """结束一次请求计量；若本次未触发任何 LLM 调用则记为 offline_rule_requests。"""
    b = _BUCKET_VAR.get()
    label = _LABEL_VAR.get() or "unknown"
    _BUCKET_VAR.set(None)
    if b is None:
        return dict(_blank(), label=label, tier=tier)
    if b["calls"] == 0:
        with _LOCK:
            _GLOBAL["offline_rule_requests"] += 1
            _GLOBAL_BY_LABEL.setdefault(label, _blank())["offline_rule_requests"] += 1
    out = dict(b)
    out["label"] = label
    out["tier"] = tier
    return out


def snapshot(with_labels: bool = True) -> dict:
    with _LOCK:
        total = dict(_GLOBAL)
        total["errors"] = dict(_GLOBAL["errors"])
        total["models"] = dict(_GLOBAL["models"])
        by_label = {
            k: dict(v, errors=dict(v["errors"]), models=dict(v["models"]))
            for k, v in _GLOBAL_BY_LABEL.items()
        }
    p = pricing()
    return {
        "basis": p["basis"],
        "pricing": p,
        "priced": priced(),
        "uptime_s": round(time.time() - _STARTED_AT, 1),
        "total": total,
        "by_endpoint": by_label if with_labels else {},
        "note": (
            "离线规则模式 Token 恒为 0；未配置单价时金额恒为 0，仅统计实测/估算 Token"
            if not priced()
            else "离线规则模式 Token 恒为 0；真实模型调用金额按已配置单价折算"
        ),
    }


def reset() -> None:
    global _GLOBAL, _STARTED_AT
    with _LOCK:
        _GLOBAL = _blank()
        _GLOBAL_BY_LABEL.clear()
        _STARTED_AT = time.time()
    _BUCKET_VAR.set(None)
