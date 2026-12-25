import React from 'react';

export default function ChatInput({
  query,
  onQueryChange,
  running,
  activePresetBids,
  onClearPresetBids,
  onSubmit,
  onCancel,
}) {
  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (!running && query.trim()) {
        onSubmit(query, activePresetBids || {});
      }
    }
  };

  return (
    <div className="composer-wrap">
      {activePresetBids?.bids?.length > 0 && (
        <div className="attached-chip-row">
          <div className="attached-chip">
            <span>已附带 {activePresetBids.bids.length} 家投标报价（用于智能评标）</span>
            <button
              type="button"
              className="attached-clear-btn"
              onClick={onClearPresetBids}
              disabled={running}
              title="清除附带报价"
            >
              ×
            </button>
          </div>
        </div>
      )}

      <div className="composer-bar">
        <textarea
          className="composer-input"
          rows={1}
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="向 ChemSource 提问供应商寻源、标书起草或综合评标要求…"
          disabled={running}
        />

        <div className="composer-right">
          {running ? (
            <button
              type="button"
              className="send-btn is-stop"
              onClick={onCancel}
              title="停止当前任务"
              aria-label="停止任务"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
                <rect x="6" y="6" width="12" height="12" rx="2" />
              </svg>
            </button>
          ) : (
            <button
              type="button"
              className="send-btn"
              disabled={!query.trim()}
              onClick={() => onSubmit(query, activePresetBids || {})}
              title="发送（Enter）"
              aria-label="发送需求"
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
  );
}
