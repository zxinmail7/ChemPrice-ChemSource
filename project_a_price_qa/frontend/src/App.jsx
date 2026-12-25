import React, { useEffect, useRef, useState } from 'react'
import ChatInput from './components/ChatInput.jsx'
import ProcessTrace from './components/ProcessTrace.jsx'
import ResultView from './components/ResultView.jsx'

function createSessionId() {
  return `sess_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`
}

function formatBubbleText(text) {
  return String(text || '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/^\s*>\s?/gm, '')
    .replace(/^\s*#{1,3}\s+/gm, '')
    .trim()
}

const TOKEN_STORAGE_KEY = 'chemprocure_api_token'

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

function authHeaders(token, extra = {}) {
  return token ? { ...extra, 'X-API-Token': token } : { ...extra }
}

export default function App() {
  const isDebugMode =
    typeof window !== 'undefined' &&
    new URLSearchParams(window.location.search).get('debug') === '1'
  const useSseTransport =
    typeof window !== 'undefined' &&
    new URLSearchParams(window.location.search).get('transport') === 'sse'

  const [question, setQuestion] = useState('')
  const [sessionId, setSessionId] = useState(createSessionId)
  const [messages, setMessages] = useState([])
  const [traceEvents, setTraceEvents] = useState([])
  const [currentResult, setCurrentResult] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [apiToken, setApiToken] = useState(getSavedToken)
  const [tokenInput, setTokenInput] = useState(getSavedToken)
  const [authRequired, setAuthRequired] = useState(false)
  const [health, setHealth] = useState({ ok: false, label: '检测服务连接…' })
  const abortRef = useRef(null)

  const checkHealth = async (tokenToUse) => {
    try {
      const r = await fetch('/api/materials', {
        headers: authHeaders(tokenToUse),
      })
      if (r.status === 401) {
        setAuthRequired(true)
        setHealth({ ok: false, label: '需要访问口令验证' })
        return false
      }
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      const data = await r.json()
      const count = Array.isArray(data?.materials) ? data.materials.length : 0
      setAuthRequired(false)
      setHealth({
        ok: true,
        label: `服务已就绪 · 覆盖 ${count} 种化工原料`,
      })
      return true
    } catch {
      setHealth({ ok: false, label: '服务暂未连接' })
      return false
    }
  }

  useEffect(() => {
    checkHealth(apiToken)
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

  const handleSend = async (rawText) => {
    const text = String(rawText || '').trim()
    if (!text || loading) return

    if (abortRef.current) {
      abortRef.current.abort()
    }
    const controller = new AbortController()
    abortRef.current = controller

    setMessages((prev) => [...prev, { role: 'user', text }])
    setQuestion('')
    setTraceEvents([])
    setCurrentResult(null)
    setError('')
    setLoading(true)

    try {
      const endpoint = useSseTransport ? '/api/agent/sse' : '/api/agent/stream'
      const resp = await fetch(endpoint, {
        method: 'POST',
        headers: authHeaders(apiToken, { 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          question: text,
          session_id: sessionId,
        }),
        signal: controller.signal,
      })

      if (!resp.ok) {
        let msg = `请求失败（HTTP ${resp.status}）`
        if (resp.status === 401) {
          setAuthRequired(true)
          setHealth({ ok: false, label: '需要访问口令验证' })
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
          const ev = JSON.parse(jsonText)
          if (ev.type === 'answer') {
            finalAnswer = ev
            setCurrentResult(ev)
          } else {
            collectedTrace.push(ev)
            setTraceEvents([...collectedTrace])
          }
        }
      }

      if (buffer.trim()) {
        const ev = JSON.parse(buffer.trim())
        if (ev.type === 'answer') {
          finalAnswer = ev
          setCurrentResult(ev)
        } else {
          collectedTrace.push(ev)
          setTraceEvents([...collectedTrace])
        }
      }

      if (finalAnswer) {
        setMessages((prev) => [
          ...prev,
          {
            role: 'bot',
            text: finalAnswer.answer || '',
            trace: collectedTrace,
            result: finalAnswer,
          },
        ])
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        setError(
          err.message?.includes('Failed to fetch')
            ? '无法连接到后端服务（http://127.0.0.1:8010），请确认后端已启动后再试。'
            : err.message || '请求执行失败，请稍后重试。'
        )
      }
    } finally {
      setLoading(false)
    }
  }

  const handleClear = () => {
    if (abortRef.current) abortRef.current.abort()
    setMessages([])
    setTraceEvents([])
    setCurrentResult(null)
    setError('')
    setSessionId(createSessionId())
  }

  const handleSelectTurn = (m) => {
    if (m.role !== 'bot') return
    setTraceEvents(m.trace || [])
    setCurrentResult(m.result || null)
    setError('')
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 2L20.5 7v10L12 22 3.5 17V7L12 2z" />
              <polyline points="8 14 11 11 13.5 13 16.5 9.5" />
            </svg>
          </div>
          <div>
            <h1>ChemPrice</h1>
            <p>化工原料智能问价与行情分析</p>
          </div>
        </div>
        <div className="topbar-right">
          {isDebugMode && <span className="badge badge-live">调试模式</span>}
          <div className={`status-pill ${health.ok ? 'ok' : 'warn'}`}>
            <span className="status-dot" />
            <span>{health.label}</span>
          </div>
        </div>
      </header>

      {authRequired && (
        <form className="auth-bar" onSubmit={handleSaveToken}>
          <span className="auth-label">当前服务已启用访问保护，请输入访问口令：</span>
          <input
            type="password"
            className="auth-input"
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder="输入访问口令"
          />
          <button type="submit" className="btn-primary-sm">验证</button>
        </form>
      )}

      <main className="workspace">
        <section className="panel chat-panel">
          <div className="panel-hd">
            <h3>对话窗口</h3>
            <span className="badge">{messages.length} 条消息</span>
          </div>

          <div className="chat-history">
            {messages.length === 0 ? (
              <div className="welcome-box">
                <p className="welcome-title">欢迎使用 ChemPrice</p>
                <p className="welcome-sub">
                  支持 54 种化工原料实时参考报价、趋势预测、多原料采购预算测算及招采合规制度问答。
                </p>
              </div>
            ) : (
              messages.map((m, idx) => (
                <div
                  key={idx}
                  className={`chat-bubble ${m.role}`}
                  onClick={() => handleSelectTurn(m)}
                  title={
                    m.role === 'bot'
                      ? isDebugMode
                        ? '点击查看该轮执行过程与详细结果'
                        : '点击查看该轮详细结果'
                      : undefined
                  }
                >
                  <div className="bubble-role">{m.role === 'user' ? '我' : '智能助手'}</div>
                  <div className="bubble-text">{m.role === 'bot' ? formatBubbleText(m.text) : m.text}</div>
                </div>
              ))
            )}
          </div>

          <ChatInput
            value={question}
            onChange={setQuestion}
            onSend={handleSend}
            onClear={handleClear}
            loading={loading}
            hasMessages={messages.length > 0}
          />
        </section>

        <section className="right-col">
          {isDebugMode && <ProcessTrace events={traceEvents} loading={loading} />}
          <ResultView
            result={currentResult}
            loading={loading}
            error={error}
            debugMode={isDebugMode}
            onPickOption={(opt) => handleSend(opt)}
          />
        </section>
      </main>
    </div>
  )
}
