import React from 'react'

function resolvePeerAppUrl() {
  const configured = (import.meta.env.VITE_PEER_APP_URL || '').trim()
  if (configured) return configured
  if (typeof window === 'undefined') return 'http://127.0.0.1:8020/app/'
  const { protocol, hostname, port } = window.location
  const portMap = {
    '8010': '8020',
    '8081': '8082',
    '18110': '18120',
  }
  const peerPort = portMap[String(port || '')] || '8020'
  return `${protocol}//${hostname}:${peerPort}/app/`
}

const PEER_APP_URL = resolvePeerAppUrl()

export default function Sidebar({
  sessions,
  activeSessionId,
  onNewSession,
  onSelectSession,
  onDeleteSession,
  health,
  costData,
  mobileOpen,
  onCloseMobile,
  debugMode,
}) {
  const totalReq = costData?.total?.requests ?? 0
  const totalTokens =
    (costData?.total?.tokens_in ?? 0) + (costData?.total?.tokens_out ?? 0)
  const costCny = costData?.total?.cost_cny ?? 0
  const isPriced = Boolean(costData?.priced)

  return (
    <>
      {mobileOpen && (
        <div
          className="sidebar-backdrop"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}

      <aside className={`sidebar ${mobileOpen ? 'is-open' : ''}`}>
        <div className="sidebar-top">
          <div className="brand-row">
            <div className="brand-left">
              <div className="brand-logo" aria-hidden="true">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M9 3h6" />
                  <path d="M10 3v6.5L4.8 18.2A2 2 0 0 0 6.5 21h11a2 2 0 0 0 1.7-2.8L14 9.5V3" />
                  <path d="M8.5 14h7" />
                </svg>
              </div>
              <span className="brand-name">ChemPrice</span>
              <span className="version-pill">v2.0</span>
            </div>
            <button
              type="button"
              className="sidebar-close-btn"
              onClick={onCloseMobile}
              aria-label="关闭侧边栏"
            >
              ✕
            </button>
          </div>

          <a
            href={PEER_APP_URL}
            className="peer-switch-btn"
            title="跳转到项目 B：ChemSource 供应商寻源与标书工作台"
          >
            <span className="peer-switch-left">
              <span className="peer-switch-icon" aria-hidden="true">⇄</span>
              <span>切换至 ChemSource</span>
            </span>
            <span className="peer-switch-arrow" aria-hidden="true">→</span>
          </a>

          <button
            type="button"
            className="new-chat-btn"
            onClick={() => {
              onNewSession()
              onCloseMobile()
            }}
          >
            <span aria-hidden="true">＋</span>
            <span>新建分析</span>
          </button>
        </div>

        <div className="sidebar-history">
          <div className="history-section-label">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="10" />
              <polyline points="12 6 12 12 16 14" />
            </svg>
            <span>最近分析记录</span>
          </div>

          {sessions.length === 0 ? (
            <div className="history-empty">暂无历史记录，发起首次分析后自动保存</div>
          ) : (
            <ul className="history-list">
              {sessions.map((s) => {
                const isActive = s.id === activeSessionId
                return (
                  <li key={s.id} className={`history-item ${isActive ? 'active' : ''}`}>
                    <button
                      type="button"
                      className="history-item-btn"
                      onClick={() => {
                        onSelectSession(s.id)
                        onCloseMobile()
                      }}
                      title={s.title}
                    >
                      <span className="history-item-title">{s.title}</span>
                    </button>
                    <button
                      type="button"
                      className="history-del-btn"
                      onClick={(e) => {
                        e.stopPropagation()
                        onDeleteSession(s.id)
                      }}
                      title="删除该条本地记录"
                      aria-label="删除记录"
                    >
                      ×
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>

        <div className="sidebar-footer">
          <div className="sidebar-status-card">
            <div className="status-line">
              <span className={`dot ${health.ok ? 'ok' : health.authNeeded ? 'warn' : 'err'}`} />
              <span className="status-line-text">
                {health.ok
                  ? `API 状态正常${health.latencyMs !== null ? ` (${health.latencyMs}ms)` : ''}`
                  : health.authNeeded
                    ? '需要访问口令验证'
                    : '后端暂未连接'}
              </span>
            </div>

            <div className="status-subline">
              {costData ? (
                isPriced && costCny > 0 ? (
                  <>
                    累计费用：<strong>¥{costCny.toFixed(4)}</strong>
                  </>
                ) : totalTokens > 0 ? (
                  <>
                    请求 {totalReq} 次 · <strong>{totalTokens.toLocaleString('zh-CN')} tok</strong>
                  </>
                ) : (
                  <>
                    请求 {totalReq} 次 · 离线规则模式
                  </>
                )
              ) : (
                <>等待连接成本统计…</>
              )}
            </div>
          </div>

          <div className="user-footer-row">
            <div className="user-identity">
              <span className="user-avatar" aria-hidden="true">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
                  <circle cx="12" cy="7" r="4" />
                </svg>
              </span>
              <span className="user-role-text">化学采购部 · 采购员</span>
            </div>
            {debugMode && <span className="mini-debug-tag">DEBUG</span>}
          </div>
        </div>
      </aside>
    </>
  )
}
