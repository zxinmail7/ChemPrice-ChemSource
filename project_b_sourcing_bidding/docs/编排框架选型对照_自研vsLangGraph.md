# 项目 B 编排框架选型对照：自研轻量 Runtime vs LangGraph 状态图

> 项目 B 主生产链路保留自研轻量编排引擎（[agent_engine.py](../backend/agent_engine.py)），同时提供最小 `LangGraph` 状态图对照实现（[langgraph_workflow.py](../backend/langgraph_workflow.py)），便于面试与架构演进对照。

| 对比维度 | 自研轻量 Runtime (`agent_engine.py` + `session_store.py`) | LangGraph StateGraph (`langgraph_workflow.py`) |
| :--- | :--- | :--- |
| **依赖体积与启动速度** | 零重型框架依赖（仅 FastAPI + Pandas + SQLite），毫秒级启动、易于单步调试 | 需引入 `langgraph` / `langchain-core` 依赖树，版本升级较快 |
| **状态流转与回炉重试** | 线性步骤列表 + 单次 Reflection 修正；适合固定 5 类招采流程 | 原生支持有向循环图（`add_conditional_edges`），天然表达“校验不通过 → 回炉重写最多 N 次” |
| **断点续跑与人工介入** | 通过 `session_store.py` 手写 SQLite `task_runs` / `task_steps` 即可精准控制 | 内置 Checkpointer（SQLite/Postgres）与 `interrupt_before` 人工审批暂停 |
| **可观测性与契约可控度** | 全链路代码透明可见，SSE 事件格式与错误降级 100% 自主掌控 | 需适配框架事件流（`astream_events`），报错堆栈较深 |
| **本项目选型结论** | **当前主生产默认方案**：招采流程清晰、对确定性降级与零外部依赖要求高 | **多智能体/复杂循环审批演进方案**：后续若扩展“法务审标 → 财务核价 → 人工打回重写”多角色闭环，可平滑切换 |
