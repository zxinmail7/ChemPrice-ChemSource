import React, { useRef } from 'react'

export default function ChatInput({ value, onChange, onSend, onAbort, loading }) {
  const textareaRef = useRef(null)

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (!loading && value.trim()) {
        onSend(value)
      }
    }
  }

  return (
    <div className="composer-wrap">
      <div className="composer-bar">
        <textarea
          ref={textareaRef}
          rows={1}
          className="composer-input"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="向 ChemPrice 提问原料价格、趋势预测或合规要求…"
          disabled={loading}
        />
        <div className="composer-right">
          {loading ? (
            <button
              type="button"
              className="send-btn is-stop"
              onClick={onAbort}
              title="停止当前生成"
              aria-label="停止生成"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
                <rect x="6" y="6" width="12" height="12" rx="2" />
              </svg>
            </button>
          ) : (
            <button
              type="button"
              className="send-btn"
              onClick={() => onSend(value)}
              disabled={!value.trim()}
              title="发送（Enter）"
              aria-label="发送提问"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M22 2L11 13" />
                <path d="M22 2L15 22L11 13L2 9L22 2Z" />
              </svg>
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
