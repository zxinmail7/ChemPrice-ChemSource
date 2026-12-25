# -*- coding: utf-8 -*-
"""轻量 SQLite 会话存储：服务端维护多轮历史，避免依赖前端回传全量 history。"""
import json
import os
import sqlite3
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("SESSION_DB", os.path.join(BASE, "..", "data", "sessions.db"))
MAX_MESSAGES = int(os.getenv("SESSION_MAX_MESSAGES", "20"))

_LOCK = threading.Lock()


def _connect():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS sessions ("
        "session_id TEXT PRIMARY KEY,"
        "messages TEXT NOT NULL,"
        "updated_at REAL NOT NULL)"
    )
    return conn


def get_history(session_id):
    if not session_id:
        return []
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT messages FROM sessions WHERE session_id=?", (session_id,)
        ).fetchone()
        return json.loads(row[0]) if row else []
    finally:
        conn.close()


def append(session_id, role, text):
    if not session_id:
        return
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT messages FROM sessions WHERE session_id=?", (session_id,)
            ).fetchone()
            messages = json.loads(row[0]) if row else []
            messages.append({"role": role, "text": text or ""})
            messages = messages[-MAX_MESSAGES:]
            conn.execute(
                "INSERT INTO sessions(session_id, messages, updated_at) "
                "VALUES(?,?,?) "
                "ON CONFLICT(session_id) DO UPDATE SET "
                "messages=excluded.messages, updated_at=excluded.updated_at",
                (session_id, json.dumps(messages, ensure_ascii=False), time.time()),
            )
            conn.commit()
        finally:
            conn.close()


def reset(session_id):
    if not session_id:
        return
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM sessions WHERE session_id=?", (session_id,))
            conn.commit()
        finally:
            conn.close()
