# -*- coding: utf-8 -*-
"""成本报告（本文件为新增）

从留痕 JSONL 汇总成本归因，不启动服务也能出报告。

用法：
    python scripts/cost_report.py
    python scripts/cost_report.py --date 20261211 --out reports/成本报告.md
    python scripts/cost_report.py --price-in 2 --price-out 8   # 按云端单价折算假想成本

为什么要 --price-in/--price-out：
    系统内部的金额依赖你配置的单价（自托管按 GPU 卡时）。这两个参数是
    「如果按云端价格卖，这批调用值多少钱」的换算，用于向评委/客户说明量级，
    **不会写回系统**，也不改变留痕里的原始记录。
"""
import argparse
import glob
import json
import os
import sys
from collections import Counter, defaultdict

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
TRACE_DIR = os.path.join(ROOT, "data", "trace")


def load(files):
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


def agg(rows, key):
    out = defaultdict(lambda: {"calls": 0, "calls_model": 0, "tin": 0, "tout": 0,
                               "cost": 0.0, "ms": 0.0, "est": 0, "errors": Counter()})
    for r in rows:
        k = r.get(key) or "(未标注)"
        s = out[k]
        s["calls"] += 1
        s["ms"] += float(r.get("duration_ms") or 0)
        n = int(r.get("llm_calls") or 0)
        s["calls_model"] += n
        s["tin"] += int(r.get("tokens_in") or 0)
        s["tout"] += int(r.get("tokens_out") or 0)
        s["cost"] += float(r.get("cost_cny") or 0)
        if r.get("cost_estimated"):
            s["est"] += 1
        if r.get("llm_errors"):
            for e in str(r["llm_errors"]).split(","):
                if e.strip():
                    s["errors"][e.strip()] += 1
    return out


def table(title, data):
    lines = [f"### {title}", "",
             "| 分组 | 请求数 | 调用模型次数 | 输入 token | 输出 token | 金额(元) | 占比 |",
             "|---|---|---|---|---|---|---|"]
    total_cost = sum(v["cost"] for v in data.values()) or 0.0
    for k, v in sorted(data.items(), key=lambda x: -x[1]["calls"]):
        share = f"{v['cost'] / total_cost * 100:.1f}%" if total_cost else "—"
        lines.append(f"| {k} | {v['calls']} | {v['calls_model']} | {v['tin']:,} | "
                     f"{v['tout']:,} | {v['cost']:.4f} | {share} |")
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="", help="只看某天的文件，如 20261211")
    ap.add_argument("--out", default="")
    ap.add_argument("--price-in", type=float, default=0.0, help="假想输入单价（元/百万 token）")
    ap.add_argument("--price-out", type=float, default=0.0, help="假想输出单价（元/百万 token）")
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    pattern = os.path.join(TRACE_DIR, f"agent_trace-{args.date or '*'}.jsonl")
    files = sorted(glob.glob(pattern))
    if not files:
        print(f"未找到留痕文件：{pattern}")
        return 2

    rows = load(files)
    if not rows:
        print("留痕文件为空")
        return 2

    n_req = len(rows)
    tin = sum(int(r.get("tokens_in") or 0) for r in rows)
    tout = sum(int(r.get("tokens_out") or 0) for r in rows)
    cost = sum(float(r.get("cost_cny") or 0) for r in rows)
    n_model = sum(int(r.get("llm_calls") or 0) for r in rows)
    est = sum(1 for r in rows if r.get("cost_estimated"))
    errs = Counter()
    for r in rows:
        if r.get("llm_errors"):
            for e in str(r["llm_errors"]).split(","):
                if e.strip():
                    errs[e.strip()] += 1

    lines = ["# 成本归因报告", "",
             f"- 留痕文件：{len(files)} 个（{os.path.basename(files[0])} …）",
             f"- 请求总数：**{n_req}**，其中调用模型 **{n_model}** 次"
             f"（未调模型占比 {(1 - n_model / n_req) * 100:.1f}%，含价格直答与确定性接口）",
             f"- token：输入 **{tin:,}** / 输出 **{tout:,}**",
             f"- 金额：**{cost:.4f} 元**（系统内记录）",
             f"- 估算标记：{est} 条请求的 token 为估算值（无 usage 返回时）", ""]

    if args.price_in or args.price_out:
        hypo = tin / 1e6 * args.price_in + tout / 1e6 * args.price_out
        lines += [f"> 假想成本（按 {args.price_in}/{args.price_out} 元每百万 token）："
                  f"**{hypo:.4f} 元**，单请求均值 {hypo / n_req:.6f} 元", ""]

    if errs:
        lines += ["### 失败分类", "", "| 分类 | 次数 |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in errs.most_common()]
        lines.append("")

    lines += table("按接口", agg(rows, "endpoint"))
    lines += [""]
    lines += table("按路由档位", agg(rows, "tier"))
    lines += [""]
    lines += table("按模型", agg(rows, "model"))

    text = "\n".join(lines)
    print(text)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text + "\n")
        print(f"\n已写入 {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
