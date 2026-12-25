# -*- coding: utf-8 -*-
"""项目 B 安全加固单测：API_TOKEN 鉴权、OPTIONS 预检、CORS 白名单及 price_client 代理/令牌处理。"""
import os
import sys

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import main          # noqa: E402
import price_client  # noqa: E402


def test_api_token_auth_enforcement(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "secret-token-b")
    client = TestClient(main.app)

    assert client.get("/").status_code == 200

    r_none = client.get("/api/agent/status")
    assert r_none.status_code == 401
    assert r_none.json() == {"detail": "unauthorized"}

    r_wrong = client.get("/api/agent/status", headers={"X-API-Token": "wrong-token"})
    assert r_wrong.status_code == 401

    r_x = client.get("/api/agent/status", headers={"X-API-Token": "secret-token-b"})
    assert r_x.status_code == 200

    r_b = client.get("/api/agent/status", headers={"Authorization": "Bearer secret-token-b"})
    assert r_b.status_code == 200


def test_cors_preflight_allowed_even_with_auth(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "secret-token-b")
    client = TestClient(main.app)

    r = client.options(
        "/api/agent/status",
        headers={
            "Origin": "http://127.0.0.1:8020",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "X-API-Token",
        },
    )
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == "http://127.0.0.1:8020"


def test_cors_rejects_disallowed_origin():
    client = TestClient(main.app)
    r = client.get("/api/agent/status", headers={"Origin": "https://evil.example.com"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers


def test_price_client_disables_proxy_and_forwards_token(monkeypatch):
    captured_init = {}

    class DummyClient:
        def __init__(self, **kwargs):
            captured_init.update(kwargs)

    monkeypatch.setattr(price_client, "_client", None)
    monkeypatch.setattr(httpx, "Client", DummyClient)
    c = price_client._get_client()
    assert isinstance(c, DummyClient)
    assert captured_init.get("trust_env") is False

    seen_headers = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"materials": ["甲醇"]}

    class FakeHttp:
        def request(self, method, url, json=None, headers=None):
            seen_headers.update(headers or {})
            return FakeResp()

    monkeypatch.setattr(price_client, "_get_client", lambda: FakeHttp())
    monkeypatch.setattr(price_client, "BASE_URL", "http://127.0.0.1:8010")
    monkeypatch.setattr(price_client, "API_TOKEN", "")
    monkeypatch.setenv("PROJECT_A_API_TOKEN", "cross-service-token")

    status, body = price_client._request("GET", "/api/materials")
    assert status == 200
    assert body == {"materials": ["甲醇"]}
    assert seen_headers.get("X-API-Token") == "cross-service-token"
