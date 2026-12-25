# -*- coding: utf-8 -*-
"""项目 B → 项目 A 行情客户端的降级行为（不发真实网络请求）。"""
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import price_client  # noqa: E402

KEYS = {"material", "available", "source", "profile", "forecast", "fetched_at", "error"}


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    monkeypatch.setattr(price_client, "BASE_URL", "http://project-a.test")
    monkeypatch.setattr(price_client, "_down_until", 0.0)


def test_not_configured():
    price_client.BASE_URL = ""
    r = price_client.market("甲醇")
    assert set(r) == KEYS
    assert r["available"] is False and r["error"] == "project_a_not_configured"
    assert price_client.materials() is None


def test_network_failure_degrades_and_cools_down(monkeypatch):
    calls = []

    class Refused:
        def request(self, *a, **k):
            calls.append(1)
            raise httpx.ConnectError("refused")

    monkeypatch.setattr(price_client, "_get_client", lambda: Refused())
    r = price_client.market("甲醇")
    assert r["available"] is False and r["error"] == "project_a_unreachable"
    # 冷静期内再次调用不再发请求
    price_client.market("甲醇")
    assert len(calls) == 1


def test_unauthorized_and_unknown_material(monkeypatch):
    monkeypatch.setattr(price_client, "_request", lambda *a, **k: (401, {"detail": "unauthorized"}))
    assert price_client.market("甲醇")["error"] == "project_a_unauthorized"
    monkeypatch.setattr(price_client, "_request", lambda *a, **k: (404, {"detail": {}}))
    assert price_client.market("稀土")["error"] == "unknown_material"


def test_success_merges_profile_and_forecast(monkeypatch):
    profile = {"material": "甲醇", "unit": "元/吨", "latest_price": 2523.9}
    forecast = {"material": "甲醇", "predict_next": 2498.4}
    monkeypatch.setattr(price_client, "_request",
                        lambda m, p, j=None: (200, profile) if m == "GET" else (200, {"ok": True, "data": forecast}))
    r = price_client.market("甲醇")
    assert set(r) == KEYS
    assert r["available"] is True and r["source"] == "project_a"
    assert r["profile"] == profile and r["forecast"] == forecast and r["error"] is None
