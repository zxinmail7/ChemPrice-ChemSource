# -*- coding: utf-8 -*-
"""项目 B 执行引擎单步调度与结果拼装模块（拆分自 agent_engine.py）。"""
from datetime import datetime
import json
import re
import time

import agent_tools
import llm_client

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


def _llm_enrich_tender_custom_clauses(doc, query, ext):
    """接入真实 LLM 时，依据用户原话提取非标/个性化采购要求并写入标书定制小节。

    仅补充定制技术与商务要求，不篡改报价、预算估算公式与法定危化/20日红线；
    未配置 LLM 或调用失败时静默返回原标书，保证离线兜底零回归。
    """
    q = (query or "").strip()
    if not q or not doc or not llm_client.is_configured():
        return doc, False

    material = (ext.get("material") or "").strip() or "目标化工原料"
    messages = [
        {
            "role": "system",
            "content": (
                "你是资深化工采购与招投标法务专家。"
                "请阅读采购人的原始需求，提取其中除基础品名/数量/地区/公开招标方式之外的【个性化或非标要求】"
                "（例如：分批交付、槽车/夜班卸货、第三方SGS/CMA检测报告、指定纯度或杂质指标、包装要求、付款/账期、质保售后等）。\n"
                "输出规则：\n"
                "1. 若存在个性化要求，请输出 2～6 条规范的招标条款（每行以 `- **条款主题**：具体要求` 开头），"
                "逐条落实用户原话中的所有特殊要求，语言严谨专业，严禁编造具体金额、供应商名称或虚假国标号。\n"
                "2. 不要输出 Markdown 标题（不要 # / ## / ###），不要解释说明。\n"
                "3. 若用户需求仅包含常规品名、数量、地区、危化证和标书起草，没有任何额外个性化要求，请仅输出 `NONE`。"
            ),
        },
        {
            "role": "user",
            "content": f"采购标的：{material}\n采购人原始需求：{q}",
        },
    ]
    res = llm_client.chat(messages, temperature=0.25, json_mode=False, timeout=20)
    if not res.get("ok"):
        return doc, False

    raw = (res.get("content") or "").strip()
    if not raw or raw.upper().startswith("NONE") or raw in ("无", "无额外要求"):
        return doc, False

    cleaned_lines = []
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("```"):
            continue
        if not s.startswith("- "):
            s = f"- {s.lstrip('•*0123456789.、 ')}"
        cleaned_lines.append(s)

    if not cleaned_lines:
        return doc, False

    custom_block = (
        "### 采购人定制技术与商务要求（AI 依据需求定制）\n"
        + "\n".join(cleaned_lines[:8])
        + "\n\n"
    )
    if "### 采购人定制技术与商务要求" in doc:
        return doc, False
    if "## 六、联系方式" in doc:
        return doc.replace("## 六、联系方式", f"{custom_block}## 六、联系方式", 1), True
    return f"{doc.rstrip()}\n\n{custom_block}", True


def synthesize_llm_summary(query, task_type, ext, result, reflection):
    """接入真实 LLM 时，基于已落库/工具查得的真实事实生成自然语言采购综合分析。

    严格以工具结果为唯一事实来源（不编造报价与企业名）；离线或调用失败返回 None，
    前端自动回退至结构化 3 点摘要。
    """
    q = (query or "").strip()
    if not q or not isinstance(result, dict) or not llm_client.is_configured():
        return None

    suppliers = result.get("suppliers") or []
    top_suppliers = [
        {
            "name": s.get("company_name"),
            "province": s.get("province"),
            "credit": s.get("credit_level"),
            "qualification": s.get("qualification"),
        }
        for s in suppliers[:4]
    ]

    market = result.get("market") or {}
    market_brief = None
    if market.get("available") and isinstance(market.get("market"), dict):
        prof = market["market"].get("profile") or {}
        fc = market["market"].get("forecast") or {}
        market_brief = {
            "source": "ChemPrice 实时联调",
            "latest_price": prof.get("latest_price"),
            "unit": prof.get("unit") or "吨",
            "predict_next": fc.get("predict_next"),
            "trend": fc.get("trend"),
        }
    elif market.get("degraded"):
        market_brief = {
            "source": "行情服务降级（本地历史标案兜底）",
            "degrade_message": market.get("degrade_message"),
        }

    hist = result.get("tender_history") or {}
    hist_brief = (
        {
            "record_count": hist.get("record_count"),
            "avg_unit_price": hist.get("avg_unit_price"),
            "common_unit": hist.get("common_unit"),
            "common_specs": (hist.get("common_specs") or [])[:3],
        }
        if hist.get("found")
        else None
    )

    eval_res = result.get("evaluation") or {}
    eval_brief = None
    if isinstance(eval_res, dict) and eval_res.get("ranking"):
        eval_brief = {
            "advice": eval_res.get("advice"),
            "top_candidates": [
                {
                    "supplier": r.get("supplier"),
                    "price": r.get("price"),
                    "total": r.get("total"),
                    "qualification": r.get("qualification"),
                    "disqualified": r.get("disqualified", False),
                }
                for r in (eval_res.get("ranking") or [])[:4]
            ],
        }

    refl_issues = [
        {
            "code": i.get("code"),
            "severity": i.get("severity"),
            "message": i.get("message"),
            "auto_fixed": i.get("auto_fixed"),
        }
        for i in ((reflection or {}).get("issues") or [])[:5]
    ]

    grounding = {
        "task_type": task_type,
        "material": ext.get("material"),
        "region": ext.get("province"),
        "quantity": ext.get("quantity"),
        "unit": ext.get("unit"),
        "matched_supplier_count": len(suppliers) if result.get("suppliers") is not None else None,
        "top_suppliers": top_suppliers,
        "market": market_brief,
        "tender_history": hist_brief,
        "evaluation": eval_brief,
        "tender_generated": bool(result.get("document")),
        "custom_clauses_embedded": "采购人定制技术与商务要求" in (result.get("document") or ""),
        "reflection_issues": refl_issues,
    }

    messages = [
        {
            "role": "system",
            "content": (
                "你是 ChemSource 资深化工采购与供应链合规顾问。"
                "请严格依据提供的【真实执行结果 JSON】直接回复采购人的具体需求。\n"
                "要求：\n"
                "1. 结合用户原话里的个性化诉求（如交付方式、第三方检测、价格时机、合规资质、评标取舍）给出有针对性的专业建议，"
                "语言自然清晰、像资深采购顾问，不要机械照抄固定模板。\n"
                "2. 输出 3～4 条精炼要点（每条以 `- **小标题**：内容` 开头，总字数 160～320 字），重点突出决策建议与合规提醒。\n"
                "3. 严禁编造任何未在 JSON 中出现的企业名称、价格数字、信用等级或检测标准。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"采购人原始提问：{q}\n\n"
                f"真实执行结果 JSON：\n{json.dumps(grounding, ensure_ascii=False)}"
            ),
        },
    ]
    res = llm_client.chat(messages, temperature=0.35, json_mode=False, timeout=20)
    if not res.get("ok"):
        return None
    text = (res.get("content") or "").strip()
    return re.sub(r"^```(?:markdown)?\s*|\s*```$", "", text).strip() or None


def execute_step(step_def, ext, ctx, warnings, query="", mode="rule_fallback"):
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
                custom_enriched = False
                if mode == "llm" and llm_client.is_configured():
                    enhanced_doc, custom_enriched = _llm_enrich_tender_custom_clauses(
                        enhanced_doc, query, ext
                    )
                ctx["document"] = enhanced_doc
                ctx["tender_meta"] = {
                    "material": draft.get("material", mat),
                    "method": draft.get("method", tender_in["method"]),
                }
                context_patch["document"] = enhanced_doc
                context_patch["tender_meta"] = ctx["tender_meta"]
                summary = (
                    f"已生成「{mat}」招标文件初稿（{len(enhanced_doc)} 字"
                    f"{'，已按需求补充定制条款' if custom_enriched else ''}）"
                )
                output_summary = {
                    "material": ctx["tender_meta"]["material"],
                    "method": ctx["tender_meta"]["method"],
                    "doc_length": len(enhanced_doc),
                    "custom_clauses_added": custom_enriched,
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
