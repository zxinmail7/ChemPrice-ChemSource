# -*- coding: utf-8 -*-
"""项目 B 成本归因统计脚本（离线读本地追踪 JSONL，零外部依赖）。

用法：
  python scripts/cost_report.py
  python scripts/cost_report.py --date 20261222 --price-in 2 --price-out 8
  python scripts/cost_report.py --out docs/成本报告快照.md

口径说明：
  - 优先读取 data/trace/observability-*.jsonl 中的实测 prompt_tokens / completion_tokens；
  - 离线规则模式（mode=rule_fallback）未调大模型，Token 恒为 0；
  - --price-in / --price-out 仅用于按指定单价（元/百万 Token）做假想成本折算，不篡改日志。
"""
import argparse
import glob
import json
import os
import sys
from collections import defaultdict

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
TRACE_DIR = os.path.join(ROOT, "data", "trace")


def load_jsonl(files):
    rows = []
    for fp in files:
        with open(fp, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return rows


def summarize(rows, price_in=0.0, price_out=0.0):
    total_runs = len(rows)
    rule_runs = 0
    llm_runs = 0
    total_pt = 0
    total_ct = 0
    total_ms = 0.0
    by_task = defaultdict(lambda: {"runs": 0, "llm_runs": 0, "pt": 0, "ct": 0, "ms": 0.0})

    for r in rows:
        meta = r.get("metadata") or {}
        mode = meta.get("mode") or "rule_fallback"
        task_type = meta.get("task_type") or "(未标注)"
        toks = r.get("tokens") or {}
        pt = int(toks.get("prompt_tokens") or 0)
        ct = int(toks.get("completion_tokens") or 0)
        ms = float(r.get("duration_ms") or 0.0)

        has_llm = (pt + ct) > 0 or mode == "llm"
        if has_llm:
            llm_runs += 1
        else:
            rule_runs += 1

        total_pt += pt
        total_ct += ct
        total_ms += ms

        slot = by_task[task_type]
        slot["runs"] += 1
        if has_llm:
            slot["llm_runs"] += 1
        slot["pt"] += pt
        slot["ct"] += ct
        slot["ms"] += ms

    est_cost = round(total_pt / 1e6 * price_in + total_ct / 1e6 * price_out, 6)
    return {
        "total_runs": total_runs,
        "rule_runs": rule_runs,
        "llm_runs": llm_runs,
        "prompt_tokens": total_pt,
        "completion_tokens": total_ct,
        "total_tokens": total_pt + total_ct,
        "avg_duration_ms": round(total_ms / total_runs, 2) if total_runs else 0.0,
        "est_cost_cny": est_cost,
        "by_task": dict(by_task),
    }


def render_markdown(files, stats, price_in=0.0, price_out=0.0):
    lines = [
        "# 项目 B 成本归因统计报告",
        "",
        f"- 数据来源：`{len(files)}` 个本地追踪文件（`data/trace/observability-*.jsonl`）",
        f"- 任务总数：**{stats['total_runs']}**（离线规则模式 **{stats['rule_runs']}** 次，Token=0；调用大模型 **{stats['llm_runs']}** 次）",
        f"- 实测 Token：输入 **{stats['prompt_tokens']:,}** / 输出 **{stats['completion_tokens']:,}** / 合计 **{stats['total_tokens']:,}**",
        f"- 平均单次耗时：**{stats['avg_duration_ms']} ms**",
    ]
    if price_in or price_out:
        lines.append(
            f"- 假想云端折算（输入 {price_in} 元/M、输出 {price_out} 元/M）：**{stats['est_cost_cny']:.6f} 元**"
        )
    else:
        lines.append("- 金额说明：未传入单价参数（`--price-in`/`--price-out`），仅输出实测 Token，不虚构账单。")

    lines.extend([
        "",
        "## 按任务类型汇总",
        "",
        "| 任务类型 | 总次数 | 调模型次数 | 输入 Token | 输出 Token | 平均耗时(ms) |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for task_type, v in sorted(stats["by_task"].items(), key=lambda kv: -kv[1]["runs"]):
        avg_ms = round(v["ms"] / v["runs"], 2) if v["runs"] else 0.0
        lines.append(
            f"| {task_type} | {v['runs']} | {v['llm_runs']} | {v['pt']:,} | {v['ct']:,} | {avg_ms} |"
        )
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="汇总项目 B 本地追踪日志中的 Token 与耗时成本")
    ap.add_argument("--date", default="", help="可选：只统计某天，如 20261222")
    ap.add_argument("--price-in", type=float, default=0.0, help="假想输入单价（元/百万 Token）")
    ap.add_argument("--price-out", type=float, default=0.0, help="假想输出单价（元/百万 Token）")
    ap.add_argument("--out", default="", help="可选：将 Markdown 报告写入文件")
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    pattern = os.path.join(TRACE_DIR, f"observability-{args.date or '*'}.jsonl")
    files = sorted(glob.glob(pattern))
    if not files:
        print(f"未找到可观测性追踪文件：{pattern}（当前无实测记录，离线规则模式 Token=0）")
        return 0

    rows = load_jsonl(files)
    stats = summarize(rows, price_in=args.price_in, price_out=args.price_out)
    report = render_markdown(files, stats, price_in=args.price_in, price_out=args.price_out)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"[OK] 已输出报告：{args.out}")
    else:
        print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
