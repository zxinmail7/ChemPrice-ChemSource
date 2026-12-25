# -*- coding: utf-8 -*-
"""二期 Agent 统一工具封装层。

设计原则：
  1. 复用一期 data_loader / agents / price_client / tools，不修改一期原有接口返回结构；
  2. 新增「本地历史标案检索」与「多条件供应商筛选」，盘活 tenders.csv / suppliers.csv；
  3. 外部行情接口（项目 A）不可达时自动降级到本地历史成交参考，并保证所有输出无 NaN。
"""
import re

import pandas as pd

import agents
import chem_normalize
import price_client
import tools
from data_loader import load_all

DATA = load_all()

_CREDIT_ORDER = {"AAA": 4, "AA": 3, "A": 2, "BBB": 1}

_REGION_PROVINCES = {
    "华东": ["上海", "江苏", "浙江", "安徽", "福建", "江西", "山东"],
    "华北": ["北京", "天津", "河北", "山西", "内蒙古"],
    "华南": ["广东", "广西", "海南"],
    "华中": ["河南", "湖北", "湖南"],
    "西南": ["重庆", "四川", "贵州", "云南", "西藏"],
    "西北": ["陕西", "甘肃", "青海", "宁夏", "新疆"],
    "东北": ["辽宁", "吉林", "黑龙江"],
}

_DEGRADE_MSG = {
    price_client.ERR_NOT_CONFIGURED: "未配置项目 A 行情服务地址，已自动降级为本地历史招标参考",
    price_client.ERR_UNREACHABLE: "项目 A 行情服务未连接或超时，已自动降级为本地历史招标参考",
    price_client.ERR_UNAUTHORIZED: "项目 A 行情服务鉴权失败（token 不匹配），已自动降级为本地历史招标参考",
    price_client.ERR_UNKNOWN_MATERIAL: "项目 A 暂无该原料实时行情，已自动降级为本地历史招标参考",
    price_client.ERR_A_ERROR: "项目 A 行情服务返回异常，已自动降级为本地历史招标参考",
}

_SUPPLIER_COLS = [
    "company_name", "province", "city", "main_products",
    "qualification", "credit_rating", "contact",
]

_QUAL_SYNONYMS = {
    "危化": ("危险化学品", "危化"),
    "危化证": ("危险化学品", "危化"),
    "危险化学品经营许可证": ("危险化学品", "危化"),
    "安许": ("安全生产许可证", "安全生产"),
    "安许证": ("安全生产许可证", "安全生产"),
    "安全生产许可证": ("安全生产许可证", "安全生产"),
}


def _qual_keywords(qual):
    q = (qual or "").strip()
    if not q:
        return ()
    for key, syns in _QUAL_SYNONYMS.items():
        if q == key or key in q:
            return syns
    return (q,)


def _clean_str(val, default=""):
    if val is None or pd.isna(val):
        return default
    return str(val).strip()


def _clean_float(val):
    if val is None or pd.isna(val):
        return None
    try:
        num = float(val)
        return None if pd.isna(num) else num
    except (TypeError, ValueError):
        return None


def _clean_record(row):
    out = {}
    for k, v in row.items():
        if v is None or pd.isna(v):
            out[k] = None
        elif hasattr(v, "item"):
            out[k] = v.item()
        else:
            out[k] = v
    return out


def list_known_materials():
    """汇总本地招标表与供应商主营产品中的原料名（去重排序）。"""
    local = set()
    tenders_df = DATA["tenders"]
    if "material" in tenders_df.columns:
        local.update(
            s.strip() for s in tenders_df["material"].dropna().astype(str) if s.strip()
        )
    suppliers_df = DATA["suppliers"]
    if "main_products" in suppliers_df.columns:
        for products in suppliers_df["main_products"].dropna().astype(str):
            local.update(p.strip() for p in re.split(r"[、,，;；/]", products) if p.strip())
    return sorted(local)


def lookup_tender_history(material, limit=5):
    """检索本地 tenders.csv 中指定原料的常见规格、单位、历史中标单价与最近记录。"""
    mat_raw = (material or "").strip()
    mat, _ = chem_normalize.normalize_for_material(mat_raw) if mat_raw else ("", [])
    empty_res = {
        "material": mat,
        "found": False,
        "record_count": 0,
        "common_specs": [],
        "common_unit": "吨",
        "common_methods": [],
        "avg_unit_price": None,
        "min_unit_price": None,
        "max_unit_price": None,
        "frequent_winners": [],
        "recent_tenders": [],
    }
    if not mat:
        return empty_res

    df = DATA["tenders"]
    mat_series = df["material"].astype(str)
    matched = df[mat_series == mat].copy()
    if matched.empty:
        matched = df[mat_series.str.contains(mat, na=False, regex=False)].copy()
    if matched.empty:
        return empty_res

    specs = [
        str(x) for x in matched["spec"].dropna().astype(str).str.strip().value_counts().head(5).index
        if str(x)
    ]
    units = [
        str(x) for x in matched["unit"].dropna().astype(str).str.strip().value_counts().index
        if str(x)
    ]
    common_unit = units[0] if units else "吨"
    methods = [
        str(x) for x in matched["method"].dropna().astype(str).str.strip().value_counts().head(3).index
        if str(x)
    ]
    winners = [
        str(x) for x in matched["winner"].dropna().astype(str).str.strip().value_counts().head(5).index
        if str(x)
    ]

    valid_prices = matched[
        (matched["quantity"].fillna(0) > 0) & (matched["win_amount"].fillna(0) > 0)
    ].copy()
    avg_unit = min_unit = max_unit = None
    if not valid_prices.empty:
        unit_prices = valid_prices["win_amount"] / valid_prices["quantity"]
        avg_unit = round(float(unit_prices.mean()), 2)
        min_unit = round(float(unit_prices.min()), 2)
        max_unit = round(float(unit_prices.max()), 2)

    recent_df = matched.copy()
    if "publish_date" in recent_df.columns:
        recent_df = recent_df.sort_values("publish_date", ascending=False)
    recent_df = recent_df.head(max(1, int(limit)))

    recent_tenders = []
    for _, row in recent_df.iterrows():
        qty = _clean_float(row.get("quantity"))
        win_amt = _clean_float(row.get("win_amount"))
        up = round(win_amt / qty, 2) if (qty and qty > 0 and win_amt and win_amt > 0) else None
        recent_tenders.append({
            "tender_no": _clean_str(row.get("tender_no")),
            "project_name": _clean_str(row.get("project_name")),
            "material": _clean_str(row.get("material")),
            "spec": _clean_str(row.get("spec")),
            "purchaser": _clean_str(row.get("purchaser")),
            "method": _clean_str(row.get("method")),
            "quantity": qty,
            "unit": _clean_str(row.get("unit"), "吨"),
            "budget": _clean_float(row.get("budget")),
            "publish_date": _clean_str(row.get("publish_date")),
            "winner": _clean_str(row.get("winner")),
            "win_amount": win_amt,
            "unit_price": up,
            "province": _clean_str(row.get("province")),
            "city": _clean_str(row.get("city")),
        })

    return {
        "material": mat,
        "found": True,
        "record_count": int(len(matched)),
        "common_specs": specs,
        "common_unit": common_unit,
        "common_methods": methods,
        "avg_unit_price": avg_unit,
        "min_unit_price": min_unit,
        "max_unit_price": max_unit,
        "frequent_winners": winners,
        "recent_tenders": recent_tenders,
    }


def search_suppliers_filtered(material, top_k=10, province=None, qualification=None, min_credit=None):
    """支持按地区/大区、资质、最低信用等级筛选供应商，按信用降序返回固定 7 字段。"""
    mat_raw = (material or "").strip()
    mat, _ = chem_normalize.normalize_for_material(mat_raw) if mat_raw else ("", [])
    prov = (province or "").strip() or None
    qual = (qualification or "").strip() or None
    credit_req = (min_credit or "").strip().upper() or None
    limit = max(1, min(int(top_k or 10), 50))

    df = DATA["suppliers"]
    if not mat:
        return {
            "material": mat,
            "filters": {"province": prov, "qualification": qual, "min_credit": credit_req},
            "total_matched": 0,
            "unfiltered_count": 0,
            "suppliers": [],
        }

    base_mask = df["main_products"].astype(str).str.contains(mat, na=False, regex=False)
    base_df = df[base_mask].copy()
    unfiltered_count = int(len(base_df))

    if not prov and not qual and not credit_req:
        records = agents.search_suppliers(mat, limit)
        return {
            "material": mat,
            "filters": {"province": None, "qualification": None, "min_credit": None},
            "total_matched": unfiltered_count,
            "unfiltered_count": unfiltered_count,
            "suppliers": [_clean_record(r) for r in records],
        }

    filtered = base_df
    if prov and not filtered.empty:
        keywords = _REGION_PROVINCES.get(prov, [prov])
        prov_series = filtered["province"].astype(str)
        city_series = filtered["city"].astype(str)
        loc_mask = pd.Series(False, index=filtered.index)
        for kw in keywords:
            loc_mask = loc_mask | prov_series.str.contains(kw, na=False, regex=False) | city_series.str.contains(kw, na=False, regex=False)
        filtered = filtered[loc_mask]

    if qual and not filtered.empty:
        q_keys = _qual_keywords(qual)
        q_series = filtered["qualification"].astype(str)
        q_mask = pd.Series(False, index=filtered.index)
        for kw in q_keys:
            q_mask = q_mask | q_series.str.contains(kw, na=False, regex=False)
        filtered = filtered[q_mask]

    if credit_req and not filtered.empty:
        min_score = _CREDIT_ORDER.get(credit_req, 0)
        if min_score > 0:
            scores = filtered["credit_rating"].astype(str).str.upper().map(_CREDIT_ORDER).fillna(0)
            filtered = filtered[scores >= min_score]

    total_matched = int(len(filtered))
    if filtered.empty:
        suppliers = []
    else:
        filtered = filtered.copy()
        filtered["_credit"] = filtered["credit_rating"].map(_CREDIT_ORDER).fillna(0)
        filtered = filtered.sort_values("_credit", ascending=False).head(limit)
        raw_records = [_clean_record(r) for r in filtered[_SUPPLIER_COLS].to_dict("records")]
        suppliers = agents.mask_supplier_records(raw_records)

    return {
        "material": mat,
        "filters": {"province": prov, "qualification": qual, "min_credit": credit_req},
        "total_matched": total_matched,
        "unfiltered_count": unfiltered_count,
        "suppliers": suppliers,
    }


def get_market_with_fallback(material, days=30):
    """查询项目 A 行情；不可达或未找到时自动回退到本地历史标案参考。"""
    mat = (material or "").strip()
    m = price_client.market(mat, days)
    if m.get("available"):
        return {
            "available": True,
            "source": "project_a",
            "degraded": False,
            "degrade_reason": None,
            "degrade_message": None,
            "market": m,
            "local_reference": None,
        }

    err = m.get("error") or price_client.ERR_A_ERROR
    msg = _DEGRADE_MSG.get(err, "项目 A 行情服务暂不可用，已降级为本地历史参考")
    hist = lookup_tender_history(mat, limit=3)
    source = "local_history_fallback" if hist["found"] else "none"
    return {
        "available": False,
        "source": source,
        "degraded": True,
        "degrade_reason": err,
        "degrade_message": msg,
        "market": m,
        "local_reference": hist,
    }


def generate_tender_draft(params):
    """调用一期招标公告模板生成初稿（保持返回 {document, material, method}）。"""
    return agents.generate_tender_doc(params or {})


def evaluate_bids_tool(bids):
    """调用一期工具契约层执行逐条评标（非法入参统一返回 INVALID_INPUT）。"""
    return tools.call("evaluate_bids", {"bids": bids if bids is not None else []})


AGENT_TOOLS = {
    "lookup_tender_history": {
        "title": "本地历史标案检索",
        "description": "从 tenders.csv 查询常见规格、单位、采购方式与历史成交单价",
        "fn": lookup_tender_history,
    },
    "search_suppliers_filtered": {
        "title": "多条件供应商寻源",
        "description": "按原料、地区/大区、资质与信用等级筛选供应商",
        "fn": search_suppliers_filtered,
    },
    "get_market_with_fallback": {
        "title": "原料行情查询（含本地兜底）",
        "description": "优先调用项目 A 行情，不可达时自动回退本地历史标案参考",
        "fn": get_market_with_fallback,
    },
    "generate_tender_draft": {
        "title": "招标文件初稿生成",
        "description": "基于模板与行情/参数生成 Markdown 招标公告初稿",
        "fn": generate_tender_draft,
    },
    "evaluate_bids_tool": {
        "title": "智能评标计算",
        "description": "按价格分 60% + 商务资质分 40% 校验并计算投标排名",
        "fn": evaluate_bids_tool,
    },
}
