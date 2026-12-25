# -*- coding: utf-8 -*-
"""LLM 客户端：可插拔（AutoDL 本地模型 / 云端 API / 检索原文兜底）

通过环境变量配置：
  LLM_MODE     = rule | api     （rule 表示不调用模型，返回 None 走兜底）
  LLM_BASE_URL = http://...      （AutoDL 或云端 OpenAI 兼容地址）
  LLM_API_KEY  = ...             （API Key，AutoDL 本地可填任意值）
  LLM_MODEL    = chatglm3-6b     （模型名；start.py 会注入 qwen2.5-7b）

v1.2 变更（仅旁路，不改行为）：
  1. 每次真实模型调用上报 usage_meter（token / 耗时 / 失败分类），供成本归因；
  2. 失败不再被压成「一个 None」：超时 / 鉴权 / 限流 / 服务端 / 返回不可解析 /
     网络不通 / 未配置，分别记到 usage_meter 的错误分类里。
     **`chat()` 的签名与返回值仍是 str | None —— 所有既有调用方无需改动。**
"""
import json
import os
import time

import httpx

import observability
import usage_meter

# 失败分类（写死在枚举里，避免各处自由发挥导致对不上账）
ERR_NO_CONFIG = "no_config"
ERR_TIMEOUT = "timeout"
ERR_AUTH = "auth"
ERR_RATE_LIMIT = "rate_limit"
ERR_SERVER = "server"
ERR_NETWORK = "network"
ERR_BAD_RESPONSE = "bad_response"
ERR_UNKNOWN = "unknown"

ERROR_CODES = (ERR_NO_CONFIG, ERR_TIMEOUT, ERR_AUTH, ERR_RATE_LIMIT,
               ERR_SERVER, ERR_NETWORK, ERR_BAD_RESPONSE, ERR_UNKNOWN)

RETRYABLE_ERRORS = {ERR_TIMEOUT, ERR_NETWORK, ERR_SERVER, ERR_RATE_LIMIT}


def _classify(exc):
    """把异常映射到失败分类。分类的目的不是好看，而是能据此决定重试/降级/告警。"""
    if isinstance(exc, httpx.TimeoutException):
        return ERR_TIMEOUT
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code in (401, 403):
            return ERR_AUTH
        if code == 429:
            return ERR_RATE_LIMIT
        if code >= 500:
            return ERR_SERVER
        return ERR_BAD_RESPONSE
    if isinstance(exc, httpx.RequestError):
        return ERR_NETWORK
    if isinstance(exc, (KeyError, IndexError, ValueError, TypeError)):
        return ERR_BAD_RESPONSE
    return ERR_UNKNOWN


class LLMClient:
    def __init__(self):
        self.mode = os.getenv("LLM_MODE", "rule")
        self.provider = os.getenv("LLM_PROVIDER", "deepseek").strip().lower()
        self.base_url = os.getenv("LLM_BASE_URL", "").rstrip("/")
        self.api_key = os.getenv("LLM_API_KEY", "none")
        self.model = os.getenv("LLM_MODEL", "chatglm3-6b")
        self.max_retries = int(os.getenv("LLM_MAX_RETRIES", "2"))
        self.retry_backoff = float(os.getenv("LLM_RETRY_BACKOFF", "0.5"))
        self.timeout = float(os.getenv("LLM_TIMEOUT", "30"))
        self._apply_profile()

    def _apply_profile(self):
        # DeepSeek 为默认主模型；显式设置 LLM_BASE_URL/LLM_MODEL 时以配置为准
        if self.provider == "deepseek":
            self.base_url = self.base_url or "https://api.deepseek.com"
            if not os.getenv("LLM_MODEL"):
                self.model = "deepseek-chat"
        elif self.provider == "openai":
            self.base_url = self.base_url or "https://api.openai.com/v1"

    def available(self):
        return self.mode == "api" and bool(self.base_url)

    def _chat_url(self):
        base = self.base_url.rstrip("/")
        if base.endswith("/v1"):
            return f"{base}/chat/completions"
        return f"{base}/v1/chat/completions"

    def _post(self, messages):
        return httpx.post(
            self._chat_url(),
            json={"model": self.model, "messages": messages,
                  "temperature": 0.7, "max_tokens": 512},
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout,
        )

    def chat(self, prompt, system=None):
        """调用大模型；失败或未配置时返回 None（由调用方走检索原文兜底）。"""
        if self.mode != "api":
            return None
        if not self.base_url:
            usage_meter.observe(prompt=prompt, model=self.model, error=ERR_NO_CONFIG)
            return None

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        total_started = time.perf_counter()
        wall_start = time.time()
        text, usage, err = None, None, None
        for attempt in range(self.max_retries + 1):
            try:
                r = self._post(messages)
                r.raise_for_status()
                payload = r.json()
                text = payload["choices"][0]["message"]["content"]
                usage = payload.get("usage") or {}
                if not text:
                    raise ValueError("empty completion")
                err = None
                break
            except Exception as exc:            # noqa: BLE001
                err = _classify(exc)
                if err in RETRYABLE_ERRORS and attempt < self.max_retries:
                    time.sleep(self.retry_backoff * (2 ** attempt))
                    continue
                break

        wall_end = time.time()
        usage_meter.observe(
            prompt=prompt, completion=text, usage=usage, model=self.model,
            latency_ms=(time.perf_counter() - total_started) * 1000, error=err,
        )
        u = usage or {}
        tin = u.get("prompt_tokens") if u.get("prompt_tokens") is not None else usage_meter.estimate_tokens(prompt)
        tout = u.get("completion_tokens") if u.get("completion_tokens") is not None else usage_meter.estimate_tokens(text)
        observability.record_generation(
            name="llm.chat",
            model=self.model,
            prompt_input=messages,
            output_data=text,
            usage={"input": tin, "output": tout, "total": (tin or 0) + (tout or 0)},
            start_time=wall_start,
            end_time=wall_end,
            level="ERROR" if err else "DEFAULT",
            status_message=err,
        )
        return text

    def chat_with_tools(self, messages, tools=None):
        """支持 OpenAI Tool Calling 的对话调用；不可用或失败时返回 None 供上层兜底。"""
        if self.mode != "api":
            return None
        if not self.base_url:
            usage_meter.observe(prompt=json.dumps(messages, ensure_ascii=False),
                                model=self.model, error=ERR_NO_CONFIG)
            return None

        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 768,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"

        started = time.perf_counter()
        wall_start = time.time()
        result, usage, err = None, None, None
        prompt_text = json.dumps({"messages": messages, "tools": tools or []}, ensure_ascii=False)
        for attempt in range(self.max_retries + 1):
            try:
                r = httpx.post(
                    self._chat_url(),
                    json=body,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    timeout=self.timeout,
                )
                r.raise_for_status()
                payload = r.json()
                msg = (payload.get("choices") or [{}])[0].get("message") or {}
                content = msg.get("content") or ""
                tool_calls = msg.get("tool_calls") or []
                if not content and not tool_calls:
                    raise ValueError("empty tool completion")
                usage = payload.get("usage") or {}
                result = {"content": content, "tool_calls": tool_calls}
                err = None
                break
            except Exception as exc:            # noqa: BLE001
                err = _classify(exc)
                if err in RETRYABLE_ERRORS and attempt < self.max_retries:
                    time.sleep(self.retry_backoff * (2 ** attempt))
                    continue
                break

        wall_end = time.time()
        usage_meter.observe(
            prompt=prompt_text,
            completion=(result or {}).get("content") or None,
            usage=usage,
            model=self.model,
            latency_ms=(time.perf_counter() - started) * 1000,
            error=err,
        )
        u = usage or {}
        tin = u.get("prompt_tokens") if u.get("prompt_tokens") is not None else usage_meter.estimate_tokens(prompt_text)
        out_str = json.dumps(result, ensure_ascii=False) if result else ""
        tout = u.get("completion_tokens") if u.get("completion_tokens") is not None else usage_meter.estimate_tokens(out_str)
        observability.record_generation(
            name="llm.chat_with_tools",
            model=self.model,
            prompt_input=messages,
            output_data=result,
            usage={"input": tin, "output": tout, "total": (tin or 0) + (tout or 0)},
            start_time=wall_start,
            end_time=wall_end,
            level="ERROR" if err else "DEFAULT",
            status_message=err,
        )
        return result

    def stream_chat(self, prompt, system=None):
        """流式调用；逐个产出文本增量，结束时上报计量。"""
        if self.mode != "api":
            return
        if not self.base_url:
            usage_meter.observe(prompt=prompt, model=self.model, error=ERR_NO_CONFIG)
            return

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        started = time.perf_counter()
        wall_start = time.time()
        collected = []
        usage = None
        err = None
        try:
            with httpx.stream(
                "POST", self._chat_url(),
                json={"model": self.model, "messages": messages,
                      "temperature": 0.7, "max_tokens": 512, "stream": True},
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=self.timeout,
            ) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except Exception:
                        continue
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                    text = delta.get("content")
                    if text:
                        collected.append(text)
                        yield text
        except Exception as exc:            # noqa: BLE001
            err = _classify(exc)
        finally:
            wall_end = time.time()
            comp = "".join(collected) or None
            usage_meter.observe(
                prompt=prompt, completion=comp,
                usage=usage, model=self.model,
                latency_ms=(time.perf_counter() - started) * 1000, error=err,
            )
            u = usage or {}
            tin = u.get("prompt_tokens") if u.get("prompt_tokens") is not None else usage_meter.estimate_tokens(prompt)
            tout = u.get("completion_tokens") if u.get("completion_tokens") is not None else usage_meter.estimate_tokens(comp)
            observability.record_generation(
                name="llm.stream_chat",
                model=self.model,
                prompt_input=messages,
                output_data=comp,
                usage={"input": tin, "output": tout, "total": (tin or 0) + (tout or 0)},
                start_time=wall_start,
                end_time=wall_end,
                level="ERROR" if err else "DEFAULT",
                status_message=err,
            )


llm = LLMClient()
