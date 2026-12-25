import React, { useState } from 'react'
import PriceChart from './PriceChart.jsx'

function fmtNum(v, digits = 2) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '-'
  return Number(v).toLocaleString('zh-CN', { maximumFractionDigits: digits })
}

function formatScorePill(score) {
  if (typeof score !== 'number' || Number.isNaN(score)) return null
  if (score > 0 && score <= 1) {
    return `相关度 ${Math.round(score * 100)}%`
  }
  return `相关度 ${score.toFixed(2)}`
}

function formatUptime(sec) {
  const s = Math.max(0, Math.round(Number(sec || 0)))
  if (s < 60) return `${s} 秒`
  if (s < 3600) return `${Math.floor(s / 60)} 分 ${s % 60} 秒`
  return `${Math.floor(s / 3600)} 小时 ${Math.floor((s % 3600) / 60)} 分`
}

export default function ResultView({
  result,
  linkedForecast,
  linkedProfile,
  loading,
  error,
  activeTab,
  onTabChange,
  costData,
  onRefreshCost,
  materialCount,
}) {
  const [showHistoryTable, setShowHistoryTable] = useState(false)

  const sources = Array.isArray(result?.sources) ? result.sources : []
  const structured = result?.structured || null
  const forecast = structured?.forecast || linkedForecast || null
  const price = structured?.price || null
  const profile = structured?.profile || linkedProfile || null
  const review = result?.review || null

  const hasMarketData = Boolean(price || forecast || profile)

  const priceSources = profile?.sources || linkedProfile?.sources || []
  const liveSource = priceSources.find((s) => String(s).includes('实时') || String(s).includes('期货'))
  const displaySource = liveSource || priceSources[0] || ''
  const isLiveFeed = Boolean(liveSource)

  // Derive 3 real KPI cards strictly from actual backend fields
  const kpiCurrentPrice =
    price?.price ?? forecast?.latest ?? profile?.latest_price ?? null
  const kpiUnit = price?.unit || profile?.unit || '元/吨'
  const kpiDate = price?.date || profile?.latest_date || (forecast?.history?.slice(-1)?.[0]?.date ?? '')
  const kpiRegion = price?.region || (profile?.regions || []).join(' / ') || ''

  // 统一涨跌幅口径与天数标签：有 forecast 曲线时统一取 forecast 的同窗口口径，避免数字与天数错配
  const historyDays = Array.isArray(forecast?.history) ? forecast.history.length : 0
  const useForecastWindow = Boolean(forecast && historyDays > 0 && forecast.change_pct !== undefined && forecast.change_pct !== null)
  const kpiChangePct = useForecastWindow
    ? Number(forecast.change_pct)
    : price?.change_pct !== undefined && price?.change_pct !== null
      ? Number(price.change_pct)
      : null
  const kpiTrend = useForecastWindow ? (forecast?.trend || '') : (price?.trend || forecast?.trend || '')
  const kpiChangeLabel = useForecastWindow ? `近${historyDays}日涨跌` : '区间涨跌'

  const kpiPredict = forecast?.predict_next ?? null
  const kpiAvg = forecast?.avg ?? null

  return (
    <aside className="right-panel">
      <div className="right-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'trend'}
          className={`tab-btn ${activeTab === 'trend' ? 'active' : ''}`}
          onClick={() => onTabChange('trend')}
        >
          行情趋势
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'sources'}
          className={`tab-btn ${activeTab === 'sources' ? 'active' : ''}`}
          onClick={() => onTabChange('sources')}
        >
          知识引用
          {sources.length > 0 && <span className="tab-count">{sources.length}</span>}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'cost'}
          className={`tab-btn ${activeTab === 'cost' ? 'active' : ''}`}
          onClick={() => onTabChange('cost')}
        >
          成本追踪
        </button>
      </div>

      <div className="right-panel-body">
        {error && (
          <div className="panel-alert err">
            <strong>连接或请求异常</strong>
            <p>{error}</p>
          </div>
        )}

        {/* TAB 1: 行情趋势 */}
        {activeTab === 'trend' && (
          <div className="tab-content">
            {loading && !result ? (
              <div className="right-empty-state">
                <div className="spinner-ring" />
                <p className="empty-title">正在查询最新行情与预测模型…</p>
                <p className="empty-desc">后端正在执行价格库检索与线性回归预测，请稍候。</p>
              </div>
            ) : !result ? (
              <div className="right-empty-state">
                <div className="empty-icon-box" aria-hidden="true">
                  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
                  </svg>
                </div>
                <p className="empty-title">交互成果面板已就绪</p>
                <p className="empty-desc">
                  在左侧发起问价或趋势预测后，这里将实时呈现真实 KPI 指标卡片、历史与预测走势图及 RAG 合规引用。
                  {materialCount > 0 ? ` 当前价格库已加载 ${materialCount} 种化工原料。` : ''}
                </p>
              </div>
            ) : (
              <>
                {hasMarketData ? (
                  <>
                    {(displaySource || kpiDate) && (
                      <div className="data-source-bar">
                        <span className={`source-tag ${isLiveFeed ? 'live' : 'hist'}`}>
                          {isLiveFeed ? '实时期货行情' : '历史行情库'}
                        </span>
                        <span className="source-meta-text">
                          {displaySource ? `来源：${displaySource}` : '本地行情库'}
                          {kpiDate ? ` · 最新日期 ${kpiDate}` : ''}
                        </span>
                      </div>
                    )}

                    <div className="kpi-grid">
                      <div className="kpi-card">
                        <div className="kpi-label">
                          {price ? '最新报价' : '当前参考价'}
                        </div>
                        <div className="kpi-value-row">
                          <span className="kpi-value">
                            {kpiCurrentPrice !== null ? `¥${fmtNum(kpiCurrentPrice)}` : '—'}
                          </span>
                          {kpiCurrentPrice !== null && (
                            <span className="kpi-unit">/{kpiUnit.replace(/^元\//, '')}</span>
                          )}
                        </div>
                        <div className="kpi-sub">
                          {[kpiRegion, kpiDate].filter(Boolean).join(' · ') || (profile?.material || forecast?.material || '实时数据')}
                        </div>
                      </div>

                      <div className="kpi-card">
                        <div className="kpi-label">{kpiChangeLabel}</div>
                        <div className="kpi-value-row">
                          <span
                            className={`kpi-value ${
                              kpiChangePct !== null
                                ? kpiChangePct > 0
                                  ? 'is-up'
                                  : kpiChangePct < 0
                                    ? 'is-down'
                                    : ''
                                : ''
                            }`}
                          >
                            {kpiChangePct !== null
                              ? `${kpiChangePct > 0 ? '+' : ''}${kpiChangePct.toFixed(2)}%`
                              : '—'}
                          </span>
                        </div>
                        <div className="kpi-sub">
                          {kpiTrend ? `走势：${kpiTrend}` : '暂无区间波动数据'}
                        </div>
                      </div>

                      <div className="kpi-card">
                        <div className="kpi-label">
                          {kpiPredict !== null ? '下期预测价' : '库内规格'}
                        </div>
                        <div className="kpi-value-row">
                          {kpiPredict !== null ? (
                            <>
                              <span className="kpi-value is-accent">¥{fmtNum(kpiPredict)}</span>
                              <span className="kpi-unit">/吨</span>
                            </>
                          ) : (
                            <span className="kpi-value">
                              {profile?.specs?.length ? `${profile.specs.length} 种` : '—'}
                            </span>
                          )}
                        </div>
                        <div className="kpi-sub">
                          {kpiAvg !== null
                            ? `区间均价 ¥${fmtNum(kpiAvg)}`
                            : profile?.specs?.length
                              ? profile.specs.slice(0, 2).join(' / ')
                              : '数据源自价格库'}
                        </div>
                      </div>
                    </div>

                    {forecast && Array.isArray(forecast.history) && forecast.history.length >= 2 && (
                      <div className="section-card">
                        <div className="section-card-hd">
                          <div>
                            <h4 className="section-card-title">
                              {forecast.material || price?.material || ''} 价格走势与预测（元/吨）
                            </h4>
                            <span className="section-card-meta">
                              {forecast.history[0].date} ~ {forecast.history[forecast.history.length - 1].date}（共 {forecast.history.length} 条真实样本）
                            </span>
                          </div>
                          <button
                            type="button"
                            className="btn-subtle-sm"
                            onClick={() => setShowHistoryTable((v) => !v)}
                          >
                            {showHistoryTable ? '收起明细' : '价格明细'}
                          </button>
                        </div>

                        <PriceChart forecast={forecast} />

                        {showHistoryTable && (
                          <div className="history-table-wrap">
                            <table className="data-table compact">
                              <thead>
                                <tr>
                                  <th>报价日期</th>
                                  <th>参考价（元/吨）</th>
                                </tr>
                              </thead>
                              <tbody>
                                {forecast.history.slice().reverse().map((row) => (
                                  <tr key={row.date}>
                                    <td>{row.date}</td>
                                    <td>¥{fmtNum(row.price)}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </div>
                    )}
                  </>
                ) : (
                  <div className="info-banner">
                    当前回答属于知识问答或澄清引导，未关联特定原料价格曲线。可在右侧查看 RAG 引用依据。
                  </div>
                )}

                {/* RAG 引用卡片区块（与设计稿一致放在行情图下方） */}
                <div className="rag-section">
                  <div className="rag-section-hd">
                    <h4 className="section-card-title">知识库引用与合规依据（RAG）</h4>
                    {sources.length > 0 && (
                      <button
                        type="button"
                        className="btn-inline-link"
                        onClick={() => onTabChange('sources')}
                      >
                        查看全部 ({sources.length}) →
                      </button>
                    )}
                  </div>

                  {sources.length === 0 ? (
                    <div className="rag-empty-note">
                      本次回复未召回额外知识库片段（如纯价格库直查或追问澄清场景）。
                    </div>
                  ) : (
                    <div className="rag-card-list">
                      {sources.slice(0, 3).map((s, idx) => {
                        const scoreLabel = formatScorePill(s.score)
                        return (
                          <div key={idx} className="rag-card">
                            <div className="rag-card-top">
                              <span className="rag-doc-title">
                                <span className="rag-doc-icon" aria-hidden="true">📄</span>
                                [{idx + 1}] {s.title || s.type || '采购知识条目'}
                              </span>
                              {scoreLabel && <span className="rag-score-pill">{scoreLabel}</span>}
                            </div>
                            <p className="rag-doc-snippet">{s.text}</p>
                          </div>
                        )
                      })}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        )}

        {/* TAB 2: 知识引用 */}
        {activeTab === 'sources' && (
          <div className="tab-content">
            {review && (
              <div className="section-card review-card">
                <div className="section-card-hd">
                  <h4 className="section-card-title">内容核验摘要</h4>
                  <span
                    className={`status-pill-sm ${
                      review.grounded !== false && review.numeric_ok !== false ? 'ok' : 'warn'
                    }`}
                  >
                    {review.grounded !== false && review.numeric_ok !== false ? '✓ 校验通过' : '需复核'}
                  </span>
                </div>
                <div className="review-badges">
                  <span className={`mini-chip ${review.grounded !== false ? 'ok' : 'warn'}`}>
                    有据可依：{review.grounded !== false ? '是' : '存疑'}
                  </span>
                  <span className={`mini-chip ${review.complete !== false ? 'ok' : 'warn'}`}>
                    要素完整：{review.complete !== false ? '是' : '待补全'}
                  </span>
                  <span className={`mini-chip ${review.numeric_ok !== false ? 'ok' : 'warn'}`}>
                    数值一致：{review.numeric_ok !== false ? '是' : '待核对'}
                  </span>
                </div>
                {Array.isArray(review.notes) && review.notes.length > 0 && (
                  <ul className="review-notes">
                    {review.notes.map((n, i) => (
                      <li key={i}>{n}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {sources.length === 0 ? (
              <div className="right-empty-state">
                <p className="empty-title">暂无知识库引用</p>
                <p className="empty-desc">
                  当您提问危化品合规、采购审批制度或招采问答时，检索到的法规与文档依据会完整展示在这里。
                </p>
              </div>
            ) : (
              <div className="rag-card-list">
                {sources.map((s, idx) => {
                  const scoreLabel = formatScorePill(s.score)
                  return (
                    <div key={idx} className="rag-card full">
                      <div className="rag-card-top">
                        <span className="rag-doc-title">
                          <span className="cite-tag">[{idx + 1}]</span>
                          <span>{s.title || '知识库文档'}</span>
                        </span>
                        <div className="rag-top-pills">
                          {s.type && <span className="type-pill">{s.type}</span>}
                          {scoreLabel && <span className="rag-score-pill">{scoreLabel}</span>}
                        </div>
                      </div>
                      <p className="rag-doc-full">{s.text}</p>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        )}

        {/* TAB 3: 成本追踪 */}
        {activeTab === 'cost' && (
          <div className="tab-content">
            <div className="section-card">
              <div className="section-card-hd">
                <div>
                  <h4 className="section-card-title">实时成本与 Token 归因</h4>
                  <span className="section-card-meta">
                    实时统计自当前服务运行记录
                  </span>
                </div>
                <button type="button" className="btn-subtle-sm" onClick={onRefreshCost}>
                  刷新
                </button>
              </div>

              {!costData ? (
                <p className="rag-empty-note">暂未获取到成本统计数据，请确认后端已连接。</p>
              ) : (
                <>
                  <div className="kpi-grid">
                    <div className="kpi-card">
                      <div className="kpi-label">累计请求</div>
                      <div className="kpi-value-row">
                        <span className="kpi-value">{costData.total?.requests ?? 0}</span>
                        <span className="kpi-unit">次</span>
                      </div>
                      <div className="kpi-sub">
                        触发模型 {costData.total?.requests_with_model ?? 0} 次
                      </div>
                    </div>

                    <div className="kpi-card">
                      <div className="kpi-label">Token 消耗</div>
                      <div className="kpi-value-row">
                        <span className="kpi-value">
                          {fmtNum((costData.total?.tokens_in ?? 0) + (costData.total?.tokens_out ?? 0), 0)}
                        </span>
                      </div>
                      <div className="kpi-sub">
                        入 {costData.total?.tokens_in ?? 0} / 出 {costData.total?.tokens_out ?? 0}
                      </div>
                    </div>

                    <div className="kpi-card">
                      <div className="kpi-label">折算费用</div>
                      <div className="kpi-value-row">
                        <span className="kpi-value is-accent">
                          ¥{Number(costData.total?.cost_cny ?? 0).toFixed(4)}
                        </span>
                      </div>
                      <div className="kpi-sub">
                        {costData.priced ? `按 ${costData.basis} 计费` : '未配置单价 / 离线'}
                      </div>
                    </div>
                  </div>

                  <div className="cost-meta-list">
                    <div className="cost-meta-row">
                      <span>计费基准</span>
                      <strong>{costData.basis === 'gpu' ? '自托管 GPU 卡时' : '云端 Token 按量'}</strong>
                    </div>
                    <div className="cost-meta-row">
                      <span>服务运行时长</span>
                      <strong>{formatUptime(costData.uptime_s)}</strong>
                    </div>
                    <div className="cost-meta-row">
                      <span>模型成功 / 失败</span>
                      <strong>
                        {costData.total?.ok ?? 0} 成功 / {costData.total?.failed ?? 0} 失败
                      </strong>
                    </div>
                    <div className="cost-meta-row">
                      <span>口径说明</span>
                      <span className="muted-val">{costData.note}</span>
                    </div>
                  </div>

                  {costData.by_endpoint && Object.keys(costData.by_endpoint).length > 0 && (
                    <div className="history-table-wrap">
                      <table className="data-table compact">
                        <thead>
                          <tr>
                            <th>接口端点</th>
                            <th>请求数</th>
                            <th>Token</th>
                            <th>费用(¥)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {Object.entries(costData.by_endpoint).map(([ep, stat]) => (
                            <tr key={ep}>
                              <td><code>{ep}</code></td>
                              <td>{stat.requests}</td>
                              <td>{(stat.tokens_in || 0) + (stat.tokens_out || 0)}</td>
                              <td>{Number(stat.cost_cny || 0).toFixed(4)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </aside>
  )
}
