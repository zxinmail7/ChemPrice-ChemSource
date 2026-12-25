import React from 'react'

const QUICK_PROMPTS = [
  { label: '甲醇现在什么价格？', hint: '先查规格再报价' },
  { label: '95%甲醇现在多少钱？', hint: '规格冲突追问' },
  { label: '帮我查一下最近价格', hint: '缺原料名追问' },
  { label: '预测甲醇近15天价格趋势', hint: '预测 + 价格表' },
  { label: '危险化学品经营需要什么资质？', hint: '法规知识问答' },
]

export default function ChatInput({ value, onChange, onSend, onClear, loading, hasMessages }) {
  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (!loading && value.trim()) {
        onSend(value)
      }
    }
  }

  return (
    <div className="composer-panel">
      <div className="quick-row">
        {QUICK_PROMPTS.map((item) => (
          <button
            key={item.label}
            type="button"
            className="quick-pill"
            disabled={loading}
            onClick={() => onSend(item.label)}
            title={item.hint}
          >
            <span>{item.label}</span>
            <small>{item.hint}</small>
          </button>
        ))}
      </div>

      <div className="composer-box">
        <textarea
          rows={2}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="输入原料问价、纯度规格、走势预测或采购法规问题（Enter 发送，Shift+Enter 换行）…"
          disabled={loading}
        />
        <div className="composer-actions">
          {hasMessages && (
            <button
              type="button"
              className="btn-ghost"
              onClick={onClear}
              disabled={loading}
            >
              清空会话
            </button>
          )}
          <button
            type="button"
            className="btn-primary"
            onClick={() => onSend(value)}
            disabled={loading || !value.trim()}
          >
            {loading ? '执行中…' : '发送'}
          </button>
        </div>
      </div>
    </div>
  )
}
