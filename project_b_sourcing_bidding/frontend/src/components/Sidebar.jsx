import React from 'react';

function resolvePeerAppUrl() {
  const configured = (import.meta.env.VITE_PEER_APP_URL || '').trim();
  if (configured) return configured;
  if (typeof window === 'undefined') return 'http://127.0.0.1:8010/app/';
  const { protocol, hostname, port } = window.location;
  const portMap = {
    '8020': '8010',
    '8082': '8081',
    '18120': '18110',
  };
  const peerPort = portMap[String(port || '')] || '8010';
  return `${protocol}//${hostname}:${peerPort}/app/`;
}

const PEER_APP_URL = resolvePeerAppUrl();

export default function Sidebar({
  sessions,
  activeSessionId,
  onNewSession,
  onSelectSession,
  onDeleteSession,
  sysStatus,
  latestMarket,
  runsCount,
  costData,
  mobileOpen,
  onCloseMobile,
  debugMode,
}) {
  const totalTokens = Number(
    costData?.total?.total_tokens ??
      ((costData?.total?.prompt_tokens ?? 0) + (costData?.total?.completion_tokens ?? 0))
  );
  const costCny = Number(costData?.total?.cost_cny ?? 0);
  const isPriced = Boolean(costData?.priced);
  // Determine real ChemPrice linkage indicator
  let linkDot = 'warn';
  let linkText = '联调状态检测中…';

  if (sysStatus) {
    if (!sysStatus.reachable) {
      linkDot = 'err';
      linkText = '后端暂未连接';
    } else if (sysStatus.unauthorized) {
      linkDot = 'warn';
      linkText = '需要访问口令验证';
    } else if (latestMarket?.degraded) {
      linkDot = 'warn';
      linkText = 'ChemPrice 已降级（本地兜底）';
    } else if (latestMarket?.available) {
      linkDot = 'ok';
      linkText = `ChemPrice 联调正常${sysStatus.latencyMs ? ` (${sysStatus.latencyMs}ms)` : ''}`;
    } else if (sysStatus.project_a_configured) {
      linkDot = 'ok';
      linkText = `ChemPrice 联调就绪${sysStatus.latencyMs ? ` (${sysStatus.latencyMs}ms)` : ''}`;
    } else {
      linkDot = 'warn';
      linkText = '未配置 ChemPrice（本地模式）';
    }
  }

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
                  <path d="M12 2L20.5 7v10L12 22 3.5 17V7L12 2z" />
                  <path d="M9 12l2 2 4-4" />
                </svg>
              </div>
              <span className="brand-name">ChemSource</span>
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
            title="跳转到项目 A：ChemPrice 化工行情与问价分析"
          >
            <span className="peer-switch-left">
              <span className="peer-switch-icon" aria-hidden="true">⇄</span>
              <span>切换至 ChemPrice</span>
            </span>
            <span className="peer-switch-arrow" aria-hidden="true">→</span>
          </a>

          <button
            type="button"
            className="new-chat-btn"
            onClick={() => {
              onNewSession();
              onCloseMobile();
            }}
          >
            <span aria-hidden="true">＋</span>
            <span>新建寻源任务</span>
          </button>
        </div>

        <div className="sidebar-history">
          <div className="history-section-label">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="10" />
              <polyline points="12 6 12 12 16 14" />
            </svg>
            <span>最近寻源记录</span>
          </div>

          {sessions.length === 0 ? (
            <div className="history-empty">暂无历史记录，发起首次寻源或起草后自动保存</div>
          ) : (
            <ul className="history-list">
              {sessions.map((s) => {
                const isActive = s.id === activeSessionId;
                return (
                  <li key={s.id} className={`history-item ${isActive ? 'active' : ''}`}>
                    <button
                      type="button"
                      className="history-item-btn"
                      onClick={() => {
                        onSelectSession(s.id);
                        onCloseMobile();
                      }}
                      title={s.title}
                    >
                      <span className="history-item-title">{s.title}</span>
                    </button>
                    <button
                      type="button"
                      className="history-del-btn"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeleteSession(s.id);
                      }}
                      title="删除该条本地记录"
                      aria-label="删除记录"
                    >
                      ×
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="sidebar-footer">
          <div className="sidebar-status-card">
            <div className="status-line">
              <span className={`dot ${linkDot}`} />
              <span className="status-line-text">{linkText}</span>
            </div>

            <div className="status-subline">
              <span className="check-icon" aria-hidden="true">✓</span>
              <span>
                断点续跑已开启
                {typeof runsCount === 'number' ? ` · ${runsCount} 条任务` : ''}
              </span>
            </div>

            {costData && (
              <div className="status-subline usage-line">
                <span>
                  {totalTokens > 0 ? (
                    <>
                      累计 <strong>{totalTokens.toLocaleString('zh-CN')} tok</strong>
                      {isPriced ? ` · ¥${costCny.toFixed(4)}` : ' · 未配单价'}
                    </>
                  ) : (
                    <>Token 0 · 离线规则模式</>
                  )}
                </span>
              </div>
            )}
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
  );
}
