import React, { useMemo, useState } from 'react'

const TOOL_DISPLAY = {
  get_material_profile: 'get_material_profile',
  query_price: 'query_price',
  predict_price: 'predict_price',
  ask_question: 'RAG 知识检索',
}

function formatArgsInline(args) {
  if (!args || typeof args !== 'object') return ''
  const entries = Object.entries(args).filter(([, v]) => v !== null && v !== undefined && v !== '')
  if (!entries.length) return ''
  return entries
    .map(([k, v]) => `${k}=${typeof v === 'string' ? `"${v}"` : v}`)
    .join(', ')
}

function buildSteps(events, review, loading) {
  const steps = []
  const openByTool = new Map()

  for (const ev of events || []) {
    if (ev.type === 'tool_call') {
      const label = TOOL_DISPLAY[ev.tool] || ev.tool
      const argsStr = formatArgsInline(ev.args)
      const item = {
        id: `call-${steps.length}`,
        tool: ev.tool,
        title: argsStr ? `${label} (${argsStr})` : label,
        summary: '',
        status: 'running',
        durationMs: null,
        startedAt: ev._ts || null,
        rawArgs: ev.args,
      }
      steps.push(item)
      openByTool.set(ev.tool, item)
    } else if (ev.type === 'tool_result') {
      const existing = openByTool.get(ev.tool)
      if (existing) {
        existing.status = ev.ok ? 'ok' : 'err'
        existing.summary = ev.summary || ''
        if (typeof ev._durationMs === 'number') {
          existing.durationMs = Math.max(1, Math.round(ev._durationMs))
        } else if (existing.startedAt && ev._ts) {
          existing.durationMs = Math.max(1, Math.round(ev._ts - existing.startedAt))
        }
        openByTool.delete(ev.tool)
      } else {
        steps.push({
          id: `res-${steps.length}`,
          tool: ev.tool,
          title: `${TOOL_DISPLAY[ev.tool] || ev.tool}`,
          summary: ev.summary || '',
          status: ev.ok ? 'ok' : 'err',
          durationMs: typeof ev._durationMs === 'number' ? Math.max(1, Math.round(ev._durationMs)) : null,
        })
      }
    }
  }

  // If no tool calls occurred but there were thought events, display them cleanly
  if (steps.length === 0 && (events || []).length > 0) {
    for (const ev of events) {
      if (ev.type === 'thought' && ev.text) {
        steps.push({
          id: `th-${steps.length}`,
          tool: 'thought',
          title: ev.text,
          summary: '',
          status: loading ? 'running' : 'ok',
          durationMs: null,
        })
      }
    }
  }

  // Add real ReviewAgent verification step if returned by backend
  if (review && typeof review === 'object') {
    const passed = review.grounded !== false && review.numeric_ok !== false
    const note =
      Array.isArray(review.notes) && review.notes.length
        ? review.notes[0]
        : passed
          ? '数据与依据校验通过'
          : '已标注核验提示'
    steps.push({
      id: 'review-step',
      tool: 'review',
      title: `Reflection 反思验证（${note}）`,
      summary: '',
      status: passed ? 'ok' : 'warn',
      durationMs: null,
    })
  }

  return steps
}

export default function ProcessTrace({
  events = [],
  review = null,
  turnUsage = null,
  loading = false,
  defaultExpanded = true,
  debugMode = false,
}) {
  const [expanded, setExpanded] = useState(defaultExpanded)
  const [showThoughts, setShowThoughts] = useState(false)

  const steps = useMemo(() => buildSteps(events, review, loading), [events, review, loading])
  const thoughts = useMemo(
    () => (events || []).filter((e) => e.type === 'thought' && e.text),
    [events]
  )

  if (!loading && steps.length === 0) return null

  return (
    <div className={`trace-card ${loading ? 'is-running' : ''}`}>
      <div
        className="trace-card-hd"
        role="button"
        tabIndex={0}
        onClick={() => setExpanded((v) => !v)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            setExpanded((v) => !v)
          }
        }}
      >
        <div className="trace-hd-left">
          <span className="trace-icon" aria-hidden="true">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
            </svg>
          </span>
          <span className="trace-title">Agent 运行轨迹</span>
          <span className="trace-subtitle">（ReAct 思考与工具调用）</span>
        </div>

        <div className="trace-hd-right">
          <span className="trace-expand-icon" aria-hidden="true">
            {expanded ? '▾' : '▸'}
          </span>
          <span className={`trace-status-pill ${loading ? 'running' : 'done'}`}>
            {loading ? (
              <>
                <span className="pulse-dot" />
                运行中
              </>
            ) : (
              <>✓ 已完成</>
            )}
          </span>
        </div>
      </div>

      {expanded && (
        <div className="trace-card-body">
          {steps.length === 0 && loading ? (
            <div className="trace-row">
              <span className="trace-step-icon running">◌</span>
              <span className="trace-step-text">正在规划工具调用与行情检索…</span>
            </div>
          ) : (
            <ul className="trace-step-list">
              {steps.map((st) => (
                <li key={st.id} className="trace-row">
                  <span className={`trace-step-icon ${st.status}`}>
                    {st.status === 'ok'
                      ? '✓'
                      : st.status === 'err'
                        ? '✕'
                        : st.status === 'warn'
                          ? '!'
                          : '◌'}
                  </span>
                  <div className="trace-step-main">
                    <span className="trace-step-text">{st.title}</span>
                    {st.summary && st.tool === 'ask_question' && (
                      <span className="trace-step-sub">（{st.summary}）</span>
                    )}
                  </div>
                  {st.durationMs !== null && (
                    <span className="trace-step-ms">· {st.durationMs}ms</span>
                  )}
                </li>
              ))}
            </ul>
          )}

          {turnUsage && (
            <div className="trace-usage-row">
              <span>本次计量：</span>
              <span>输入 {turnUsage.promptTokens} tok</span>
              <span>输出 {turnUsage.completionTokens} tok</span>
              <span>合计 {turnUsage.totalTokens} tok</span>
              <span>调用 {turnUsage.calls} 次</span>
              <span>耗时 {turnUsage.elapsedMs}ms</span>
              <span>
                费用 {turnUsage.priced ? `¥${turnUsage.costCny.toFixed(6)}` : '¥0（未配单价）'}
              </span>
            </div>
          )}

          {debugMode && thoughts.length > 0 && (
            <div className="trace-debug-wrap">
              <button
                type="button"
                className="btn-inline-link"
                onClick={(e) => {
                  e.stopPropagation()
                  setShowThoughts((v) => !v)
                }}
              >
                {showThoughts ? '收起原始 Thought 推理日志' : `查看原始 Thought 推理日志（${thoughts.length}）`}
              </button>
              {showThoughts && (
                <ol className="trace-thoughts-list">
                  {thoughts.map((t, i) => (
                    <li key={i}>
                      <strong>Step {t.step}:</strong> {t.text}
                    </li>
                  ))}
                </ol>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
