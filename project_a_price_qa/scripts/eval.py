# -*- coding: utf-8 -*-
"""接口行为契约评测（本文件为新增）

用法：
    python scripts/eval.py                       # 默认打 http://127.0.0.1:8000
    python scripts/eval.py --base http://127.0.0.1:8010
    python scripts/eval.py --out reports/eval.md

判定规则：
    - severity=blocking 的用例失败 → 退出码 1（可直接当发版门禁）
    - severity=known_gap 的用例失败 → 只记录，不阻断；通过则说明缺口已闭合
    - 顶层字段用 top_keys 做**精确集合匹配**，任一字段增删都会被抓出来

设计原则：只断言结构与行为，不做文本逐字比对（LLM 输出不稳定，逐字比对必然误报）。
"""
import argparse
import json
import os
import re
import statistics
import sys
import time

import httpx

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)

_RX_IDX = re.compile(r"^(\w+)\[(\d+)\]\.(\w+)$")
_RX_LISTFIELD = re.compile(r"^(\w+)\[\]\.(\w+)$")

CREDIT_ORDER = {"AAA": 4, "AA": 3, "A": 2, "BBB": 1}


def resolve(payload, path):
    """从响应体取值，支持 a / a.b.c / a[] / a[0].b / a[].b 四种路径"""
    if not isinstance(payload, dict):
        return None
    # 纯点号路径（不含列表下标）：逐层下钻，用于断言工具网关的 data.*
    if "." in path and "[" not in path:
        cur = payload
        for seg in path.split("."):
            if not isinstance(cur, dict):
                return None
            cur = cur.get(seg)
        return cur
    if path in payload:
        return payload[path]
    m = _RX_LISTFIELD.match(path)
    if m:
        lst = payload.get(m.group(1)) or []
        return [x.get(m.group(2)) if isinstance(x, dict) else None for x in lst]
    m = _RX_IDX.match(path)
    if m:
        lst = payload.get(m.group(1)) or []
        i = int(m.group(2))
        if i >= len(lst):
            return None
        return lst[i].get(m.group(3)) if isinstance(lst[i], dict) else None
    return None


def check(payload, expect):
    """返回失败原因列表；空列表表示通过"""
    fails = []

    if "top_keys" in expect:
        want = sorted(expect["top_keys"])
        got = sorted(payload.keys()) if isinstance(payload, dict) else []
        if want != got:
            only_missing = [k for k in want if k not in got]
            only_extra = [k for k in got if k not in want]
            msg = f"顶层字段不符：缺 {only_missing or '无'}，多 {only_extra or '无'}"
            fails.append(msg)

    for path, n in expect.get("min_len", {}).items():
        v = resolve(payload, path)
        if not isinstance(v, (list, str)):
            fails.append(f"{path} 不是列表/字符串，无法判断长度")
        elif len(v) < n:
            fails.append(f"{path} 长度 {len(v)} < {n}")

    for path, n in expect.get("len_eq", {}).items():
        v = resolve(payload, path)
        if not isinstance(v, (list, str)) or len(v) != n:
            fails.append(f"{path} 长度 {len(v) if isinstance(v,(list,str)) else v} != {n}")

    for path, allowed in expect.get("value_in", {}).items():
        v = resolve(payload, path)
        if v not in allowed:
            fails.append(f"{path}={v!r} 不在允许集合 {allowed}")

    for path, want in expect.get("value_eq", {}).items():
        v = resolve(payload, path)
        if v != want:
            fails.append(f"{path}={v!r} 期望 {want!r}")

    for path, subs in expect.get("contains", {}).items():
        v = resolve(payload, path)
        if not isinstance(v, str):
            fails.append(f"{path} 不是字符串，无法做包含判断")
            continue
        missing = [s for s in subs if s not in v]
        if missing:
            fails.append(f"{path} 缺少内容 {missing}")

    for path, subs in expect.get("excludes", {}).items():
        v = resolve(payload, path)
        if isinstance(v, str):
            hit = [s for s in subs if s in v]
            if hit:
                fails.append(f"{path} 出现不应有的内容 {hit}")

    for path, fields in expect.get("each_has", {}).items():
        lst = resolve(payload, path)
        if not isinstance(lst, list):
            fails.append(f"{path} 不是列表")
            continue
        if not lst:
            continue
        bad = []
        for i, item in enumerate(lst):
            if not isinstance(item, dict):
                bad.append(f"[{i}] 非对象")
                continue
            miss = [f for f in fields if f not in item]
            if miss:
                bad.append(f"[{i}] 缺 {miss}")
        if bad:
            fails.append(f"{path} 元素字段缺失：{bad[:3]}")

    for path, allowed in expect.get("each_in", {}).items():
        vals = resolve(payload, path)
        if not isinstance(vals, list):
            fails.append(f"{path} 解析失败")
            continue
        bad = sorted({v for v in vals if v not in allowed})
        if bad:
            fails.append(f"{path} 出现非法值 {bad[:5]}")

    for path, enabled in expect.get("each_in_str", {}).items():
        if not enabled:
            continue
        lst = resolve(payload, path)
        if not isinstance(lst, list):
            fails.append(f"{path} 不是列表")
        elif any(not isinstance(x, str) for x in lst):
            fails.append(f"{path} 存在非字符串元素")

    for path, want in expect.get("each_eq", {}).items():
        vals = resolve(payload, path)
        if not isinstance(vals, list):
            fails.append(f"{path} 解析失败")
            continue
        bad = [v for v in vals if v != want]
        if bad:
            fails.append(f"{path} 出现非 {want!r} 的值 {bad[:3]}")

    for path, field in expect.get("sorted_desc", {}).items():
        lst = resolve(payload, path)
        if not isinstance(lst, list) or not lst:
            fails.append(f"{path} 为空，无法判断排序")
            continue
        try:
            seq = [float(x.get(field)) for x in lst]
        except Exception:
            fails.append(f"{path}[].{field} 不是数值")
            continue
        if any(seq[i] < seq[i + 1] for i in range(len(seq) - 1)):
            fails.append(f"{path} 未按 {field} 降序：{seq}")

    for spec in expect.get("sorted_desc_by_credit", []):
        lst = resolve(payload, spec["path"])
        if not isinstance(lst, list):
            fails.append(f"{spec['path']} 解析失败")
            continue
        seq = [CREDIT_ORDER.get(x.get("credit_rating"), 0) for x in lst]
        if any(seq[i] < seq[i + 1] for i in range(len(seq) - 1)):
            fails.append(f"{spec['path']} 未按信用等级降序：{seq}")

    for path, n in expect.get("gt", {}).items():
        v = resolve(payload, path)
        try:
            if float(v) <= float(n):
                fails.append(f"{path}={v} 未大于 {n}")
        except Exception:
            fails.append(f"{path}={v!r} 不可比较")

    return fails


def build_request(case):
    method, path = case["endpoint"].split(" ", 1)
    params = case.get("query")
    body = case.get("input")
    return method.upper(), path, params, body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8010")
    ap.add_argument("--golden", default=os.path.join(ROOT, "data", "golden.json"))
    ap.add_argument("--out", default="")
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    with open(args.golden, encoding="utf-8") as f:
        suite = json.load(f)
    cases = suite["cases"]

    client = httpx.Client(base_url=args.base, timeout=args.timeout)
    rows, lat_by_ep = [], {}

    for c in cases:
        method, path, params, body = build_request(c)
        t0 = time.perf_counter()
        try:
            if method == "GET":
                resp = client.get(path, params=params)
            else:
                resp = client.post(path, json=body)
            dt = (time.perf_counter() - t0) * 1000
            payload = resp.json()
            err = None
        except Exception as e:
            dt = (time.perf_counter() - t0) * 1000
            resp, payload, err = None, None, f"请求异常：{type(e).__name__} {e}"

        key = f"{method} {path}"
        lat_by_ep.setdefault(key, []).append(round(dt, 1))

        expect = c["expect"]
        fails = []
        if err:
            fails = [err]
        else:
            want_status = expect.get("status", 200)
            if resp.status_code != want_status:
                fails.append(f"状态码 {resp.status_code} != {want_status}")
            else:
                fails = check(payload, expect)

        rows.append({"id": c["id"], "endpoint": key, "severity": c["severity"],
                     "ok": not fails, "fails": fails, "ms": round(dt, 1),
                     "note": c.get("note", "")})

    blocking = [r for r in rows if r["severity"] == "blocking"]
    gaps = [r for r in rows if r["severity"] == "known_gap"]
    b_pass = sum(1 for r in blocking if r["ok"])
    b_total = len(blocking)
    rate = (b_pass / b_total * 100) if b_total else 100.0

    print(f"\n=== 接口契约评测 @ {args.base} ===")
    for r in rows:
        if r["ok"]:
            mark = "PASS"
        else:
            mark = "FAIL" if r["severity"] == "blocking" else "GAP "
        print(f"  [{mark}] {r['id']:4} {r['endpoint']:34} {r['ms']:8.1f} ms")
        if not r["ok"]:
            for f in r["fails"]:
                print(f"         └─ {f}")

    print(f"\n门禁用例：{b_pass}/{b_total} 通过，通过率 {rate:.1f}%")
    if gaps:
        g_ok = sum(1 for r in gaps if r["ok"])
        print(f"已知缺口：{len(gaps)} 条，其中 {g_ok} 条当前已通过、{len(gaps)-g_ok} 条仍失败")

    # ---- 写 markdown 报告 ----
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        lines = [f"# 接口契约评测报告", "",
                 f"- 目标：`{args.base}`",
                 f"- 时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
                 f"- 门禁用例通过率：**{rate:.1f}%**（{b_pass}/{b_total}）",
                 f"- 门禁线：85%（低于即非零退出）", "",
                 "| 用例 | 接口 | 级别 | 结果 | 耗时(ms) | 说明 |", "|---|---|---|---|---|---|"]
        for r in rows:
            res = "通过" if r["ok"] else ("失败" if r["severity"] == "blocking" else "缺口")
            lines.append(f"| {r['id']} | `{r['endpoint']}` | {r['severity']} | {res} | {r['ms']} | {r['note']} |")
        bad = [r for r in rows if not r["ok"]]
        if bad:
            lines += ["", "## 失败明细", ""]
            for r in bad:
                lines.append(f"- **{r['id']}** `{r['endpoint']}`：{'；'.join(r['fails'])}")
        lines += ["", "## 接口耗时（本轮单次调用）", "", "| 接口 | 最小 | 中位 | 最大 | 次数 |", "|---|---|---|---|---|"]
        for ep, arr in lat_by_ep.items():
            lines.append(f"| `{ep}` | {min(arr)} | {statistics.median(arr)} | {max(arr)} | {len(arr)} |")
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        print(f"\n  报告已写入 {args.out}")

    return 1 if rate < 85.0 else 0


if __name__ == "__main__":
    sys.exit(main())
