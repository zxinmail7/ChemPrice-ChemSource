import React from 'react'

const TOOL_LABELS = {
  get_material_profile: '查询原料规格与参数',
  query_price: '查询最新行情报价',
  predict_price: '线性回归价格预测',
  ask_question: '检索采购知识库',
}

export default function ProcessTrace({ events, loading }) {
  if (!events?.length && !loading) {
    return (
      <div className="panel trace-panel">
        <div className="panel-hd">
          <h3>Agent 执行过程（ReAct）</h3>
          <span className="badge">待命中</span>
        </div>
        <p className="empty-hint">
          发送问题后，这里会实时展示 Agent 的思考过程、正在调用的工具及返回摘要。
        </p>
      </div>
    )
  }

  return (
    <div className="panel trace-panel">
      <div className="panel-hd">
        <h3>Agent 执行过程（ReAct）</h3>
        <span className={`badge ${loading ? 'badge-live' : 'badge-done'}`}>
          {loading ? '推理与调用中…' : `已完成（${events.length} 条记录）`}
        </span>
      </div>

      <ol className="trace-list">
        {events.map((ev, idx) => {
          if (ev.type === 'thought') {
            return (
              <li key={idx} className="trace-item trace-thought">
                <div className="trace-tag">Thought · 第 {ev.step} 步</div>
                <div className="trace-body">{ev.text}</div>
              </li>
            )
          }

          if (ev.type === 'tool_call') {
            return (
              <li key={idx} className="trace-item trace-call">
                <div className="trace-tag">
                  Action · 调用工具 <code>{ev.tool}</code>
                  {TOOL_LABELS[ev.tool] ? `（${TOOL_LABELS[ev.tool]}）` : ''}
                </div>
                <pre className="trace-args">{JSON.stringify(ev.args || {}, null, 2)}</pre>
              </li>
            )
          }

          if (ev.type === 'tool_result') {
            return (
              <li key={idx} className={`trace-item ${ev.ok ? 'trace-ok' : 'trace-err'}`}>
                <div className="trace-tag">
                  Observation · <code>{ev.tool}</code> {ev.ok ? '返回成功' : '返回异常'}
                </div>
                <div className="trace-body">{ev.summary}</div>
              </li>
            )
          }

          return null
        })}
      </ol>
    </div>
  )
}
