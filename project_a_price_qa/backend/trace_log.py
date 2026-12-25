# -*- coding: utf-8 -*-
"""非阻塞留痕模块（A/B 独立维护，保持接口、字段与轮转策略一致）。

特性：
  1. 请求路径内只做 queue.put_nowait()，微秒级返回，绝不阻塞、绝不抛异常；
  2. 后台 daemon 线程按批追加写入统一目录 TRACE_DIR（默认 data/trace/）；
  3. 支持按天分文件（agent_trace-YYYYMMDD.jsonl）+ 按单文件上限轮转（TRACE_MAX_MB，默认 20MB）
     + 按保留天数自动清理过期日志（TRACE_RETENTION_DAYS，默认 14 天）；
  4. 进程退出时 atexit 尽力刷出队列残留。
"""
import atexit
import json
import os
import queue
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
TRACE_DIR = os.getenv("TRACE_DIR", os.path.join(BASE, "..", "data", "trace"))
TRACE_ENABLED = os.getenv("TRACE_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")
QUEUE_MAX = int(os.getenv("TRACE_QUEUE_MAX", "5000"))
BATCH_MAX = int(os.getenv("TRACE_BATCH_MAX", "64"))
FLUSH_INTERVAL = float(os.getenv("TRACE_FLUSH_INTERVAL", "0.5"))
INPUT_MAX_CHARS = int(os.getenv("TRACE_INPUT_MAX_CHARS", "120"))
TRACE_MAX_BYTES = int(float(os.getenv("TRACE_MAX_MB", "20") or 20) * 1024 * 1024)
TRACE_RETENTION_DAYS = int(os.getenv("TRACE_RETENTION_DAYS", "14") or 14)

_q = queue.Queue(maxsize=QUEUE_MAX)
_lock = threading.Lock()
_dropped = 0
_written = 0
_flush_errors = 0
_started = False
_stop = threading.Event()
_last_cleanup_day = ""


def _ensure_started():
    global _started
    with _lock:
        if _started:
            return
        _started = True
    t = threading.Thread(target=_worker, name="trace-flusher", daemon=True)
    t.start()
    atexit.register(_shutdown)


def _digest(text, limit=INPUT_MAX_CHARS):
    """入参摘要：截断，避免把长文写进留痕。"""
    if text is None:
        return ""
    s = str(text).replace("\n", " ").strip()
    return s if len(s) <= limit else s[:limit] + "…"


def _rotate_if_needed(path):
    """单文件超过 TRACE_MAX_BYTES 时执行体积轮转（.1 / .2 ...）。"""
    if TRACE_MAX_BYTES <= 0 or not os.path.isfile(path):
        return
    try:
        if os.path.getsize(path) < TRACE_MAX_BYTES:
            return
        idx = 1
        base, ext = os.path.splitext(path)
        while os.path.exists(f"{base}.{idx}{ext}") and idx < 99:
            idx += 1
        os.replace(path, f"{base}.{idx}{ext}")
    except OSError:
        pass


def _cleanup_expired():
    """按 TRACE_RETENTION_DAYS 清理过期 JSONL 追踪文件（每天最多执行一次）。"""
    global _last_cleanup_day
    if TRACE_RETENTION_DAYS <= 0 or not os.path.isdir(TRACE_DIR):
        return
    today = time.strftime("%Y%m%d")
    if _last_cleanup_day == today:
        return
    _last_cleanup_day = today
    cutoff = time.time() - TRACE_RETENTION_DAYS * 86400
    try:
        for fn in os.listdir(TRACE_DIR):
            if not fn.endswith(".jsonl"):
                continue
            fp = os.path.join(TRACE_DIR, fn)
            try:
                if os.path.isfile(fp) and os.path.getmtime(fp) < cutoff:
                    os.remove(fp)
            except OSError:
                continue
    except OSError:
        pass


def record(endpoint, status=200, duration_ms=None, tier=None, reason=None,
           question=None, extra=None):
    """记录一次调用（非阻塞，仅入队）。"""
    if not TRACE_ENABLED:
        return
    if not _started:
        _ensure_started()
    try:
        item = {
            "epoch": round(time.time(), 3),
            "endpoint": endpoint,
            "status": status,
            "duration_ms": round(duration_ms, 2) if duration_ms is not None else None,
            "tier": tier,
            "route_reason": reason,
            "q": _digest(question) if question else None,
            "pid": os.getpid(),
        }
        if extra:
            for k, v in extra.items():
                item[k] = _digest(v) if isinstance(v, str) else v
        _q.put_nowait(item)
    except queue.Full:
        global _dropped
        with _lock:
            _dropped += 1
    except Exception:
        pass


def _flush(batch):
    global _written, _flush_errors
    if not batch:
        return
    try:
        os.makedirs(TRACE_DIR, exist_ok=True)
        _cleanup_expired()
        path = os.path.join(TRACE_DIR, f"agent_trace-{time.strftime('%Y%m%d')}.jsonl")
        _rotate_if_needed(path)
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            for item in batch:
                ts = time.strftime(
                    "%Y-%m-%dT%H:%M:%S",
                    time.localtime(item.get("epoch") or time.time()),
                )
                row = {"ts": ts}
                row.update(item)
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        with _lock:
            _written += len(batch)
    except Exception:
        with _lock:
            _flush_errors += 1


def _worker():
    while not _stop.is_set():
        batch = []
        try:
            batch.append(_q.get(timeout=FLUSH_INTERVAL))
        except queue.Empty:
            continue
        deadline = time.time() + 0.05
        while len(batch) < BATCH_MAX:
            try:
                batch.append(_q.get_nowait())
            except queue.Empty:
                if time.time() >= deadline:
                    break
                time.sleep(0.002)
        _flush(batch)


def _shutdown():
    _stop.set()
    rest = []
    try:
        while len(rest) < QUEUE_MAX:
            rest.append(_q.get_nowait())
    except queue.Empty:
        pass
    _flush(rest)


def stats():
    return {
        "enabled": TRACE_ENABLED,
        "queued": _q.qsize(),
        "written": _written,
        "dropped": _dropped,
        "flush_errors": _flush_errors,
        "dir": TRACE_DIR,
        "max_mb": round(TRACE_MAX_BYTES / (1024 * 1024), 2),
        "retention_days": TRACE_RETENTION_DAYS,
    }


def recent(limit=20):
    """读取最近 N 条留痕（供自检脚本使用）。"""
    if not os.path.isdir(TRACE_DIR):
        return []
    files = sorted(f for f in os.listdir(TRACE_DIR) if f.startswith("agent_trace-") and f.endswith(".jsonl"))
    rows = []
    for fn in reversed(files):
        with open(os.path.join(TRACE_DIR, fn), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        if len(rows) >= limit:
            break
    return rows[-limit:]
