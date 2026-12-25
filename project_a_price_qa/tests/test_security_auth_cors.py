# -*- coding: utf-8 -*-
"""项目 A 安全加固单测：API_TOKEN 鉴权、OPTIONS 预检放行与 CORS 白名单。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient

import main  # noqa: E402


def test_api_token_auth_enforcement(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "secret-token-a")
    client = TestClient(main.app)

    # 根健康检查不受 /api/* 鉴权限制
    assert client.get("/").status_code == 200

    # 无口令 / 错口令均返回 401
    r_none = client.get("/api/materials")
    assert r_none.status_code == 401
    assert r_none.json() == {"detail": "unauthorized"}

    r_wrong = client.get("/api/materials", headers={"X-API-Token": "wrong-token"})
    assert r_wrong.status_code == 401

    # X-API-Token 与 Authorization: Bearer 均放行
    r_x = client.get("/api/materials", headers={"X-API-Token": "secret-token-a"})
    assert r_x.status_code == 200

    r_b = client.get("/api/materials", headers={"Authorization": "Bearer secret-token-a"})
    assert r_b.status_code == 200


def test_cors_preflight_allowed_even_with_auth(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "secret-token-a")
    client = TestClient(main.app)

    r = client.options(
        "/api/materials",
        headers={
            "Origin": "http://127.0.0.1:8010",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "X-API-Token",
        },
    )
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == "http://127.0.0.1:8010"


def test_cors_rejects_disallowed_origin():
    client = TestClient(main.app)
    r = client.get("/api/materials", headers={"Origin": "https://evil.example.com"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers


def test_parse_cors_origins_env(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert main._parse_cors_origins() == list(main.DEFAULT_CORS_ORIGINS)

    monkeypatch.setenv("CORS_ORIGINS", " https://a.example.com/ , https://b.example.com ")
    assert main._parse_cors_origins() == ["https://a.example.com", "https://b.example.com"]
