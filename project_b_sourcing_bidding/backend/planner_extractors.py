# -*- coding: utf-8 -*-
"""项目 B 规划器参数抽取模块（拆分自 agent_planner.py，接入 chem_normalize 标准化）。"""
import re

import agent_tools
import chem_normalize

VALID_TASK_TYPES = {
    "sourcing",
    "tender",
    "sourcing_and_tender",
    "bid_evaluate",
    "market",
}

_TENDER_OUTLINE = [
    "一、项目概况",
    "二、投标人资格要求",
    "三、招标文件的获取",
    "四、投标文件的递交",
    "五、评标办法",
    "六、联系方式",
    "七、参考价格与行情",
]

_UNIT_MAP = {
    "t": "吨",
    "T": "吨",
    "吨": "吨",
    "千克": "千克",
    "公斤": "公斤",
    "kg": "kg",
    "KG": "kg",
    "升": "升",
    "L": "L",
    "立方米": "立方米",
    "方": "立方米",
}

_METHODS = [
    "公开招标",
    "邀请招标",
    "竞争性谈判",
    "竞争性磋商",
    "询价采购",
    "框架协议采购",
    "单一来源采购",
]

_PROVINCE_CITIES = [
    "北京", "上海", "天津", "重庆",
    "江苏", "浙江", "安徽", "福建", "江西", "山东",
    "河北", "山西", "内蒙古", "广东", "广西", "海南",
    "河南", "湖北", "湖南", "四川", "贵州", "云南", "西藏",
    "陕西", "甘肃", "青海", "宁夏", "新疆",
    "辽宁", "吉林", "黑龙江",
    "南京", "苏州", "无锡", "杭州", "宁波", "合肥", "福州", "厦门",
    "济南", "青岛", "淄博", "东营", "广州", "深圳", "东莞", "武汉",
    "宜昌", "长沙", "岳阳", "成都", "西安", "大连", "盘锦", "石家庄",
]

_BID_WORDS = ("评标", "评个标", "打分", "排名", "比价", "比选", "投标报价", "中标候选人")
_BID_REGEX = re.compile(r"评.{0,2}标")
_SOURCING_WORDS = ("寻源", "供应商", "厂家", "货源", "供货商", "推荐", "筛选")
_TENDER_WORDS = ("招标", "标书", "公告", "起草", "采购文件")
_MARKET_WORDS = ("行情", "价格", "走势", "预测", "均价", "单价", "多少钱", "历史价")

_NON_LOC_SUFFIXES = (
    "市场", "市价", "超市", "上市", "市面", "市区", "市内", "市外",
    "节省", "省钱", "省心", "省事", "省时", "省下", "省点", "省力", "省得", "省去", "省略",
    "帮我省", "查一下市",
)


def _has_bid_intent(text):
    """判断自然语言是否包含评标/比选/打分意图（兼容“评个标”等口语插入）。"""
    s = (text or "").strip()
    if not s:
        return False
    return any(w in s for w in _BID_WORDS) or bool(_BID_REGEX.search(s))


def _extract_material(query):
    """先做化工错别字与别名标准化，再按原料名长度降序匹配，防止短名称截胡长名称。"""
    text = (query or "").strip()
    if not text:
        return ""
    norm_text, _ = chem_normalize.normalize_for_material(text)
    known = sorted(agent_tools.list_known_materials(), key=len, reverse=True)
    for mat in known:
        if mat and mat in norm_text:
            return mat
    return ""


def _extract_qual_from_text(text):
    if not text or "无资质" in text:
        return None
    norm = chem_normalize.fix_typos(text)
    if any(k in norm for k in ("危险化学品经营许可证", "危化证", "危化")):
        return "危险化学品经营许可证"
    if any(k in norm for k in ("安全生产许可证", "安许证", "安许")):
        return "安全生产许可证"
    upper = norm.upper()
    if "ISO9001" in upper:
        return "ISO9001"
    if "ISO14001" in upper:
        return "ISO14001"
    return None


def _extract_credit_from_text(text):
    if not text:
        return None
    upper = text.upper()
    if re.search(r"(?<![A-Z])AAA(?![A-Z])", upper):
        return "AAA"
    if re.search(r"(?<![A-Z])AA(?![A-Z])", upper):
        return "AA"
    if re.search(r"(?<![A-Z])BBB(?![A-Z])", upper):
        return "BBB"
    if re.search(r"(?<![A-Z])A(?![A-Z])", upper):
        return "A"
    return None


def _clean_supplier_name(raw):
    s = (raw or "").strip()
    s = re.sub(
        r"^(?:帮我评标|帮我|请|对比|评标|以下|三家|两家|多家|以及|和|与|其中|还有|\d+[.、)）]|[：:\s])+",
        "",
        s,
    ).strip()
    s = re.sub(
        r"^(?:帮我评标|帮我|请|对比|评标|以下|三家|两家|多家|以及|和|与|其中|还有|\d+[.、)）]|[：:\s])+",
        "",
        s,
    ).strip()
    return s


def _extract_bids_from_text(query):
    """从自然语言文本中提取报价条目，兼容单字前缀、无后缀简称、元/吨、资质与非法负价。"""
    text = (query or "").strip()
    if not text:
        return []

    price_anchor = re.compile(
        r"(?:报价|出价|投标价)[为是：:\s]*(-?\d+(?:\.\d+)?)\s*(?:元(?:/[吨tT千克kgKg]+)?)?"
    )
    clauses = [c.strip() for c in re.split(r"[,，;；。\n]+", text) if c.strip()]
    bids = []
    current_bid = None
    pending_supplier = ""

    for clause in clauses:
        m_price = price_anchor.search(clause)
        if m_price:
            head = clause[:m_price.start()].strip()
            tail = clause[m_price.end():].strip()
            supplier = _clean_supplier_name(head)
            if not supplier and pending_supplier:
                supplier = _clean_supplier_name(pending_supplier)
            pending_supplier = ""
            if not supplier:
                continue
            try:
                price = float(m_price.group(1))
            except ValueError:
                continue

            item = {"supplier": supplier, "price": price}
            qual = _extract_qual_from_text(tail)
            if qual:
                item["qualification"] = qual
            credit = _extract_credit_from_text(tail)
            if credit:
                item["credit"] = credit
            bids.append(item)
            current_bid = item
        else:
            qual = _extract_qual_from_text(clause)
            credit = _extract_credit_from_text(clause)
            if current_bid is not None and (qual or credit or "无资质" in clause):
                if qual and "qualification" not in current_bid:
                    current_bid["qualification"] = qual
                if credit and "credit" not in current_bid:
                    current_bid["credit"] = credit
                pending_supplier = ""
            else:
                pending_supplier = clause

    return bids


def _extract_params(query, override_params=None):
    """从自然语言 query 中抽取采购结构化参数，并用 override_params 显式覆盖。"""
    text = (query or "").strip()
    norm_text = chem_normalize.fix_typos(text)
    override = dict(override_params or {})

    material = _extract_material(text)

    quantity = "100"
    unit = "吨"
    m_qty = re.search(
        r"(\d+(?:\.\d+)?)\s*(吨|t|T|千克|公斤|kg|KG|升|L|立方米|方)",
        text,
    )
    if m_qty:
        quantity = m_qty.group(1)
        unit = _UNIT_MAP.get(m_qty.group(2), m_qty.group(2))

    method = "公开招标"
    for m in _METHODS:
        if m in text:
            method = m
            break

    budget = ""
    m_budget = re.search(r"预算[为是约：:\s]*(\d+(?:\.\d+)?)\s*(万)?\s*元?", text)
    if m_budget:
        budget = f"{m_budget.group(1)}万元" if m_budget.group(2) else f"{m_budget.group(1)}元"

    deadline = "20"
    m_dl = re.search(r"(?:截止|交标|递交|有效期)[^\d]{0,6}(\d+)\s*[天日]", text)
    if not m_dl:
        m_dl = re.search(r"(\d+)\s*[天日]内", text)
    if m_dl:
        deadline = m_dl.group(1)

    purchaser = "XX化工有限公司"
    if not _has_bid_intent(text):
        m_pur = re.search(
            r"(?:采购人[为是：:\s]*|替|为|帮)?([\u4e00-\u9fa5A-Za-z0-9（）()]{2,20}(?:股份有限公司|有限公司))",
            text,
        )
        if m_pur:
            cand = m_pur.group(1).strip()
            cand = re.sub(r"^(?:我是|代表|替|为|帮)", "", cand).strip()
            if cand:
                purchaser = cand

    province = None
    for region in agent_tools._REGION_PROVINCES:
        if region in text:
            province = region
            break
    if not province:
        for loc in _PROVINCE_CITIES:
            if loc in text:
                province = loc
                break
    if not province:
        for m_prov in re.finditer(
            r"([\u4e00-\u9fa5]{2,7}(?:自治区|省|市))(?![场价面区内外钱心事时下力得去略])",
            text,
        ):
            raw_loc = m_prov.group(1)
            if any(raw_loc.endswith(bad) for bad in _NON_LOC_SUFFIXES):
                continue
            cand_p = re.sub(
                r"^(?:帮我|请|找|在|查|筛选|推荐|位于|关于|到|去|的|有)+",
                "",
                raw_loc,
            ).strip()
            if (
                cand_p.endswith(("省", "市", "自治区"))
                and len(cand_p) >= 3
                and not any(cand_p.endswith(bad) for bad in _NON_LOC_SUFFIXES)
            ):
                province = cand_p
                break

    qualification = None
    if any(k in norm_text for k in ("危险化学品经营许可证", "危化证", "危化")):
        qualification = "危险化学品经营许可证"
    elif any(k in norm_text for k in ("安全生产许可证", "安许")):
        qualification = "安全生产许可证"
    elif "ISO9001" in norm_text.upper():
        qualification = "ISO9001"
    elif "ISO14001" in norm_text.upper():
        qualification = "ISO14001"

    min_credit = None
    upper_text = text.upper()
    if "AAA" in upper_text:
        min_credit = "AAA"
    elif "AA" in upper_text:
        min_credit = "AA"
    elif "BBB" in upper_text:
        min_credit = "BBB"
    elif re.search(r"(?:信用\s*A|A\s*级以上|\bA级)", upper_text):
        min_credit = "A"

    top_k = 10
    m_topk = re.search(
        r"(?:前|最多|至多|不超过|返回|推荐|提供|列出|给出|给|挑|选|找)\s*(?:返回|推荐|提供|给出|给|列|出|找|选|挑)?\s*(\d{1,2})\s*[家个条]",
        text,
    )
    if m_topk:
        top_k = max(1, min(int(m_topk.group(1)), 50))

    spec = ""
    for pat in (
        r"(\d+(?:\.\d+)?[%％])",
        r"(E-\d+)",
        r"(MDI\s*PM\d+)",
        r"(Ni系)",
        r"(\d+cs)",
        r"(工业级|优等品|优级品|试剂级|食品级|医药级|椰壳)",
    ):
        m_spec = re.search(pat, text, re.IGNORECASE)
        if m_spec:
            spec = chem_normalize.normalize_spec(m_spec.group(1))
            break

    bids = _extract_bids_from_text(text)

    params = {
        "material": material,
        "quantity": quantity,
        "unit": unit,
        "method": method,
        "budget": budget,
        "deadline": deadline,
        "purchaser": purchaser,
        "province": province,
        "qualification": qualification,
        "min_credit": min_credit,
        "top_k": top_k,
        "spec": spec,
        "bids": bids,
    }

    for k, v in override.items():
        if v is not None and v != "":
            params[k] = v

    return params


def _detect_task_type(query, extracted_params):
    """判定二期契约约定的 5 类任务之一。"""
    text = (query or "").strip()
    bids = extracted_params.get("bids") or []
    if (isinstance(bids, list) and len(bids) > 0) or _has_bid_intent(text):
        return "bid_evaluate"

    has_sourcing = any(w in text for w in _SOURCING_WORDS)
    has_tender = any(w in text for w in _TENDER_WORDS)
    has_market = any(w in text for w in _MARKET_WORDS)

    if has_sourcing and has_tender:
        return "sourcing_and_tender"
    if has_tender:
        return "tender"
    if has_sourcing:
        return "sourcing"
    if has_market:
        return "market"
    return "sourcing"
