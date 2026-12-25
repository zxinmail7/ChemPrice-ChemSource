# -*- coding: utf-8 -*-
"""轻量 RAG + Agent 基线评测脚本（支持多轮对话、按难点拆解、直调或 HTTP 真实评测）。

用法：
  python scripts/eval_baseline.py --out docs/基线评测报告_v2_扩充版.md
  python scripts/eval_baseline.py --api-base http://127.0.0.1:8010 --out docs/基线评测报告_v2_扩充版.md
  python scripts/eval_baseline.py --require-llm --out docs/基线评测报告_llm.md
"""
import argparse
import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional
import uuid

from dotenv import load_dotenv
import httpx

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
load_dotenv(os.path.join(ROOT, ".env"))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import agent_runtime  # noqa: E402
import agents         # noqa: E402
from llm import llm   # noqa: E402
import rag            # noqa: E402

_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

_DIFFICULTY_NAMES = {
    "basic": "基础规范",
    "synonym": "同义词/口语改写",
    "typo": "轻微错别字",
    "confusion": "近似概念混淆",
    "out_of_scope": "超纲拒答",
    "unseen_typo": "词典外生僻错别字",
    "meta_filter": "元数据定向过滤",
    "param_gap": "缺失参数/冲突",
    "multi_turn": "多轮上下文",
    "multi_step": "多步对比计算",
    "boundary": "越界转交项目B",
}


def _engine_label(api_base: str = "") -> str:
    via = f"HTTP 接口（{api_base}）" if api_base else "本地直调后端模块（无 Mock）"
    if llm.available():
        return f"{via}｜真实 LLM API（{llm.model}）+ jieba TF-IDF 检索"
    return f"{via}｜本地规则 ReAct 兜底 + jieba TF-IDF 检索（LLM_MODE={llm.mode}，未调用外部大模型）"


def _expected_budget_total() -> float:
    total = 0.0
    for mat in ("甲醇", "乙醇"):
        prof = agents.material_profile(mat)
        if prof:
            total += 50.0 * float(prof["latest_price"])
    return round(total, 2)


def _answer_has_approx_number(answer: str, target: float, rel_tol: float = 0.03) -> bool:
    if not answer or target <= 0:
        return False
    for raw in _NUM_RE.findall(answer):
        try:
            val = float(raw.replace(",", ""))
        except ValueError:
            continue
        if abs(val - target) / target <= rel_tol:
            return True
    return False


def _short(text: str, limit: int = 80) -> str:
    s = str(text or "").replace("\r\n", " ").replace("\n", " ").strip()
    return s if len(s) <= limit else s[:limit] + "…"


def _run_rag_query(question: str, client: Optional[httpx.Client]) -> Dict[str, Any]:
    if client is None:
        return agents.answer_question(question)
    resp = client.post("/api/chat", json={"question": question})
    resp.raise_for_status()
    return resp.json()


def _eval_rag_case(case: Dict[str, Any], client: Optional[httpx.Client]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    res = _run_rag_query(case["question"], client)
    ms = round((time.perf_counter() - t0) * 1000, 1)

    sources = res.get("sources") or []
    answer = res.get("answer") or ""
    expect_hit = bool(case.get("expect_hit", True))
    reasons: List[str] = []

    if expect_hit:
        retrieval_ok = len(sources) >= 1
        top1_score = float(sources[0].get("score") or 0.0) if sources else 0.0
        if not retrieval_ok:
            reasons.append("未检索到任何参考资料")

        ctx_text = " ".join(str(s.get("text") or "") for s in sources)
        ans_tokens = set(rag.tokenize(answer))
        ctx_tokens = set(rag.tokenize(ctx_text))
        overlap = len(ans_tokens & ctx_tokens) / max(len(ans_tokens), 1)
        kw_list = case.get("expected_keywords") or []
        kw_ok = (not kw_list) or any(k in answer for k in kw_list)
        if retrieval_ok and overlap < 0.60:
            reasons.append(f"忠实度词重合不足({overlap:.2f})")
        if retrieval_ok and not kw_ok:
            reasons.append(f"未命中核心词{kw_list}")
        faithfulness_ok = retrieval_ok and (overlap >= 0.60) and kw_ok
    else:
        retrieval_ok = len(sources) == 0
        top1_score = None
        if not retrieval_ok:
            reasons.append(f"超纲问题误召回 {len(sources)} 条")
        hit_bad = [k for k in (case.get("forbidden_keywords") or []) if k in answer]
        if hit_bad:
            reasons.append(f"回答含无关词{hit_bad}")
        kw_list = case.get("expected_keywords") or []
        kw_ok = (not kw_list) or any(k in answer for k in kw_list)
        if not kw_ok:
            reasons.append("未给出明确拒答提示")
        faithfulness_ok = retrieval_ok and (not hit_bad) and kw_ok

    passed = retrieval_ok and faithfulness_ok
    return {
        "id": case["id"],
        "difficulty": case.get("difficulty", "basic"),
        "question": case["question"],
        "expect_hit": expect_hit,
        "hit_count": len(sources),
        "top1_score": top1_score,
        "retrieval_ok": retrieval_ok,
        "faithfulness_ok": faithfulness_ok,
        "passed": passed,
        "ms": ms,
        "mode": res.get("mode"),
        "answer": answer,
        "reason": "通过" if passed else "；".join(reasons),
    }


def _run_agent_stream_once(
    question: str,
    history_turns: List[Dict[str, str]],
    session_id: str,
    client: Optional[httpx.Client],
) -> Dict[str, Any]:
    tool_calls: List[Dict[str, Any]] = []
    final: Dict[str, Any] = {}

    if client is None:
        events = agent_runtime.orchestrator.stream_run(question, history=history_turns)
    else:
        resp = client.post("/api/agent/stream", json={"question": question, "session_id": session_id})
        resp.raise_for_status()
        events = [json.loads(line) for line in resp.text.strip().splitlines() if line.strip()]

    for ev in events:
        et = ev.get("type")
        if et == "tool_call":
            tool_calls.append({"tool": ev["tool"], "args": ev.get("args") or {}, "ok": None})
        elif et == "tool_result" and tool_calls:
            tool_calls[-1]["ok"] = ev.get("ok")
        elif et == "answer":
            final = ev
    return {"tool_calls": tool_calls, "final": final}


def _eval_agent_case(case: Dict[str, Any], client: Optional[httpx.Client]) -> Dict[str, Any]:
    turns_input = list(case.get("turns") or [case["question"]])
    session_id = f"eval_{case['id']}_{uuid.uuid4().hex[:6]}"
    history_turns: List[Dict[str, str]] = []

    t0 = time.perf_counter()
    last_run: Dict[str, Any] = {"tool_calls": [], "final": {}}
    for q in turns_input:
        last_run = _run_agent_stream_once(q, history_turns, session_id, client)
        ans_txt = (last_run["final"] or {}).get("answer") or ""
        history_turns.append({"role": "user", "text": q})
        history_turns.append({"role": "assistant", "text": ans_txt})
    ms = round((time.perf_counter() - t0) * 1000, 1)

    tool_calls = last_run["tool_calls"]
    final = last_run["final"]
    called = [c["tool"] for c in tool_calls]
    answer = final.get("answer") or ""
    reasons: List[str] = []

    want_tools = case.get("expected_tools") or []
    forbid_tools = case.get("forbidden_tools") or []
    req_mats = case.get("expected_materials_queried") or []
    queried_mats = {
        str((c.get("args") or {}).get("material") or "")
        for c in tool_calls
        if c["tool"] in ("get_material_profile", "query_price", "predict_price")
    }
    missing_tools = [t for t in want_tools if t not in called]
    hit_forbidden = [t for t in forbid_tools if t in called]
    missing_mats = [m for m in req_mats if m not in queried_mats]
    tool_ok = (not missing_tools) and (not hit_forbidden) and (not missing_mats)
    if missing_tools:
        reasons.append(f"漏调工具{missing_tools}")
    if hit_forbidden:
        reasons.append(f"误调工具{hit_forbidden}")
    if missing_mats:
        reasons.append(f"漏查原料{missing_mats}")

    arg_ok = True
    if any(c.get("ok") is False for c in tool_calls):
        arg_ok = False
        reasons.append("工具调用返回失败")
    for rule in case.get("expected_args") or []:
        tname = rule["tool"]
        want_kv = rule["match"]
        matched = False
        for c in tool_calls:
            if c["tool"] != tname:
                continue
            args = c.get("args") or {}
            if all(
                args.get(k) == v and (not isinstance(v, int) or (isinstance(args.get(k), int) and not isinstance(args.get(k), bool)))
                for k, v in want_kv.items()
            ):
                matched = True
                break
        if not matched:
            arg_ok = False
            reasons.append(f"{tname}参数不符{want_kv}")
    if missing_mats:
        arg_ok = False

    clarify_ok = True
    if case.get("expect_clarification") is True and not final.get("needs_clarification"):
        clarify_ok = False
        reasons.append("未触发缺参/冲突追问")
    elif case.get("expect_clarification") is False and final.get("needs_clarification"):
        clarify_ok = False
        reasons.append("不该追问却触发追问")

    any_kw = case.get("must_contain_any") or []
    content_ok = (not any_kw) or any(k in answer for k in any_kw)
    if not content_ok:
        reasons.append(f"缺少关键词{any_kw}")
    bad_hits = [k for k in (case.get("must_not_contain") or []) if k in answer]
    if bad_hits:
        content_ok = False
        reasons.append(f"出现违禁词{bad_hits}")
    if case.get("check_budget_calc"):
        expected_total = _expected_budget_total()
        if not _answer_has_approx_number(answer, expected_total):
            content_ok = False
            reasons.append(f"未算出正确总预算(约{expected_total}元)")

    passed = tool_ok and arg_ok and clarify_ok and content_ok
    return {
        "id": case["id"],
        "difficulty": case.get("difficulty", "basic"),
        "question": " -> ".join(turns_input),
        "tools": "->".join(called) or "无",
        "tool_ok": tool_ok,
        "arg_ok": arg_ok,
        "clarify_ok": clarify_ok,
        "content_ok": content_ok,
        "passed": passed,
        "ms": ms,
        "answer": answer,
        "reason": "通过" if passed else "；".join(reasons),
    }


def _pct(n: int, d: int) -> str:
    return f"{(n / d * 100):.1f}%" if d else "0.0%"


def _difficulty_breakdown(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(r["difficulty"], []).append(r)
    out = []
    for diff, items in groups.items():
        ok_cnt = sum(1 for x in items if x["passed"])
        out.append({
            "difficulty": diff,
            "label": _DIFFICULTY_NAMES.get(diff, diff),
            "passed": ok_cnt,
            "total": len(items),
            "rate": _pct(ok_cnt, len(items)),
        })
    return out


def write_report(
    path: str,
    rag_rows: List[Dict[str, Any]],
    agt_rows: List[Dict[str, Any]],
    rag_summary: Dict[str, Any],
    agt_summary: Dict[str, Any],
    engine: str,
) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    lines = [
        "# 项目 A RAG + Agent 基线评测报告（v2 扩充版）",
        "",
        f"- 评测时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 运行模式：**{engine}**",
        "",
        "## 一、基线指标总览",
        "",
        f"### 1. RAG 基线指标（{rag_summary['total']} 条）",
        "",
        f"- 检索命中 / 拒答准确率：**{rag_summary['retrieval_rate']}**",
        f"- 平均 Top-1 相关性得分：**{rag_summary['avg_top1']}**",
        f"- 回答忠实度（不胡编）：**{rag_summary['faithfulness_rate']}**",
        f"- 综合通过率：**{rag_summary['pass_rate']}**",
        f"- 平均耗时：**{rag_summary['avg_ms']} ms**",
        "",
        f"### 2. Agent 基线指标（{agt_summary['total']} 条）",
        "",
        f"- 工具选对率：**{agt_summary['tool_rate']}**",
        f"- 参数准确率：**{agt_summary['arg_rate']}**",
        f"- 任务完成率：**{agt_summary['pass_rate']}**",
        f"- 平均耗时：**{agt_summary['avg_ms']} ms**",
        "",
        "## 二、按难点维度拆解（定位薄弱项）",
        "",
        "### RAG 难点拆解",
        "",
        "| 难点维度 | 通过 / 总数 | 通过率 |",
        "|---|---|---|",
    ]
    for b in _difficulty_breakdown(rag_rows):
        lines.append(f"| {b['label']} (`{b['difficulty']}`) | {b['passed']}/{b['total']} | {b['rate']} |")

    lines += [
        "",
        "### Agent 难点拆解",
        "",
        "| 难点维度 | 通过 / 总数 | 通过率 |",
        "|---|---|---|",
    ]
    for b in _difficulty_breakdown(agt_rows):
        lines.append(f"| {b['label']} (`{b['difficulty']}`) | {b['passed']}/{b['total']} | {b['rate']} |")

    lines += [
        "",
        "## 三、逐题明细",
        "",
        f"### RAG 明细（{len(rag_rows)} 条）",
        "",
        "| ID | 难点 | 问题 | 命中 | Top-1 | 检索 | 忠实度 | 耗时(ms) | 结果 | 诊断说明 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rag_rows:
        lines.append(
            f"| {r['id']} | {r['difficulty']} | {r['question']} | {r['hit_count']} | "
            f"{r['top1_score'] if r['top1_score'] is not None else '-'} | "
            f"{'PASS' if r['retrieval_ok'] else 'FAIL'} | {'PASS' if r['faithfulness_ok'] else 'FAIL'} | "
            f"{r['ms']} | **{'PASS' if r['passed'] else 'FAIL'}** | {r['reason']} |"
        )

    lines += [
        "",
        f"### Agent 明细（{len(agt_rows)} 条）",
        "",
        "| ID | 难点 | 问题 / 多轮 | 工具链 | 选对 | 参数 | 耗时(ms) | 结果 | 诊断说明 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for a in agt_rows:
        lines.append(
            f"| {a['id']} | {a['difficulty']} | {a['question']} | `{a['tools']}` | "
            f"{'PASS' if a['tool_ok'] else 'FAIL'} | {'PASS' if a['arg_ok'] else 'FAIL'} | "
            f"{a['ms']} | **{'PASS' if a['passed'] else 'FAIL'}** | {a['reason']} |"
        )

    failed_rag = [r for r in rag_rows if not r["passed"]]
    failed_agt = [a for a in agt_rows if not a["passed"]]
    if failed_rag or failed_agt:
        lines += ["", "## 四、失败样例实际输出摘录（用于优化前后对照）", ""]
        for r in failed_rag:
            lines.append(f"- **{r['id']}**（{r['question']}）：`{_short(r['answer'], 140)}` — *{r['reason']}*")
        for a in failed_agt:
            lines.append(f"- **{a['id']}**（{a['question']}）：`{_short(a['answer'], 140)}` — *{a['reason']}*")

    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="项目 A 轻量 RAG + Agent 基线评测")
    ap.add_argument("--dataset", default=os.path.join(ROOT, "data", "eval_baseline.json"))
    ap.add_argument("--out", default="", help="可选：导出 Markdown 评测报告路径")
    ap.add_argument("--api-base", default="", help="可选：通过真实 HTTP 接口评测（如 http://127.0.0.1:8010）")
    ap.add_argument("--require-llm", action="store_true", help="要求 .env 已配置真实 LLM API，否则退出提示")
    ap.add_argument("--strict", action="store_true", help="任意用例失败时返回非零退出码")
    args = ap.parse_args()

    if args.require_llm and not llm.available():
        print("当前 .env 中 LLM_MODE 不是 api 或未配置有效模型地址，无法执行真实大模型评测。")
        print("请在 .env 中配置 LLM_MODE=api、LLM_API_KEY 与 LLM_BASE_URL 后重试。")
        return 1

    with open(args.dataset, encoding="utf-8") as f:
        ds = json.load(f)

    client: Optional[httpx.Client] = None
    if args.api_base:
        client = httpx.Client(base_url=args.api_base.rstrip("/"), timeout=60.0, trust_env=False)

    try:
        rag_rows = [_eval_rag_case(c, client) for c in ds.get("rag_cases", [])]
        agt_rows = [_eval_agent_case(c, client) for c in ds.get("agent_cases", [])]
    finally:
        if client is not None:
            client.close()

    hit_scores = [r["top1_score"] for r in rag_rows if r["top1_score"] is not None]
    rag_summary = {
        "total": len(rag_rows),
        "retrieval_rate": _pct(sum(1 for r in rag_rows if r["retrieval_ok"]), len(rag_rows)),
        "avg_top1": round(sum(hit_scores) / max(len(hit_scores), 1), 4),
        "faithfulness_rate": _pct(sum(1 for r in rag_rows if r["faithfulness_ok"]), len(rag_rows)),
        "pass_rate": _pct(sum(1 for r in rag_rows if r["passed"]), len(rag_rows)),
        "avg_ms": round(sum(r["ms"] for r in rag_rows) / max(len(rag_rows), 1), 1),
    }
    agt_summary = {
        "total": len(agt_rows),
        "tool_rate": _pct(sum(1 for a in agt_rows if a["tool_ok"]), len(agt_rows)),
        "arg_rate": _pct(sum(1 for a in agt_rows if a["arg_ok"]), len(agt_rows)),
        "pass_rate": _pct(sum(1 for a in agt_rows if a["passed"]), len(agt_rows)),
        "avg_ms": round(sum(a["ms"] for a in agt_rows) / max(len(agt_rows), 1), 1),
    }

    engine = _engine_label(args.api_base)
    print("\n=== 项目 A 基线评测结果（v2 扩充版） ===")
    print(f"运行模式：{engine}")

    print(f"\n[RAG]   样本 {rag_summary['total']} | 检索/拒答 {rag_summary['retrieval_rate']} | "
          f"平均Top1 {rag_summary['avg_top1']} | 忠实度 {rag_summary['faithfulness_rate']} | "
          f"综合通过 {rag_summary['pass_rate']} | 平均耗时 {rag_summary['avg_ms']} ms")
    for b in _difficulty_breakdown(rag_rows):
        print(f"        - {b['label']:10} ({b['difficulty']}): {b['passed']}/{b['total']} ({b['rate']})")
    for r in rag_rows:
        print(f"  [{'PASS' if r['passed'] else 'FAIL'}] {r['id']} [{r['difficulty']}] hits={r['hit_count']} top1={r['top1_score']} | {r['question']} ({r['reason']})")

    print(f"\n[Agent] 样本 {agt_summary['total']} | 工具选对 {agt_summary['tool_rate']} | "
          f"参数准确 {agt_summary['arg_rate']} | 任务完成 {agt_summary['pass_rate']} | "
          f"平均耗时 {agt_summary['avg_ms']} ms")
    for b in _difficulty_breakdown(agt_rows):
        print(f"        - {b['label']:10} ({b['difficulty']}): {b['passed']}/{b['total']} ({b['rate']})")
    for a in agt_rows:
        print(f"  [{'PASS' if a['passed'] else 'FAIL'}] {a['id']} [{a['difficulty']}] tools={a['tools']} | {a['question']} ({a['reason']})")

    if args.out:
        out_path = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
        write_report(out_path, rag_rows, agt_rows, rag_summary, agt_summary, engine)
        print(f"\n基线评测报告已写入：{out_path}")

    if args.strict:
        all_ok = all(r["passed"] for r in rag_rows) and all(a["passed"] for a in agt_rows)
        return 0 if all_ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
