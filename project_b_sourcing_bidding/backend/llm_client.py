# -*- coding: utf-8 -*-
"""OpenAI 兼容大模型适配层（二期双轨底座）。

设计原则：
  1. 未配置 LLM_API_KEY 时立即可用：is_configured() 返回 False，chat() 返回
     llm_not_configured，绝不发外网请求、绝不阻塞。
  2. 所有对外函数都不抛未捕获异常，调用方只需判断返回的 ok 字段并在失败时降级。
  3. 每次真实外部请求都会旁路写入 trace_log，便于排查耗时与状态码。
"""
import json
import os
import re
import time

import httpx

import observability
import trace_log
import usage_meter

ERR_NOT_CONFIGURED = "llm_not_configured"
ERR_UNREACHABLE = "llm_unreachable"
ERR_HTTP_ERROR = "llm_http_error"
ERR_BAD_RESPONSE = "llm_bad_response"

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


def _config():
    """动态读取环境变量，便于测试 monkeypatch 与运行时重载。"""
    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
    if not base_url:
        base_url = "https://api.openai.com/v1"
    model = os.getenv("LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    raw_timeout = os.getenv("LLM_TIMEOUT", "15").strip()
    try:
        timeout = float(raw_timeout)
        if timeout <= 0:
            timeout = 15.0
    except (TypeError, ValueError):
        timeout = 15.0
    return {
        "api_key": api_key,
        "base_url": base_url,
        "model": model,
        "timeout": timeout,
    }


def is_configured():
    """是否已配置大模型 API Key。"""
    return bool(_config()["api_key"])


def status():
    """返回当前大模型配置状态（不包含密钥本身）。"""
    cfg = _config()
    return {
        "configured": bool(cfg["api_key"]),
        "model": cfg["model"],
        "base_url": cfg["base_url"],
    }


def _post_chat(url, headers, payload, timeout):
    """底层 HTTP POST 请求，便于单元测试替换。"""
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url, headers=headers, json=payload)
    try:
        body = resp.json()
    except Exception:
        body = None
    return resp.status_code, body


def _parse_json_content(text):
    """尝试从模型回复文本中解析 JSON 对象（兼容 ```json 代码块）。"""
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if not stripped:
        return None
    try:
        obj = json.loads(stripped)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m = _FENCED_JSON_RE.search(stripped)
    if m:
        try:
            obj = json.loads(m.group(1).strip())
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None
    return None


def _record_trace(status_code, duration_ms):
    try:
        trace_log.record("llm:chat/completions", status=status_code, duration_ms=duration_ms)
    except Exception:
        pass


def _extract_usage(body):
    if not isinstance(body, dict):
        return None
    usage = body.get("usage")
    if not isinstance(usage, dict):
        return None
    try:
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        tt = int(usage.get("total_tokens") or (pt + ct))
        return {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt}
    except (TypeError, ValueError):
        return None


def _record_gen(model, messages, output=None, usage=None, duration_ms=None, status="ok", error=None):
    try:
        observability.record_generation(
            name="llm_chat",
            model=model,
            messages=messages,
            output=output,
            usage=usage,
            duration_ms=duration_ms,
            status=status,
            error=error,
        )
    except Exception:
        pass
    try:
        usage_meter.observe(
            prompt=json.dumps(messages, ensure_ascii=False),
            completion=output,
            usage=usage,
            model=model,
            latency_ms=duration_ms,
            error=error if status != "ok" else None,
        )
    except Exception:
        pass


def _chat_url(base_url):
    """兼容末尾带或不带 /v1 的 OpenAI 兼容网关地址（如 https://api.deepseek.com）。"""
    base = (base_url or "").strip().rstrip("/")
    if base.endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"


def chat(messages, temperature=0.2, json_mode=False, timeout=None):
    """调用 OpenAI 兼容 /chat/completions 接口。

    始终包含 5 个核心键：{ok, content, parsed, error, detail}，并附带 usage（Token 统计）。
    """
    cfg = _config()
    if not cfg["api_key"]:
        return {
            "ok": False,
            "content": None,
            "parsed": None,
            "error": ERR_NOT_CONFIGURED,
            "detail": "未配置 LLM_API_KEY，已走离线规则模式",
            "usage": None,
        }

    req_timeout = cfg["timeout"] if timeout is None else float(timeout)
    url = _chat_url(cfg["base_url"])
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": temperature,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    started = time.perf_counter()
    try:
        status_code, body = _post_chat(url, headers, payload, req_timeout)
    except httpx.HTTPError as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000
        _record_trace(0, elapsed_ms)
        detail = f"{type(exc).__name__}: {exc}"
        _record_gen(cfg["model"], messages, duration_ms=elapsed_ms, status="error", error=detail)
        return {
            "ok": False,
            "content": None,
            "parsed": None,
            "error": ERR_UNREACHABLE,
            "detail": detail,
            "usage": None,
        }
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000
        _record_trace(0, elapsed_ms)
        detail = f"{type(exc).__name__}: {exc}"
        _record_gen(cfg["model"], messages, duration_ms=elapsed_ms, status="error", error=detail)
        return {
            "ok": False,
            "content": None,
            "parsed": None,
            "error": ERR_BAD_RESPONSE,
            "detail": detail,
            "usage": None,
        }

    elapsed_ms = (time.perf_counter() - started) * 1000
    _record_trace(status_code, elapsed_ms)
    usage = _extract_usage(body)

    if status_code != 200 or not isinstance(body, dict):
        detail = f"HTTP {status_code}"
        _record_gen(cfg["model"], messages, usage=usage, duration_ms=elapsed_ms, status="error", error=detail)
        return {
            "ok": False,
            "content": None,
            "parsed": None,
            "error": ERR_HTTP_ERROR,
            "detail": detail,
            "usage": usage,
        }

    try:
        choices = body.get("choices") or []
        content = choices[0]["message"]["content"]
    except (IndexError, KeyError, TypeError):
        detail = "响应缺少 choices[0].message.content"
        _record_gen(cfg["model"], messages, usage=usage, duration_ms=elapsed_ms, status="error", error=detail)
        return {
            "ok": False,
            "content": None,
            "parsed": None,
            "error": ERR_BAD_RESPONSE,
            "detail": detail,
            "usage": usage,
        }

    if not isinstance(content, str):
        detail = "message.content 不是字符串"
        _record_gen(cfg["model"], messages, usage=usage, duration_ms=elapsed_ms, status="error", error=detail)
        return {
            "ok": False,
            "content": None,
            "parsed": None,
            "error": ERR_BAD_RESPONSE,
            "detail": detail,
            "usage": usage,
        }

    parsed = None
    if json_mode:
        parsed = _parse_json_content(content)
        if parsed is None:
            detail = "json_mode=True 但模型返回内容无法解析为 JSON 对象"
            _record_gen(cfg["model"], messages, output=content, usage=usage, duration_ms=elapsed_ms, status="error", error=detail)
            return {
                "ok": False,
                "content": content,
                "parsed": None,
                "error": ERR_BAD_RESPONSE,
                "detail": detail,
                "usage": usage,
            }

    _record_gen(cfg["model"], messages, output=content, usage=usage, duration_ms=elapsed_ms, status="ok")
    return {
        "ok": True,
        "content": content,
        "parsed": parsed,
        "error": None,
        "detail": None,
        "usage": usage,
    }
