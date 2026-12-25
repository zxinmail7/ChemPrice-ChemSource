# -*- coding: utf-8 -*-
"""本地全链路追踪查看脚本（免注册，直接读取 logs/traces.jsonl）。

用法：
  python scripts/view_traces.py           # 查看最近 5 条对话追踪
  python scripts/view_traces.py -n 10     # 查看最近 10 条
  python scripts/view_traces.py --full    # 不截断，打印完整 Prompt 与工具输出
"""
import argparse
import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)


def _short(obj, limit=180, full=False):
    if obj is None:
        return "-"
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    s = s.replace("\r\n", " ").replace("\n", " ")
    if full or len(s) <= limit:
        return s
    return s[:limit] + "…"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    default_trace = os.path.join(ROOT, "data", "trace", "traces.jsonl")
    legacy_trace = os.path.join(ROOT, "logs", "traces.jsonl")
    if not os.path.isfile(default_trace) and os.path.isfile(legacy_trace):
        default_trace = legacy_trace

    ap = argparse.ArgumentParser(description="查看本地全链路追踪（data/trace/traces.jsonl）")
    ap.add_argument("-n", "--limit", type=int, default=5, help="显示最近 N 条（默认 5）")
    ap.add_argument("--file", default=default_trace, help="追踪文件路径")
    ap.add_argument("--full", action="store_true", help="打印完整 Prompt 与入参/出参，不做截断")
    args = ap.parse_args()

    path = args.file if os.path.isabs(args.file) else os.path.join(ROOT, args.file)
    if not os.path.isfile(path):
        print(f"暂未找到追踪文件：{path}")
        print("请先启动服务或跑一次测试/对话后，再执行本脚本查看。")
        return 0

    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue

    if not rows:
        print(f"追踪文件为空：{path}")
        return 0

    recent = list(reversed(rows[-max(1, args.limit):]))
    print(f"\n=== 本地全链路追踪（共 {len(rows)} 条，展示最近 {len(recent)} 条） ===")
    print(f"文件：{path}\n")

    for idx, tr in enumerate(recent, 1):
        tok = tr.get("token_usage") or {}
        print(f"[{idx}] {tr.get('timestamp')} | {tr.get('name')} | trace_id={tr.get('trace_id')}")
        print(f"    会话: {tr.get('session_id') or '-'} | 总耗时: {tr.get('duration_ms')} ms | "
              f"Token: in={tok.get('input', 0)} out={tok.get('output', 0)} total={tok.get('total', 0)}")
        print(f"    用户输入: {_short(tr.get('input'), 160, args.full)}")
        print(f"    最终回答: {_short(tr.get('output'), 200, args.full)}")

        spans = tr.get("spans") or []
        if spans:
            print("    执行节点 (Spans):")
            for sp in spans:
                lvl = f" [{sp.get('level')}]" if sp.get("level") not in (None, "DEFAULT") else ""
                print(f"      - {sp.get('name')}{lvl} ({sp.get('duration_ms')} ms)")
                print(f"        入参: {_short(sp.get('input'), 140, args.full)}")
                print(f"        出参: {_short(sp.get('output'), 160, args.full)}")

        gens = tr.get("generations") or []
        if gens:
            print("    大模型调用 (Generations):")
            for g in gens:
                u = g.get("usage") or {}
                print(f"      - {g.get('name')} model={g.get('model')} ({g.get('duration_ms')} ms) "
                      f"tokens={u.get('total', 0)}")
                print(f"        Prompt: {_short(g.get('input'), 180, args.full)}")
                print(f"        输出:   {_short(g.get('output'), 180, args.full)}")
                if g.get("status_message"):
                    print(f"        状态:   {g.get('status_message')}")
        print("-" * 78)

    return 0


if __name__ == "__main__":
    sys.exit(main())
