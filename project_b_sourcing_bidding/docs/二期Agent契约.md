# 二期 Agent 接口与事件契约

> 版本：v2.0（Phase 2）  
> 适用项目：项目 B（化工采购寻源与智能标书生成 Agent）

---

## 一、兼容性声明（红线）

1. **一期所有接口一字不改**：`GET /`、`GET /api/materials`、`GET /api/market/{material}`、`POST /api/sourcing`、`POST /api/tender/generate`、`POST /api/bid/evaluate`、`GET /api/tenders`、`GET /api/suppliers`、`GET /api/tools`、`POST /api/tools/{name}`、`GET /api/trace/stats` 的请求体、响应顶层键与元素字段保持 100% 不变。
2. **二期仅增量扩展**：新增以下两个对话编排端点，供新版 React 前端或上层调度器调用：
   - `POST /api/agent/run`（同步一次返回完整规划、执行轨迹、自检结果与最终产出）
   - `POST /api/agent/stream`（SSE 流式推送每一步规划、工具执行与自检修正过程）

---

## 二、请求体协议（`AgentRunReq`）

两个端点共用同一请求体结构：

```json
{
  "query": "帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书",
  "params": {
    "material": "甲醇",
    "quantity": "100",
    "unit": "吨",
    "purchaser": "XX化工有限公司",
    "budget": "",
    "method": "公开招标",
    "deadline": "20",
    "province": "华东",
    "qualification": "危化",
    "top_k": 10,
    "bids": []
  },
  "enable_reflection": true
}
```

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `query` | `string` | 是 | — | 自然语言采购需求，长度至少 1 个非空字符 |
| `params` | `object` | 否 | `{}` | 可选结构化覆盖参数（同名字段优先于从 `query` 中抽取的值）；支持 `material`、`quantity`、`unit`、`purchaser`、`budget`、`method`、`deadline`、`province`、`qualification`、`top_k`、`bids` |
| `enable_reflection` | `boolean` | 否 | `true` | 是否启用生成后的 Reflection 自检与自动修正阶段 |

---

## 三、同步响应体（`POST /api/agent/run`，HTTP 200）

无论内部调用大模型或项目 A 是否降级，响应体始终保持 **固定 8 个顶层键**：

```json
{
  "ok": true,
  "mode": "rule_fallback",
  "task_type": "sourcing_and_tender",
  "plan": {
    "goal": "为采购人筛选华东有危化证的甲醇供应商，并生成100吨甲醇公开招标文件",
    "task_type": "sourcing_and_tender",
    "extracted_params": {
      "material": "甲醇",
      "quantity": "100",
      "unit": "吨",
      "province": "华东",
      "qualification": "危化",
      "method": "公开招标"
    },
    "outline": [
      "一、项目概况",
      "二、投标人资格要求",
      "三、招标文件的获取",
      "四、投标文件的递交",
      "五、评标办法",
      "六、联系方式",
      "七、参考价格与本地历史行情"
    ],
    "steps": [
      {
        "step_id": "step_1",
        "title": "查询原料行情与预测价",
        "tool": "get_market_with_fallback",
        "purpose": "优先获取项目 A 实时行情，不可达时回退本地历史标案参考"
      }
    ]
  },
  "steps": [
    {
      "step_id": "step_1",
      "title": "查询原料行情与预测价",
      "tool": "get_market_with_fallback",
      "status": "degraded",
      "duration_ms": 12.4,
      "summary": "项目 A 行情服务未连接，已自动降级为本地历史招标参考",
      "input_summary": { "material": "甲醇", "days": 30 },
      "output_summary": { "available": false, "source": "local_history_fallback" }
    }
  ],
  "reflection": {
    "passed": true,
    "mode": "rule",
    "checked_items": [
      "关键技术参数完整性（原料/规格/数量/单位）",
      "商务条款完整性（采购方式/预算/截止期）",
      "危化品强制资质核对"
    ],
    "issues": [
      {
        "code": "MISSING_SPEC_FILLED",
        "severity": "warning",
        "field": "spec",
        "message": "未指定产品规格，已按历史招标常见规格补全参考说明",
        "auto_fixed": true,
        "fix_note": "已在项目概况中补充历史常见规格 99.9%"
      }
    ],
    "summary": "自检完成：发现 1 项待完善条款，已全部自动修正"
  },
  "result": {
    "result_type": "composite",
    "headline": "已完成甲醇供应商寻源与招标文件生成",
    "suppliers": [],
    "market": {},
    "tender_history": {},
    "document": "# 招标公告\n...",
    "evaluation": null,
    "meta": {
      "material": "甲醇",
      "method": "公开招标",
      "generated_at": "2026-12-18T22:35:00"
    }
  },
  "warnings": [
    "未配置大模型 API Key，本次由离线规则引擎执行 Plan-and-Solve 与自检"
  ]
}
```

### 字段取值约定

| 字段 | 允许值与说明 |
|---|---|
| `ok` | `boolean`，核心流程是否完成并返回可用结果 |
| `mode` | `"llm"`（大模型参与规划/润色/语义自检） \| `"rule_fallback"`（纯离线规则执行） |
| `task_type` | `"sourcing"`（寻源） \| `"tender"`（标书生成） \| `"sourcing_and_tender"`（寻源+标书） \| `"bid_evaluate"`（评标） \| `"market"`（行情与历史参考） |
| `steps[].status` | `"done"`（成功） \| `"degraded"`（外部依赖失败已降级） \| `"skipped"`（前置条件不足跳过） \| `"error"`（单步执行异常） |
| `reflection.mode` | `"llm"` \| `"rule"` |
| `reflection.issues[].severity` | `"info"` \| `"warning"` \| `"error"` |
| `result.result_type` | `"table"`（供应商/评标表） \| `"market"`（行情参考卡片） \| `"document"`（标书长文本） \| `"composite"`（含多种结果的综合视图） |

---

## 四、流式事件协议（`POST /api/agent/stream`）

- 响应 `Content-Type`：`text/event-stream; charset=utf-8`
- 每条 SSE 帧格式固定为：

```text
event: <event_name>
data: <UTF-8 JSON>

```

### 6 种事件定义

| 事件名 | 触发时机 | `data` 核心结构 |
|---|---|---|
| `plan` | Planner 完成意图拆解与步骤/大纲规划 | `{"mode": "...", "task_type": "...", "plan": {...}}` |
| `step_start` | 即将调用某工具执行单步 | `{"step_id": "...", "title": "...", "tool": "...", "purpose": "..."}` |
| `step_end` | 单步工具执行完毕（含降级状态） | 同 `steps[]` 元素结构 |
| `reflection` | Reflector 完成自检与自动修正 | 同 `reflection` 对象结构 |
| `final` | 全流程收尾完成，推送完整最终载荷 | 与 `POST /api/agent/run` 完全一致的 8 键对象 |
| `error` | 请求参数非法或不可恢复内部异常 | `{"ok": false, "code": "...", "message": "..."}` |

---

## 五、外部依赖降级矩阵（接口兼容与兜底）

| 外部依赖状态 | 降级行为 | 对用户/前端提示（`warnings` / `steps[].summary`） |
|---|---|---|
| 未配置 `LLM_API_KEY` | 自动切换为离线规则 Planner + 规则 Reflector，所有工具 100% 正常执行 | `"未配置大模型 API Key，本次由离线规则引擎执行"` |
| 大模型请求超时 / HTTP 错误 / 非法 JSON | 当次调用立即降级为规则引擎处理，绝不崩溃或返回 500 | `"大模型响应异常（<错误码>），已自动切换为规则模式"` |
| 项目 A 未启动 / 超时 / 401 / 404 | `get_market_with_fallback` 自动回退检索本地 `tenders.csv` 历史成交参考价 | `"项目 A 行情服务未连接，已自动降级为本地历史招标参考"`（按具体错误原因映射） |

---

## 六、二期新增环境变量（`.env`，均可选）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `LLM_API_KEY` | 空 | OpenAI 兼容接口密钥；留空即默认离线规则模式 |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI 兼容服务地址（如 DeepSeek / 通义 / Gemini 代理网关） |
| `LLM_MODEL` | `gpt-4o-mini` | 模型名称 |
| `LLM_TIMEOUT` | `15` | 单次大模型请求超时时间（秒） |
