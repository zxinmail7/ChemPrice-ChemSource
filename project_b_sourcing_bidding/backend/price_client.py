# -*- coding: utf-8 -*-
"""项目 B → 项目 A 行情客户端。

约定（见 交付/接口文档.md）：
  - 只有 B 调 A，A 不调 B；协议为 HTTP + JSON，无中间件
  - A 的地址与令牌来自 .env：PROJECT_A_URL / PROJECT_A_API_TOKEN / PROJECT_A_TIMEOUT
  - 失败立即降级、不重试；网络不通后 30 秒内不再请求 A（避免每次都白等超时）
  - 所有函数不抛异常，调用方只需看返回值
"""
import os
import threading
import time
from datetime import datetime
from urllib.parse import quote

import httpx

import trace_log

BASE_URL = os.getenv("PROJECT_A_URL", "").strip().rstrip("/")
API_TOKEN = os.getenv("PROJECT_A_API_TOKEN", "").strip()
TIMEOUT = float(os.getenv("PROJECT_A_TIMEOUT", "3"))
COOLDOWN = 30.0            # 秒

ERR_NOT_CONFIGURED = "project_a_not_configured"
ERR_UNREACHABLE = "project_a_unreachable"
ERR_UNAUTHORIZED = "project_a_unauthorized"
ERR_UNKNOWN_MATERIAL = "unknown_material"
ERR_A_ERROR = "project_a_error"

_lock = threading.Lock()
_down_until = 0.0         # 网络失败后的冷静期截止时刻（epoch）
_client = None            # 复用同一个 HTTP 客户端：新建客户端有固定开销，且可复用连接


def _get_client():
    global _client
    if _client is None:
        # 禁用环境变量代理继承，避免本机系统代理拦截内网 127.0.0.1:8010 请求
        _client = httpx.Client(timeout=TIMEOUT, trust_env=False)
    return _client


def configured():
    """是否配置了项目 A 地址"""
    return bool(BASE_URL)


def _in_cooldown():
    with _lock:
        return time.time() < _down_until


def _mark_down():
    global _down_until
    with _lock:
        _down_until = time.time() + COOLDOWN


def _request(method, path, json_body=None):
    """调用项目 A。返回 (HTTP 状态码, JSON 或 None)；网络不通 / 超时返回 (None, None)。"""
    token = API_TOKEN or os.getenv("PROJECT_A_API_TOKEN", "").strip()
    headers = {"X-API-Token": token} if token else {}
    started = time.perf_counter()
    try:
        resp = _get_client().request(method, BASE_URL + path, json=json_body, headers=headers)
    except httpx.HTTPError:
        _mark_down()
        try:
            trace_log.record(f"project_a:{path}", status=0,
                             duration_ms=(time.perf_counter() - started) * 1000)
        except Exception:
            pass
        return None, None
    if resp.status_code >= 500:
        _mark_down()
    try:
        body = resp.json()
    except Exception:
        body = None
    try:
        trace_log.record(f"project_a:{path}", status=resp.status_code,
                         duration_ms=(time.perf_counter() - started) * 1000)
    except Exception:
        pass
    return resp.status_code, body


def _classify(status, body):
    """把 A 的响应映射成接口文档约定的 error 值；成功返回 None"""
    if status is None:
        return ERR_UNREACHABLE
    if status == 401:
        return ERR_UNAUTHORIZED
    if status == 404:
        return ERR_UNKNOWN_MATERIAL
    if status != 200 or not isinstance(body, dict):
        return ERR_A_ERROR
    return None


def materials():
    """原料列表（来自 A）。拿不到时返回 None，由调用方回退本地数据。"""
    if not configured() or _in_cooldown():
        return None
    status, body = _request("GET", "/api/materials")
    if status == 200 and isinstance(body, dict) and isinstance(body.get("materials"), list):
        return body["materials"]
    return None


def market(material, days=30):
    """行情：原料参数（A 的 2.2）+ 价格预测（A 的 2.3）。

    始终返回固定 7 个键：material / available / source / profile / forecast / fetched_at / error
    """
    out = {"material": material, "available": False, "source": "none",
           "profile": None, "forecast": None, "fetched_at": None, "error": None}

    def fail(code):
        out["error"] = code
        return out

    if not configured():
        return fail(ERR_NOT_CONFIGURED)
    if _in_cooldown():
        return fail(ERR_UNREACHABLE)

    status, body = _request("GET", f"/api/materials/{quote(material, safe='')}")
    err = _classify(status, body)
    if err:
        return fail(err)
    profile = body
    if profile.get("latest_price") is None:
        return fail(ERR_A_ERROR)

    status, body = _request("POST", "/api/tools/predict_price",
                            {"material": material, "days": days})
    err = _classify(status, body)
    if err:
        return fail(err)
    forecast = body.get("data")
    if not isinstance(forecast, dict) or forecast.get("predict_next") is None:
        return fail(ERR_A_ERROR)

    global _down_until
    with _lock:
        _down_until = 0.0
    out.update({"available": True, "source": "project_a", "profile": profile,
                "forecast": forecast,
                "fetched_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")})
    return out
