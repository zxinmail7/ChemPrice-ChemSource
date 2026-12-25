# -*- coding: utf-8 -*-
"""Pytest 共享夹具：隔离本机 .env 中的真实密钥、模型配置与运行态落盘路径。

目标：
  1. 隔离 API_TOKEN / ADMIN_API_TOKEN，避免配好口令后误伤默认免密单测（鉴权单测仍显式设置 main.API_TOKEN 验证 401）；
  2. 强制离线规则模式（LLM_MODE=rule、LLM_API_KEY=""），防止单测意外调用付费外部 LLM；
  3. 关闭默认工作区 Trace 落盘并将 SESSION_DB / TRACE_DIR 指向 tmp_path，防止单测污染工作区数据。
"""
import sys

import pytest


@pytest.fixture(autouse=True)
def _isolate_test_runtime(monkeypatch, tmp_path):
    # 1. 隔离鉴权口令
    monkeypatch.delenv("API_TOKEN", raising=False)
    monkeypatch.delenv("ADMIN_API_TOKEN", raising=False)
    main_mod = sys.modules.get("main")
    if main_mod is not None:
        if hasattr(main_mod, "API_TOKEN"):
            monkeypatch.setattr(main_mod, "API_TOKEN", "")
        if hasattr(main_mod, "ADMIN_API_TOKEN"):
            monkeypatch.setattr(main_mod, "ADMIN_API_TOKEN", "")

    # 2. 强制离线规则模式，避免单测误调真实外部 API
    monkeypatch.setenv("LLM_MODE", "rule")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_BASE_URL", "")
    llm_mod = sys.modules.get("llm")
    if llm_mod is not None and hasattr(llm_mod, "llm"):
        monkeypatch.setattr(llm_mod.llm, "mode", "rule")
        monkeypatch.setattr(llm_mod.llm, "api_key", "")
        monkeypatch.setattr(llm_mod.llm, "base_url", "")

    # 3. 隔离运行态数据库与追踪日志目录至 tmp_path，不污染工作区
    tmp_db = str(tmp_path / "sessions.db")
    tmp_trace_dir = str(tmp_path / "trace")
    tmp_obs_file = str(tmp_path / "trace" / "observability.jsonl")
    monkeypatch.setenv("SESSION_DB", tmp_db)
    monkeypatch.setenv("TRACE_DIR", tmp_trace_dir)
    monkeypatch.setenv("TRACE_ENABLED", "0")
    monkeypatch.setenv("LOCAL_TRACE_ENABLED", "false")
    monkeypatch.setenv("LOCAL_TRACE_FILE", tmp_obs_file)
    monkeypatch.setenv("LANGFUSE_ENABLED", "false")
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")

    ss_mod = sys.modules.get("session_store")
    if ss_mod is not None and hasattr(ss_mod, "DB_PATH"):
        monkeypatch.setattr(ss_mod, "DB_PATH", tmp_db)

    tl_mod = sys.modules.get("trace_log")
    if tl_mod is not None:
        if hasattr(tl_mod, "TRACE_DIR"):
            monkeypatch.setattr(tl_mod, "TRACE_DIR", tmp_trace_dir)
        if hasattr(tl_mod, "TRACE_ENABLED"):
            monkeypatch.setattr(tl_mod, "TRACE_ENABLED", False)
