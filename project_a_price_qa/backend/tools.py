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
class AskInput(BaseModel):
    question: str = Field(..., min_length=1, description="用户问题")
    history: Optional[List[str]] = Field(None, description="多轮历史，按时间正序")
    top_k: int = Field(3, ge=1, le=10, description="检索条数")


class PriceInput(BaseModel):
    material: str = Field(..., min_length=1, description="原料名")
    days: int = Field(30, ge=5, le=365, description="回看天数")
    spec: Optional[str] = Field(None, description="可选规格/纯度，如 99.9%")


class MaterialProfileInput(BaseModel):
    material: str = Field(..., min_length=1, description="原料名")


class QueryPriceInput(BaseModel):
    material: str = Field(..., min_length=1, description="原料名")
    days: int = Field(30, ge=1, le=365, description="回看天数")
    spec: Optional[str] = Field(None, description="可选规格/纯度，如 99.9%")


# ---- 工具处理器 ----
def _ask(inp):
    return agents.answer_question(inp.question, history=inp.history, top_k=inp.top_k)


def _price(inp):
    r = agents.predict_price(inp.material, inp.days, spec=inp.spec)
    if "error" in r:
        # 双形态返回的归一：业务对象不存在，不是「成功但带 error 键」
        raise ToolError(ERR_NOT_FOUND, str(r.get("error") or "未找到该原料的价格数据"),
                        {"material": inp.material})
    return r


def _normalize_spec(val: str) -> str:
    return (val or "").strip().lower().replace("％", "%")


def _material_profile(inp):
    profile = agents.material_profile(inp.material)
    if profile is None:
        raise ToolError(ERR_NOT_FOUND, f"未找到原料「{inp.material}」的参数与报价数据",
                        {"material": inp.material})
    return profile


def _query_price(inp):
    df = agents.DATA["prices"]
    sub = df[df["material"] == inp.material].sort_values("date")
    if sub.empty:
        raise ToolError(ERR_NOT_FOUND, f"未找到原料「{inp.material}」的价格数据",
                        {"material": inp.material})

    specs_available = sorted(sub["spec"].dropna().astype(str).unique().tolist())
    spec_matched = True
    if inp.spec and inp.spec.strip():
        req_norm = _normalize_spec(inp.spec)
        matched_rows = sub[sub["spec"].astype(str).map(
            lambda s: req_norm == _normalize_spec(s) or req_norm.rstrip("%") == _normalize_spec(s).rstrip("%")
        )]
        if matched_rows.empty:
            raise ToolError(
                ERR_NOT_FOUND,
                f"未找到「{inp.material}」规格为「{inp.spec}」的报价，当前可选规格：{', '.join(specs_available)}",
                {"material": inp.material, "requested_spec": inp.spec,
                 "available_specs": specs_available},
            )
        sub = matched_rows
    else:
        spec_matched = False

    window = sub.tail(inp.days)
    latest = window.iloc[-1]
    prices = window["price"].tolist()
    first = prices[0]
    change = round((prices[-1] - first) / first * 100, 2) if first else 0.0
    trend = "上涨" if change > 0 else ("下跌" if change < 0 else "平稳")
    return {
        "material": inp.material,
        "spec": str(latest["spec"]),
        "specs_available": specs_available,
        "unit": str(latest["unit"]),
        "region": str(latest["region"]),
        "price": round(float(latest["price"]), 2),
        "date": str(latest["date"]),
        "trend": trend,
        "change_pct": change,
        "spec_matched": spec_matched,
    }


# ---- 契约声明 ----
TOOLS = {
    "ask_question": {
        "title": "智能问答（法规/业务）",
        "input": AskInput,
        "output_keys": ["answer", "sources", "mode"],
        "handler": _ask,
        "http": "POST /api/chat",
        "notes": "mode ∈ {data(价格直答), rule(检索原文兜底), llm(模型生成)}；"
                 "sources 元素在 data 模式下无 score 键，属既有行为，未改动",
    },
    "predict_price": {
        "title": "价格预测",
        "input": PriceInput,
        "output_keys": ["material", "latest", "avg", "trend", "change_pct",
                        "predict_next", "history", "advice"],
        "handler": _price,
        "http": "POST /api/price/predict",
        "notes": "线性外推；未知原料在此层归一为 NOT_FOUND，不再返回双形态",
    },
    "get_material_profile": {
        "title": "查询原料规格与基础参数",
        "input": MaterialProfileInput,
        "output_keys": ["material", "specs", "unit", "regions", "sources",
                        "records", "latest_price", "latest_date", "change_pct"],
        "handler": _material_profile,
        "http": "GET /api/materials/{material}",
        "notes": "返回原料规格/纯度列表、单位、市场与最新价，供 ReAct 前置核对参数",
    },
    "query_price": {
        "title": "查询原料最新行情（支持规格核对）",
        "input": QueryPriceInput,
        "output_keys": ["material", "spec", "specs_available", "unit", "region",
                        "price", "date", "trend", "change_pct", "spec_matched"],
        "handler": _query_price,
        "http": "POST /api/tools/query_price",
        "notes": "查询原料近期价格与涨跌幅；传入 spec 时校验规格是否匹配",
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


def openai_tools_schema():
    """生成 OpenAI Tool Calling 兼容的 tools 参数列表。"""
    out = []
    for name, spec in TOOLS.items():
        schema = spec["input"].model_json_schema() if hasattr(spec["input"], "model_json_schema") else spec["input"].schema()
        out.append({
            "type": "function",
            "function": {
                "name": name,
                "description": f"{spec['title']}：{spec['notes']}",
                "parameters": {
                    "type": "object",
                    "properties": schema.get("properties", {}),
                    "required": schema.get("required", []),
                },
            },
        })
    return out


if __name__ == "__main__":
    print(json.dumps(describe(), ensure_ascii=False, indent=2))
