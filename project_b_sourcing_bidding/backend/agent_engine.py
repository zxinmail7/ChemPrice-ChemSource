# -*- coding: utf-8 -*-
"""二期 Agent 执行引擎（Plan-and-Solve 中的 Solve 阶段与流式调度，薄入口层）。

模块化拆分说明：
  - engine_handlers.py ：各工具步骤执行、标书补全、标题与空结果构建
  - session_store.py   ：SQLite 长任务状态与步骤级断点续跑持久化
  - agent_engine.py    ：薄编排循环 stream_run() / run()，保持固定 8 键返回兼容
"""
from datetime import datetime
import math
import time

import agent_planner
import agent_reflector
import llm_client
import observability
import session_store
import usage_meter
from engine_handlers import (
    _RESULT_TYPE_MAP,
    _append_warning,
    _build_headline,
    _default_reflection,
    _empty_result,
    _enhance_tender_document,
    execute_step,
    synthesize_llm_summary,
)

__all__ = [
    "stream_run",
    "run",
    "_enhance_tender_document",
    "_build_headline",
    "_empty_result",
    "_default_reflection",
]


def _sanitize_nan(obj):
    """递归清洗字典/列表中的 float NaN（及 Inf），转为 None 以保证 allow_nan=False 严格序列化安全。"""
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, dict):
        return {k: _sanitize_nan(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_nan(v) for v in obj]
    if isinstance(obj, tuple):
        return [_sanitize_nan(v) for v in obj]
    return obj


def stream_run(
    query,
    params=None,
    enable_reflection=True,
    reflector_fn=None,
    run_id=None,
    session_id=None,
    resume=False,
):
    """流式执行 Plan-and-Solve，依次产出 (event_name, data) 元组；支持 SQLite 分步落盘与断点续跑。"""
    q = (query or "").strip()
    if not q:
        yield ("error", {
            "ok": False,
            "code": "INVALID_INPUT",
            "message": "请输入采购需求内容",
        })
        return

    usage_meter.begin("agent_engine")
    trace = observability.start_trace(
        "agent_run",
        input_data={"query": q, "params": params or {}, "enable_reflection": enable_reflection},
    )
    final_summary = None
    mode = "rule_fallback"
    task_type = "sourcing"
    active_run_id = run_id
    usage_ended = False

    try:
        # 断点续跑：若指定 run_id 且 resume=True，复用已落盘的 plan 与已完成步骤上下文
        saved_run = session_store.get_run(run_id) if (resume and run_id) else None
        reusable_steps = session_store.completed_steps(run_id) if saved_run else {}

        if saved_run and isinstance(saved_run.get("plan"), dict):
            plan = dict(saved_run["plan"])
            plan["extracted_params"] = dict(plan.get("extracted_params") or {})
            for k, v in (params or {}).items():
                if v is not None and v != "":
                    plan["extracted_params"][k] = v
            mode = saved_run.get("mode") or "rule_fallback"
            warnings = list(saved_run.get("warnings") or [])
            plan_ms = 0.0
        else:
            plan_started = time.perf_counter()
            mode, plan, warnings = agent_planner.make_plan(q, params)
            plan_ms = round((time.perf_counter() - plan_started) * 1000, 2)

        task_type = plan["task_type"]
        ext = plan["extracted_params"]

        try:
            active_run_id = session_store.create_run(
                query=q,
                plan=plan,
                mode=mode,
                session_id=session_id,
                run_id=active_run_id,
                warnings=warnings,
            )
        except Exception:
            active_run_id = None

        trace.span(
            name="plan",
            input_data={"query": q, "resume": bool(saved_run)},
            output_data={
                "mode": mode,
                "task_type": task_type,
                "outline": plan.get("outline") or [],
                "step_count": len(plan.get("steps") or []),
            },
            duration_ms=plan_ms,
            status="ok",
            node_type="plan",
        )

        yield ("plan", {
            "mode": mode,
            "task_type": task_type,
            "plan": plan,
        })

        step_logs = []
        ctx = {
            "market_res": None,
            "tender_hist": None,
            "suppliers_res": None,
            "document": None,
            "tender_meta": {},
            "eval_res": None,
        }
        if saved_run and isinstance(saved_run.get("context"), dict):
            ctx.update(saved_run["context"])

        has_step_error = False
        for step_def in plan["steps"]:
            step_id = step_def["step_id"]
            tool_name = step_def["tool"]
            yield ("step_start", dict(step_def))

            if step_id in reusable_steps:
                cached = reusable_steps[step_id]
                patch = cached.get("context_patch") or {}
                if isinstance(patch, dict):
                    ctx.update(patch)
                step_rec = {
                    "step_id": step_id,
                    "title": cached.get("title") or step_def["title"],
                    "tool": tool_name,
                    "status": cached.get("status") or "done",
                    "duration_ms": 0.0,
                    "summary": f"[断点复用] {cached.get('summary') or '已复用上次完成结果'}",
                    "input_summary": cached.get("input_summary") or {},
                    "output_summary": cached.get("output_summary") or {},
                }
            else:
                step_rec, context_patch, err_msg = execute_step(
                    step_def, ext, ctx, warnings, query=q, mode=mode
                )
                if step_rec["status"] == "error":
                    has_step_error = True
                if active_run_id:
                    try:
                        session_store.record_step(
                            active_run_id,
                            step_rec,
                            context_patch=context_patch,
                            error_message=err_msg,
                        )
                    except Exception:
                        pass

            step_logs.append(step_rec)
            node_type = (
                "rag_retrieve"
                if tool_name in ("lookup_tender_history", "search_suppliers_filtered")
                else "tool"
            )
            trace.span(
                name=f"solve:{tool_name}",
                input_data=step_rec["input_summary"],
                output_data=step_rec["output_summary"],
                duration_ms=step_rec["duration_ms"],
                status=step_rec["status"],
                node_type=node_type,
                metadata={
                    "step_id": step_id,
                    "title": step_def["title"],
                    "summary": step_rec["summary"],
                },
            )
            yield ("step_end", step_rec)

        suppliers = (ctx["suppliers_res"] or {}).get("suppliers") if ctx["suppliers_res"] else None
        result = {
            "result_type": _RESULT_TYPE_MAP.get(task_type, "table"),
            "headline": _build_headline(
                task_type, ext, suppliers, ctx["document"], ctx["eval_res"], ctx["market_res"]
            ),
            "suppliers": suppliers,
            "market": ctx["market_res"],
            "tender_history": ctx["tender_hist"],
            "document": ctx["document"],
            "evaluation": ctx["eval_res"],
            "meta": {
                "material": ext.get("material") or "",
                "method": (ctx["tender_meta"] or {}).get("method") or ext.get("method"),
                "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            },
        }

        refl_started = time.perf_counter()
        if enable_reflection:
            fn = reflector_fn or agent_reflector.reflect
            reflection, result = fn(plan, step_logs, result, warnings, mode)
        else:
            reflection = _default_reflection(False)
        refl_ms = round((time.perf_counter() - refl_started) * 1000, 2)

        trace.span(
            name="reflection",
            input_data={"enable_reflection": enable_reflection, "task_type": task_type},
            output_data={
                "passed": reflection.get("passed"),
                "mode": reflection.get("mode"),
                "issue_count": len(reflection.get("issues") or []),
                "auto_fixed_count": sum(
                    1 for i in (reflection.get("issues") or []) if i.get("auto_fixed")
                ),
            },
            duration_ms=refl_ms,
            status="ok" if reflection.get("passed") else "warn",
            node_type="reflection",
        )

        yield ("reflection", reflection)

        if mode == "llm" and llm_client.is_configured() and isinstance(result, dict):
            synth_started = time.perf_counter()
            llm_summary = synthesize_llm_summary(q, task_type, ext, result, reflection)
            synth_ms = round((time.perf_counter() - synth_started) * 1000, 2)
            trace.span(
                name="synthesize_summary",
                input_data={"task_type": task_type, "query_len": len(q)},
                output_data={"generated": bool(llm_summary), "length": len(llm_summary or "")},
                duration_ms=synth_ms,
                status="ok" if llm_summary else "skipped",
                node_type="llm",
            )
            if llm_summary:
                meta = dict(result.get("meta") or {})
                meta["llm_summary"] = llm_summary
                meta["llm_model"] = llm_client.status().get("model") or ""
                result["meta"] = meta

        usage_summary = usage_meter.end(tier=mode)
        usage_ended = True
        if isinstance(result, dict):
            meta = dict(result.get("meta") or {})
            meta["turn_usage"] = {
                "prompt_tokens": usage_summary.get("prompt_tokens", 0),
                "completion_tokens": usage_summary.get("completion_tokens", 0),
                "total_tokens": usage_summary.get("total_tokens", 0),
                "calls": usage_summary.get("calls", 0),
                "cost_cny": usage_summary.get("cost_cny", 0.0),
                "priced": usage_meter.priced(),
            }
            result["meta"] = meta

        final_payload = _sanitize_nan({
            "ok": True,
            "mode": mode,
            "task_type": task_type,
            "plan": plan,
            "steps": step_logs,
            "reflection": reflection,
            "result": result,
            "warnings": warnings,
        })
        final_summary = {
            "ok": True,
            "result_type": result.get("result_type"),
            "headline": result.get("headline"),
            "reflection_passed": reflection.get("passed"),
            "warning_count": len(warnings),
        }
        if active_run_id:
            try:
                session_store.finish_run(
                    active_run_id,
                    status="failed" if has_step_error else "completed",
                    result=result,
                    warnings=warnings,
                )
            except Exception:
                pass
        yield ("final", final_payload)
    finally:
        if not usage_ended:
            usage_meter.end(tier=mode)
        trace.finish(
            output=final_summary,
            metadata={"mode": mode, "task_type": task_type, "run_id": active_run_id},
        )


def run(
    query,
    params=None,
    enable_reflection=True,
    reflector_fn=None,
    run_id=None,
    session_id=None,
    resume=False,
):
    """同步执行入口：返回契约规定的固定 8 键字典，绝不抛异常。"""
    final_payload = None
    error_payload = None
    try:
        for evt, data in stream_run(
            query,
            params=params,
            enable_reflection=enable_reflection,
            reflector_fn=reflector_fn,
            run_id=run_id,
            session_id=session_id,
            resume=resume,
        ):
            if evt == "final":
                final_payload = data
            elif evt == "error":
                error_payload = data
    except Exception as exc:  # noqa: BLE001
        error_payload = {
            "ok": False,
            "code": "INTERNAL",
            "message": f"{type(exc).__name__}: {exc}",
        }

    if final_payload is not None:
        return final_payload

    msg = (error_payload or {}).get("message") or "执行失败"
    return {
        "ok": False,
        "mode": "rule_fallback",
        "task_type": "sourcing",
        "plan": {
            "goal": "",
            "task_type": "sourcing",
            "extracted_params": {},
            "outline": [],
            "steps": [],
        },
        "steps": [],
        "reflection": {
            "passed": False,
            "mode": "rule",
            "checked_items": [],
            "issues": [],
            "summary": msg,
        },
        "result": _empty_result(),
        "warnings": [msg],
    }
