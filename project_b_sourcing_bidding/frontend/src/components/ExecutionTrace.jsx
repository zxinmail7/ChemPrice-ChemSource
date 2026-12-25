import React from 'react';

const STATUS_LABEL = {
  pending: '待执行',
  running: '执行中...',
  done: '已完成',
  degraded: '已降级',
  skipped: '已跳过',
  error: '异常',
};

const PARAM_LABELS = {
  material: '原料',
  quantity: '数量',
  unit: '单位',
  province: '地区',
  qualification: '资质',
  min_credit: '最低信用',
  method: '采购方式',
  deadline: '截止天数',
  spec: '规格',
  budget: '预算',
};

export default function ExecutionTrace({
  phase,
  mode,
  plan,
  steps,
  reflection,
  warnings,
  errorMsg,
}) {
  if (phase === 'idle' && !plan && !errorMsg) {
    return (
      <section className="card trace-card empty-box">
        <h2>Agent 执行过程</h2>
        <p className="sub-text">
          点击上方快捷场景或输入需求后，这里会实时展示：
          <strong>① 规划步骤与标书大纲</strong> → <strong>② 逐个调用工具</strong> → <strong>③ 自检与自动修正</strong>。
        </p>
      </section>
    );
  }

  const ext = plan?.extracted_params || {};
  const paramTags = Object.entries(PARAM_LABELS)
    .filter(([key]) => ext[key] !== undefined && ext[key] !== null && ext[key] !== '')
    .map(([key, label]) => ({ key, label, val: ext[key] }));

  return (
    <section className="card trace-card">
      <div className="card-header">
        <div>
          <h2>Agent 执行过程</h2>
          <p className="sub-text">
            {phase === 'running' ? '正在执行 Plan-and-Solve 流水线...' : '本次执行轨迹与自检记录'}
          </p>
        </div>
        {mode && (
          <span className={`badge ${mode === 'llm' ? 'badge-blue' : 'badge-gray'}`}>
            {mode === 'llm' ? '大模型双轨模式' : '离线规则模式'}
          </span>
        )}
      </div>

      {errorMsg && (
        <div className="alert alert-error">
          <strong>执行中断：</strong>
          {errorMsg}
        </div>
      )}

      {warnings?.length > 0 && (
        <div className="alert alert-warn">
          <div className="alert-title">运行与降级提示</div>
          <ul>
            {warnings.map((w, idx) => (
              <li key={idx}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      {plan && (
        <div className="trace-section">
          <div className="section-title">
            <span className="step-num">1</span>
            <span>Plan · 任务规划与大纲</span>
          </div>
          <div className="plan-goal">{plan.goal}</div>

          {paramTags.length > 0 && (
            <div className="tag-list">
              {paramTags.map((t) => (
                <span key={t.key} className="param-tag">
                  {t.label}：{String(t.val)}
                </span>
              ))}
            </div>
          )}

          {plan.outline?.length > 0 && (
            <div className="outline-box">
              <div className="outline-title">规划标书大纲：</div>
              <div className="outline-chips">
                {plan.outline.map((sec, idx) => (
                  <span key={idx} className="outline-chip">
                    {sec}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {steps?.length > 0 && (
        <div className="trace-section">
          <div className="section-title">
            <span className="step-num">2</span>
            <span>Solve · 分步工具调用</span>
          </div>
          <div className="timeline">
            {steps.map((s) => (
              <div key={s.step_id} className={`timeline-item status-${s.status}`}>
                <div className="timeline-dot" />
                <div className="timeline-body">
                  <div className="timeline-top">
                    <span className="timeline-title">{s.title}</span>
                    <div className="timeline-meta">
                      <code className="tool-code">{s.tool}</code>
                      <span className={`badge status-badge-${s.status}`}>
                        {STATUS_LABEL[s.status] || s.status}
                      </span>
                      {typeof s.duration_ms === 'number' && (
                        <span className="duration-text">{s.duration_ms} ms</span>
                      )}
                    </div>
                  </div>
                  <div className="timeline-summary">{s.summary || s.purpose}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {reflection && (
        <div className="trace-section">
          <div className="section-title">
            <span className="step-num">3</span>
            <span>Reflection · 自检与自动修正</span>
            <span className={`badge ${reflection.passed ? 'badge-green' : 'badge-red'}`}>
              {reflection.passed ? '质检通过' : '存在阻断问题'}
            </span>
          </div>
          <p className="reflection-summary">{reflection.summary}</p>

          {reflection.checked_items?.length > 0 && (
            <div className="checked-list">
              {reflection.checked_items.map((item, idx) => (
                <span key={idx} className="checked-chip">
                  ✓ {item}
                </span>
              ))}
            </div>
          )}

          {reflection.issues?.length > 0 && (
            <div className="issue-list">
              {reflection.issues.map((issue, idx) => (
                <div key={`${issue.code}-${idx}`} className={`issue-item sev-${issue.severity}`}>
                  <div className="issue-top">
                    <span className="issue-code">{issue.code}</span>
                    <span className={`badge ${issue.auto_fixed ? 'badge-green' : 'badge-amber'}`}>
                      {issue.auto_fixed ? '已自动修正' : '待人工确认'}
                    </span>
                  </div>
                  <div className="issue-msg">{issue.message}</div>
                  {issue.fix_note && <div className="issue-fix">处理说明：{issue.fix_note}</div>}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
