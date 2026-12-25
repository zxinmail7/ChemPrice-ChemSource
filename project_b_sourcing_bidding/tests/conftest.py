# -*- coding: utf-8 -*-
"""Pytest 共享夹具：隔离本机 .env 中的真实 API_TOKEN，
避免用户按安全规范配好口令后误伤默认免密单测（鉴权单测仍显式设置 main.API_TOKEN 验证 401）。
"""
import sys

import pytest


@pytest.fixture(autouse=True)
def _isolate_env_api_token(monkeypatch):
    monkeypatch.delenv("API_TOKEN", raising=False)
    mod = sys.modules.get("main")
    if mod is not None and hasattr(mod, "API_TOKEN"):
        monkeypatch.setattr(mod, "API_TOKEN", "")
