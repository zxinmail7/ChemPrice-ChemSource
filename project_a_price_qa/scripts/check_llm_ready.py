# -*- coding: utf-8 -*-
"""正式上线前双端 LLM 接入预检脚本（绝不打印任何明文 API Key）。

用法：
  python scripts/check_llm_ready.py          # 离线检查 .env 配置状态
  python scripts/check_llm_ready.py --ping   # 若已配置 Key，额外发送极短连通性探测
"""
import argparse
import os
import sys
import time

import httpx
from dotenv import dotenv_values

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_A_ROOT = os.path.dirname(BASE_DIR)
WORKSPACE_ROOT = os.path.dirname(PROJECT_A_ROOT)
PROJECT_B_ROOT = os.path.join(WORKSPACE_ROOT, "project_b_sourcing_bidding")


def _chat_url(base_url):
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1"):
        return f"{url}/chat/completions"
    return f"{url}/v1/chat/completions"


def _has_real_key(val):
    text = (val or "").strip()
    return bool(text) and text.lower() not in ("none", "null", "your-api-key", "changeme")


def _ping_openai(base_url, api_key, model, timeout=15.0):
    url = _chat_url(base_url)
    t0 = time.perf_counter()
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        resp = client.post(
            url,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "messages": [{"role": "user", "content": "你好，请只回复 OK"}],
                "max_tokens": 8,
                "temperature": 0,
            },
        )
    ms = round((time.perf_counter() - t0) * 1000, 1)
    if resp.status_code != 200:
        return False, ms, f"HTTP {resp.status_code}"
    data = resp.json()
    content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
    return True, ms, content[:40] or "空响应"


def inspect_project_a(env_path, do_ping=False):
    cfg = dotenv_values(env_path) if os.path.exists(env_path) else {}
    mode = (cfg.get("LLM_MODE") or "rule").strip().lower()
    provider = (cfg.get("LLM_PROVIDER") or "deepseek").strip()
    base_url = (cfg.get("LLM_BASE_URL") or "").strip()
    if not base_url and provider.lower() == "deepseek":
        base_url = "https://api.deepseek.com"
    model = (cfg.get("LLM_MODEL") or ("deepseek-chat" if provider.lower() == "deepseek" else "")).strip()
    key = (cfg.get("LLM_API_KEY") or "").strip()
    configured = mode == "api" and _has_real_key(key) and bool(base_url)

    print("=== 项目 A（ask/price）LLM 配置状态 ===")
    print(f"  .env 路径 : {env_path} ({'存在' if os.path.exists(env_path) else '缺失'})")
    print(f"  运行模式  : {'云端/外部 API' if configured else '规则兜底（LLM_MODE=' + mode + '）'}")
    print(f"  接口地址  : {base_url or '(未配置)'}")
    print(f"  模型名称  : {model or '(未配置)'}")
    print(f"  API Key   : {'已配置（已隐藏）' if _has_real_key(key) else '未配置'}")
    if not configured:
        print("  上线切换示例（写入 project_a_price_qa/.env）：")
        print("    LLM_MODE=api")
        print("    LLM_PROVIDER=deepseek")
        print("    LLM_API_KEY=你的真实Key")
        print("    LLM_MODEL=deepseek-chat")
    elif do_ping:
        try:
            ok, ms, msg = _ping_openai(base_url, key, model)
            print(f"  连通探测  : {'PASS' if ok else 'FAIL'} ({ms} ms) | {msg}")
        except Exception as exc:  # noqa: BLE001
            print(f"  连通探测  : FAIL | {type(exc).__name__}: {exc}")


def inspect_project_b(env_path, do_ping=False):
    cfg = dotenv_values(env_path) if os.path.exists(env_path) else {}
    base_url = (cfg.get("LLM_BASE_URL") or "https://api.openai.com/v1").strip()
    model = (cfg.get("LLM_MODEL") or "gpt-4o-mini").strip()
    key = (cfg.get("LLM_API_KEY") or "").strip()
    configured = _has_real_key(key) and bool(base_url)

    print("\n=== 项目 B（sourcing/bidding）LLM 配置状态 ===")
    print(f"  .env 路径 : {env_path} ({'存在' if os.path.exists(env_path) else '缺失'})")
    print(f"  运行模式  : {'云端/外部 API' if configured else '离线规则引擎兜底'}")
    print(f"  接口地址  : {base_url}")
    print(f"  模型名称  : {model}")
    print(f"  API Key   : {'已配置（已隐藏）' if _has_real_key(key) else '未配置'}")
    if not configured:
        print("  上线切换示例（写入 project_b_sourcing_bidding/.env）：")
        print("    LLM_BASE_URL=https://api.deepseek.com/v1")
        print("    LLM_API_KEY=你的真实Key")
        print("    LLM_MODEL=deepseek-chat")
    elif do_ping:
        try:
            ok, ms, msg = _ping_openai(base_url, key, model)
            print(f"  连通探测  : {'PASS' if ok else 'FAIL'} ({ms} ms) | {msg}")
        except Exception as exc:  # noqa: BLE001
            print(f"  连通探测  : FAIL | {type(exc).__name__}: {exc}")


def main():
    ap = argparse.ArgumentParser(description="检查项目 A 与项目 B 的大模型上线配置状态")
    ap.add_argument("--ping", action="store_true", help="对已配置 Key 的服务发起极短连通性探测")
    args = ap.parse_args()
    inspect_project_a(os.path.join(PROJECT_A_ROOT, ".env"), do_ping=args.ping)
    inspect_project_b(os.path.join(PROJECT_B_ROOT, ".env"), do_ping=args.ping)
    return 0


if __name__ == "__main__":
    sys.exit(main())
