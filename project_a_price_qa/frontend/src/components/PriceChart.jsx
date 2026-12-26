import React, { useMemo, useState } from 'react'

function shortDate(d) {
  const s = String(d || '')
  if (s.length >= 10) return s.slice(5, 10)
  return s
}

function addDaysLabel(dateStr, offsetDays) {
  const dt = new Date(`${dateStr}T00:00:00`)
  if (Number.isNaN(dt.getTime())) return `+${offsetDays}日`
  dt.setDate(dt.getDate() + offsetDays)
  const mm = String(dt.getMonth() + 1).padStart(2, '0')
  const dd = String(dt.getDate()).padStart(2, '0')
  return `${mm}-${dd}`
}

function fmtPrice(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '-'
  return Number(v).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
}

export default function PriceChart({ forecast }) {
  const [hoverIdx, setHoverIdx] = useState(null)

  const chart = useMemo(() => {
    const rawHistory = Array.isArray(forecast?.history) ? forecast.history : []
    if (rawHistory.length < 2) return null

    const histPoints = rawHistory.map((h) => ({
      date: String(h.date || ''),
      label: shortDate(h.date),
      price: Number(h.price),
      isForecast: false,
    }))

    const lastHist = histPoints[histPoints.length - 1]
    const nextPrice = Number(forecast?.predict_next)
    const hasForecast = Number.isFinite(nextPrice)

    // Compute honest empirical std-dev of daily price deltas for volatility reference band
    const diffs = []
    for (let i = 1; i < histPoints.length; i += 1) {
      diffs.push(histPoints[i].price - histPoints[i - 1].price)
    }
    const meanDiff = diffs.length ? diffs.reduce((a, b) => a + b, 0) / diffs.length : 0
    const variance = diffs.length
      ? diffs.reduce((acc, d) => acc + (d - meanDiff) ** 2, 0) / diffs.length
      : 0
    const dailySigma = Math.sqrt(variance) || Math.max(Math.abs(lastHist.price) * 0.006, 5)

    // 如实渲染后端返回的单点下期预测（predict_next），不虚构多日插值点
    const forecastPoints = []
    if (hasForecast) {
      const bandHalf = dailySigma * 1.25
      forecastPoints.push({
        date: '下期预测',
        label: '下期预测',
        price: Number(nextPrice.toFixed(2)),
        upper: Number((nextPrice + bandHalf).toFixed(2)),
        lower: Number((nextPrice - bandHalf).toFixed(2)),
        isForecast: true,
      })
    }

    const allPoints = [...histPoints, ...forecastPoints]
    const allValues = [
      ...histPoints.map((p) => p.price),
      ...forecastPoints.flatMap((p) => [p.upper, p.lower, p.price]),
    ]
    const rawMin = Math.min(...allValues)
    const rawMax = Math.max(...allValues)
    const padVal = Math.max((rawMax - rawMin) * 0.16, 12)
    const minVal = rawMin - padVal
    const maxVal = rawMax + padVal
    const span = maxVal - minVal || 1

    const W = 540
    const H = 228
    const padL = 48
    const padR = 26
    const padT = 36
    const padB = 34
    const plotW = W - padL - padR
    const plotH = H - padT - padB

    const histW = hasForecast ? plotW * 0.84 : plotW
    const xOf = (idx) => {
      if (hasForecast && idx >= histPoints.length) {
        return padL + plotW
      }
      return padL + (idx / Math.max(histPoints.length - 1, 1)) * histW
    }
    const yOf = (val) =>
      padT + plotH - ((val - minVal) / span) * plotH

    const coords = allPoints.map((p, idx) => ({
      ...p,
      idx,
      x: xOf(idx),
      y: yOf(p.price),
      yUpper: p.upper !== undefined ? yOf(p.upper) : yOf(p.price),
      yLower: p.lower !== undefined ? yOf(p.lower) : yOf(p.price),
    }))

    const histCoords = coords.slice(0, histPoints.length)
    const fCoords = coords.slice(histPoints.length - 1) // starts at lastHist

    const histPath = histCoords
      .map((c, i) => `${i === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`)
      .join(' ')

    const areaPath = `${histPath} L ${histCoords[histCoords.length - 1].x.toFixed(1)} ${(padT + plotH).toFixed(1)} L ${histCoords[0].x.toFixed(1)} ${(padT + plotH).toFixed(1)} Z`

    const forecastPath =
      fCoords.length > 1
        ? fCoords
            .map((c, i) => `${i === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`)
            .join(' ')
        : ''

    let bandPath = ''
    if (fCoords.length > 1) {
      const upperSeg = fCoords
        .map((c, i) => `${i === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.yUpper.toFixed(1)}`)
        .join(' ')
      const lowerSeg = [...fCoords]
        .reverse()
        .map((c) => `L ${c.x.toFixed(1)} ${c.yLower.toFixed(1)}`)
        .join(' ')
      bandPath = `${upperSeg} ${lowerSeg} Z`
    }

    // 4 horizontal gridlines
    const yTicks = [0, 0.33, 0.66, 1].map((t) => {
      const val = minVal + span * t
      return { val: Math.round(val), y: yOf(val) }
    })

    // Pick ~5 evenly spaced X labels
    const xTickIndices = new Set([0, histPoints.length - 1, allPoints.length - 1])
    const step = Math.max(1, Math.floor(histPoints.length / 3))
    for (let idx = step; idx < histPoints.length - 1; idx += step) {
      xTickIndices.add(idx)
    }
    const xTicks = Array.from(xTickIndices)
      .sort((a, b) => a - b)
      .map((idx) => coords[idx])

    return {
      W,
      H,
      padL,
      padR,
      padT,
      padB,
      plotH,
      coords,
      histCoords,
      fCoords,
      lastHistCoord: histCoords[histCoords.length - 1],
      lastForecastCoord: fCoords.length > 1 ? fCoords[fCoords.length - 1] : null,
      histPath,
      areaPath,
      forecastPath,
      bandPath,
      yTicks,
      xTicks,
      hasForecast,
    }
  }, [forecast])

  if (!chart) return null

  const activePoint =
    hoverIdx !== null && chart.coords[hoverIdx] ? chart.coords[hoverIdx] : null

  return (
    <div className="chart-wrap">
      <svg
        viewBox={`0 0 ${chart.W} ${chart.H}`}
        className="price-chart-svg"
        role="img"
        aria-label={`${forecast.material || '原料'}价格走势与预测图`}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <defs>
          <linearGradient id="chempriceAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" style={{ stopColor: 'var(--chart-area-top)' }} />
            <stop offset="100%" style={{ stopColor: 'var(--chart-area-bottom)' }} />
          </linearGradient>
        </defs>

        {/* Horizontal gridlines + Y-axis labels */}
        {chart.yTicks.map((t, idx) => (
          <g key={idx}>
            <line
              x1={chart.padL}
              y1={t.y}
              x2={chart.W - chart.padR}
              y2={t.y}
              className="chart-grid-line"
            />
            <text x={chart.padL - 8} y={t.y + 4} textAnchor="end" className="chart-axis-text">
              {t.val}
            </text>
          </g>
        ))}

        {/* Vertical divider at latest historical point */}
        <line
          x1={chart.lastHistCoord.x}
          y1={chart.padT}
          x2={chart.lastHistCoord.x}
          y2={chart.padT + chart.plotH}
          className="chart-divider-line"
        />

        {/* Historical area fill */}
        <path d={chart.areaPath} fill="url(#chempriceAreaGrad)" />

        {/* Volatility band around forecast */}
        {chart.bandPath && <path d={chart.bandPath} className="chart-band-path" />}

        {/* Historical line */}
        <path d={chart.histPath} className="chart-hist-line" />

        {/* Forecast dashed line */}
        {chart.forecastPath && <path d={chart.forecastPath} className="chart-forecast-line" />}

        {/* Highlight dots for latest & forecast */}
        <circle
          cx={chart.lastHistCoord.x}
          cy={chart.lastHistCoord.y}
          r="4.2"
          className="chart-dot-latest"
        />
        {chart.lastForecastCoord && (
          <circle
            cx={chart.lastForecastCoord.x}
            cy={chart.lastForecastCoord.y}
            r="3.8"
            className="chart-dot-forecast"
          />
        )}

        {/* Floating callout for Latest */}
        <g
          transform={`translate(${Math.min(Math.max(chart.lastHistCoord.x - (chart.lastForecastCoord ? 28 : 0), chart.padL + 42), chart.W - 134)}, ${Math.max(chart.lastHistCoord.y - 36, 6)})`}
        >
          <rect x="-38" y="0" width="76" height="28" rx="6" className="chart-callout-box" />
          <text x="0" y="11" textAnchor="middle" className="chart-callout-label">
            最新
          </text>
          <text x="0" y="23" textAnchor="middle" className="chart-callout-val">
            ¥{fmtPrice(chart.lastHistCoord.price)}
          </text>
        </g>

        {/* Floating callout for Forecast */}
        {chart.lastForecastCoord && (
          <g
            transform={`translate(${Math.min(chart.lastForecastCoord.x, chart.W - 44)}, ${Math.max(chart.lastForecastCoord.y - 36, 6)})`}
          >
            <rect x="-38" y="0" width="76" height="28" rx="6" className="chart-callout-box forecast" />
            <text x="0" y="11" textAnchor="middle" className="chart-callout-label">
              预测
            </text>
            <text x="0" y="23" textAnchor="middle" className="chart-callout-val">
              ¥{fmtPrice(chart.lastForecastCoord.price)}
            </text>
          </g>
        )}

        {/* Hover vertical indicator & dot */}
        {activePoint && (
          <g>
            <line
              x1={activePoint.x}
              y1={chart.padT}
              x2={activePoint.x}
              y2={chart.padT + chart.plotH}
              className="chart-hover-line"
            />
            <circle cx={activePoint.x} cy={activePoint.y} r="5" className="chart-dot-hover" />
          </g>
        )}

        {/* X-axis labels */}
        {chart.xTicks.map((c, idx) => (
          <text
            key={idx}
            x={c.x}
            y={chart.H - 10}
            textAnchor="middle"
            className="chart-axis-text"
          >
            {c.label}
          </text>
        ))}

        {/* Invisible hover hit targets */}
        {chart.coords.map((c) => (
          <circle
            key={c.idx}
            cx={c.x}
            cy={c.y}
            r="14"
            fill="transparent"
            style={{ cursor: 'crosshair' }}
            onMouseEnter={() => setHoverIdx(c.idx)}
          />
        ))}
      </svg>

      <div className="chart-footer-bar">
        <div className="chart-legend">
          <span className="legend-item">
            <i className="legend-dot hist" />
            历史价格
          </span>
          {chart.hasForecast && (
            <>
              <span className="legend-item">
                <i className="legend-dash" />
                预测趋势
              </span>
              <span className="legend-item">
                <i className="legend-band" />
                波动参考区间 (±1σ)
              </span>
            </>
          )}
        </div>
        {activePoint && (
          <div className="chart-hover-readout">
            <span>{activePoint.isForecast ? '预测点' : activePoint.date}</span>
            <strong>¥{fmtPrice(activePoint.price)}/吨</strong>
          </div>
        )}
      </div>
    </div>
  )
}
