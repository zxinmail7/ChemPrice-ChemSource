# -*- coding: utf-8 -*-
"""项目 B 轻量 SQLite 会话与长任务断点续跑存储（独立存在于项目 B 内）。

表结构：
  1. task_runs：记录每次采购编排任务的 run_id、session_id、原始 query、计划、上下文快照、
     最终结果、告警和状态（running / completed / failed）。
  2. task_steps：按 step_id 逐步骤落盘执行状态（done / degraded / skipped / error）、
     耗时、摘要、尝试次数与上下文增量（context_patch）。

断点续跑能力：
  - 某一步失败或中途中断后，可携同一 run_id + resume=True 重新执行；
  - 已成功的步骤（done / degraded / skipped）直接复用已落盘的 context_patch，
    仅重跑失败或尚未执行的步骤，避免重复调用外部接口或重复生成。
"""
import json
import os
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("SESSION_DB", os.path.join(BASE, "..", "data", "b_sessions.db"))

_LOCK = threading.Lock()
_REUSABLE_STATUSES = ("done",)
MAX_STORED_RUNS = int(os.getenv("SESSION_MAX_RUNS", "100") or 100)


def _prune_old_runs(conn: sqlite3.Connection) -> None:
    """保留最近 MAX_STORED_RUNS 条任务记录，防止 SQLite 数据库无限膨胀。"""
    limit = max(10, int(os.getenv("SESSION_MAX_RUNS", str(MAX_STORED_RUNS)) or MAX_STORED_RUNS))
    stale = conn.execute(
        "SELECT run_id FROM task_runs ORDER BY updated_at DESC LIMIT -1 OFFSET ?",
        (limit,),
    ).fetchall()
    if stale:
        stale_ids = [(r["run_id"],) for r in stale]
        conn.executemany("DELETE FROM task_steps WHERE run_id=?", stale_ids)
        conn.executemany("DELETE FROM task_runs WHERE run_id=?", stale_ids)


def _db_path() -> str:
    env_val = os.getenv("SESSION_DB", "").strip()
    return env_val or DB_PATH


def _connect() -> sqlite3.Connection:
    path = _db_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS task_runs ("
        "run_id TEXT PRIMARY KEY,"
        "session_id TEXT,"
        "query TEXT NOT NULL,"
        "task_type TEXT,"
        "mode TEXT,"
        "status TEXT NOT NULL,"
        "plan_json TEXT,"
        "context_json TEXT,"
        "result_json TEXT,"
        "warnings_json TEXT,"
        "error_message TEXT,"
        "created_at REAL NOT NULL,"
        "updated_at REAL NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS task_steps ("
        "run_id TEXT NOT NULL,"
        "step_id TEXT NOT NULL,"
        "title TEXT,"
        "tool TEXT NOT NULL,"
        "status TEXT NOT NULL,"
        "duration_ms REAL,"
        "summary TEXT,"
        "input_json TEXT,"
        "output_json TEXT,"
        "context_patch_json TEXT,"
        "attempts INTEGER NOT NULL DEFAULT 1,"
        "error_message TEXT,"
        "updated_at REAL NOT NULL,"
        "PRIMARY KEY (run_id, step_id))"
    )
    return conn


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _loads(raw: Optional[str], default: Any = None) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def create_run(
    query: str,
    plan: Optional[Dict[str, Any]] = None,
    mode: str = "rule_fallback",
    session_id: Optional[str] = None,
    run_id: Optional[str] = None,
    warnings: Optional[List[str]] = None,
) -> str:
    """创建或更新一条长任务运行记录，返回 run_id。"""
    rid = (run_id or "").strip() or f"run_{uuid.uuid4().hex[:12]}"
    now = time.time()
    task_type = (plan or {}).get("task_type") or ""
    with _LOCK:
        conn = _connect()
        try:
            existing = conn.execute(
                "SELECT run_id FROM task_runs WHERE run_id=?", (rid,)
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE task_runs SET status=?, mode=?, task_type=?, "
                    "plan_json=COALESCE(?, plan_json), warnings_json=?, "
                    "error_message=NULL, updated_at=? WHERE run_id=?",
                    (
                        "running",
                        mode,
                        task_type,
                        _dumps(plan) if plan is not None else None,
                        _dumps(warnings or []),
                        now,
                        rid,
                    ),
                )
            else:
                conn.execute(
                    "INSERT INTO task_runs("
                    "run_id, session_id, query, task_type, mode, status, "
                    "plan_json, context_json, result_json, warnings_json, "
                    "error_message, created_at, updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        rid,
                        session_id,
                        query or "",
                        task_type,
                        mode,
                        "running",
                        _dumps(plan) if plan is not None else None,
                        _dumps({}),
                        None,
                        _dumps(warnings or []),
                        None,
                        now,
                        now,
                    ),
                )
            _prune_old_runs(conn)
            conn.commit()
        finally:
            conn.close()
    return rid


def record_step(
    run_id: str,
    step_rec: Dict[str, Any],
    context_patch: Optional[Dict[str, Any]] = None,
    error_message: Optional[str] = None,
) -> None:
    """落盘单步执行结果，并把该步产出的上下文增量合并到 task_runs.context_json。"""
    if not run_id:
        return
    now = time.time()
    step_id = str(step_rec.get("step_id") or "")
    if not step_id:
        return
    with _LOCK:
        conn = _connect()
        try:
            prev = conn.execute(
                "SELECT attempts FROM task_steps WHERE run_id=? AND step_id=?",
                (run_id, step_id),
            ).fetchone()
            attempts = (int(prev["attempts"]) + 1) if prev else 1
            conn.execute(
                "INSERT INTO task_steps("
                "run_id, step_id, title, tool, status, duration_ms, summary, "
                "input_json, output_json, context_patch_json, attempts, error_message, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(run_id, step_id) DO UPDATE SET "
                "title=excluded.title, tool=excluded.tool, status=excluded.status, "
                "duration_ms=excluded.duration_ms, summary=excluded.summary, "
                "input_json=excluded.input_json, output_json=excluded.output_json, "
                "context_patch_json=excluded.context_patch_json, attempts=excluded.attempts, "
                "error_message=excluded.error_message, updated_at=excluded.updated_at",
                (
                    run_id,
                    step_id,
                    step_rec.get("title") or "",
                    step_rec.get("tool") or "",
                    step_rec.get("status") or "done",
                    step_rec.get("duration_ms"),
                    step_rec.get("summary") or "",
                    _dumps(step_rec.get("input_summary") or {}),
                    _dumps(step_rec.get("output_summary") or {}),
                    _dumps(context_patch or {}),
                    attempts,
                    error_message,
                    now,
                ),
            )
            if context_patch:
                row = conn.execute(
                    "SELECT context_json FROM task_runs WHERE run_id=?", (run_id,)
                ).fetchone()
                if row:
                    cur_ctx = _loads(row["context_json"], {}) or {}
                    cur_ctx.update(context_patch)
                    conn.execute(
                        "UPDATE task_runs SET context_json=?, updated_at=? WHERE run_id=?",
                        (_dumps(cur_ctx), now, run_id),
                    )
            conn.commit()
        finally:
            conn.close()


def finish_run(
    run_id: str,
    status: str = "completed",
    result: Optional[Dict[str, Any]] = None,
    warnings: Optional[List[str]] = None,
    error_message: Optional[str] = None,
) -> None:
    """更新任务最终状态与产出结果。"""
    if not run_id:
        return
    now = time.time()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                "UPDATE task_runs SET status=?, result_json=?, warnings_json=?, "
                "error_message=?, updated_at=? WHERE run_id=?",
                (
                    status,
                    _dumps(result) if result is not None else None,
                    _dumps(warnings or []),
                    error_message,
                    now,
                    run_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()


def get_run(run_id: str) -> Optional[Dict[str, Any]]:
    """读取单次任务及其全部分步记录。"""
    if not run_id:
        return None
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM task_runs WHERE run_id=?", (run_id,)
        ).fetchone()
        if not row:
            return None
        step_rows = conn.execute(
            "SELECT * FROM task_steps WHERE run_id=? ORDER BY step_id ASC",
            (run_id,),
        ).fetchall()
        steps = []
        for s in step_rows:
            steps.append({
                "step_id": s["step_id"],
                "title": s["title"],
                "tool": s["tool"],
                "status": s["status"],
                "duration_ms": s["duration_ms"],
                "summary": s["summary"],
                "input_summary": _loads(s["input_json"], {}),
                "output_summary": _loads(s["output_json"], {}),
                "context_patch": _loads(s["context_patch_json"], {}),
                "attempts": int(s["attempts"]),
                "error_message": s["error_message"],
            })
        return {
            "run_id": row["run_id"],
            "session_id": row["session_id"],
            "query": row["query"],
            "task_type": row["task_type"],
            "mode": row["mode"],
            "status": row["status"],
            "plan": _loads(row["plan_json"], None),
            "context": _loads(row["context_json"], {}),
            "result": _loads(row["result_json"], None),
            "warnings": _loads(row["warnings_json"], []),
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "steps": steps,
        }
    finally:
        conn.close()


def completed_steps(run_id: str) -> Dict[str, Dict[str, Any]]:
    """返回指定 run_id 中已完成且可复用的步骤字典（key=step_id）。"""
    run = get_run(run_id)
    if not run:
        return {}
    return {
        s["step_id"]: s
        for s in run.get("steps") or []
        if s.get("status") in _REUSABLE_STATUSES
    }


def list_runs(session_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    """列出最近的任务运行摘要。"""
    safe_limit = max(1, min(int(limit or 20), 100))
    conn = _connect()
    try:
        if session_id:
            rows = conn.execute(
                "SELECT run_id, session_id, query, task_type, mode, status, created_at, updated_at "
                "FROM task_runs WHERE session_id=? ORDER BY updated_at DESC LIMIT ?",
                (session_id, safe_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT run_id, session_id, query, task_type, mode, status, created_at, updated_at "
                "FROM task_runs ORDER BY updated_at DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def reset_run(run_id: str) -> None:
    """删除指定 run_id 的任务与步骤记录。"""
    if not run_id:
        return
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM task_steps WHERE run_id=?", (run_id,))
            conn.execute("DELETE FROM task_runs WHERE run_id=?", (run_id,))
            conn.commit()
        finally:
            conn.close()
