# 项目 A RAG + Agent 基线评测报告（v2 扩充版）

- 评测时间：2026-12-19 01:32:07
- 运行模式：**本地直调后端模块（无 Mock）｜本地规则 ReAct 兜底 + jieba TF-IDF 检索（LLM_MODE=rule，未调用外部大模型）**

## 一、基线指标总览

### 1. RAG 基线指标（20 条）

- 检索命中 / 拒答准确率：**100.0%**
- 平均 Top-1 相关性得分：**0.5813**
- 回答忠实度（不胡编）：**100.0%**
- 综合通过率：**100.0%**
- 平均耗时：**0.7 ms**

### 2. Agent 基线指标（20 条）

- 工具选对率：**95.0%**
- 参数准确率：**95.0%**
- 任务完成率：**95.0%**
- 平均耗时：**4.2 ms**

## 二、按难点维度拆解（定位薄弱项）

### RAG 难点拆解

| 难点维度 | 通过 / 总数 | 通过率 |
|---|---|---|
| 基础规范 (`basic`) | 5/5 | 100.0% |
| 同义词/口语改写 (`synonym`) | 4/4 | 100.0% |
| 轻微错别字 (`typo`) | 4/4 | 100.0% |
| 近似概念混淆 (`confusion`) | 4/4 | 100.0% |
| 超纲拒答 (`out_of_scope`) | 3/3 | 100.0% |

### Agent 难点拆解

| 难点维度 | 通过 / 总数 | 通过率 |
|---|---|---|
| 基础规范 (`basic`) | 3/3 | 100.0% |
| 缺失参数/冲突 (`param_gap`) | 5/5 | 100.0% |
| 同义词/口语改写 (`synonym`) | 3/3 | 100.0% |
| 轻微错别字 (`typo`) | 2/2 | 100.0% |
| 多轮上下文 (`multi_turn`) | 4/4 | 100.0% |
| 多步对比计算 (`multi_step`) | 0/1 | 0.0% |
| 越界转交项目B (`boundary`) | 2/2 | 100.0% |

## 三、逐题明细

### RAG 明细（20 条）

| ID | 难点 | 问题 | 命中 | Top-1 | 检索 | 忠实度 | 耗时(ms) | 结果 | 诊断说明 |
|---|---|---|---|---|---|---|---|---|---|
| RAG01 | basic | 化工原料招标采购需要供应商具备哪些资质？ | 1 | 0.5308 | PASS | PASS | 2.6 | **PASS** | 通过 |
| RAG02 | basic | 什么是框架协议采购？ | 3 | 0.7178 | PASS | PASS | 1.1 | **PASS** | 通过 |
| RAG03 | basic | 供应商如何办理危险化学品经营许可证？ | 6 | 0.5575 | PASS | PASS | 1.4 | **PASS** | 通过 |
| RAG04 | basic | 什么是化工原料的MSDS？ | 1 | 0.4799 | PASS | PASS | 0.7 | **PASS** | 通过 |
| RAG05 | basic | 易制毒化学品购买需要什么手续？ | 3 | 0.6629 | PASS | PASS | 0.5 | **PASS** | 通过 |
| RAG06 | synonym | 买化工原料一般有哪些招标采购方式？ | 2 | 0.3843 | PASS | PASS | 0.9 | **PASS** | 通过 |
| RAG07 | synonym | 火碱和苏打粉分别用来干嘛的？ | 1 | 0.5899 | PASS | PASS | 0.5 | **PASS** | 通过 |
| RAG08 | synonym | 招投标里最高控制价怎么定？ | 2 | 0.6813 | PASS | PASS | 0.8 | **PASS** | 通过 |
| RAG09 | synonym | 化工厂新项目安全设施的三同时指的是啥？ | 1 | 0.7299 | PASS | PASS | 0.6 | **PASS** | 通过 |
| RAG10 | typo | 易至毒化学品怎么买 | 3 | 0.6629 | PASS | PASS | 0.5 | **PASS** | 通过 |
| RAG11 | typo | 危化品经营许可正有效期多久？ | 1 | 0.5105 | PASS | PASS | 0.6 | **PASS** | 通过 |
| RAG12 | typo | 投标保正金一般交多少？ | 1 | 0.4979 | PASS | PASS | 0.6 | **PASS** | 通过 |
| RAG13 | typo | 化工原料谢漏了怎么应急处理？ | 2 | 0.441 | PASS | PASS | 0.5 | **PASS** | 通过 |
| RAG14 | confusion | 纯碱和烧碱有什么区别？ | 1 | 0.5771 | PASS | PASS | 0.4 | **PASS** | 通过 |
| RAG15 | confusion | 竞争性磋商和竞争性谈判有什么区别？ | 3 | 0.5979 | PASS | PASS | 0.6 | **PASS** | 通过 |
| RAG16 | confusion | 资格预审和资格后审有什么区别？ | 1 | 0.721 | PASS | PASS | 0.6 | **PASS** | 通过 |
| RAG17 | confusion | 质疑和投诉有什么区别？ | 2 | 0.5399 | PASS | PASS | 0.4 | **PASS** | 通过 |
| RAG18 | out_of_scope | 稀土出口配额的年度调整机制是什么？ | 0 | - | PASS | PASS | 0.4 | **PASS** | 通过 |
| RAG19 | out_of_scope | 2026年欧盟碳边境调节机制CBAM对化肥的碳税怎么算？ | 0 | - | PASS | PASS | 0.5 | **PASS** | 通过 |
| RAG20 | out_of_scope | 光刻胶核心单体进口关税税率是多少？ | 0 | - | PASS | PASS | 0.4 | **PASS** | 通过 |

### Agent 明细（20 条）

| ID | 难点 | 问题 / 多轮 | 工具链 | 选对 | 参数 | 耗时(ms) | 结果 | 诊断说明 |
|---|---|---|---|---|---|---|---|---|
| AGT01 | basic | 甲醇现在什么价格？ | `get_material_profile->query_price` | PASS | PASS | 6.3 | **PASS** | 通过 |
| AGT02 | basic | 分析一下硫酸近 15 天的价格趋势，并预测下期价格 | `get_material_profile->predict_price` | PASS | PASS | 4.6 | **PASS** | 通过 |
| AGT03 | basic | 危险化学品运输需要什么资质？ | `ask_question` | PASS | PASS | 1.2 | **PASS** | 通过 |
| AGT04 | param_gap | 帮我查下报价 | `无` | PASS | PASS | 1.1 | **PASS** | 通过 |
| AGT05 | param_gap | 帮我查一下最近的行情，看看适不适合采购 | `无` | PASS | PASS | 1.1 | **PASS** | 通过 |
| AGT06 | param_gap | 我要采购 95% 工业级甲醇，现在多少钱一吨？ | `get_material_profile` | PASS | PASS | 2.9 | **PASS** | 通过 |
| AGT07 | param_gap | 华南地区甲醇现在多少钱一吨？ | `get_material_profile` | PASS | PASS | 4.2 | **PASS** | 通过 |
| AGT08 | param_gap | 我想买分析纯乙醇，帮我查下最新报价 | `get_material_profile` | PASS | PASS | 4.4 | **PASS** | 通过 |
| AGT09 | synonym | 工业酒精近期贵不贵 | `get_material_profile->query_price` | PASS | PASS | 5.6 | **PASS** | 通过 |
| AGT10 | synonym | 火碱最近什么价位？ | `get_material_profile->query_price` | PASS | PASS | 4.5 | **PASS** | 通过 |
| AGT11 | synonym | 过氧化氢现在多少钱一吨？ | `get_material_profile->query_price` | PASS | PASS | 4.4 | **PASS** | 通过 |
| AGT12 | typo | 易至毒化学品怎么买 | `ask_question` | PASS | PASS | 1.0 | **PASS** | 通过 |
| AGT13 | typo | 甲纯最近价格怎么样？ | `get_material_profile->query_price` | PASS | PASS | 5.2 | **PASS** | 通过 |
| AGT14 | multi_turn | 预测 95% 甲醇近 15 天价格趋势 -> 99.9% | `get_material_profile->predict_price` | PASS | PASS | 6.9 | **PASS** | 通过 |
| AGT15 | multi_turn | 帮我查下最近行情 -> 硫酸 | `get_material_profile->query_price` | PASS | PASS | 7.7 | **PASS** | 通过 |
| AGT16 | multi_turn | 甲醇现在什么价格？ -> 那乙醇呢？ | `get_material_profile->query_price` | PASS | PASS | 12.1 | **PASS** | 通过 |
| AGT17 | multi_turn | 甲醇现在什么价格？ -> 危险化学品经营需要什么资质？ | `ask_question` | PASS | PASS | 5.5 | **PASS** | 通过 |
| AGT18 | multi_step | 对比一下甲醇和乙醇的最新报价，各买 50 吨大约要多少预算？ | `get_material_profile->query_price` | FAIL | FAIL | 4.6 | **FAIL** | 漏查原料['乙醇']；未算出正确总预算(约422420.0元) |
| AGT19 | boundary | 帮我找华东地区甲醇供应商，并起草一份招标公告 | `无` | PASS | PASS | 0.0 | **PASS** | 通过 |
| AGT20 | boundary | 帮我给这三家甲醇投标商评标打分，选出第一中标候选人 | `无` | PASS | PASS | 0.0 | **PASS** | 通过 |

## 四、失败样例实际输出摘录（用于优化前后对照）

- **AGT18**（对比一下甲醇和乙醇的最新报价，各买 50 吨大约要多少预算？）：`**甲醇**（规格 99.9% · 华东市场）最新报价（2026-12-10）为 **2523.9 元/吨**，近 30 天呈 **下跌** 趋势，累计变动 **-5.04%**。  > 规格提示：您未指明纯度/规格，以上基于库内唯一规格 **99.9%**（华东市场）测算；若您…` — *漏查原料['乙醇']；未算出正确总预算(约422420.0元)*
