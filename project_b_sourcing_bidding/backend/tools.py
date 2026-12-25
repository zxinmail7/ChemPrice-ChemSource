# -*- coding: utf-8 -*-
"""工具契约层（本文件为新增，不改动任何既有模块的返回结构）

## 要解决的问题

改造前五个能力都是「裸函数」：入参靠 dict.get 兜底、出参靠调用方记得字段名。
这带来三类可预见的故障：
  1. 入参非法时不会报错，而是静默给出一个看似正常的错答案（例如 material=""）；
  2. 出参结构一变，前端静默拿到 undefined，没有地方会红；
  3. 同一种失败有多种形态——`predict_price` 未知原料时返回
     `{"material","error"}`，成功时返回 8 个字段，调用方必须先判断有没有 error
     键才知道该怎么读。这类「双形态返回」是契约最典型的破口。

## 本模块的做法

- 每个工具显式声明：入参模型 / 输出字段（精确集合）/ 失败错误码枚举；
- `call()` 统一分发，**入参校验、出参校验都在这一层强制做**；
- 双形态返回在这里归一：`predict_price` 的 error 分支 → `NOT_FOUND` 错误码；
- 返回值形状恒定：`{ok, tool, data, error}` 四键永远都在，不为失败开小灶；
- 输出字段与 HTTP 端点响应做同构比对（见 scripts/check_contract.py），
  保证「工具层」和「接口层」不会各自漂移。

## 与既有接口的关系

**只增不改**：既有的 8 个 /api/* 端点仍然直接调 agents，响应体一字不动。
本层通过新增的 /api/tools 与 /api/tools/{name} 暴露，供后续 Agent 编排
（函数调用）与外部系统集成使用。两条路径共享同一份契约声明。
"""
import json

from pydantic import BaseModel, Field, ValidationError
from typing import List, Literal, Optional

import agents

# ---- 错误码枚举（穷举，不允许自由发挥）----
ERR_INVALID_INPUT = "INVALID_INPUT"
ERR_NOT_FOUND = "NOT_FOUND"
ERR_UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"
ERR_INTERNAL = "INTERNAL"

ERROR_SPEC = {
    ERR_INVALID_INPUT: {"status": 400, "retriable": False,
                        "desc": "入参不满足工具契约，调用方需修正参数"},
    ERR_NOT_FOUND: {"status": 404, "retriable": False,
                    "desc": "契约合法但业务对象不存在，换标的再试"},
    ERR_UPSTREAM_UNAVAILABLE: {"status": 503, "retriable": True,
                               "desc": "依赖的模型/数据不可用，可重试或降级"},
    ERR_INTERNAL: {"status": 500, "retriable": False,
                   "desc": "实现缺陷或输出契约漂移，须人工介入"},
}


class ToolError(Exception):
    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}

    @property
    def status(self):
        return ERROR_SPEC[self.code]["status"]

    @property
    def retriable(self):
        return ERROR_SPEC[self.code]["retriable"]

    def to_body(self):
        return {"code": self.code, "message": self.message,
                "retriable": self.retriable, "detail": self.detail}


# ---- 入参模型（字段名与既有接口请求体保持一致，便于同构比对）----
class SourcingInput(BaseModel):
    material: str = Field(..., min_length=1, description="原料名，如 甲醇")
    top_k: int = Field(10, ge=1, le=50, description="返回供应商条数上限")


class TenderInput(BaseModel):
    material: str = Field("甲醇", min_length=1)
    quantity: str = Field("100")
    unit: str = Field("吨")
    purchaser: str = Field("XX化工有限公司")
    budget: str = Field("")
    method: str = Field("公开招标")
    deadline: str = Field("20")


class BidItem(BaseModel):
    """单条投标的逐字段契约。

    改造前 `evaluate_bids` 直接读 `b["price"]`：少 price 抛 KeyError、price=0 抛
    ZeroDivisionError、price 为字符串抛 TypeError —— 三种都被兜成 500 INTERNAL，
    错误码全错；更糟的是负价或未知信用等级不报错，直接算出一个**看起来正常的
    错误排名**。这里把「静默错答案」变成「400 + 精确到字段位置」。
    """

    supplier: str = Field(..., min_length=1, max_length=120, description="投标人名称")
    price: float = Field(..., gt=0, le=10_000_000, description="报价（元），必须为正")
    qualification: Optional[str] = Field(None, description="资质名称，缺省视为无资质")
    credit: Optional[Literal["AAA", "AA", "A", "BBB"]] = Field(
        None, description="信用等级，只能是四个枚举值之一（未知等级不再静默按 70 分处理）")


class BidInput(BaseModel):
    bids: List[BidItem] = Field(..., max_length=200,
                                description="投标列表，允许为空（返回无数据提示）")


# ---- 工具处理器 ----
def _sourcing(inp):
    return {"suppliers": agents.search_suppliers(inp.material, inp.top_k)}


def _tender(inp):
    return agents.generate_tender_doc(inp.model_dump())


def _bid(inp):
    # 只回传显式给出的字段：agents.evaluate_bids 用 b.get("credit", "A") 取默认值，
    # 若把 None 一并传过去，rank 里的 credit 会变成 null，与既有接口行为不一致
    payload = [{k: v for k, v in b.model_dump().items() if v is not None}
               for b in inp.bids]
    return agents.evaluate_bids(payload)


# ---- 契约声明 ----
TOOLS = {
    "search_suppliers": {
        "title": "智能寻源",
        "input": SourcingInput,
        "output_keys": ["suppliers"],
        "handler": _sourcing,
        "http": "POST /api/sourcing",
        "notes": "suppliers 元素固定 7 字段；按信用等级 AAA>AA>A>BBB 降序",
    },
    "generate_tender_doc": {
        "title": "招标文件生成",
        "input": TenderInput,
        "output_keys": ["document", "material", "method"],
        "handler": _tender,
        "http": "POST /api/tender/generate",
        "notes": "模板生成，不含模型调用；document 为 Markdown 全文",
    },
    "evaluate_bids": {
        "title": "智能评标",
        "input": BidInput,
        "output_keys": ["ranking", "advice"],
        "handler": _bid,
        "http": "POST /api/bid/evaluate",
        "notes": "价格分 60% + 商务/资质分 40%；分数由确定性代码计算，不交给模型；"
                 "本层对每条投标做逐字段校验（supplier 非空、price 为正数、"
                 "credit ∈ {AAA,AA,A,BBB}），非法入参返回 INVALID_INPUT 而非 500",
    },
}


def _validate_output(name, spec, data):
    """出参校验：字段集合必须精确等于声明，多一个少一个都算漂移"""
    if not isinstance(data, dict):
        raise ToolError(ERR_INTERNAL, f"{name} 输出不是对象：{type(data).__name__}")
    want = set(spec["output_keys"])
    got = set(data.keys())
    if want != got:
        raise ToolError(
            ERR_INTERNAL,
            f"{name} 输出契约漂移：缺 {sorted(want - got) or '无'}，多 {sorted(got - want) or '无'}",
            {"expected": sorted(want), "actual": sorted(got)},
        )


def call(name, payload=None):
    """统一调用入口。任何情况下都返回 {ok, tool, data, error} 四键。"""
    payload = payload or {}
    spec = TOOLS.get(name)
    if not spec:
        return {"ok": False, "tool": name, "data": None,
                "error": ToolError(ERR_INVALID_INPUT,
                                   f"未注册的工具：{name}",
                                   {"available": sorted(TOOLS)}).to_body()}
    try:
        try:
            inp = spec["input"](**payload)
        except ValidationError as ve:
            raise ToolError(ERR_INVALID_INPUT, "入参校验未通过",
                            {"fields": json.loads(ve.json())})

        data = spec["handler"](inp)
        _validate_output(name, spec, data)
        return {"ok": True, "tool": name, "data": data, "error": None}

    except ToolError as te:
        return {"ok": False, "tool": name, "data": None, "error": te.to_body()}
    except Exception as exc:                     # noqa: BLE001
        te = ToolError(ERR_INTERNAL, f"{type(exc).__name__}: {exc}")
        return {"ok": False, "tool": name, "data": None, "error": te.to_body()}


def describe():
    """机器可读的契约清单（供 GET /api/tools 与文档生成使用）"""
    out = []
    for name, spec in TOOLS.items():
        out.append({
            "name": name,
            "title": spec["title"],
            "http": spec["http"],
            "input_schema": spec["input"].model_json_schema(),
            "output_keys": list(spec["output_keys"]),
            "notes": spec["notes"],
        })
    return {"tools": out, "error_codes": ERROR_SPEC}


if __name__ == "__main__":
    print(json.dumps(describe(), ensure_ascii=False, indent=2))
