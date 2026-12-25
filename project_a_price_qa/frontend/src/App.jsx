import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Sidebar from './components/Sidebar.jsx'
import ProcessTrace from './components/ProcessTrace.jsx'
import ChatInput from './components/ChatInput.jsx'
import ResultView from './components/ResultView.jsx'
import RichMarkdown from './components/RichMarkdown.jsx'
import { useTheme } from './hooks/useTheme.js'

const TOKEN_STORAGE_KEY = 'chemprocure_api_token'
const SESSIONS_STORAGE_KEY = 'chemprice_sessions_v2'

const QUICK_STARTERS = [
  {
    title: '华东甲醇最新行情',
    prompt: '甲醇现在什么价格？',
    desc: '先查库内规格再返回实时参考报价与走势',
  },
  {
    title: '甲醇15日价格走势预测',
    prompt: '预测甲醇近15天价格趋势',
    desc: '历史走势曲线 + 回归预测与波动区间',
  },
  {
    title: '95%规格冲突智能追问',
    prompt: '95%甲醇现在多少钱？',
    desc: '展示纯度规格自动校验与澄清引导',
  },
  {
    title: '危化品经营资质与合规',
    prompt: '危险化学品经营需要什么资质？',
    desc: 'RAG 检索法规条文并附依据引用',
  },
]

function createSessionId() {
  return `sess_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`
}

function createMsgId() {
  return `msg_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`
}

function deriveSessionTitle(question) {
  const clean = String(question || '').trim().replace(/\s+/g, ' ')
  if (!clean) return '新行情分析'
  return clean.length > 20 ? `${clean.slice(0, 20)}…` : clean
}

function getSavedToken() {
  try {
    return window.sessionStorage.getItem(TOKEN_STORAGE_KEY) || ''
  } catch {
    return ''
  }
}

function saveToken(token) {
  try {
    if (token) {
      window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token)
    } else {
      window.sessionStorage.removeItem(TOKEN_STORAGE_KEY)
    }
  } catch {
    // ignore storage errors
  }
}

function loadSavedSessions() {
  try {
    const raw = window.localStorage.getItem(SESSIONS_STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.slice(0, 20) : []
  } catch {
    return []
  }
}

function persistSessions(sessions) {
  try {
    window.localStorage.setItem(
      SESSIONS_STORAGE_KEY,
      JSON.stringify(sessions.slice(0, 20))
    )
  } catch {
    // ignore quota errors
  }
}

function authHeaders(token, extra = {}) {
  return token ? { ...extra, 'X-API-Token': token } : { ...extra }
}

function computeTurnUsage(before, after, elapsedMs) {
  const b = before?.total || {}
  const a = after?.total || {}
  const promptTokens = Math.max(0, Number(a.tokens_in || 0) - Number(b.tokens_in || 0))
  const completionTokens = Math.max(0, Number(a.tokens_out || 0) - Number(b.tokens_out || 0))
  const totalTokens = promptTokens + completionTokens
  const costCny = Math.max(
    0,
    Number((Number(a.cost_cny || 0) - Number(b.cost_cny || 0)).toFixed(6))
  )
  const calls = Math.max(0, Number(a.calls || 0) - Number(b.calls || 0))
  return {
    promptTokens,
    completionTokens,
    totalTokens,
    costCny,
    calls,
    priced: Boolean(after?.priced),
    elapsedMs: Math.max(1, Math.round(elapsedMs || 0)),
  }
}

function formatUsageInline(u) {
  if (!u) return null
  if (u.totalTokens > 0) {
    const costPart = u.priced ? `¥${u.costCny.toFixed(4)}` : '未配单价'
    return `↑${u.promptTokens.toLocaleString('zh-CN')} · ↓${u.completionTokens.toLocaleString('zh-CN')} tok · ${costPart}`
  }
  const sec = (u.elapsedMs / 1000).toFixed(1)
  return `0 tok · 规则直出 · ${sec}s`
}

function downloadMarkdownReport(msg) {
  const lines = [
    '# ChemPrice 行情与合规分析报告',
    '',
    `- 生成时间：${new Date().toLocaleString('zh-CN')}`,
  ]
  if (msg.question) {
    lines.push(`- 分析问题：${msg.question}`)
  }
  lines.push('', '## 分析结论', '', msg.text || '')

  const sources = msg.result?.sources || []
  if (sources.length > 0) {
    lines.push('', '## 参考依据（RAG）', '')
    sources.forEach((s, i) => {
      lines.push(`${i + 1}. **${s.title || s.type || '参考条目'}**：${s.text || ''}`)
    })
  }

  const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `ChemPrice_分析报告_${Date.now()}.md`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

export default function App() {
  const isDebugMode =
    typeof window !== 'undefined' &&
    new URLSearchParams(window.location.search).get('debug') === '1'
  const useSseTransport =
    typeof window !== 'undefined' &&
    new URLSearchParams(window.location.search).get('transport') === 'sse'

  const { isDark, toggleTheme } = useTheme()

  const [sessions, setSessions] = useState(loadSavedSessions)
  const [activeSessionId, setActiveSessionId] = useState(() => {
    const saved = loadSavedSessions()
    return saved[0]?.id || createSessionId()
  })
  const [messages, setMessages] = useState(() => {
    const saved = loadSavedSessions()
    return saved[0]?.messages || []
  })
  const [selectedMsgId, setSelectedMsgId] = useState(() => {
    const saved = loadSavedSessions()
    const msgs = saved[0]?.messages || []
    const lastBot = [...msgs].reverse().find((m) => m.role === 'bot')
    return lastBot?.id || null
  })

  const [question, setQuestion] = useState('')
  const [liveTrace, setLiveTrace] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [rightTab, setRightTab] = useState('trend')
  const [copiedId, setCopiedId] = useState(null)
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false)

  const [apiToken, setApiToken] = useState(getSavedToken)
  const [tokenInput, setTokenInput] = useState(getSavedToken)
  const [authRequired, setAuthRequired] = useState(false)
  const [health, setHealth] = useState({
    ok: false,
    authNeeded: false,
    latencyMs: null,
    materialCount: 0,
    label: '检测中',
  })
  const [costData, setCostData] = useState(null)

  const abortRef = useRef(null)
  const chatEndRef = useRef(null)

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === activeSessionId) || null,
    [sessions, activeSessionId]
  )

  const selectedTurn = useMemo(() => {
    const botMsgs = messages.filter((m) => m.role === 'bot')
    if (botMsgs.length === 0) return null
    return botMsgs.find((m) => m.id === selectedMsgId) || botMsgs[botMsgs.length - 1]
  }, [messages, selectedMsgId])

  const fetchCost = useCallback(async (tokenToUse) => {
    try {
      const r = await fetch('/api/cost', { headers: authHeaders(tokenToUse) })
      if (!r.ok) return null
      const data = await r.json()
      setCostData(data)
      return data
    } catch {
      return null
    }
  }, [])

  const checkHealth = useCallback(
    async (tokenToUse) => {
      const started = performance.now()
      try {
        const r = await fetch('/api/materials', {
          headers: authHeaders(tokenToUse),
        })
        const latencyMs = Math.max(1, Math.round(performance.now() - started))
        if (r.status === 401) {
          setAuthRequired(true)
          setHealth({
            ok: false,
            authNeeded: true,
            latencyMs: null,
            materialCount: 0,
            label: '需口令',
          })
          return false
        }
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        const data = await r.json()
        const count = Array.isArray(data?.materials) ? data.materials.length : 0
        setAuthRequired(false)
        setHealth({
          ok: true,
          authNeeded: false,
          latencyMs,
          materialCount: count,
          label: '已就绪',
        })
        fetchCost(tokenToUse)
        return true
      } catch {
        setHealth({
          ok: false,
          authNeeded: false,
          latencyMs: null,
          materialCount: 0,
          label: '未连接',
        })
        return false
      }
    },
    [fetchCost]
  )

  useEffect(() => {
    checkHealth(apiToken)
  }, [checkHealth, apiToken])

  useEffect(() => {
    if (chatEndRef.current) {
      chatEndRef.current.scrollIntoView({ behavior: 'smooth', block: 'end' })
    }
  }, [messages.length, liveTrace.length, loading])

  const upsertSession = useCallback((sessId, updatedMessages, fallbackTitle) => {
    setSessions((prev) => {
      const existing = prev.find((s) => s.id === sessId)
      const firstUser = updatedMessages.find((m) => m.role === 'user')
      const title =
        existing?.title ||
        deriveSessionTitle(firstUser?.text || fallbackTitle)
      const nextItem = {
        id: sessId,
        title,
        updatedAt: Date.now(),
        messages: updatedMessages,
      }
      const nextList = [nextItem, ...prev.filter((s) => s.id !== sessId)].slice(0, 20)
      persistSessions(nextList)
      return nextList
    })
  }, [])

  const handleSaveToken = async (e) => {
    e.preventDefault()
    const clean = tokenInput.trim()
    saveToken(clean)
    setApiToken(clean)
    setError('')
    const ok = await checkHealth(clean)
    if (!ok) {
      setError('访问口令校验未通过，请确认后重试。')
    }
  }

  const handleNewSession = () => {
    if (abortRef.current) abortRef.current.abort()
    setLoading(false)
    setLiveTrace([])
    setError('')
    setQuestion('')
    setActiveSessionId(createSessionId())
    setMessages([])
    setSelectedMsgId(null)
    setRightTab('trend')
  }

  const handleSelectSession = (id) => {
    if (abortRef.current) abortRef.current.abort()
    const found = sessions.find((s) => s.id === id)
    if (!found) return
    setLoading(false)
    setLiveTrace([])
    setError('')
    setActiveSessionId(found.id)
    setMessages(found.messages || [])
    const lastBot = [...(found.messages || [])].reverse().find((m) => m.role === 'bot')
    setSelectedMsgId(lastBot?.id || null)
  }

  const handleDeleteSession = (id) => {
    setSessions((prev) => {
      const next = prev.filter((s) => s.id !== id)
      persistSessions(next)
      if (id === activeSessionId) {
        if (next.length > 0) {
          setActiveSessionId(next[0].id)
          setMessages(next[0].messages || [])
          const lastBot = [...(next[0].messages || [])].reverse().find((m) => m.role === 'bot')
          setSelectedMsgId(lastBot?.id || null)
        } else {
          setActiveSessionId(createSessionId())
          setMessages([])
          setSelectedMsgId(null)
        }
      }
      return next
    })
  }

  const handleCopy = async (msg) => {
    try {
      await navigator.clipboard.writeText(msg.text || '')
      setCopiedId(msg.id)
      setTimeout(() => {
        setCopiedId((cur) => (cur === msg.id ? null : cur))
      }, 1800)
    } catch {
      // ignore clipboard errors
    }
  }

  const handleAbort = () => {
    if (abortRef.current) {
      abortRef.current.abort()
      abortRef.current = null
    }
    setLoading(false)
  }

  const handleSend = async (rawText) => {
    const text = String(rawText || '').trim()
    if (!text || loading) return

    if (abortRef.current) {
      abortRef.current.abort()
    }
    const controller = new AbortController()
    abortRef.current = controller

    const currentSessId = activeSessionId
    const userMsg = { id: createMsgId(), role: 'user', text }
    const nextWithUser = [...messages, userMsg]
    setMessages(nextWithUser)
    upsertSession(currentSessId, nextWithUser, text)

    setQuestion('')
    setLiveTrace([])
    setError('')
    setLoading(true)

    const turnStarted = performance.now()
    const beforeCost = costData

    try {
      const endpoint = useSseTransport ? '/api/agent/sse' : '/api/agent/stream'
      const resp = await fetch(endpoint, {
        method: 'POST',
        headers: authHeaders(apiToken, { 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          question: text,
          session_id: currentSessId,
        }),
        signal: controller.signal,
      })

      if (!resp.ok) {
        let msg = `请求失败（HTTP ${resp.status}）`
        if (resp.status === 401) {
          setAuthRequired(true)
          setHealth((h) => ({ ...h, ok: false, authNeeded: true, label: '需口令' }))
          msg = '访问口令无效或已过期，请在上方输入正确口令后重试。'
        }
        throw new Error(msg)
      }

      if (!resp.body) {
        throw new Error('浏览器不支持流式响应读取')
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder('utf-8')
      let buffer = ''
      let finalAnswer = null
      const collectedTrace = []
      const callStartByTool = new Map()

      const processEvent = (ev) => {
        const now = performance.now()
        if (ev.type === 'answer') {
          finalAnswer = ev
          return
        }
        const enriched = { ...ev, _ts: now }
        if (ev.type === 'tool_call' && ev.tool) {
          callStartByTool.set(ev.tool, now)
        } else if (ev.type === 'tool_result' && ev.tool) {
          const started = callStartByTool.get(ev.tool)
          if (typeof started === 'number') {
            enriched._durationMs = Math.max(1, Math.round(now - started))
            callStartByTool.delete(ev.tool)
          }
        }
        collectedTrace.push(enriched)
        setLiveTrace([...collectedTrace])
      }

      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          const trimmed = line.trim()
          if (!trimmed || trimmed.startsWith('event:') || trimmed.startsWith(':')) continue
          const jsonText = trimmed.startsWith('data:') ? trimmed.slice(5).trim() : trimmed
          if (!jsonText) continue
          processEvent(JSON.parse(jsonText))
        }
      }

      if (buffer.trim()) {
        const trimmed = buffer.trim()
        const jsonText = trimmed.startsWith('data:') ? trimmed.slice(5).trim() : trimmed
        if (jsonText && !jsonText.startsWith('event:') && !jsonText.startsWith(':')) {
          processEvent(JSON.parse(jsonText))
        }
      }

      if (!finalAnswer) {
        throw new Error('流式响应意外中断，未收到完整回复，请稍后重试。')
      }

      // 仅非追问澄清回复才按需补拉真实历史与预测曲线，避免追问场景偷拉预测图
      let linkedForecast = null
      let linkedProfile = null
      const structured = finalAnswer.structured
      const matName =
        structured?.forecast?.material ||
        structured?.price?.material ||
        structured?.profile?.material ||
        null

      const queryCallEv = [...collectedTrace]
        .reverse()
        .find((ev) => ev.type === 'tool_call' && ev.tool === 'query_price')
      const queryDays = Math.max(
        5,
        Math.min(365, Number(queryCallEv?.args?.days || 30) || 30)
      )

      const extraTasks = []
      if (!finalAnswer.needs_clarification && matName && !structured?.forecast) {
        extraTasks.push(
          fetch('/api/price/predict', {
            method: 'POST',
            headers: authHeaders(apiToken, { 'Content-Type': 'application/json' }),
            body: JSON.stringify({ material: matName, days: queryDays }),
            signal: controller.signal,
          })
            .then((r) => (r.ok ? r.json() : null))
            .then((pData) => {
              if (Array.isArray(pData?.history) && pData.history.length >= 2) {
                linkedForecast = pData
              }
            })
            .catch(() => {})
        )
      }
      if (matName && !structured?.profile?.sources) {
        extraTasks.push(
          fetch(`/api/materials/${encodeURIComponent(matName)}`, {
            headers: authHeaders(apiToken),
            signal: controller.signal,
          })
            .then((r) => (r.ok ? r.json() : null))
            .then((prof) => {
              if (prof && prof.material) linkedProfile = prof
            })
            .catch(() => {})
        )
      }

      const elapsedMs = Math.max(1, Math.round(performance.now() - turnStarted))
      let turnUsage = null
      if (finalAnswer.turn_usage && typeof finalAnswer.turn_usage === 'object') {
        const tu = finalAnswer.turn_usage
        turnUsage = {
          promptTokens: Number(tu.tokens_in || 0),
          completionTokens: Number(tu.tokens_out || 0),
          totalTokens: Number(tu.total_tokens || Number(tu.tokens_in || 0) + Number(tu.tokens_out || 0)),
          costCny: Number(tu.cost_cny || 0),
          calls: Number(tu.calls || 0),
          priced: Boolean(tu.priced),
          elapsedMs,
        }
        await Promise.all(extraTasks)
        fetchCost(apiToken)
      } else {
        const afterCostPromise = fetchCost(apiToken)
        await Promise.all([...extraTasks, afterCostPromise])
        const afterCost = await afterCostPromise
        turnUsage = computeTurnUsage(beforeCost, afterCost, elapsedMs)
      }

      const botMsg = {
        id: createMsgId(),
        role: 'bot',
        question: text,
        text: finalAnswer.answer || '',
        trace: collectedTrace,
        result: finalAnswer,
        linkedForecast,
        linkedProfile,
        turnUsage,
      }

      const finalMsgs = [...nextWithUser, botMsg]
      setMessages(finalMsgs)
      setSelectedMsgId(botMsg.id)
      upsertSession(currentSessId, finalMsgs, text)

      if (structured?.price || structured?.forecast || structured?.profile || linkedForecast) {
        setRightTab('trend')
      } else if ((finalAnswer.sources || []).length > 0) {
        setRightTab('sources')
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        setError(
          err.message?.includes('Failed to fetch')
            ? '无法连接到后端服务，请确认 ChemPrice 后端已启动后再试。'
            : err.message || '请求执行失败，请稍后重试。'
        )
      }
    } finally {
      setLoading(false)
      setLiveTrace([])
      abortRef.current = null
    }
  }

  return (
    <div className="workbench">
      <Sidebar
        sessions={sessions}
        activeSessionId={activeSessionId}
        onNewSession={handleNewSession}
        onSelectSession={handleSelectSession}
        onDeleteSession={handleDeleteSession}
        health={health}
        costData={costData}
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        debugMode={isDebugMode}
      />

      {/* CENTER MAIN CHAT COLUMN */}
      <main className="center-pane">
        <header className="center-topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="mobile-menu-btn"
              onClick={() => setMobileSidebarOpen(true)}
              aria-label="展开历史侧栏"
            >
              ☰
            </button>
            <h1 className="session-title" title={activeSession?.title || '新建行情与合规分析'}>
              {activeSession?.title || '化工原料行情与合规分析'}
            </h1>
            <span className="mode-pill">
              <span className="mode-dot" />
              {isDebugMode ? 'ReAct 调试模式' : '智能行情分析'}
            </span>
          </div>

          <div className="topbar-right">
            <span className={`ready-pill ${health.ok ? 'ok' : health.authNeeded ? 'warn' : 'err'}`}>
              {health.label}
            </span>
            <button
              type="button"
              className="theme-toggle-btn"
              onClick={toggleTheme}
              title={isDark ? '切换至浅色模式' : '切换至暗黑模式'}
              aria-label={isDark ? '切换至浅色模式' : '切换至暗黑模式'}
            >
              <span aria-hidden="true">{isDark ? '☀️' : '🌙'}</span>
            </button>
          </div>
        </header>

        {authRequired && (
          <form className="auth-banner" onSubmit={handleSaveToken}>
            <span>当前后端已开启接口访问保护，请输入访问口令：</span>
            <div className="auth-banner-inputs">
              <input
                type="password"
                className="auth-input"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                placeholder="输入 API_TOKEN"
              />
              <button type="submit" className="btn-primary-xs">
                验证
              </button>
            </div>
          </form>
        )}

        <div className="chat-scroll">
          {messages.length === 0 && !loading ? (
            <div className="welcome-stage">
              <div className="welcome-badge">
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M9 3h6" />
                  <path d="M10 3v6.5L4.8 18.2A2 2 0 0 0 6.5 21h11a2 2 0 0 0 1.7-2.8L14 9.5V3" />
                  <path d="M8.5 14h7" />
                </svg>
              </div>
              <h2 className="welcome-heading">ChemPrice 智能问价与行情分析</h2>
              <p className="welcome-desc">
                基于 ReAct 工具调用与本地知识库检索，提供
                {health.materialCount > 0 ? ` ${health.materialCount} 种` : '主流'}
                化工原料实时参考价、回归预测与危化品采购合规问答。
              </p>

              <div className="starter-grid">
                {QUICK_STARTERS.map((item) => (
                  <button
                    key={item.prompt}
                    type="button"
                    className="starter-card"
                    onClick={() => handleSend(item.prompt)}
                  >
                    <div className="starter-title">{item.title}</div>
                    <div className="starter-desc">{item.desc}</div>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="message-stream">
              {messages.map((m, idx) => {
                if (m.role === 'user') {
                  return (
                    <div key={m.id || idx} className="msg-row user">
                      <div className="user-bubble">{m.text}</div>
                    </div>
                  )
                }

                const isSelected = selectedTurn?.id === m.id
                const isLatestBot = idx === messages.length - 1
                const options = m.result?.options || []
                const missing = m.result?.missing || []

                return (
                  <div
                    key={m.id || idx}
                    className={`msg-row bot ${isSelected ? 'is-selected' : ''}`}
                    onClick={() => setSelectedMsgId(m.id)}
                  >
                    {isDebugMode && (
                      <ProcessTrace
                        events={m.trace || []}
                        review={m.result?.review || null}
                        turnUsage={m.turnUsage || null}
                        loading={false}
                        defaultExpanded={isLatestBot}
                        debugMode={isDebugMode}
                      />
                    )}

                    <div className="bot-answer-wrap">
                      <div className="bot-avatar" aria-hidden="true">
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M9 3h6" />
                          <path d="M10 3v6.5L4.8 18.2A2 2 0 0 0 6.5 21h11a2 2 0 0 0 1.7-2.8L14 9.5V3" />
                          <path d="M8.5 14h7" />
                        </svg>
                      </div>

                      <div className="bot-card">
                        <RichMarkdown
                          text={m.text}
                          onCiteClick={() => {
                            setSelectedMsgId(m.id)
                            setRightTab('sources')
                          }}
                        />

                        {options.length > 0 && (
                          <div className="clarify-box">
                            <span className="clarify-hint">
                              {missing.includes('material')
                                ? '点击快速选择原料：'
                                : '请点击确认具体规格/纯度：'}
                            </span>
                            <div className="clarify-chips">
                              {options.map((opt) => (
                                <button
                                  key={opt}
                                  type="button"
                                  className="clarify-chip"
                                  disabled={loading}
                                  onClick={(e) => {
                                    e.stopPropagation()
                                    handleSend(opt)
                                  }}
                                >
                                  {opt}
                                </button>
                              ))}
                            </div>
                          </div>
                        )}

                        <div className="bot-actions">
                          {m.question && (
                            <button
                              type="button"
                              className="action-btn"
                              disabled={loading}
                              onClick={(e) => {
                                e.stopPropagation()
                                handleSend(m.question)
                              }}
                              title="重新执行该问题"
                            >
                              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                                <polyline points="23 4 23 10 17 10" />
                                <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
                              </svg>
                              <span>重新生成</span>
                            </button>
                          )}

                          <button
                            type="button"
                            className="action-btn"
                            onClick={(e) => {
                              e.stopPropagation()
                              downloadMarkdownReport(m)
                            }}
                            title="导出为 Markdown 分析报告"
                          >
                            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                              <polyline points="7 10 12 15 17 10" />
                              <line x1="12" y1="15" x2="12" y2="3" />
                            </svg>
                            <span>导出报告</span>
                          </button>

                          <button
                            type="button"
                            className="action-btn"
                            onClick={(e) => {
                              e.stopPropagation()
                              handleCopy(m)
                            }}
                            title="复制正文内容"
                          >
                            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                              <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                              <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
                            </svg>
                            <span>{copiedId === m.id ? '已复制' : '复制'}</span>
                          </button>

                          {m.turnUsage && (
                            <span
                              className="usage-micro-pill"
                              title={`本次输入 ${m.turnUsage.promptTokens} / 输出 ${m.turnUsage.completionTokens} Token，耗时 ${m.turnUsage.elapsedMs}ms`}
                            >
                              {formatUsageInline(m.turnUsage)}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                )
              })}

              {loading && (
                <div className="msg-row bot">
                  {isDebugMode ? (
                    <ProcessTrace
                      events={liveTrace}
                      review={null}
                      loading={true}
                      defaultExpanded={true}
                      debugMode={isDebugMode}
                    />
                  ) : (
                    <div className="bot-answer-wrap">
                      <div className="bot-avatar" aria-hidden="true">
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M9 3h6" />
                          <path d="M10 3v6.5L4.8 18.2A2 2 0 0 0 6.5 21h11a2 2 0 0 0 1.7-2.8L14 9.5V3" />
                          <path d="M8.5 14h7" />
                        </svg>
                      </div>
                      <div className="bot-card typing-card">
                        <span className="pulse-dot" />
                        <span>正在查询实时行情与合规资料，请稍候…</span>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {error && (
                <div className="inline-error-card">
                  <strong>请求遇到问题</strong>
                  <p>{error}</p>
                </div>
              )}

              <div ref={chatEndRef} />
            </div>
          )}
        </div>

        <ChatInput
          value={question}
          onChange={setQuestion}
          onSend={handleSend}
          onAbort={handleAbort}
          loading={loading}
        />
      </main>

      {/* RIGHT INTERACTIVE OUTCOME PANEL */}
      <ResultView
        result={selectedTurn?.result || null}
        linkedForecast={selectedTurn?.linkedForecast || null}
        linkedProfile={selectedTurn?.linkedProfile || null}
        loading={loading}
        error={error}
        activeTab={rightTab}
        onTabChange={setRightTab}
        costData={costData}
        onRefreshCost={() => fetchCost(apiToken)}
        materialCount={health.materialCount}
      />
    </div>
  )
}
