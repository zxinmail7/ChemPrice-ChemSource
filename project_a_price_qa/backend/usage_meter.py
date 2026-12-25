# -*- coding: utf-8 -*-
"""成本归因（本文件为新增，不改动任何既有模块的返回结构）

## 为什么需要它

改造前系统只记「耗时」，回答不了三个问题：
  1. 这一次问答花了多少 token？
  2. 钱花在哪个接口、哪一档路由上？
  3. 调用失败是超时、鉴权、限流，还是模型返回了不可解析内容？

## 三条计量口径（写死在代码里，不靠口头约定）

1) **token 优先取 API 返回的 usage**（vLLM / OpenAI 兼容接口都会给）。
   只有拿不到时才估算，并在结果里标 `estimated=True`——估算值不许冒充实测值。

2) **计费基准二选一**：
   - `token`：云端按量计费，按输入/输出 token 单价折算
   - `gpu`  ：自托管按卡时计费，按调用占用时长折算
   `LLM_COST_MODE=auto`（默认）时：base_url 指向本机/内网 → gpu，否则 token。

   为什么必须区分：AutoDL 上的 Qwen2.5-7B 是 SSH 隧道映射到 127.0.0.1:8001 的，
   token 没有边际价格，真正花钱的是 GPU 卡时。用「每千 token 多少钱」算自托管
   成本是错的，会把成本算成 0 或算成天文数字。

3) **金额必须由你配置单价**。未配置时金额恒为 0，并标记 `priced=False`。
   我不替你拍单价——token 数是实测的，单价是你的商务事实。

## 每请求归因为什么用 thread_local

FastAPI 的同步端点跑在 anyio 线程池里，同一次请求的处理（含 llm.chat 调用）
始终在同一个线程上。所以 thread_local 天然就是「请求级」作用域，既不需要
contextvar 的传播假设，也不会被并发请求互相污染。
请求结束时 `end()` 取走并清零，线程被复用时不会串数据。

已知局限（写在文档里，不藏）：gpu 基准按「调用占用时长」折算，是近似值。
若服务端开了 continuous batching，一张卡同时服务多个请求，则单请求的实际
GPU 占用低于其墙钟时长，此处会高估。
"""
from contextvars import ContextVar
import os
import threading
import time

_LOCK = threading.Lock()
_BUCKET_VAR: ContextVar = ContextVar("a_usage_bucket", default=None)
_LABEL_VAR: ContextVar = ContextVar("a_usage_label", default="unknown")


def _effective_base_url():
    """读取当前生效的大模型 base_url（优先环境变量，留空时回退 llm.llm 实际生效地址）。"""
    env_url = os.getenv("LLM_BASE_URL", "").strip()
    if env_url:
        return env_url
    try:
        import llm as llm_mod
        inst = getattr(llm_mod, "llm", None)
        if inst is not None and getattr(inst, "base_url", ""):
            return str(inst.base_url).strip()
    except Exception:
        pass
    provider = os.getenv("LLM_PROVIDER", "deepseek").strip().lower()
    if provider == "deepseek":
        return "https://api.deepseek.com"
    if provider == "openai":
        return "https://api.openai.com/v1"
    return ""


def _looks_local(url):
    """base_url 是否指向本机/内网（用于 auto 判定自托管）"""
    u = (url or "").lower()
    if not u:
        return True  # 没配地址 = 没接云端，按自托管算
    for host in ("127.0.0.1", "localhost", "::1", "0.0.0.0"):
        if host in u:
            return True
    for prefix in ("10.", "192.168.", "172.16.", "172.17.", "172.18.", "172.19.",
                   "172.2", "172.30.", "172.31."):
        if f"//{prefix}" in u or f"@{prefix}" in u:
            return True
    return False


def basis():
    """当前计费基准：token | gpu（动态计算，避免不可刷新的模块缓存导致误判）"""
    mode = os.getenv("LLM_COST_MODE", "auto").strip().lower()
    if mode in ("token", "gpu"):
        return mode
    return "gpu" if _looks_local(_effective_base_url()) else "token"


def pricing():
    """单价配置（全为 0 表示未配置，此时金额不计）"""
    return {
        "basis": basis(),
        "price_in_per_m": float(os.getenv("LLM_PRICE_IN_PER_M", "0") or 0),
        "price_out_per_m": float(os.getenv("LLM_PRICE_OUT_PER_M", "0") or 0),
        "gpu_price_per_hour": float(os.getenv("GPU_PRICE_PER_HOUR", "0") or 0),
    }


def priced():
    """是否配置了任一单价"""
    p = pricing()
    if p["basis"] == "gpu":
        return p["gpu_price_per_hour"] > 0
    return p["price_in_per_m"] > 0 or p["price_out_per_m"] > 0


def estimate_tokens(text):
    """估算 token 数（仅在没有 usage 时使用）

    中文按 1.5 字/token、其余按 4 字符/token —— 这是 Qwen/GPT 系分词器在
    中英混排文本上的经验值，误差通常在 ±20%。所以结果会标 estimated=True。
    """
    if not text:
        return 0
    s = str(text)
    cjk = sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")
    other = len(s) - cjk
    n = cjk / 1.5 + other / 4.0
    return max(int(round(n)), 1)


def _cost_of(tokens_in, tokens_out, latency_ms):
    p = pricing()
    if p["basis"] == "gpu":
        if p["gpu_price_per_hour"] <= 0 or latency_ms is None:
            return 0.0
        return round(latency_ms / 1000.0 / 3600.0 * p["gpu_price_per_hour"], 8)
    cost = (tokens_in / 1e6 * p["price_in_per_m"]
            + tokens_out / 1e6 * p["price_out_per_m"])
    return round(cost, 8)


def _blank():
    return {"calls": 0, "ok": 0, "failed": 0,
            "tokens_in": 0, "tokens_out": 0,
            "cost_cny": 0.0, "latency_ms": 0.0,
            "estimated": False, "errors": {}, "models": {},
            # 请求级计数：calls 只数「模型调用次数」，rule/data 档一次模型都不碰，
            # 只给 calls 会让面板在演示时全零、看起来像没接计量。故单独记请求数。
            "requests": 0, "requests_with_model": 0}


# ---- 全局累计（供 /api/cost 汇总）----
_GLOBAL = _blank()
_GLOBAL_BY_LABEL = {}
_STARTED_AT = time.time()


def begin(label="unknown"):
    """进入一次请求的计量作用域（ContextVar 隔离，支持流式与并发不串账）

    顺带把「请求数」记到全局：这里只是两个整数自增，锁持有时间是微秒级，
    不构成阻塞点（真正的 I/O 都在 observe() 里，且不持锁）。
    """
    _BUCKET_VAR.set(_blank())
    _LABEL_VAR.set(label)
    with _LOCK:
        _GLOBAL["requests"] += 1
        _GLOBAL_BY_LABEL.setdefault(label, _blank())["requests"] += 1


def observe(prompt=None, completion=None, usage=None, model=None,
            latency_ms=None, error=None):
    """记录一次模型调用。可在同一请求内被调用多次（多轮/多工具）。

    usage: API 原始 usage dict，形如 {"prompt_tokens":..,"completion_tokens":..}
    error: 失败分类字符串（timeout/auth/rate_limit/server/bad_response/network/no_config）
    """
    b = _BUCKET_VAR.get()
    if b is None:
        # 没有显式 begin() 的调用（如脚本直连）也照记，不丢数据
        b = _blank()
        _BUCKET_VAR.set(b)
        _LABEL_VAR.set("unknown")

    b["calls"] += 1
    first_model_call = b["calls"] == 1     # 本次请求的第一次模型调用
    est = False
    if usage and (usage.get("prompt_tokens") or usage.get("completion_tokens")):
        tin = int(usage.get("prompt_tokens") or 0)
        tout = int(usage.get("completion_tokens") or 0)
    else:
        tin, tout = estimate_tokens(prompt), estimate_tokens(completion)
        est = True
    if est:
        b["estimated"] = True

    b["tokens_in"] += tin
    b["tokens_out"] += tout
    if latency_ms is not None:
        b["latency_ms"] += float(latency_ms)
    b["cost_cny"] = round(b["cost_cny"] + _cost_of(tin, tout, latency_ms), 8)

    if model:
        b["models"][model] = b["models"].get(model, 0) + 1

    if error:
        b["failed"] += 1
        b["errors"][error] = b["errors"].get(error, 0) + 1
    else:
        b["ok"] += 1

    # 立即并入全局：这样即使某条路径忘了 begin()/end()，累计数也不会丢。
    # 请求级结果由 end() 从 thread_local 桶里取，二者不重复累加。
    delta = _blank()
    delta["calls"] = 1
    if first_model_call:
        delta["requests_with_model"] = 1
    delta["ok" if not error else "failed"] = 1
    delta["tokens_in"] = tin
    delta["tokens_out"] = tout
    delta["latency_ms"] = float(latency_ms or 0)
    delta["cost_cny"] = _cost_of(tin, tout, latency_ms)
    delta["estimated"] = est
    if error:
        delta["errors"][error] = 1
    if model:
        delta["models"][model] = 1

    label = _LABEL_VAR.get() or "unknown"
    with _LOCK:                      # 唯一一次加锁，且不调用任何加锁函数
        _merge(_GLOBAL, delta)
        _merge(_GLOBAL_BY_LABEL.setdefault(label, _blank()), delta)


def end(tier=None):
    """结束请求，返回本次请求的计量结果并清零（不阻塞、不加全局锁）"""
    b = _BUCKET_VAR.get()
    label = _LABEL_VAR.get() or "unknown"
    _BUCKET_VAR.set(None)
    if b is None or not b:
        return dict(_blank(), label=label, tier=tier)

    out = dict(b)
    b.clear()
    out["label"] = label
    out["tier"] = tier
    # estimated 只反映「本请求内是否有过估算」，由 observe() 逐次置位
    return out


def _merge(dst, src):
    """把 src 累加进 dst。**调用方必须已持有 _LOCK**（本函数不再自己加锁）。"""
    for k in ("calls", "ok", "failed", "tokens_in", "tokens_out", "latency_ms",
              "requests", "requests_with_model"):
        dst[k] += src[k]
    dst["cost_cny"] = round(dst["cost_cny"] + src["cost_cny"], 8)
    dst["estimated"] = dst["estimated"] or src["estimated"]
    for e, n in src["errors"].items():
        dst["errors"][e] = dst["errors"].get(e, 0) + n
    for m, n in src["models"].items():
        dst["models"][m] = dst["models"].get(m, 0) + n


def snapshot(with_labels=True):
    """汇总视图（供 /api/cost）"""
    with _LOCK:
        total = dict(_GLOBAL)
        total["errors"] = dict(_GLOBAL["errors"])
        total["models"] = dict(_GLOBAL["models"])
        by_label = {k: dict(v, errors=dict(v["errors"]), models=dict(v["models"]))
                    for k, v in _GLOBAL_BY_LABEL.items()}
    p = pricing()
    return {
        "basis": p["basis"],
        "pricing": p,
        "priced": priced(),
        "uptime_s": round(time.time() - _STARTED_AT, 1),
        "total": total,
        "by_endpoint": by_label if with_labels else {},
        "note": ("未配置单价，金额恒为 0；token 数为实测" if not priced()
                 else "金额按已配置单价折算"),
    }


def reset():
    """清零累计（演示前清场用）"""
    global _GLOBAL, _STARTED_AT
    with _LOCK:
        _GLOBAL = _blank()
        _GLOBAL_BY_LABEL.clear()
        _STARTED_AT = time.time()
    _BUCKET_VAR.set(None)
