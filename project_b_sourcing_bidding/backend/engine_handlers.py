# -*- coding: utf-8 -*-
"""项目 B 执行引擎单步调度与结果拼装模块（拆分自 agent_engine.py）。"""
from datetime import datetime
import time

import agent_tools

_RESULT_TYPE_MAP = {
    "sourcing_and_tender": "composite",
    "tender": "document",
    "market": "market",
    "sourcing": "table",
    "bid_evaluate": "table",
}


def _append_warning(warnings, msg):
    if msg and msg not in warnings:
        warnings.append(msg)


def _enhance_tender_document(doc, ext, market_res, tender_hist):
    """在二期侧对模板标书初稿补充技术规格与本地历史成交参考（不修改 agents.py）。"""
    text = doc or ""
    spec = (ext.get("spec") or "").strip()
    if not spec and isinstance(tender_hist, dict) and tender_hist.get("common_specs"):
        spec = str(tender_hist["common_specs"][0])

    if spec and "- 技术规格：" not in text:
        anchor = f"- 采购内容：{ext.get('material', '')}，数量 {ext.get('quantity', '100')}{ext.get('unit', '吨')}"
        if anchor in text:
            text = text.replace(anchor, f"{anchor}\n- 技术规格：{spec}", 1)

    if (
        isinstance(market_res, dict)
        and market_res.get("degraded")
        and isinstance(tender_hist, dict)
        and tender_hist.get("found")
        and "## 七、" not in text
    ):
        specs_str = "、".join(tender_hist.get("common_specs") or []) or "参见历史标案"
        avg_p = tender_hist.get("avg_unit_price")
        min_p = tender_hist.get("min_unit_price")
        max_p = tender_hist.get("max_unit_price")
        unit = tender_hist.get("common_unit") or "吨"
        price_line = (
            f"{avg_p} 元/{unit}（区间 {min_p} ~ {max_p} 元/{unit}）"
            if avg_p is not None else "暂无有效单价记录"
        )
        text += (
            "\n## 七、本地历史成交参考（行情服务离线兜底）\n"
            f"- 历史采购记录：{tender_hist.get('record_count', 0)} 条\n"
            f"- 历史常见规格：{specs_str}\n"
            f"- 历史成交参考均价：{price_line}\n"
            "- 说明：因实时行情服务暂不可用，以上数据自动取自本地历史招标记录，仅作预算编制参考。\n"
        )
    return text


def _build_headline(task_type, ext, suppliers, doc, eval_res, market_res):
    mat = ext.get("material") or "目标原料"
    if task_type == "sourcing_and_tender":
        cnt = len(suppliers or [])
        return f"已完成 {mat} 供应商寻源（命中 {cnt} 家）与招标文件生成"
    if task_type == "tender":
        return f"已完成 {mat}（{ext.get('quantity', '100')}{ext.get('unit', '吨')}）招标文件生成"
    if task_type == "market":
        src = "项目 A 实时行情" if (market_res or {}).get("available") else "本地历史参考"
        return f"已获取 {mat} 行情分析（数据来源：{src}）"
    if task_type == "bid_evaluate":
        if isinstance(eval_res, dict) and eval_res.get("advice"):
            return eval_res["advice"]
        return "已完成智能评标校验"
    cnt = len(suppliers or [])
    return f"已完成 {mat} 供应商寻源，共匹配 {cnt} 家"


def _empty_result(material=""):
    return {
        "result_type": "table",
        "headline": "未能执行采购任务",
        "suppliers": None,
        "market": None,
        "tender_history": None,
        "document": None,
        "evaluation": None,
        "meta": {
            "material": material,
            "method": None,
            "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        },
    }


def _default_reflection(enable_reflection):
    if not enable_reflection:
        return {
            "passed": True,
            "mode": "rule",
            "checked_items": [],
            "issues": [],
            "summary": "已按请求跳过 Reflection 自检阶段",
        }
    return {
        "passed": True,
        "mode": "rule",
        "checked_items": ["基础执行状态检查"],
        "issues": [],
        "summary": "未挂载独立自检器，已通过基础状态校验",
    }


def execute_step(step_def, ext, ctx, warnings):
    """执行单个计划步骤，返回 (step_rec, context_patch, error_message)。"""
    tool_name = step_def["tool"]
    started = time.perf_counter()
    status = "done"
    summary = ""
    input_summary = {}
    output_summary = {}
    context_patch = {}
    error_message = None

    try:
        if tool_name == "get_market_with_fallback":
            mat = ext.get("material") or ""
            input_summary = {"material": mat, "days": 30}
            if not mat:
                status = "skipped"
                summary = "未识别到具体化工原料名，跳过行情查询"
            else:
                mres = agent_tools.get_market_with_fallback(mat, 30)
                ctx["market_res"] = mres
                context_patch["market_res"] = mres
                if mres.get("local_reference") and not ctx["tender_hist"]:
                    ctx["tender_hist"] = mres["local_reference"]
                    context_patch["tender_hist"] = mres["local_reference"]
                if mres["available"]:
                    fc = (mres.get("market") or {}).get("forecast") or {}
                    prof = (mres.get("market") or {}).get("profile") or {}
                    summary = (
                        f"已获取项目 A 行情：最新价 {prof.get('latest_price')} {prof.get('unit', '')}，"
                        f"下期预测 {fc.get('predict_next')}"
                    )
                else:
                    status = "degraded"
                    _append_warning(warnings, mres.get("degrade_message"))
                    loc = mres.get("local_reference") or {}
                    if loc.get("found"):
                        summary = (
                            f"{mres.get('degrade_message')}；本地命中 {loc.get('record_count')} 条历史标案，"
                            f"均价 {loc.get('avg_unit_price')} 元/{loc.get('common_unit', '吨')}"
                        )
                    else:
                        summary = mres.get("degrade_message") or "项目 A 不可达且本地无历史参考"
                output_summary = {
                    "available": mres["available"],
                    "source": mres["source"],
                    "degraded": mres["degraded"],
                }

        elif tool_name == "lookup_tender_history":
            mat = ext.get("material") or ""
            input_summary = {"material": mat, "limit": 5}
            if not mat:
                status = "skipped"
                summary = "未识别到原料名，跳过本地历史标案检索"
            else:
                hist = agent_tools.lookup_tender_history(mat, limit=5)
                ctx["tender_hist"] = hist
                context_patch["tender_hist"] = hist
                if hist["found"]:
                    specs = "、".join(hist["common_specs"][:3]) or "无"
                    summary = (
                        f"命中 {hist['record_count']} 条历史标案，常见规格 {specs}，"
                        f"历史均价 {hist['avg_unit_price']} 元/{hist['common_unit']}"
                    )
                else:
                    summary = f"本地 tenders.csv 中未找到「{mat}」的历史标案"
                output_summary = {
                    "found": hist["found"],
                    "record_count": hist["record_count"],
                    "avg_unit_price": hist["avg_unit_price"],
                }

        elif tool_name == "search_suppliers_filtered":
            mat = ext.get("material") or ""
            input_summary = {
                "material": mat,
                "top_k": ext.get("top_k", 10),
                "province": ext.get("province"),
                "qualification": ext.get("qualification"),
                "min_credit": ext.get("min_credit"),
            }
            if not mat:
                status = "skipped"
                summary = "未识别到原料名，请补充原料名称后再寻源"
                _append_warning(warnings, "未能从输入中识别原料名称，寻源步骤已跳过")
            else:
                sres = agent_tools.search_suppliers_filtered(
                    mat,
                    top_k=ext.get("top_k", 10),
                    province=ext.get("province"),
                    qualification=ext.get("qualification"),
                    min_credit=ext.get("min_credit"),
                )
                ctx["suppliers_res"] = sres
                context_patch["suppliers_res"] = sres
                if sres["total_matched"] == 0 and sres["unfiltered_count"] > 0:
                    summary = (
                        f"按当前筛选条件未命中供应商；若放宽地区/资质限制，共有 "
                        f"{sres['unfiltered_count']} 家「{mat}」供应商"
                    )
                elif sres["total_matched"] == 0:
                    summary = f"本地供应商库中暂未找到经营「{mat}」的企业"
                else:
                    summary = (
                        f"共匹配 {sres['total_matched']} 家供应商，"
                        f"已返回前 {len(sres['suppliers'])} 家（按信用等级降序）"
                    )
                output_summary = {
                    "total_matched": sres["total_matched"],
                    "returned": len(sres["suppliers"]),
                    "unfiltered_count": sres["unfiltered_count"],
                }

        elif tool_name == "generate_tender_draft":
            mat = (ext.get("material") or "").strip()
            if not mat:
                status = "skipped"
                summary = "未识别到具体化工原料名称，已跳过标书生成（避免误填默认原料），请补充采购标的"
                _append_warning(warnings, summary)
            else:
                tender_in = {
                    "material": mat,
                    "quantity": str(ext.get("quantity") or "100"),
                    "unit": str(ext.get("unit") or "吨"),
                    "purchaser": str(ext.get("purchaser") or "XX化工有限公司"),
                    "budget": str(ext.get("budget") or ""),
                    "method": str(ext.get("method") or "公开招标"),
                    "deadline": str(ext.get("deadline") or "20"),
                }
                input_summary = dict(tender_in)
                draft = agent_tools.generate_tender_draft(tender_in)
                enhanced_doc = _enhance_tender_document(
                    draft.get("document", ""),
                    ext,
                    ctx.get("market_res"),
                    ctx.get("tender_hist"),
                )
                ctx["document"] = enhanced_doc
                ctx["tender_meta"] = {
                    "material": draft.get("material", mat),
                    "method": draft.get("method", tender_in["method"]),
                }
                context_patch["document"] = enhanced_doc
                context_patch["tender_meta"] = ctx["tender_meta"]
                summary = f"已生成「{mat}」招标文件初稿（{len(enhanced_doc)} 字）"
                output_summary = {
                    "material": ctx["tender_meta"]["material"],
                    "method": ctx["tender_meta"]["method"],
                    "doc_length": len(enhanced_doc),
                }

        elif tool_name == "evaluate_bids_tool":
            bids = ext.get("bids") or []
            input_summary = {"bid_count": len(bids) if isinstance(bids, list) else 0}
            if not bids:
                status = "skipped"
                summary = "未提供投标报价列表，请补充供应商名称与报价后再评标"
                _append_warning(warnings, "未提供投标报价数据，评标步骤已跳过")
            else:
                eres = agent_tools.evaluate_bids_tool(bids)
                if eres.get("ok"):
                    ctx["eval_res"] = eres["data"]
                    context_patch["eval_res"] = eres["data"]
                    summary = eres["data"].get("advice") or "评标计算完成"
                    output_summary = {"ranking_count": len(eres["data"].get("ranking") or [])}
                else:
                    status = "error"
                    err = eres.get("error") or {}
                    summary = f"评标校验失败（{err.get('code')}）：{err.get('message')}"
                    error_message = summary
                    _append_warning(warnings, summary)
                    output_summary = {"error_code": err.get("code")}

        else:
            status = "skipped"
            summary = f"未识别的工具名：{tool_name}"

    except Exception as exc:  # noqa: BLE001
        status = "error"
        summary = f"工具 {tool_name} 执行异常：{type(exc).__name__}: {exc}"
        error_message = summary
        _append_warning(warnings, summary)

    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    step_rec = {
        "step_id": step_def["step_id"],
        "title": step_def["title"],
        "tool": tool_name,
        "status": status,
        "duration_ms": duration_ms,
        "summary": summary,
        "input_summary": input_summary,
        "output_summary": output_summary,
    }
    return step_rec, context_patch, error_message
