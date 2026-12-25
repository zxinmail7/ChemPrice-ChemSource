# -*- coding: utf-8 -*-
"""项目 B 二期轻量评测脚本（RAG 检索与忠实度 + Agent 端到端基线）。

用法示例：
  python scripts/eval_rag_agent.py
  python scripts/eval_rag_agent.py --out docs/eval_baseline_report.md
  python scripts/eval_rag_agent.py --use-llm --live-project-a --out docs/eval_v2_real_baseline.md
"""
import argparse
import glob
import json
import os
import re
import sys
import time

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
load_dotenv(os.path.join(ROOT, ".env"))

BACKEND_DIR = os.path.join(ROOT, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import agent_engine   # noqa: E402
import llm_client     # noqa: E402
import observability  # noqa: E402
import price_client   # noqa: E402

_EN_NUM_RE = re.compile(r"[A-Za-z0-9_.\-%]+")
_ZH_BLOCK_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_ZH_STOP_BIGRAMS = {"多少", "什么", "如何", "怎么", "哪些", "需要", "可以", "请问", "分别", "是否"}
_NUMERIC_ONLY_KW_RE = re.compile(r"^[\d.%℃°万千百十]+$")


def _tokenize(text):
    """提取英文/数字词项与中文 2-gram，用于无重型依赖的轻量检索基线。"""
    s = (text or "").strip()
    tokens = set()
    for m in _EN_NUM_RE.findall(s):
        t = m.lower()
        if len(t) >= 2 or t.isdigit():
            tokens.add(t)
    for blk in _ZH_BLOCK_RE.findall(s):
        if len(blk) == 2:
            if blk not in _ZH_STOP_BIGRAMS:
                tokens.add(blk)
        else:
            for i in range(len(blk) - 1):
                bg = blk[i:i + 2]
                if bg not in _ZH_STOP_BIGRAMS:
                    tokens.add(bg)
    return tokens


def _retrieve_chunks(query, kb_chunks, filters=None, top_k=3):
    """带元数据过滤与阈值拦截的轻量检索器（返回带 score 的切片列表）。"""
    flt = dict(filters or {})
    mat_flt = (flt.get("material") or "").strip()
    type_flt = (flt.get("doc_type") or "").strip()

    candidates = []
    for ch in kb_chunks:
        if type_flt and ch.get("doc_type") != type_flt:
            continue
        if mat_flt and ch.get("material") not in (mat_flt, "通用"):
            continue
        candidates.append(ch)

    q_tokens = _tokenize(query)
    if not q_tokens or not candidates:
        return []

    scored = []
    for ch in candidates:
        doc_text = f"{ch.get('title', '')} {' '.join(ch.get('keywords') or [])} {ch.get('content', '')}"
        doc_tokens = _tokenize(doc_text)
        overlap = q_tokens & doc_tokens
        if not overlap:
            continue

        score = len(overlap) / max(len(q_tokens), 1)
        kw_bonus = 0.0
        q_lower = query.lower()
        for kw in (ch.get("keywords") or []):
            if kw.lower() in q_lower:
                # 纯数字/百分比关键词（如 "30%"）区分度较弱，降权以防超纲制度误召回
                kw_bonus += 0.08 if _NUMERIC_ONLY_KW_RE.match(kw.strip()) else 0.35
        mat = (ch.get("material") or "").strip()
        if mat and mat != "通用" and mat in query:
            kw_bonus += 0.5
        total_score = round(score + kw_bonus, 4)
        if total_score >= 0.25:
            enriched = dict(ch)
            enriched["score"] = total_score
            scored.append((total_score, enriched))

    scored.sort(key=lambda x: -x[0])
    return [item[1] for item in scored[:top_k]]


def _generate_rag_answer(query, retrieved, use_llm=False):
    """生成 RAG 回答：无资料时严格拒答；有资料时默认抽取原文或调 LLM 严格作答。"""
    if not retrieved:
        return "未找到相关化工资料依据，无法回答该问题，请核实原料名称或补充知识库文档。"

    if use_llm and llm_client.is_configured():
        ctx_text = "\n\n".join(
            f"[{c['id']}] {c['title']}（{c['material']} / {c['doc_type']}，相关分 {c.get('score')}）：{c['content']}"
            for c in retrieved
        )
        resp = llm_client.chat(
            [
                {
                    "role": "system",
                    "content": (
                        "你是化工采购知识库问答助手。请根据下方【参考资料】完整回答用户问题：\n"
                        "1. 直接摘录并整合参考资料中的核心结论、具体数字（温度、百分比、金额、时限、家数）以及原文专业术语和合规原话，不要省略关键细节；\n"
                        "2. 只能依据参考资料作答，严禁编造资料中没有的价格或制度；\n"
                        "3. 只有当参考资料与用户问题完全无关时，才回复“未找到相关资料，无法回答”。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"【参考资料】\n{ctx_text}\n\n"
                        f"【用户问题】{query}\n\n"
                        "请依据上述参考资料直接作答，完整保留资料中的数字、专有名词、要求与禁止条款："
                    ),
                },
            ],
            temperature=0.1,
        )
        if resp["ok"] and resp.get("content"):
            return resp["content"].strip()

    return "\n".join(f"【{c['title']}】{c['content']}" for c in retrieved)


def _norm(text):
    """去掉空白符后比对事实（防止 '3 家' 与 '3家' 空格差异误判）。"""
    return re.sub(r"\s+", "", (text or "")).lower()


def _eval_rag(rag_cases, kb_chunks, top_k=3, use_llm=False):
    rows = []
    for c in rag_cases:
        t0 = time.perf_counter()
        sess = observability.start_trace(
            f"eval_rag:{c['id']}",
            input_data={"query": c["query"], "filters": c.get("filters") or {}},
        )
        retrieved = _retrieve_chunks(
            c["query"], kb_chunks, filters=c.get("filters"), top_k=top_k
        )
        observability.record_rag_span(
            query=c["query"],
            filters=c.get("filters"),
            docs=retrieved,
            duration_ms=(time.perf_counter() - t0) * 1000,
        )
        answer = _generate_rag_answer(c["query"], retrieved, use_llm=use_llm)
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        sess.finish(output={"retrieved_ids": [d["id"] for d in retrieved], "answer": answer[:160]})

        got_ids = [d["id"] for d in retrieved]
        got_scores = [{"id": d["id"], "score": d.get("score")} for d in retrieved]
        exp_ids = c.get("expected_doc_ids") or []
        unanswerable = bool(c.get("unanswerable"))

        if unanswerable:
            hit = len(got_ids) == 0
            recall = 1.0 if len(got_ids) == 0 else 0.0
            ans_n = _norm(answer)
            refused = any(_norm(f) in ans_n for f in (c.get("expected_facts") or ["未找到", "无法回答"]))
            hallucinated = any(_norm(bad) in ans_n for bad in (c.get("forbidden_claims") or []))
            faithful = 1.0 if (refused and not hallucinated) else 0.0
        else:
            hit = any(eid in got_ids for eid in exp_ids)
            recall = (sum(1 for eid in exp_ids if eid in got_ids) / len(exp_ids)) if exp_ids else 1.0

            ans_n = _norm(answer)
            ctx_n = _norm(" ".join(d["content"] for d in retrieved))
            facts = c.get("expected_facts") or []
            if not facts:
                faithful = 1.0
            else:
                grounded = sum(1 for f in facts if (_norm(f) in ans_n and _norm(f) in ctx_n))
                faithful = grounded / len(facts)

        rows.append({
            "id": c["id"],
            "unanswerable": unanswerable,
            "got_ids": got_ids,
            "got_scores": got_scores,
            "hit": hit,
            "recall": round(recall, 3),
            "faithful": round(faithful, 3),
            "latency_ms": latency_ms,
        })

    n = len(rows) or 1
    ans_rows = [r for r in rows if not r["unanswerable"]]
    unans_rows = [r for r in rows if r["unanswerable"]]
    ans_n = len(ans_rows) or 1
    unans_n = len(unans_rows) or 1
    return {
        "total": len(rows),
        "answerable_count": len(ans_rows),
        "unanswerable_count": len(unans_rows),
        "hit_rate": round(sum(1 for r in rows if r["hit"]) / n * 100, 1),
        "recall_rate": round(sum(r["recall"] for r in rows) / n * 100, 1),
        "faithfulness_rate": round(sum(r["faithful"] for r in rows) / n * 100, 1),
        "answerable_hit_rate": round(sum(1 for r in ans_rows if r["hit"]) / ans_n * 100, 1) if ans_rows else 0.0,
        "answerable_recall_rate": round(sum(r["recall"] for r in ans_rows) / ans_n * 100, 1) if ans_rows else 0.0,
        "answerable_faithfulness_rate": round(sum(r["faithful"] for r in ans_rows) / ans_n * 100, 1) if ans_rows else 0.0,
        "unanswerable_refusal_rate": round(sum(1 for r in unans_rows if r["faithful"] >= 1.0) / unans_n * 100, 1) if unans_rows else 0.0,
        "avg_latency_ms": round(sum(r["latency_ms"] for r in rows) / n, 2),
        "rows": rows,
    }


def _eval_agent(agent_cases, live_project_a=False, base_project_a_url=""):
    rows = []
    for c in agent_cases:
        forced = c.get("force_project_a_mode")
        if forced == "live":
            price_client.BASE_URL = base_project_a_url or "http://127.0.0.1:8010"
        elif forced == "degraded":
            price_client.BASE_URL = ""
        else:
            price_client.BASE_URL = base_project_a_url if live_project_a else ""
        price_client._down_until = 0.0

        t0 = time.perf_counter()
        res = agent_engine.run(c["query"], params=c.get("params") or {})
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)

        exp = c["expect"]
        steps = res.get("steps") or []
        actual_tools = [s.get("tool") for s in steps if s.get("status") != "skipped"]
        exp_tools = exp.get("expected_tools") or []
        it = iter(actual_tools)
        tool_ok = all(t in it for t in exp_tools)

        ext = (res.get("plan") or {}).get("extracted_params") or {}
        exp_params = exp.get("expected_params") or {}
        if not exp_params:
            param_acc = 1.0
        else:
            hits = 0
            for k, want in exp_params.items():
                if k == "bids_count":
                    bids = ext.get("bids")
                    if isinstance(bids, list) and len(bids) == int(want):
                        hits += 1
                    continue
                got = ext.get(k)
                if got is not None and str(got).strip() == str(want).strip():
                    hits += 1
            param_acc = hits / len(exp_params)

        completed = bool(res.get("ok"))
        fail_reasons = []
        if exp.get("task_type") and res.get("task_type") != exp["task_type"]:
            completed = False
            fail_reasons.append(f"task_type={res.get('task_type')}!={exp['task_type']}")

        result_obj = res.get("result") or {}
        min_sup = int(exp.get("min_suppliers") or 0)
        if min_sup > 0:
            sups = result_obj.get("suppliers") or []
            if len(sups) < min_sup:
                completed = False
                fail_reasons.append(f"suppliers={len(sups)}<{min_sup}")

        doc_text = result_obj.get("document") or ""
        for sub in (exp.get("doc_must_contain") or []):
            if sub not in doc_text:
                completed = False
                fail_reasons.append(f"doc缺少'{sub}'")

        refl = res.get("reflection") or {}
        issue_codes = {i.get("code") for i in (refl.get("issues") or [])}
        for code in (exp.get("expected_reflection_codes") or []):
            if code not in issue_codes:
                completed = False
                fail_reasons.append(f"缺少自检码{code}")

        if exp.get("expect_incomplete"):
            if refl.get("passed") is not False:
                completed = False
                fail_reasons.append("预期自检未通过拦截")
        elif res.get("task_type") == "bid_evaluate":
            ev = result_obj.get("evaluation") or {}
            if not ev.get("ranking"):
                completed = False
                fail_reasons.append("缺少评标排名")

        if exp.get("expect_step_error"):
            if not any(s.get("status") == "error" for s in steps):
                completed = False
                fail_reasons.append("预期步骤报错拦截")

        if exp.get("expect_live_market"):
            mkt = result_obj.get("market") or {}
            if not (mkt.get("available") is True and mkt.get("source") == "project_a"):
                completed = False
                fail_reasons.append("项目A未联调成功")

        if exp.get("expect_degraded"):
            mkt = result_obj.get("market") or {}
            if not (mkt.get("degraded") is True and any(s.get("status") == "degraded" for s in steps)):
                completed = False
                fail_reasons.append("未触发预期降级")

        if res.get("task_type") == "market":
            if not (result_obj.get("tender_history") or {}).get("found"):
                completed = False
                fail_reasons.append("缺少历史参考")

        rows.append({
            "id": c["id"],
            "mode": res.get("mode"),
            "task_type": res.get("task_type"),
            "tool_ok": tool_ok,
            "param_acc": round(param_acc, 3),
            "completed": completed,
            "latency_ms": latency_ms,
            "fail_reason": "; ".join(fail_reasons),
        })

    n = len(rows) or 1
    return {
        "total": len(rows),
        "tool_acc_rate": round(sum(1 for r in rows if r["tool_ok"]) / n * 100, 1),
        "param_acc_rate": round(sum(r["param_acc"] for r in rows) / n * 100, 1),
        "completion_rate": round(sum(1 for r in rows if r["completed"]) / n * 100, 1),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in rows) / n, 2),
        "rows": rows,
    }


def _collect_trace_stats(obs_dir, start_line_count):
    path = os.path.join(obs_dir, f"observability-{time.strftime('%Y%m%d')}.jsonl")
    if not os.path.isfile(path):
        return {"trace_file": path, "new_traces": 0, "llm_calls": 0, "total_tokens": 0, "prompt_tokens": 0, "completion_tokens": 0}
    with open(path, encoding="utf-8") as f:
        lines = [ln for ln in f if ln.strip()]
    added = lines[start_line_count:]
    llm_calls = pt = ct = tt = 0
    for ln in added:
        try:
            obj = json.loads(ln)
            toks = obj.get("tokens") or {}
            pt += int(toks.get("prompt_tokens") or 0)
            ct += int(toks.get("completion_tokens") or 0)
            tt += int(toks.get("total_tokens") or 0)
            llm_calls += sum(1 for n in (obj.get("nodes") or []) if n.get("type") == "generation")
        except Exception:
            pass
    return {
        "trace_file": path,
        "new_traces": len(added),
        "llm_calls": llm_calls,
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "total_tokens": tt,
    }


def _count_today_lines(obs_dir):
    path = os.path.join(obs_dir, f"observability-{time.strftime('%Y%m%d')}.jsonl")
    if not os.path.isfile(path):
        return 0
    with open(path, encoding="utf-8") as f:
        return sum(1 for ln in f if ln.strip())


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="项目 B 二期 RAG + Agent 轻量评测脚本")
    ap.add_argument("--dataset", default=os.path.join(ROOT, "data", "eval_dataset.json"))
    ap.add_argument("--kb", default=os.path.join(ROOT, "data", "rag_sample_kb.json"))
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--live-project-a", action="store_true", help="开启后保留项目 A 地址进行实时联调评测")
    ap.add_argument("--use-llm", action="store_true", help="已配置 LLM_API_KEY 时用大模型生成 RAG 回答")
    ap.add_argument("--out", default="", help="导出 Markdown 基线报告路径")
    args = ap.parse_args()

    orig_url = price_client.BASE_URL
    base_a_url = orig_url or os.getenv("PROJECT_A_URL", "http://127.0.0.1:8010").strip().rstrip("/")
    obs_dir = observability._config()["log_dir"]
    start_lines = _count_today_lines(obs_dir)

    try:
        with open(args.dataset, encoding="utf-8") as f:
            ds = json.load(f)
        with open(args.kb, encoding="utf-8") as f:
            kb_chunks = json.load(f)["chunks"]

        rag_summary = _eval_rag(
            ds.get("rag_cases") or [],
            kb_chunks,
            top_k=args.top_k,
            use_llm=args.use_llm,
        )
        agent_summary = _eval_agent(
            ds.get("agent_cases") or [],
            live_project_a=args.live_project_a,
            base_project_a_url=base_a_url,
        )
    finally:
        price_client.BASE_URL = orig_url
        price_client._down_until = 0.0

    trace_stats = _collect_trace_stats(obs_dir, start_lines)
    llm_st = llm_client.status()

    print("\n=== 项目 B 二期 RAG + Agent 基线评测 ===")
    print(f"\n[1] RAG 评测（{rag_summary['total']} 题，Top-{args.top_k}）")
    print(
        f"  - 可答题（{rag_summary['answerable_count']} 题）Hit@{args.top_k} / Recall@{args.top_k} / 忠实度 : "
        f"{rag_summary['answerable_hit_rate']}% / {rag_summary['answerable_recall_rate']}% / {rag_summary['answerable_faithfulness_rate']}%\n"
        f"  - 超纲拒答题（{rag_summary['unanswerable_count']} 题）防胡编拒答率   : {rag_summary['unanswerable_refusal_rate']}%\n"
        f"  - 综合 Hit@{args.top_k} / Recall@{args.top_k} / 忠实度  : "
        f"{rag_summary['hit_rate']}% / {rag_summary['recall_rate']}% / {rag_summary['faithfulness_rate']}%\n"
        f"  - 平均检索生成耗时              : {rag_summary['avg_latency_ms']} ms"
    )
    for r in rag_summary["rows"]:
        tag = "PASS" if (r["hit"] and r["faithful"] >= 1.0) else "WARN"
        print(
            f"    [{tag}] {r['id']}  scores={r['got_scores']}  hit={r['hit']}  "
            f"recall={r['recall']}  faithful={r['faithful']}  {r['latency_ms']}ms"
        )

    print(f"\n[2] Agent 评测（{agent_summary['total']} 题）")
    print(
        f"  - 工具选对率      : {agent_summary['tool_acc_rate']}%\n"
        f"  - 参数准确率      : {agent_summary['param_acc_rate']}%\n"
        f"  - 任务完成率      : {agent_summary['completion_rate']}%\n"
        f"  - 平均端到端耗时  : {agent_summary['avg_latency_ms']} ms"
    )
    for r in agent_summary["rows"]:
        tag = "PASS" if (r["tool_ok"] and r["completed"]) else "FAIL"
        extra = f"  reason=({r['fail_reason']})" if r["fail_reason"] else ""
        print(
            f"    [{tag}] {r['id']}  mode={r['mode']:<13}  type={r['task_type']:<19}  "
            f"tool_ok={r['tool_ok']}  param_acc={r['param_acc']}  "
            f"done={r['completed']}  {r['latency_ms']}ms{extra}"
        )

    print(
        f"\n[3] 本地追踪统计：新增 {trace_stats['new_traces']} 条 Trace，"
        f"LLM 调用 {trace_stats['llm_calls']} 次，总 Token {trace_stats['total_tokens']} "
        f"（日志：{trace_stats['trace_file']}）"
    )

    if args.out:
        out_path = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        lines = [
            "# 项目 B 二期 RAG + Agent 评测基线报告",
            "",
            f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"- 大模型模式：{'LLM 增强 (' + llm_st['model'] + ')' if (args.use_llm and llm_st['configured']) else '离线规则/抽取基线'}",
            f"- 项目 A 联调：{'开启 (' + base_a_url + '，含显式断连降级对照用例)' if args.live_project_a else '离线降级模式'}",
            f"- 本地追踪日志：`{trace_stats['trace_file']}`（本轮新增 {trace_stats['new_traces']} 条 Trace，LLM 调用 {trace_stats['llm_calls']} 次，累计 Token {trace_stats['total_tokens']} = prompt {trace_stats['prompt_tokens']} + completion {trace_stats['completion_tokens']}）",
            "",
            "## 一、RAG 评测基线",
            "",
            "| 指标 | 基线结果 |",
            "|---|---:|",
            f"| 用例总数 | {rag_summary['total']}（可答 {rag_summary['answerable_count']} / 超纲拒答 {rag_summary['unanswerable_count']}） |",
            f"| 可答题检索命中率 (Hit@{args.top_k}) | {rag_summary['answerable_hit_rate']}% |",
            f"| 可答题检索召回率 (Recall@{args.top_k}) | {rag_summary['answerable_recall_rate']}% |",
            f"| 可答题回答忠实度 | {rag_summary['answerable_faithfulness_rate']}% |",
            f"| 超纲题防胡编拒答率 | {rag_summary['unanswerable_refusal_rate']}% |",
            f"| 综合检索命中率 / 召回率 / 忠实度 | {rag_summary['hit_rate']}% / {rag_summary['recall_rate']}% / {rag_summary['faithfulness_rate']}% |",
            f"| 平均耗时 | {rag_summary['avg_latency_ms']} ms |",
            "",
            "| 用例 | 命中文档与得分 (score) | Hit | Recall | Faithfulness | 耗时(ms) |",
            "|---|---|---:|---:|---:|---:|",
        ]
        for r in rag_summary["rows"]:
            score_str = ", ".join(f"{x['id']}:{x['score']}" for x in r["got_scores"]) or "[]"
            lines.append(
                f"| {r['id']} | `{score_str}` | {r['hit']} | {r['recall']} | {r['faithful']} | {r['latency_ms']} |"
            )

        lines += [
            "",
            "## 二、Agent 评测基线",
            "",
            "| 指标 | 基线结果 |",
            "|---|---:|",
            f"| 用例总数 | {agent_summary['total']} |",
            f"| 工具选对率 | {agent_summary['tool_acc_rate']}% |",
            f"| 参数准确率 | {agent_summary['param_acc_rate']}% |",
            f"| 任务完成率 | {agent_summary['completion_rate']}% |",
            f"| 平均端到端耗时 | {agent_summary['avg_latency_ms']} ms |",
            "",
            "| 用例 | 执行模式 | 任务类型 | 工具选对 | 参数准确率 | 任务完成 | 耗时(ms) | 失败原因/备注 |",
            "|---|---|---|---:|---:|---:|---:|---|",
        ]
        for r in agent_summary["rows"]:
            lines.append(
                f"| {r['id']} | `{r['mode']}` | `{r['task_type']}` | {r['tool_ok']} | {r['param_acc']} | {r['completed']} | {r['latency_ms']} | {r['fail_reason'] or '—'} |"
            )

        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        print(f"\n基线报告已导出：{out_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
