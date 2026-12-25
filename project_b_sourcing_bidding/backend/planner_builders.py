# -*- coding: utf-8 -*-
"""项目 B 规划步骤构建与大模型输出清洗模块（拆分自 agent_planner.py）。"""
import re

import agent_tools
from planner_extractors import (
    VALID_TASK_TYPES,
    _METHODS,
    _TENDER_OUTLINE,
    _TENDER_WORDS,
    _detect_task_type,
    _extract_params,
)

PLANNER_SYSTEM_PROMPT = (
    "你是化工采购 Plan-and-Solve 规划助手。请根据用户需求与已抽取参数，"
    "输出严格 JSON 对象，包含字段：\n"
    "- goal: 一句话任务目标\n"
    "- task_type: 只能是 sourcing / tender / sourcing_and_tender / bid_evaluate / market 之一。"
    "若需求涉及评标、评个标、打分、比价或比选，必须保持 bid_evaluate\n"
    "- extracted_params: 对已抽取参数做补充（material 只能是单个原料名，未提及则留空字符串；"
    "严禁编造公司名或报价金额）\n"
    "- outline: 如果是标书生成任务，给出 5~8 条中文章节大纲列表，否则为空列表 []"
)


def _build_steps_for_task(task_type, extracted_params):
    """按任务类型生成标准化工具执行步骤清单。"""
    mat = extracted_params.get("material") or "目标原料"
    if task_type == "sourcing":
        return [
            {
                "step_id": "step_1",
                "title": f"筛选 {mat} 供应商",
                "tool": "search_suppliers_filtered",
                "purpose": "按原料、地区、资质与信用等级匹配并排序供应商",
            },
            {
                "step_id": "step_2",
                "title": f"查询 {mat} 市场行情参考",
                "tool": "get_market_with_fallback",
                "purpose": "优先获取项目 A 实时行情，不可达时回退本地历史参考",
            },
        ]
    if task_type == "market":
        return [
            {
                "step_id": "step_1",
                "title": f"查询 {mat} 行情与预测价",
                "tool": "get_market_with_fallback",
                "purpose": "调用项目 A 获取原料参数与未来价格预测，失败则本地兜底",
            },
            {
                "step_id": "step_2",
                "title": f"检索 {mat} 历史中标记录",
                "tool": "lookup_tender_history",
                "purpose": "补充本地历史采购规格、常用招标方式与成交单价区间",
            },
        ]
    if task_type == "tender":
        return [
            {
                "step_id": "step_1",
                "title": f"查询 {mat} 行情与参考预算",
                "tool": "get_market_with_fallback",
                "purpose": "获取最新价与预测价用于估算参考预算",
            },
            {
                "step_id": "step_2",
                "title": f"检索 {mat} 历史标案参数",
                "tool": "lookup_tender_history",
                "purpose": "提取常见技术规格与历史成交参考单价",
            },
            {
                "step_id": "step_3",
                "title": f"按大纲生成 {mat} 招标公告",
                "tool": "generate_tender_draft",
                "purpose": "结合技术参数、行情参考与模板生成招标文件初稿",
            },
        ]
    if task_type == "sourcing_and_tender":
        return [
            {
                "step_id": "step_1",
                "title": f"查询 {mat} 行情与预测价",
                "tool": "get_market_with_fallback",
                "purpose": "优先获取项目 A 实时行情，不可达时回退本地历史参考",
            },
            {
                "step_id": "step_2",
                "title": f"检索 {mat} 历史标案参考",
                "tool": "lookup_tender_history",
                "purpose": "提取历史常用规格、单位与中标单价区间",
            },
            {
                "step_id": "step_3",
                "title": f"多条件筛选 {mat} 供应商",
                "tool": "search_suppliers_filtered",
                "purpose": "按地区、资质与信用等级筛选推荐供应商名单",
            },
            {
                "step_id": "step_4",
                "title": f"生成 {mat} 招标公告初稿",
                "tool": "generate_tender_draft",
                "purpose": "组装完整标书章节并附带参考价格信息",
            },
        ]
    steps = [
        {
            "step_id": "step_1",
            "title": "校验投标报价并计算综合排名",
            "tool": "evaluate_bids_tool",
            "purpose": "按价格分 60% + 商务资质分 40% 得出推荐中标候选人",
        }
    ]
    if extracted_params.get("material"):
        steps.append({
            "step_id": "step_2",
            "title": f"查询 {mat} 行情辅助比价",
            "tool": "get_market_with_fallback",
            "purpose": "补充市场参考价以核对投标报价合理性",
        })
    return steps


def _build_goal(task_type, extracted_params, query):
    mat = extracted_params.get("material") or "化工原料"
    qty = extracted_params.get("quantity") or "100"
    unit = extracted_params.get("unit") or "吨"
    method = extracted_params.get("method") or "公开招标"
    if task_type == "sourcing_and_tender":
        return f"筛选 {mat} 合格供应商并生成 {qty}{unit} {method}文件"
    if task_type == "tender":
        return f"生成 {mat}（{qty}{unit}）{method}招标文件并补充行情参考"
    if task_type == "market":
        return f"查询 {mat} 实时行情走势与本地历史采购价格参考"
    if task_type == "bid_evaluate":
        return f"校验投标报价并输出 {mat} 综合评分与中标候选人建议"
    return f"按条件筛选并推荐 {mat} 优质供应商"


def _build_rule_plan(query, override_params=None):
    extracted = _extract_params(query, override_params)
    task_type = _detect_task_type(query, extracted)
    outline = list(_TENDER_OUTLINE) if task_type in ("tender", "sourcing_and_tender") else []
    steps = _build_steps_for_task(task_type, extracted)
    return {
        "goal": _build_goal(task_type, extracted, query),
        "task_type": task_type,
        "extracted_params": extracted,
        "outline": outline,
        "steps": steps,
    }


def _resolve_task_type(query, rule_task_type, llm_task_type):
    """任务类型护栏：防止小模型将强信号任务（评标/复合/招标）降级或篡改。"""
    text = (query or "").strip()
    if rule_task_type == "bid_evaluate":
        return "bid_evaluate"
    if llm_task_type not in VALID_TASK_TYPES:
        return rule_task_type
    if rule_task_type == "sourcing_and_tender" and llm_task_type in ("sourcing", "tender"):
        return "sourcing_and_tender"
    if rule_task_type == "tender" and any(w in text for w in _TENDER_WORDS):
        if llm_task_type not in ("tender", "sourcing_and_tender"):
            return "tender"
    return llm_task_type


def _is_valid_price_in_query(price_val, query):
    """检查数值报价是否真实出自用户原文（防止 LLM 凭空编造报价）。"""
    try:
        num = float(price_val)
    except (TypeError, ValueError):
        return False
    text = query or ""
    candidates = [str(num), str(int(num)) if num.is_integer() else ""]
    return any(c and c in text for c in candidates)


def _sanitize_llm_params(query, rule_params, llm_ext, task_type):
    """清洗并安全合并大模型抽取参数，拦截整串抄录、伪造报价与默认值回写。"""
    merged = dict(rule_params)
    if not isinstance(llm_ext, dict):
        return merged

    text = (query or "").strip()
    known_mats = set(agent_tools.list_known_materials())

    if not merged.get("material"):
        mat = llm_ext.get("material")
        if isinstance(mat, str):
            mat_s = mat.strip()
            has_sep = any(ch in mat_s for ch in (",", "，", "、", "/", ";", "；", "\n"))
            if mat_s and not has_sep and len(mat_s) <= 16 and mat_s in known_mats:
                if task_type != "bid_evaluate" or mat_s in text:
                    merged["material"] = mat_s

    if not merged.get("bids"):
        raw_bids = llm_ext.get("bids")
        if isinstance(raw_bids, list) and raw_bids:
            clean_bids = []
            all_ok = True
            for b in raw_bids:
                if not isinstance(b, dict):
                    all_ok = False
                    break
                sup = str(b.get("supplier") or "").strip()
                if not sup or not _is_valid_price_in_query(b.get("price"), text):
                    all_ok = False
                    break
                item = dict(b)
                item["supplier"] = sup
                item["price"] = float(b["price"])
                clean_bids.append(item)
            if all_ok and clean_bids:
                merged["bids"] = clean_bids

    if merged.get("top_k") == 10 and "top_k" in llm_ext:
        try:
            k_val = int(llm_ext["top_k"])
            merged["top_k"] = max(1, min(k_val, 50))
        except (TypeError, ValueError):
            pass

    for key in ("province", "qualification", "spec", "budget"):
        if not merged.get(key):
            val = llm_ext.get(key)
            if isinstance(val, str) and val.strip():
                merged[key] = val.strip()

    if not merged.get("min_credit"):
        mc = str(llm_ext.get("min_credit") or "").strip().upper()
        if mc in ("AAA", "AA", "A", "BBB"):
            merged["min_credit"] = mc

    if merged.get("quantity") == "100" and llm_ext.get("quantity") not in (None, ""):
        q_str = str(llm_ext["quantity"]).strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", q_str):
            merged["quantity"] = q_str

    if merged.get("deadline") == "20" and llm_ext.get("deadline") not in (None, ""):
        d_str = str(llm_ext["deadline"]).strip()
        if re.fullmatch(r"\d+", d_str):
            merged["deadline"] = d_str

    if merged.get("method") == "公开招标":
        m_str = str(llm_ext.get("method") or "").strip()
        if m_str in _METHODS:
            merged["method"] = m_str

    if merged.get("purchaser") == "XX化工有限公司":
        p_str = str(llm_ext.get("purchaser") or "").strip()
        if p_str and len(p_str) <= 30:
            merged["purchaser"] = p_str

    return merged
