import React from 'react';
import ExecutionTrace from './ExecutionTrace';

export default function DebugDrawer({
  open,
  onClose,
  enableReflection,
  onToggleReflection,
  running,
  sysStatus,
  phase,
  mode,
  plan,
  steps,
  reflection,
  warnings,
  errorMsg,
  turnUsage,
  costData,
  onRefreshCost,
}) {
  if (!open) return null;

  const tot = costData?.total || {};
  const cumPrompt = Number(tot.prompt_tokens ?? 0);
  const cumCompletion = Number(tot.completion_tokens ?? 0);
  const cumTotal = Number(tot.total_tokens ?? cumPrompt + cumCompletion);
  const cumCost = Number(tot.cost_cny ?? 0);

  return (
    <div className="debug-drawer">
      <div className="debug-drawer-hd">
        <div className="debug-drawer-title-group">
          <span className="mini-debug-tag">DEBUG</span>
          <strong>开发者调试抽屉（仅 ?debug=1 可见）</strong>
          {sysStatus?.reachable && (
            <span className="debug-meta-pill">
              {sysStatus.llm?.configured
                ? `LLM: ${sysStatus.llm.model}`
                : '规则引擎离线模式'}
            </span>
          )}
        </div>

        <div className="debug-drawer-controls">
          <label className="debug-switch">
            <input
              type="checkbox"
              checked={enableReflection}
              onChange={(e) => onToggleReflection(e.target.checked)}
              disabled={running}
            />
            <span>启用 Reflection 自检修正</span>
          </label>
          <button type="button" className="btn-subtle-sm" onClick={onRefreshCost}>
            刷新计量
          </button>
          <button type="button" className="btn-subtle-sm" onClick={onClose}>
            收起 ✕
          </button>
        </div>
      </div>

      <div className="debug-drawer-body">
        {/* 单次 & 累计 Token 与费用精准追踪 */}
        <div className="debug-usage-panel">
          <div className="debug-usage-col">
            <div className="debug-usage-title">当前提问单次计量（前端前后差值）</div>
            {turnUsage ? (
              <div className="debug-usage-kv">
                <span>输入：<strong>{turnUsage.promptTokens.toLocaleString('zh-CN')}</strong> tok</span>
                <span>输出：<strong>{turnUsage.completionTokens.toLocaleString('zh-CN')}</strong> tok</span>
                <span>合计：<strong>{turnUsage.totalTokens.toLocaleString('zh-CN')}</strong> tok</span>
                <span>调用：<strong>{turnUsage.calls}</strong> 次</span>
                <span>耗时：<strong>{turnUsage.elapsedMs}</strong> ms</span>
                <span>
                  预估费用：
                  <strong>
                    {turnUsage.priced ? `¥${turnUsage.costCny.toFixed(6)}` : '¥0.0000（未配单价）'}
                  </strong>
                </span>
              </div>
            ) : (
              <div className="debug-usage-empty">发起一次提问后显示该条问题的 Token 与费用差值</div>
            )}
          </div>

          <div className="debug-usage-col">
            <div className="debug-usage-title">
              进程累计计量（<code>GET /api/cost</code>）
            </div>
            {costData ? (
              <div className="debug-usage-kv">
                <span>总请求：<strong>{tot.requests ?? 0}</strong>（模型 {tot.requests_with_model ?? 0} / 规则 {tot.offline_rule_requests ?? 0}）</span>
                <span>累计 Token：<strong>{cumTotal.toLocaleString('zh-CN')}</strong>（入 {cumPrompt} / 出 {cumCompletion}）</span>
                <span>累计费用：<strong>¥{cumCost.toFixed(6)}</strong></span>
                <span>计费基准：<strong>{costData.basis}</strong>（{costData.priced ? '已配单价' : '未配单价'}）</span>
              </div>
            ) : (
              <div className="debug-usage-empty">暂未拉取到累计成本数据</div>
            )}
          </div>
        </div>

        <ExecutionTrace
          phase={phase}
          mode={mode}
          plan={plan}
          steps={steps}
          reflection={reflection}
          warnings={warnings}
          errorMsg={errorMsg}
        />
      </div>
    </div>
  );
}
