# -*- coding: utf-8 -*-
"""请求路由判定层（本文件为新增，不修改任何既有模块）

## 两条硬约束（来自需求，写进代码里，不靠口头约定）

1) **默认走现有的 Qwen2.5-7B，不改变默认行为。**
   实际模型名由 start.py 注入的 LLM_MODEL=qwen2.5-7b 决定，本模块 **永远读取并沿用
   llm.model**，不会因为判定出 small / none 之类档位就把请求切到别的模型。
   想启用真正的分层调度，必须显式设置环境变量 ROUTER_ENABLE_SWITCH=1 且提供
   ROUTER_MODEL_MAP；两者缺一，switched 恒为 False，模型恒为 llm.model。

2) **判定必须是确定性的、零额外网络/模型调用。**
   全部是字符串规则 + 长度阈值，微秒级，不引入任何异步或 IO。

## 为什么「只判定不切换」也有价值

判定结果会随每次请求写入留痕（trace_log），于是可以回答：
  - 哪类问题占了调用量（成本归因的前提）
  - 价格类直答比例（真正不花模型钱的那部分）
  - 长上下文请求占比（影响显存/时延规划）
等要做分层时，这份数据是「按什么比例、能省多少」的依据，而不是拍脑袋。

档位定义：
  none          价格类查询，命中原有数据直答路径，不调用模型（保持现状）
  small         单点事实型问答（"XX 需要什么资质"）
  large         多约束 / 对比 / 推理 / 方案生成
  long_context  历史或问题超长，接近上下文预算上限
  multimodal    预留：当前系统不接受图片输入，恒不出现
"""
import os

from data_loader import load_all
from llm import llm

# 与 agents._PRICE_WORDS 保持一致；此处仅用于统计归类，不改变实际执行路径
_PRICE_WORDS = ("价格", "多少钱", "行情", "报价", "价位", "现价", "单价")

# 需要更强推理的意图词
_HEAVY_WORDS = ("对比", "比较", "分析", "为什么", "如何评估", "方案", "优缺点",
                "风险", "建议", "论证", "测算", "评估", "权衡", "是否应该")

LONG_QUESTION_CHARS = int(os.getenv("ROUTER_LONG_QUESTION_CHARS", "800"))
LONG_HISTORY_CHARS = int(os.getenv("ROUTER_LONG_HISTORY_CHARS", "2000"))

# 显式开关：默认关闭。关闭时永不切换模型。
ENABLE_SWITCH = os.getenv("ROUTER_ENABLE_SWITCH", "0").strip() in ("1", "true", "yes", "on")
_raw_map = os.getenv("ROUTER_MODEL_MAP", "").strip()
MODEL_MAP = {}
if _raw_map:
    for pair in _raw_map.split(","):
        if ":" in pair:
            k, v = pair.split(":", 1)
            MODEL_MAP[k.strip()] = v.strip()

_DATA = None
_SORTED_MATERIALS = None


def _materials():
    """按长度降序的原料名列表。

    预排序一次并缓存：原写法在每次请求里都 sorted() 一遍，
    虽只有几十个元素，但在并发下是纯粹的重复开销。
    """
    global _DATA, _SORTED_MATERIALS
    if _SORTED_MATERIALS is None:
        _DATA = load_all()
        _SORTED_MATERIALS = sorted(_DATA["prices"]["material"].unique(),
                                   key=len, reverse=True)
    return _SORTED_MATERIALS


def _price_material(question, history):
    hist_join = " ".join(history) if history else ""
    has_price_word = any(w in question for w in _PRICE_WORDS)
    if has_price_word:
        for m in _materials():
            if m in question:
                return m
        for m in _materials():
            if hist_join and m in hist_join:
                return m
        return None
    # 仅「省略式追问」才允许靠历史补全价格意图，避免把无关问题误判为价格直答
    if hist_join and any(w in hist_join for w in _PRICE_WORDS):
        for m in _materials():
            if m in question:
                return m
    return None


def route(question, history=None):
    """返回 {tier, model, reason, switched}。不产生任何副作用，不调用模型。"""
    q = (question or "").strip()
    hist = history or []
    hist_chars = sum(len(str(h)) for h in hist)

    # 1) 价格类 → none（这是既有行为：agents 内部直接查表返回，不调模型）
    material = _price_material(q, hist)
    if material:
        tier, reason = "none", f"价格类查询（{material}），走数据直答，不调用模型"
    # 2) 超长 → long_context
    elif len(q) > LONG_QUESTION_CHARS or hist_chars > LONG_HISTORY_CHARS:
        tier = "long_context"
        reason = f"长度超阈值（问题 {len(q)} 字 / 历史 {hist_chars} 字）"
    # 3) 重推理 → large
    elif any(w in q for w in _HEAVY_WORDS) or q.count("？") + q.count("?") >= 2:
        hit = [w for w in _HEAVY_WORDS if w in q]
        tier = "large"
        reason = f"含推理/对比意图（{','.join(hit) if hit else '多问句'}）"
    # 4) 其余 → small
    else:
        tier, reason = "small", "单点事实型问答"

    # ---- 模型选择：默认永远沿用当前 model，不做任何降级 ----
    model = llm.model
    switched = False
    if ENABLE_SWITCH and MODEL_MAP.get(tier):
        model = MODEL_MAP[tier]
        switched = True
        reason += f"；已按 ROUTER_MODEL_MAP 切换到 {model}"

    return {"tier": tier, "model": model, "reason": reason, "switched": switched}


def describe():
    """当前路由配置，供自检/文档核对"""
    return {
        "default_model": llm.model,
        "llm_mode": llm.mode,
        "switch_enabled": ENABLE_SWITCH,
        "model_map": MODEL_MAP,
        "note": "switch_enabled=False 时，任何档位都走 default_model，行为与改造前一致",
    }


if __name__ == "__main__":
    for q in ["甲醇现在什么价格", "危险化学品经营需要什么资质",
              "请对比这两家供应商的优劣并给出采购建议", "招标投标法对投标人数量有什么要求"]:
        d = route(q)
        print(f"{q[:26]:30} -> {d['tier']:13} model={d['model']:14} switched={d['switched']}")
