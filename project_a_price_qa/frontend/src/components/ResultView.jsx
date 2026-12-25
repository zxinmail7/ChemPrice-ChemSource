import React, { useState } from 'react'

function renderInline(text) {
  const parts = String(text || '').split(/(\*\*[^*]+\*\*|`[^`]+`)/g)
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={i}>{part.slice(2, -2)}</strong>
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return <code key={i}>{part.slice(1, -1)}</code>
    }
    return <React.Fragment key={i}>{part}</React.Fragment>
  })
}

function RichMarkdown({ text }) {
  if (!text) return null
  const lines = String(text).replace(/\r\n/g, '\n').split('\n')
  const blocks = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) {
      i += 1
      continue
    }

    // Markdown table
    if (line.trim().startsWith('|') && i + 1 < lines.length && /^\s*\|?[\s:-]+\|/.test(lines[i + 1])) {
      const parseRow = (row) =>
        row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim())
      const headers = parseRow(line)
      i += 2
      const rows = []
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        rows.push(parseRow(lines[i]))
        i += 1
      }
      blocks.push(
        <div className="table-wrap" key={`tbl-${i}`}>
          <table className="data-table">
            <thead>
              <tr>{headers.map((h, idx) => <th key={idx}>{renderInline(h)}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r, rIdx) => (
                <tr key={rIdx}>
                  {headers.map((_, cIdx) => <td key={cIdx}>{renderInline(r[cIdx] || '')}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )
      continue
    }

    // Headings
    const headingMatch = line.match(/^(#{1,3})\s+(.+)/)
    if (headingMatch) {
      const level = headingMatch[1].length
      const Tag = level === 1 ? 'h2' : level === 2 ? 'h3' : 'h4'
      blocks.push(<Tag key={`h-${i}`} className="md-heading">{renderInline(headingMatch[2])}</Tag>)
      i += 1
      continue
    }

    // Blockquote
    if (line.trim().startsWith('>')) {
      const quoteLines = []
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''))
        i += 1
      }
      blocks.push(
        <blockquote key={`q-${i}`} className="md-quote">
          {quoteLines.map((ql, idx) => <p key={idx}>{renderInline(ql)}</p>)}
        </blockquote>
      )
      continue
    }

    // Bullet / numbered list
    if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
      const items = []
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*([-*]|\d+\.)\s+/, ''))
        i += 1
      }
      blocks.push(
        <ul key={`ul-${i}`} className="md-list">
          {items.map((it, idx) => <li key={idx}>{renderInline(it)}</li>)}
        </ul>
      )
      continue
    }

    // Paragraph (preserve long-text readability)
    const paraLines = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith('|') &&
      !lines[i].trim().startsWith('>') &&
      !/^(#{1,3})\s+/.test(lines[i]) &&
      !/^\s*([-*]|\d+\.)\s+/.test(lines[i])
    ) {
      paraLines.push(lines[i])
      i += 1
    }
    blocks.push(
      <p key={`p-${i}`} className="md-para">
        {paraLines.map((pl, idx) => (
          <React.Fragment key={idx}>
            {idx > 0 && <br />}
            {renderInline(pl)}
          </React.Fragment>
        ))}
      </p>
    )
  }

  return <div className="rich-text">{blocks}</div>
}

function TrendSparkline({ history }) {
  if (!history?.length) return null
  const prices = history.map((h) => Number(h.price))
  const min = Math.min(...prices)
  const max = Math.max(...prices)
  const span = max - min || 1
  const width = 460
  const height = 110
  const pad = 12

  const points = prices.map((p, idx) => {
    const x = pad + (idx / Math.max(prices.length - 1, 1)) * (width - pad * 2)
    const y = height - pad - ((p - min) / span) * (height - pad * 2)
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')

  return (
    <div className="spark-box">
      <div className="spark-meta">
        <span>区间走势（{history[0].date} ~ {history[history.length - 1].date}）</span>
        <span>最低 {min} / 最高 {max}</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="spark-svg" preserveAspectRatio="none">
        <polyline fill="none" stroke="#2563eb" strokeWidth="2.5" points={points} />
      </svg>
    </div>
  )
}

function StructuredCard({ structured }) {
  const [showHistory, setShowHistory] = useState(false)
  if (!structured) return null

  const { kind, profile, price, forecast } = structured

  if (kind === 'price' && price) {
    return (
      <div className="struct-card">
        <div className="struct-grid">
          <div className="metric">
            <span className="metric-label">原料 / 规格</span>
            <span className="metric-val">{price.material} · {price.spec}</span>
          </div>
          <div className="metric">
            <span className="metric-label">最新报价（{price.date}）</span>
            <span className="metric-val metric-accent">{price.price} {price.unit}</span>
          </div>
          <div className="metric">
            <span className="metric-label">市场</span>
            <span className="metric-val">{price.region}</span>
          </div>
          <div className="metric">
            <span className="metric-label">区间趋势 / 涨跌</span>
            <span className={`metric-val ${price.change_pct >= 0 ? 'up' : 'down'}`}>
              {price.trend}（{price.change_pct > 0 ? '+' : ''}{price.change_pct}%）
            </span>
          </div>
        </div>
      </div>
    )
  }

  if (kind === 'forecast' && forecast) {
    const history = forecast.history || []
    return (
      <div className="struct-card">
        <div className="struct-grid">
          <div className="metric">
            <span className="metric-label">原料 / 规格</span>
            <span className="metric-val">
              {forecast.material} · {(profile?.specs || []).join(' / ') || '标准'}
            </span>
          </div>
          <div className="metric">
            <span className="metric-label">最新价 / 区间均价</span>
            <span className="metric-val">{forecast.latest} / {forecast.avg} 元/吨</span>
          </div>
          <div className="metric">
            <span className="metric-label">下期预测价</span>
            <span className="metric-val metric-accent">{forecast.predict_next} 元/吨</span>
          </div>
          <div className="metric">
            <span className="metric-label">趋势 / 涨跌幅</span>
            <span className={`metric-val ${forecast.change_pct >= 0 ? 'up' : 'down'}`}>
              {forecast.trend}（{forecast.change_pct > 0 ? '+' : ''}{forecast.change_pct}%）
            </span>
          </div>
        </div>

        <TrendSparkline history={history} />

        {history.length > 0 && (
          <div className="history-section">
            <button
              type="button"
              className="btn-link"
              onClick={() => setShowHistory((v) => !v)}
            >
              {showHistory ? '收起历史价格明细表' : `展开近 ${history.length} 日价格明细表`}
            </button>
            {showHistory && (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>日期</th>
                      <th>价格（元/吨）</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.slice().reverse().map((row) => (
                      <tr key={row.date}>
                        <td>{row.date}</td>
                        <td>{row.price}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>
    )
  }

  if (kind === 'profile' && profile) {
    return (
      <div className="struct-card">
        <div className="struct-grid">
          <div className="metric">
            <span className="metric-label">原料</span>
            <span className="metric-val">{profile.material}</span>
          </div>
          <div className="metric">
            <span className="metric-label">库内可选规格</span>
            <span className="metric-val">{(profile.specs || []).join('、') || '暂无'}</span>
          </div>
          <div className="metric">
            <span className="metric-label">最新参考价</span>
            <span className="metric-val metric-accent">{profile.latest_price} {profile.unit}</span>
          </div>
          <div className="metric">
            <span className="metric-label">市场 / 日期</span>
            <span className="metric-val">{(profile.regions || []).join('、')} · {profile.latest_date}</span>
          </div>
        </div>
      </div>
    )
  }

  return null
}

export default function ResultView({ result, loading, error, debugMode = false, onPickOption }) {
  if (error) {
    return (
      <div className="panel result-panel">
        <div className="panel-hd">
          <h3>查询结果</h3>
          <span className="badge badge-err">连接异常</span>
        </div>
        <div className="error-banner">{error}</div>
      </div>
    )
  }

  if (loading && !result) {
    return (
      <div className="panel result-panel">
        <div className="panel-hd">
          <h3>查询结果</h3>
          <span className="badge badge-live">查询中…</span>
        </div>
        <p className="loading-hint">正在为您查询最新行情与采购资料，请稍候…</p>
      </div>
    )
  }

  if (!result) {
    return (
      <div className="panel result-panel">
        <div className="panel-hd">
          <h3>查询结果</h3>
          <span className="badge">等待提问</span>
        </div>
        <p className="empty-hint">
          输入问题后，这里将为您展示报价卡片、趋势图、对比表格或采购合规说明。
        </p>
      </div>
    )
  }

  const sources = result.sources || []
  const options = result.options || []
  const missing = result.missing || []

  return (
    <div className="panel result-panel">
      <div className="panel-hd">
        <h3>查询结果</h3>
        <div className="hd-tags">
          {result.needs_clarification && <span className="badge badge-warn">需要追问确认</span>}
          {debugMode && (
            <span className="badge">
              {result.mode === 'llm' ? '模型生成' : result.mode === 'data' ? '行情直查' : '规则兜底'}
            </span>
          )}
        </div>
      </div>

      <StructuredCard structured={result.structured} />

      <div className="answer-card">
        <RichMarkdown text={result.answer} />
      </div>

      {options.length > 0 && (
        <div className="clarify-row">
          <span className="clarify-label">
            {missing.includes('material') ? '选择原料快速查询：' : '点击规格/纯度继续确认：'}
          </span>
          {options.map((opt) => (
            <button
              key={opt}
              type="button"
              className="option-chip"
              disabled={loading}
              onClick={() => onPickOption(opt)}
            >
              {opt}
            </button>
          ))}
        </div>
      )}

      {sources.length > 0 && (
        <details className="sources-box">
          <summary>查看参考依据（{sources.length} 条）</summary>
          <ul>
            {sources.map((s, idx) => (
              <li key={idx}>
                <strong>[{s.type}] {s.title}</strong>
                {debugMode && typeof s.score === 'number' && <span className="score-tag">匹配度 {s.score}</span>}
                <p>{s.text}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
