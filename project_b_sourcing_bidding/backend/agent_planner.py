# -*- coding: utf-8 -*-
"""二期 Agent 规划器（Plan-and-Solve 中的 Plan 阶段，薄入口层）。

模块化拆分说明：
  - planner_extractors.py ：自然语言参数抽取、化工术语标准化与意图识别
  - planner_builders.py   ：步骤生成、目标构建、LLM 输出护栏与参数清洗
  - agent_planner.py      ：薄编排入口 make_plan() 并向后兼容导出全部既有符号
"""
import json

import llm_client
from planner_extractors import (
    VALID_TASK_TYPES,
    _BID_REGEX,
    _BID_WORDS,
    _MARKET_WORDS,
    _METHODS,
    _NON_LOC_SUFFIXES,
    _PROVINCE_CITIES,
    _SOURCING_WORDS,
    _TENDER_OUTLINE,
    _TENDER_WORDS,
    _UNIT_MAP,
    _clean_supplier_name,
    _detect_task_type,
    _extract_bids_from_text,
    _extract_credit_from_text,
    _extract_material,
    _extract_params,
    _extract_qual_from_text,
    _has_bid_intent,
)
from planner_builders import (
    PLANNER_SYSTEM_PROMPT,
    _build_goal,
    _build_rule_plan,
    _build_steps_for_task,
    _is_valid_price_in_query,
    _resolve_task_type,
    _sanitize_llm_params,
)

__all__ = [
    "VALID_TASK_TYPES",
    "PLANNER_SYSTEM_PROMPT",
    "make_plan",
    "_extract_params",
    "_detect_task_type",
    "_build_rule_plan",
    "_build_steps_for_task",
    "_build_goal",
    "_resolve_task_type",
    "_sanitize_llm_params",
]


def make_plan(query, params=None):
    """生成 Plan 对象，返回 (mode, plan, warnings)。"""
    override = dict(params or {})
    rule_plan = _build_rule_plan(query, override)
    warnings = []

    if not llm_client.is_configured():
        warnings.append("未配置大模型 API Key，本次由离线规则引擎执行 Plan-and-Solve")
        return "rule_fallback", rule_plan, warnings

    user_prompt = json.dumps({
        "query": query,
        "rule_extracted": rule_plan["extracted_params"],
        "rule_task_type": rule_plan["task_type"],
    }, ensure_ascii=False)

    resp = llm_client.chat(
        [
            {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.1,
        json_mode=True,
    )
    if not resp["ok"] or not isinstance(resp.get("parsed"), dict):
        err_code = resp.get("error") or "unknown"
        warnings.append(f"大模型规划异常（{err_code}），已自动降级为离线规则规划")
        return "rule_fallback", rule_plan, warnings

    llm_data = resp["parsed"]
    task_type = _resolve_task_type(query, rule_plan["task_type"], llm_data.get("task_type"))

    merged_params = _sanitize_llm_params(
        query,
        rule_plan["extracted_params"],
        llm_data.get("extracted_params"),
        task_type,
    )
    for k, v in override.items():
        if v is not None and v != "":
            merged_params[k] = v

    outline = rule_plan["outline"]
    if task_type in ("tender", "sourcing_and_tender"):
        raw_outline = llm_data.get("outline")
        if isinstance(raw_outline, list) and all(isinstance(x, str) and x.strip() for x in raw_outline) and raw_outline:
            outline = [x.strip() for x in raw_outline]
        elif not outline:
            outline = list(_TENDER_OUTLINE)
    else:
        outline = []

    goal = llm_data.get("goal")
    if not isinstance(goal, str) or not goal.strip():
        goal = _build_goal(task_type, merged_params, query)

    plan = {
        "goal": goal.strip(),
        "task_type": task_type,
        "extracted_params": merged_params,
        "outline": outline,
        "steps": _build_steps_for_task(task_type, merged_params),
    }
    return "llm", plan, warnings
