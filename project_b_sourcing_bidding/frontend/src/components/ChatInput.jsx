import React from 'react';

const PRESETS = [
  {
    label: '寻源 + 起草标书',
    query: '帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书',
    params: {},
  },
  {
    label: '多条件寻源',
    query: '帮我筛选有安全生产许可证、信用AA级以上的液碱供应商',
    params: {},
  },
  {
    label: '定向起草标书',
    query: '为江苏恒力石化有限公司起草一份200吨99.5%甲苯公开招标书，15天内截止',
    params: {},
  },
  {
    label: '行情与历史参考',
    query: '查询甲醇近期行情走势和历史采购均价',
    params: {},
  },
  {
    label: '智能评标示例',
    query: '帮我对以下三家甲醇投标报价进行综合评标并给出推荐建议',
    params: {
      material: '甲醇',
      bids: [
        { supplier: '华东化建供销公司', price: 2480, qualification: '危险化学品经营许可证', credit: 'AAA' },
        { supplier: '鲁西化工贸易有限公司', price: 2620, qualification: '危险化学品经营许可证', credit: 'AA' },
        { supplier: '江南精细化工有限公司', price: 3350, qualification: '', credit: 'A' },
      ],
    },
  },
];

export default function ChatInput({
  query,
  onQueryChange,
  enableReflection,
  onToggleReflection,
  running,
  debugMode = false,
  activePresetBids,
  onClearPresetBids,
  onSubmit,
  onCancel,
}) {
  const handleKeyDown = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault();
      if (!running && query.trim()) {
        onSubmit(query, activePresetBids || {});
      }
    }
  };

  const handlePresetClick = (preset) => {
    onQueryChange(preset.query, preset.params);
    if (!running) {
      onSubmit(preset.query, preset.params);
    }
  };

  return (
    <section className="card chat-card">
      <div className="card-header">
        <div>
          <h2>采购需求对话</h2>
          <p className="sub-text">输入采购需求，快速筛选合规供应商、起草招标文件或进行综合评标</p>
        </div>
        {debugMode && (
          <label className="switch-label">
            <input
              type="checkbox"
              checked={enableReflection}
              onChange={(e) => onToggleReflection(e.target.checked)}
              disabled={running}
            />
            <span>启用 Reflection 自检修正</span>
          </label>
        )}
      </div>

      <div className="preset-row">
        <span className="preset-title">快捷场景：</span>
        {PRESETS.map((p) => (
          <button
            key={p.label}
            type="button"
            className="preset-btn"
            disabled={running}
            onClick={() => handlePresetClick(p)}
          >
            {p.label}
          </button>
        ))}
      </div>

      {activePresetBids?.bids?.length > 0 && (
        <div className="attached-bar">
          <span>已附带 {activePresetBids.bids.length} 条结构化投标报价（用于智能评标）</span>
          <button type="button" className="link-btn" onClick={onClearPresetBids} disabled={running}>
            清除报价
          </button>
        </div>
      )}

      <textarea
        className="chat-textarea"
        rows={3}
        value={query}
        onChange={(e) => onQueryChange(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="例如：帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书（Ctrl+Enter 发送）"
        disabled={running}
      />

      <div className="chat-actions">
        <span className="hint-text">快捷键：Ctrl + Enter 发送</span>
        <div className="btn-group">
          {running ? (
            <button type="button" className="btn btn-secondary" onClick={onCancel}>
              取消生成
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              disabled={!query.trim()}
              onClick={() => onSubmit(query, activePresetBids || {})}
            >
              提交需求
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
