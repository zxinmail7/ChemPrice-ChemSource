# -*- coding: utf-8 -*-
"""项目 B 的三项 Agent 能力：智能寻源 / 招标文件生成 / 智能评标

（拆分自原单体项目 agents.py；智能问答与价格预测已归属项目 A。
  需要行情时通过 price_client 调用项目 A 的接口，A 不可达时自动降级。）
"""
import os
import re
from datetime import datetime

import price_client
from data_loader import load_all

DATA = load_all()


def _should_mask_contact():
    return os.getenv("MASK_SUPPLIER_CONTACT", "true").strip().lower() not in (
        "0", "false", "no", "off",
    )


def mask_contact(val):
    """供应商联系方式脱敏（默认开启，可通过 MASK_SUPPLIER_CONTACT=false 关闭）。"""
    if val is None:
        return ""
    text = str(val).strip()
    if not text or text.lower() == "nan":
        return ""
    if re.fullmatch(r"\d+\.0", text):
        text = text[:-2]
    if not _should_mask_contact():
        return text
    if "@" in text:
        local, _, domain = text.partition("@")
        if len(local) >= 2:
            return f"{local[0]}***@{domain}"
        return f"***@{domain}"
    if re.fullmatch(r"1\d{10}", text):
        return f"{text[:3]}****{text[-4:]}"
    m = re.fullmatch(r"(\d{3,4}-)(\d{3,4})(\d{4})", text)
    if m:
        return f"{m.group(1)}****{m.group(3)}"
    if len(text) >= 7 and any(ch.isdigit() for ch in text):
        return f"{text[:3]}****{text[-4:]}"
    return text


def mask_supplier_records(records):
    """对供应商记录列表中的 contact 字段进行非破坏性脱敏。"""
    masked = []
    for row in records:
        item = dict(row)
        if "contact" in item:
            item["contact"] = mask_contact(item.get("contact"))
        masked.append(item)
    return masked

# ---------------------------------------------------------------
# 1. 智能寻源（按原料名推荐供应商）
# ---------------------------------------------------------------
_CREDIT_ORDER = {"AAA": 4, "AA": 3, "A": 2, "BBB": 1}


def search_suppliers(material, top_k=10):
    mat = str(material or "").strip()
    if not mat:
        return []
    limit = max(1, min(int(top_k or 10), 50))
    df = DATA["suppliers"]
    mask = df["main_products"].astype(str).str.contains(mat, na=False, regex=False)
    matched = df[mask].copy()
    if matched.empty:
        return []
    matched["_credit"] = matched["credit_rating"].map(_CREDIT_ORDER).fillna(0)
    matched = matched.sort_values("_credit", ascending=False).head(limit)
    records = matched[["company_name", "province", "city", "main_products",
                       "qualification", "credit_rating", "contact"]].to_dict("records")
    return mask_supplier_records(records)


# ---------------------------------------------------------------
# 2. 招标文件生成（模板生成）
# ---------------------------------------------------------------
def generate_tender_doc(params):
    material = params.get("material", "甲醇")
    quantity = params.get("quantity", "100")
    unit = params.get("unit", "吨")
    purchaser = params.get("purchaser", "XX化工有限公司")
    budget = params.get("budget", "")
    method = params.get("method", "公开招标")
    deadline = params.get("deadline", "20")
    # 行情参考：从项目 A 取最新价与预测价；A 不可达时按原逻辑生成，内容不多不少
    market = price_client.market(material, 30)
    budget_line = budget or "详见招标文件"
    if market["available"]:
        price_unit = (market.get("profile") or {}).get("unit") or ""
        pred_next = (market.get("forecast") or {}).get("predict_next")
        if not budget and price_unit == f"元/{unit}" and pred_next is not None:
            try:
                total = float(str(quantity).replace(",", "")) * float(pred_next)
                budget_line = (f"{total:,.2f} 元（参考价：按行情服务下期预测价 "
                               f"{pred_next} {price_unit} × {quantity}{unit} 估算，"
                               f"仅作预算编制参考）")
            except (TypeError, ValueError):
                budget_line = "详见招标文件"
    today = datetime.now().strftime("%Y年%m月%d日")
    doc = f"""# 招标公告

## 一、项目概况
- 项目名称：{purchaser}{material}采购项目
- 采购内容：{material}，数量 {quantity}{unit}
- 采购方式：{method}
- 采购预算：{budget_line}
- 交货地点：{purchaser}指定仓库

## 二、投标人资格要求
1. 具有独立法人资格，提供有效的营业执照；
2. 涉及危险化学品的，须提供危险化学品经营许可证；
3. 提供近三年同类原料供货业绩证明；
4. 未被列入经营异常名录或严重违法失信名单。

## 三、招标文件的获取
凡有意参加投标者，请于 {today} 起至投标截止前，联系采购人获取招标文件。

## 四、投标文件的递交
- 投标截止时间：自本公告发布之日起 {deadline} 日内；
- 递交方式：现场递交或电子招投标系统递交。

## 五、评标办法
本项目采用综合评分法，从价格、技术、商务、服务四个维度评审。

## 六、联系方式
- 采购人：{purchaser}
- 联系电话：详见招标文件
"""
    if market["available"]:
        f, p = market["forecast"], market["profile"]
        doc += (f"\n## 七、行情参考\n"
                f"- 最新价：{p.get('latest_price')} {p.get('unit')}（{p.get('latest_date')}）\n"
                f"- 近30天走势：{f.get('trend')}，累计 {f.get('change_pct')}%\n"
                f"- 下期预测价：{f.get('predict_next')} {p.get('unit')}\n"
                f"- 说明：以上数据来自行情分析服务，仅作预算编制参考，不作为评标依据。\n")
    return {"document": doc, "material": material, "method": method}


# ---------------------------------------------------------------
# 3. 智能评标（综合评分法）
# ---------------------------------------------------------------
_UNQUALIFIED_MARKERS = {"无", "暂无", "无资质", "没有", "none", "null", "n/a", "-", "--"}


def evaluate_bids(bids, require_qual=False):
    """bids: [{"supplier": str, "price": float, "qualification": str, "credit": str}, ...]
    价格分 60% + 商务/资质分 40%；对标注“无资质”或危化品缺必备资质的投标人执行资格初审否决。"""
    if not bids:
        return {"ranking": [], "advice": "无投标数据"}
    credit_score = {"AAA": 100, "AA": 85, "A": 70, "BBB": 55}
    prices = [b["price"] for b in bids]
    p_min = min(prices)
    results = []
    for b in bids:
        price_score = 100 * (p_min / b["price"])
        credit = credit_score.get(b.get("credit", "A"), 70)
        qual_text = str(b.get("qualification") or "").strip()
        raw_qual = qual_text.lower()
        explicitly_unqualified = raw_qual in _UNQUALIFIED_MARKERS
        has_qual = bool(raw_qual) and not explicitly_unqualified
        disqualified = explicitly_unqualified or (bool(require_qual) and not has_qual)
        qual = 100 if has_qual else 70
        biz_score = credit * 0.6 + qual * 0.4
        total = price_score * 0.6 + biz_score * 0.4
        results.append({
            "supplier": b["supplier"],
            "price": b["price"],
            "price_score": round(price_score, 2),
            "biz_score": round(biz_score, 2),
            "total": round(total, 2),
            "credit": b.get("credit", "A"),
            "qualification": qual_text,
            "disqualified": disqualified,
        })
    # 资格初审通过者优先排前，被否决投标人不得排在合格投标人之前
    results.sort(key=lambda x: (1 if x["disqualified"] else 0, -x["total"]))
    qualified = [r for r in results if not r["disqualified"]]
    disqualified_list = [r["supplier"] for r in results if r["disqualified"]]
    if not qualified:
        advice = (
            "资格初审未通过：所有投标人均缺失必备资质或标注无资质，禁止直接推荐中标候选人，"
            "请由评标委员会人工复核资质原件或重新组织招标。"
        )
    else:
        winner = qualified[0]
        disq_note = (
            f"（已对无必备资质投标人 {', '.join(disqualified_list)} 执行资格初审否决，不得列为第一中标候选人。）"
            if disqualified_list
            else ""
        )
        advice = (
            f"推荐 {winner['supplier']} 为第一中标候选人，综合得分 {winner['total']}，"
            f"报价 {winner['price']} 元，价格分 {winner['price_score']}。{disq_note}"
            f"（仅供参考，请由评标委员会结合技术标与资质原件人工复核后定标。）"
        )
    return {"ranking": results, "advice": advice}
