# -*- coding: utf-8 -*-
"""二期 Agent 双层 Reflection 自检与自动修正器。

第一层（确定性化工规则，100% 必跑）：
  - 标书核对：技术规格缺失补全、危化品强制合规（MSDS/危化运输）、未填预算按历史均价测算/提示、
    到货验收与违约条款补全、默认占位采购人提醒；
  - 寻源核对：筛选条件过严导致 0 命中时自动放宽条件重试并标明放宽说明；
  - 评标核对：有效投标家数不足 3 家提醒、高低报价差超 30% 异常波动提醒；
  - 行情核对：项目 A 降级时核验本地历史兜底情况。

第二层（可选大模型语义复核）：
  - 仅在配置了 LLM_API_KEY 且产出标书正文时触发，失败自动降级为纯规则自检。
"""
import json
import re

import agent_tools
import llm_client
import rag_kb

_HAZMAT_MATERIALS = {
    "甲醇", "乙醇", "硫酸", "盐酸", "硝酸", "液氨", "液碱", "烧碱",
    "双氧水", "甲醛", "丙酮", "甲苯", "二甲苯", "苯乙烯", "环氧丙烷",
    "丁二烯", "正丁醇", "异丙醇", "丙烯酸", "冰醋酸", "纯苯", "乙烯",
    "丙烯", "环氧树脂", "乙二醇", "丙二醇",
    "苯酚", "磷酸", "甲基丙烯酸甲酯",
}

_NON_HAZMAT_EXCLUSIONS = {
    "纯碱", "钛白粉", "聚乙烯", "聚丙烯", "聚氯乙烯",
    "尿素", "甘油", "碳酸钙", "乙二醇",
}

_HAZMAT_KEYWORDS = (
    "氯", "氨", "氟", "苯", "酸", "碱", "醛", "酮",
    "酯", "胺", "醚", "硝基", "氰", "过氧",
)

_PRECURSOR_MATERIALS = {"硫酸", "盐酸", "甲苯", "丙酮"}


def _issue(code, severity, field, message, auto_fixed=False, fix_note=""):
    return {
        "code": code,
        "severity": severity,
        "field": field,
        "message": message,
        "auto_fixed": bool(auto_fixed),
        "fix_note": fix_note,
    }


def _append_warning(warnings, msg):
    if msg and msg not in warnings:
        warnings.append(msg)


def _is_hazmat(material):
    mat = (material or "").strip()
    if not mat:
        return False
    if mat in _NON_HAZMAT_EXCLUSIONS:
        return False
    for ex in _NON_HAZMAT_EXCLUSIONS:
        if ex in mat and not any(h in mat.replace(ex, "") for h in _HAZMAT_KEYWORDS):
            return False
    if mat in _HAZMAT_MATERIALS:
        return True
    if any(h in mat for h in _HAZMAT_MATERIALS if h not in _NON_HAZMAT_EXCLUSIONS):
        return True
    return any(kw in mat for kw in _HAZMAT_KEYWORDS)


def _is_precursor(material):
    mat = (material or "").strip()
    if not mat:
        return False
    if mat in _PRECURSOR_MATERIALS:
        return True
    return any(p in mat for p in _PRECURSOR_MATERIALS)


def _check_and_fix_document(doc, ext, tender_hist, issues, checked_items):
    checked_items.extend([
        "关键技术参数完整性（原料/规格/数量/单位）",
        "商务条款完整性（采购方式/预算/截止期限/采购人）",
        "危化品强制合规条款（危化证/MSDS/运输资质）",
        "到货质量验收与违约保障条款",
    ])
    text = doc
    material = (ext.get("material") or "").strip()
    quantity = str(ext.get("quantity") or "100").strip()
    unit = str(ext.get("unit") or "吨").strip()

    # 1. 技术规格补全
    if "- 技术规格：" not in text:
        common_specs = (tender_hist or {}).get("common_specs") or []
        spec_val = str(common_specs[0]) if common_specs else "国标工业级（待采购人按工艺指标补充）"
        m_content = re.search(r"^(- 采购内容：[^\n]*)$", text, re.MULTILINE)
        if m_content:
            line = m_content.group(1)
            text = text.replace(line, f"{line}\n- 技术规格：{spec_val}", 1)
            issues.append(_issue(
                "MISSING_SPEC",
                "warning",
                "spec",
                "招标正文缺少明确技术规格指标，已自动补充参考规格",
                auto_fixed=True,
                fix_note=f"已在项目概况补充「- 技术规格：{spec_val}」",
            ))

    # 2. 危化品合规条款（MSDS + 危化品道路运输）
    if _is_hazmat(material) and ("MSDS" not in text and "危险货物道路运输" not in text):
        extra_clause = (
            "5. 供货时须随批提供化学品安全技术说明书（MSDS/SDS）及出厂质检报告（COA），"
            "承运单位须具备危险货物道路运输资质。"
        )
        anchor = "4. 未被列入经营异常名录或严重违法失信名单。"
        if anchor in text:
            text = text.replace(anchor, f"{anchor}\n{extra_clause}", 1)
        elif "## 三、" in text:
            text = text.replace("## 三、", f"{extra_clause}\n\n## 三、", 1)
        else:
            text += f"\n{extra_clause}\n"
        issues.append(_issue(
            "HAZMAT_COMPLIANCE",
            "warning",
            "qualification",
            f"「{material}」属于危险化学品，原资格要求缺少 MSDS/SDS 及危化品运输资质要求",
            auto_fixed=True,
            fix_note="已在资格要求末尾自动追加第 5 条危化品储运与质检合规条款",
        ))

    # 2.5 易制毒化学品购买与运输备案合规条款
    if _is_precursor(material):
        checked_items.append("易制毒化学品购买与运输备案合规条款")
        if "易制毒" not in text:
            precursor_clause = (
                "6. 本次采购标的属于易制毒化学品，须严格执行《易制毒化学品管理条例》，"
                "买卖及承运各方须按规定向公安机关办理易制毒化学品购买备案证明与运输备案证明，"
                "严禁无证购销及超备案数量交付。"
            )
            hazmat_anchor = "承运单位须具备危险货物道路运输资质。"
            fallback_anchor = "4. 未被列入经营异常名录或严重违法失信名单。"
            if hazmat_anchor in text:
                text = text.replace(hazmat_anchor, f"{hazmat_anchor}\n{precursor_clause}", 1)
            elif fallback_anchor in text:
                text = text.replace(fallback_anchor, f"{fallback_anchor}\n{precursor_clause}", 1)
            elif "## 三、" in text:
                text = text.replace("## 三、", f"{precursor_clause}\n\n## 三、", 1)
            else:
                text += f"\n{precursor_clause}\n"
            issues.append(_issue(
                "PRECURSOR_COMPLIANCE",
                "warning",
                "qualification",
                f"「{material}」属于第三类易制毒化学品，原资格要求缺少购买与运输备案合规条款",
                auto_fixed=True,
                fix_note="已在资格要求中自动补充易制毒化学品购买与运输备案要求",
            ))

    # 3. 采购预算空值自检与历史均价测算
    budget_placeholder = "- 采购预算：详见招标文件"
    if re.search(r"^- 采购预算：详见招标文件\s*$", text, re.MULTILINE):
        avg_p = (tender_hist or {}).get("avg_unit_price")
        hist_unit = (tender_hist or {}).get("common_unit") or "吨"
        replaced = None
        if avg_p is not None and hist_unit == unit:
            try:
                qty_val = float(quantity.replace(",", ""))
                if qty_val > 0:
                    total = qty_val * float(avg_p)
                    replaced = (
                        f"- 采购预算：详见招标文件（本地历史均价估算约 {total:,.2f} 元，"
                        f"按 {avg_p} 元/{unit} × {quantity}{unit} 测算，正式发标前请人工核定控制价）"
                    )
                    note = f"已按本地历史均价 {avg_p} 元/{unit} 自动估算参考预算约 {total:,.2f} 元"
            except (TypeError, ValueError):
                replaced = None

        if replaced is None:
            replaced = (
                "- 采购预算：详见招标文件（提示：未填写预算且行情服务暂离线，"
                "正式发标前请采购人人工核定控制价）"
            )
            note = "已在采购预算行补充人工核定控制价提醒"

        text = re.sub(r"^- 采购预算：详见招标文件\s*$", replaced, text, count=1, flags=re.MULTILINE)
        issues.append(_issue(
            "BUDGET_UNSPECIFIED",
            "warning",
            "budget",
            "采购预算未明确填报，且未能从实时行情自动估算控制价",
            auto_fixed=True,
            fix_note=note,
        ))

    # 4. 到货质量验收与违约保障条款
    if "验收" not in text:
        qa_block = (
            "### 补充商务与质量验收条款（自检自动补全）\n"
            "- 到货验收：每批次货物须附出厂质检报告（COA），采购人按国标或合同约定指标抽检；"
            "指标不符时供应商须无条件退换货并承担由此产生的费用。\n"
            "- 履约保障：未按期交货或包装/资质不符合安全规范的，按合同约定承担逾期违约金及安全责任。\n\n"
        )
        if "## 六、联系方式" in text:
            text = text.replace("## 六、联系方式", f"{qa_block}## 六、联系方式", 1)
        else:
            text += f"\n{qa_block}"
        issues.append(_issue(
            "MISSING_DELIVERY_QA_CLAUSE",
            "warning",
            "document",
            "标书缺少到货质量抽检、退换货及逾期违约条款",
            auto_fixed=True,
            fix_note="已自动补全《补充商务与质量验收条款》小节",
        ))

    # 5. 默认占位采购人提醒（不瞎编名称，仅提示人工替换）
    if "XX化工有限公司" in text:
        issues.append(_issue(
            "PLACEHOLDER_PURCHASER",
            "info",
            "purchaser",
            "采购人当前为默认占位名称「XX化工有限公司」，正式发标前请替换为实际采购主体",
            auto_fixed=False,
            fix_note="保留占位符，提示人工确认",
        ))

    # 6. 公开招标法定 20 日截止期合规检查
    method = str(ext.get("method") or "")
    try:
        dl_days = int(ext.get("deadline") or 20)
    except (TypeError, ValueError):
        dl_days = 20
    if method == "公开招标" and dl_days < 20:
        issues.append(_issue(
            "LEGAL_DEADLINE_TOO_SHORT",
            "warning",
            "deadline",
            f"公开招标投标截止期为 {dl_days} 天，低于《招标投标法》第二十四条最短 20 日要求",
            auto_fixed=False,
            fix_note="请采购人确认是否调整为 ≥20 日或改用其他采购方式",
        ))

    # 7. 生产知识库 RAG 合规依据召回（在完成上述正文强制条款自检与补全之后追加，不干扰条款核验）
    if material and "## 八、法规与知识库参考依据" not in text:
        rag_docs = rag_kb.retrieve(
            f"{material} 采购 招标 危化 资质 验收 合规 标准",
            filters={"material": material},
            top_k=2,
        )
        if rag_docs:
            checked_items.append("生产知识库（RAG）法规与技术标准依据召回")
            cite_lines = [
                f"- [{d.get('id')}] **{d.get('title')}**：{d.get('content')}"
                for d in rag_docs
            ]
            text += "\n## 八、法规与知识库参考依据（RAG 召回）\n" + "\n".join(cite_lines) + "\n"

    return text


def _check_and_relax_sourcing(plan, step_logs, updated_result, warnings, issues, checked_items):
    checked_items.append("供应商筛选覆盖度与法定资质合规红线检查")
    suppliers = updated_result.get("suppliers")
    if suppliers is None or len(suppliers) > 0:
        return

    ext = plan.get("extracted_params") or {}
    mat = (ext.get("material") or "").strip()
    if not mat:
        return

    unfiltered_count = 0
    for s in step_logs:
        if s.get("tool") == "search_suppliers_filtered":
            unfiltered_count = int((s.get("output_summary") or {}).get("unfiltered_count") or 0)
            break

    if unfiltered_count <= 0:
        issues.append(_issue(
            "SOURCING_NO_MATCH",
            "warning",
            "suppliers",
            f"本地供应商库中暂未找到经营「{mat}」的记录，建议核对原料别名或扩充供应商名录",
            auto_fixed=False,
            fix_note="",
        ))
        return

    top_k = min(5, int(ext.get("top_k") or 10))
    orig_qual = (ext.get("qualification") or "").strip() or None
    prov = (ext.get("province") or "").strip() or None
    min_credit = (ext.get("min_credit") or "").strip() or None

    hazmat = _is_hazmat(mat)
    # 资质防绕过：危化品放宽检索时强制锁定为「危险化学品经营许可证」，禁止被 ISO9001 等非危化资质替代
    qual = "危险化学品经营许可证" if hazmat else orig_qual

    # 法定安全/危化资质红线：当标的为危化品或用户明确要求危化/安许资质时，严禁清空资质推荐无证企业
    is_statutory = hazmat or bool(
        qual and any(k in qual for k in ("危化", "危险化学品", "安全", "安许"))
    )

    relaxed = None
    relax_desc = ""

    # 1. 优先保留/强制法定资质要求，仅放宽地区 / 信用等级（或纠正危化品的非危化资质筛选）
    if qual and (prov or min_credit or (hazmat and orig_qual != qual)):
        if prov and min_credit:
            cand = agent_tools.search_suppliers_filtered(
                mat, top_k=top_k, province=prov, qualification=qual
            )
            if cand.get("suppliers"):
                relaxed = cand
                relax_desc = (
                    f"已保留法定资质「{qual}」与地区「{prov}」，放宽信用等级限制（原 {min_credit}），"
                    f"补充 {len(cand['suppliers'])} 家持证备选供应商"
                )
        if relaxed is None:
            cand = agent_tools.search_suppliers_filtered(mat, top_k=top_k, qualification=qual)
            if cand.get("suppliers"):
                relaxed = cand
                relax_desc = (
                    f"已严格保留资质要求「{qual}」，仅放宽地区/信用限制，"
                    f"为您补充全国范围内 {len(cand['suppliers'])} 家持证备选供应商"
                )

    # 2. 若属于法定危化/安许资质红线且全库无持证商，绝不清空资质推荐无证企业
    if relaxed is None and is_statutory and qual:
        msg = (
            f"「{mat}」涉及法定安全/危化资质「{qual}」，全库暂未匹配到持证供应商；"
            f"基于合规红线严禁放宽法定资质或推荐无证企业，请补充持证供应商名录。"
        )
        _append_warning(warnings, msg)
        updated_result["suppliers"] = []
        updated_result["meta"]["sourcing_relaxed"] = False
        issues.append(_issue(
            "SOURCING_STATUTORY_NO_MATCH",
            "warning",
            "suppliers",
            msg,
            auto_fixed=False,
            fix_note="严守危化/安许合规红线，拒绝降级推荐无证供应商",
        ))
        return

    # 3. 仅非危化且无法定资质要求时，允许放宽至全库备选
    if relaxed is None and not is_statutory:
        cand = agent_tools.search_suppliers_filtered(mat, top_k=top_k)
        if cand.get("suppliers"):
            relaxed = cand
            relax_desc = f"已自动放宽地区与一般筛选条件，为您补充全库 {len(cand['suppliers'])} 家「{mat}」备选供应商"
    elif relaxed is None and not qual:
        # 危化品但用户未指定具体 qual 仅按地区/信用筛选 0 命中：放宽地区/信用，但优先筛持危化/安许证企业
        for safe_q in ("危险化学品经营许可证", "安全生产许可证"):
            cand = agent_tools.search_suppliers_filtered(mat, top_k=top_k, qualification=safe_q)
            if cand.get("suppliers"):
                relaxed = cand
                relax_desc = (
                    f"已放宽地区/信用限制，并按危化品合规要求保留「{safe_q}」筛选，"
                    f"为您补充 {len(cand['suppliers'])} 家持证备选供应商"
                )
                break

    if relaxed and relaxed.get("suppliers"):
        updated_result["suppliers"] = relaxed["suppliers"]
        updated_result["meta"]["sourcing_relaxed"] = True
        updated_result["meta"]["relax_note"] = relax_desc
        _append_warning(warnings, f"精确寻源 0 命中，{relax_desc}")

        if plan.get("task_type") == "sourcing_and_tender":
            updated_result["headline"] = (
                f"已完成 {mat} 寻源（精确条件 0 命中，已放宽地区/信用补充 {len(relaxed['suppliers'])} 家持证备选）与招标文件生成"
            )
        else:
            updated_result["headline"] = f"{mat} 精确筛选 0 命中，已自动放宽地区/信用推荐 {len(relaxed['suppliers'])} 家备选供应商"

        issues.append(_issue(
            "SOURCING_EMPTY_RELAXED",
            "warning",
            "suppliers",
            f"原筛选条件过严导致 0 命中（库中共有 {unfiltered_count} 家经营「{mat}」）",
            auto_fixed=True,
            fix_note=relax_desc,
        ))


def _check_bid_evaluation(plan, updated_result, issues, checked_items):
    checked_items.append("评标资格初审、有效投标数与异常价差核验")
    ev = updated_result.get("evaluation")
    if not isinstance(ev, dict) or not ev.get("ranking"):
        issues.append(_issue(
            "BID_EVAL_INCOMPLETE",
            "error",
            "evaluation",
            "未产出有效评标排名结果，请检查投标人名称与正数报价格式",
            auto_fixed=False,
            fix_note="",
        ))
        return

    ext = (plan or {}).get("extracted_params") or {}
    material = (ext.get("material") or "").strip()
    require_qual = _is_hazmat(material)
    unqual_markers = {"无", "暂无", "无资质", "没有", "none", "null", "n/a", "-", "--"}

    ranking = [dict(r) for r in ev["ranking"]]
    disqualified_names = []
    for r in ranking:
        q_raw = str(r.get("qualification") or "").strip().lower()
        explicitly_unqual = q_raw in unqual_markers
        missing_hazmat_qual = require_qual and (not q_raw or explicitly_unqual)
        if r.get("disqualified") or explicitly_unqual or missing_hazmat_qual:
            r["disqualified"] = True
            disqualified_names.append(r["supplier"])
        else:
            r["disqualified"] = False

    ranking.sort(key=lambda x: (1 if x["disqualified"] else 0, -float(x.get("total") or 0)))
    ev["ranking"] = ranking
    qualified = [r for r in ranking if not r["disqualified"]]

    if disqualified_names:
        if not qualified:
            ev["advice"] = (
                f"资格初审拦截：全部投标人（{'、'.join(disqualified_names)}）均缺失「{material or '标的'}」必备资质，"
                f"禁止定标，须重新组织合规招标。"
            )
            issues.append(_issue(
                "UNQUALIFIED_BIDDER",
                "error",
                "bids.qualification",
                f"所有投标人（{'、'.join(disqualified_names)}）均未通过资格初审（无资质或缺少危化资质），已阻断推荐",
                auto_fixed=False,
                fix_note="已全部标记 disqualified=True，禁止任何无证企业成为中标候选人",
            ))
        else:
            winner = qualified[0]
            ev["advice"] = (
                f"推荐 {winner['supplier']} 为第一中标候选人，综合得分 {winner['total']}，"
                f"报价 {winner['price']} 元，价格分 {winner['price_score']}。"
                f"（已对无必备资质投标人 {'、'.join(disqualified_names)} 执行资格初审否决，不得列为第一中标候选人；"
                f"最终定标请由评标委员会结合技术标与资质原件人工复核。）"
            )
            issues.append(_issue(
                "UNQUALIFIED_BIDDER",
                "warning",
                "bids.qualification",
                f"投标人 {'、'.join(disqualified_names)} 缺失必备资质或标注无资质，已执行资格初审否决，不得排为第一中标候选人",
                auto_fixed=True,
                fix_note=f"已标记 disqualified=True 并重排，当前第一合规候选人为 {winner['supplier']}",
            ))

    if len(qualified) < 3:
        issues.append(_issue(
            "INSUFFICIENT_BIDDERS",
            "warning",
            "bids",
            f"当前通过资格初审的有效投标人仅 {len(qualified)} 家（公开招标法定通常需不少于 3 家），请注意流标或转采购方式风险",
            auto_fixed=False,
            fix_note="",
        ))

    prices = [float(r["price"]) for r in ranking if r.get("price") is not None]
    if len(prices) >= 2:
        min_p = min(prices)
        max_p = max(prices)
        if min_p > 0 and (max_p - min_p) / min_p > 0.30:
            spread_pct = round((max_p - min_p) / min_p * 100, 1)
            issues.append(_issue(
                "PRICE_SPREAD_ALERT",
                "warning",
                "bids.price",
                f"最高报价与最低报价价差达 {spread_pct}%（{min_p} ~ {max_p}），建议核查是否存在异常低价恶意竞标或高估冒算",
                auto_fixed=False,
                fix_note="",
            ))


def _check_market(updated_result, issues, checked_items):
    checked_items.append("行情实时性与降级兜底核验")
    mres = updated_result.get("market") or {}
    if mres.get("degraded"):
        hist_found = bool((updated_result.get("tender_history") or {}).get("found"))
        issues.append(_issue(
            "MARKET_DEGRADED_FALLBACK",
            "info",
            "market",
            mres.get("degrade_message") or "实时行情服务不可用",
            auto_fixed=hist_found,
            fix_note="已自动补充本地历史标案成交参考" if hist_found else "本地暂无历史标案，请人工核价",
        ))


def _llm_semantic_review(doc, ext, issues, warnings):
    """第二层可选大模型语义复核：绝不编造数字，失败立即回退规则模式。"""
    if not llm_client.is_configured() or not doc:
        return "rule"

    sys_prompt = (
        "你是化工采购标书合规审核专家。请对已生成的招标公告做最后一次语义复核，"
        "重点排查是否有技术或商务遗漏。严禁编造任何价格或公司名称。\n"
        "请只输出 JSON 对象：{\"extra_issues\": [{\"code\": str, \"severity\": \"info\"|\"warning\", "
        "\"field\": str, \"message\": str}], \"review_note\": str}"
    )
    user_prompt = json.dumps({
        "material": ext.get("material"),
        "method": ext.get("method"),
        "document": doc[:3000],
    }, ensure_ascii=False)

    resp = llm_client.chat(
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.1,
        json_mode=True,
    )
    if not resp["ok"] or not isinstance(resp.get("parsed"), dict):
        _append_warning(warnings, "大模型语义自检异常，已由确定性化工规则完成自检修正")
        return "rule"

    extra = resp["parsed"].get("extra_issues")
    if isinstance(extra, list):
        for item in extra[:5]:
            if not isinstance(item, dict):
                continue
            msg = str(item.get("message") or "").strip()
            if not msg:
                continue
            sev = item.get("severity")
            if sev not in ("info", "warning"):
                sev = "info"
            issues.append(_issue(
                str(item.get("code") or "LLM_REVIEW_NOTE")[:40],
                sev,
                str(item.get("field") or "document"),
                msg,
                auto_fixed=False,
                fix_note="大模型语义复核建议，供人工确认",
            ))
    return "llm"


def reflect(plan, step_logs, result, warnings, mode="rule_fallback"):
    """对执行阶段产出的结果进行自检与自动修正，返回 (reflection_dict, updated_result)。"""
    updated = dict(result or {})
    updated["meta"] = dict((result or {}).get("meta") or {})
    task_type = (plan or {}).get("task_type") or "sourcing"
    ext = (plan or {}).get("extracted_params") or {}
    tender_hist = updated.get("tender_history")

    checked_items = []
    issues = []

    try:
        if updated.get("document"):
            updated["document"] = _check_and_fix_document(
                updated["document"], ext, tender_hist, issues, checked_items
            )

        if task_type in ("sourcing", "sourcing_and_tender"):
            _check_and_relax_sourcing(plan, step_logs or [], updated, warnings, issues, checked_items)

        if task_type == "bid_evaluate":
            _check_bid_evaluation(plan, updated, issues, checked_items)

        if task_type == "market":
            _check_market(updated, issues, checked_items)

        refl_mode = _llm_semantic_review(updated.get("document"), ext, issues, warnings)
    except Exception as exc:  # noqa: BLE001
        refl_mode = "rule"
        _append_warning(warnings, f"自检过程出现非致命异常，已保留原结果：{type(exc).__name__}")
        issues.append(_issue(
            "REFLECTION_CRASHED",
            "error",
            "reflection",
            "自检过程异常，合规校验未完成，请人工复核后再发标",
            auto_fixed=False,
            fix_note=f"异常类型：{type(exc).__name__}",
        ))

    if not checked_items:
        checked_items.append("基础输出完整性检查")

    fixed_cnt = sum(1 for i in issues if i["auto_fixed"])
    manual_cnt = len(issues) - fixed_cnt
    passed = not any(i["severity"] == "error" and not i["auto_fixed"] for i in issues)

    if not issues:
        summary = "自检完成：各项技术参数与商务条款齐全，未发现问题"
    elif not passed:
        summary = f"自检未通过：存在阻断性问题（共 {len(issues)} 项提示，已自动修正 {fixed_cnt} 项）"
    else:
        summary = f"自检完成：发现 {len(issues)} 项提醒，已自动修正 {fixed_cnt} 项，待人工确认 {manual_cnt} 项"

    reflection = {
        "passed": passed,
        "mode": refl_mode,
        "checked_items": checked_items,
        "issues": issues,
        "summary": summary,
    }
    return reflection, updated
