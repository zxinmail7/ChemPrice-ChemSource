import React, { useEffect, useState } from 'react';

const HAZMAT_MATERIALS = new Set([
  '甲醇', '乙醇', '硫酸', '盐酸', '硝酸', '液氨', '液碱', '烧碱',
  '双氧水', '甲醛', '丙酮', '甲苯', '二甲苯', '苯乙烯', '环氧丙烷',
  '丁二烯', '正丁醇', '异丙醇', '丙烯酸', '冰醋酸', '纯苯', '乙烯',
  '丙烯', '环氧树脂', '乙二醇', '丙二醇', '苯酚', '磷酸', '甲基丙烯酸甲酯',
]);

function isHazmatMaterial(mat) {
  const m = String(mat || '').trim();
  if (!m) return false;
  if (HAZMAT_MATERIALS.has(m)) return true;
  for (const h of HAZMAT_MATERIALS) {
    if (m.includes(h)) return true;
  }
  return false;
}

function renderInline(text) {
  const parts = String(text || '').split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return <code key={i}>{part.slice(1, -1)}</code>;
    }
    return <React.Fragment key={i}>{part}</React.Fragment>;
  });
}

function renderMarkdownBlocks(markdown) {
  const lines = String(markdown || '').replace(/\r\n/g, '\n').split('\n');
  const blocks = [];
  let listBuf = [];
  let listType = null;

  const flushList = () => {
    if (!listBuf.length) return;
    if (listType === 'ol') {
      blocks.push(
        <ol key={`ol-${blocks.length}`} className="doc-list">
          {listBuf.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ol>
      );
    } else {
      blocks.push(
        <ul key={`ul-${blocks.length}`} className="doc-list">
          {listBuf.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ul>
      );
    }
    listBuf = [];
    listType = null;
  };

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i].trim();
    if (!line) {
      flushList();
      continue;
    }

    // Markdown table
    if (
      line.startsWith('|') &&
      i + 1 < lines.length &&
      /^\s*\|?[\s:-]+\|/.test(lines[i + 1])
    ) {
      flushList();
      const parseRow = (row) =>
        row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
      const headers = parseRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        rows.push(parseRow(lines[i]));
        i += 1;
      }
      i -= 1;
      blocks.push(
        <div className="doc-table-wrap" key={`tbl-${blocks.length}`}>
          <table className="doc-table">
            <thead>
              <tr>
                {headers.map((h, hIdx) => (
                  <th key={hIdx}>{renderInline(h)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, rIdx) => (
                <tr key={rIdx}>
                  {headers.map((_, cIdx) => (
                    <td key={cIdx}>{renderInline(r[cIdx] || '')}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    if (line.startsWith('### ')) {
      flushList();
      blocks.push(<h4 key={`h4-${blocks.length}`} className="doc-h4">{renderInline(line.slice(4))}</h4>);
    } else if (line.startsWith('## ')) {
      flushList();
      blocks.push(<h3 key={`h3-${blocks.length}`} className="doc-h3">{renderInline(line.slice(3))}</h3>);
    } else if (line.startsWith('# ')) {
      flushList();
      blocks.push(<h2 key={`h2-${blocks.length}`} className="doc-h2">{renderInline(line.slice(2))}</h2>);
    } else if (line.startsWith('- ') || line.startsWith('* ')) {
      if (listType && listType !== 'ul') flushList();
      listType = 'ul';
      listBuf.push(line.slice(2));
    } else if (/^\d+\.\s+/.test(line)) {
      if (listType && listType !== 'ol') flushList();
      listType = 'ol';
      listBuf.push(line.replace(/^\d+\.\s+/, ''));
    } else {
      flushList();
      blocks.push(<p key={`p-${blocks.length}`} className="doc-p">{renderInline(line)}</p>);
    }
  }
  flushList();
  return blocks;
}

function qualBadgeInfo(qual, hazmatMode = false) {
  const q = String(qual || '').trim();
  if (!q) return { label: '待核验资质', tone: 'warn' };
  const hasSafetyCert =
    q.includes('危化') || q.includes('危险化学品') || q.includes('安全生产');
  if (hasSafetyCert) {
    return { label: '危化/安许齐备', tone: 'ok' };
  }
  if (hazmatMode) {
    return {
      label: q.toUpperCase().includes('ISO') ? '仅含ISO认证' : '缺危化/安许证',
      tone: 'warn',
    };
  }
  return { label: q.length > 10 ? `${q.slice(0, 10)}…` : q, tone: 'ok' };
}

function formatRunTime(ts) {
  if (!ts) return '—';
  const d = new Date(ts * 1000);
  if (Number.isNaN(d.getTime())) return '—';
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${mm}-${dd} ${hh}:${mi}`;
}

export default function ResultPanel({
  result,
  reflection,
  phase,
  activeTab,
  onTabChange,
  sysStatus,
  runs,
  onRefreshRuns,
  onResumeRun,
  costData,
  running,
}) {
  const [copied, setCopied] = useState(false);
  const [docConfirmed, setDocConfirmed] = useState(false);
  const docTextCurrent = result?.document || '';

  useEffect(() => {
    setDocConfirmed(false);
    setCopied(false);
  }, [docTextCurrent]);

  const suppliers = result?.suppliers;
  const evaluation = result?.evaluation;
  const market = result?.market;
  const hist = result?.tender_history;
  const docText = result?.document || '';
  const meta = result?.meta || {};

  const projectAMarket = market?.market;
  const profile = projectAMarket?.profile;
  const forecast = projectAMarket?.forecast;

  const unfixedIssues = (reflection?.issues || []).filter((i) => !i.auto_fixed).length;

  const handleCopyDoc = async () => {
    if (!docText) return;
    try {
      await navigator.clipboard.writeText(docText);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  const handleDownloadDoc = () => {
    if (!docText) return;
    const blob = new Blob([docText], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${meta?.material || '化工原料'}_招标文件初稿.md`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <aside className="right-panel">
      <div className="right-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'sourcing'}
          className={`tab-btn ${activeTab === 'sourcing' ? 'active' : ''}`}
          onClick={() => onTabChange('sourcing')}
        >
          供应商比选
          {Array.isArray(suppliers) && suppliers.length > 0 && (
            <span className="tab-count">{suppliers.length}</span>
          )}
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'tender'}
          className={`tab-btn ${activeTab === 'tender' ? 'active' : ''}`}
          onClick={() => onTabChange('tender')}
        >
          标书预览
          {docText && <span className="tab-dot" aria-hidden="true" />}
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'linkage'}
          className={`tab-btn ${activeTab === 'linkage' ? 'active' : ''}`}
          onClick={() => onTabChange('linkage')}
        >
          联调与断点
        </button>
      </div>

      <div className="right-panel-body">
        {/* TAB 1: 供应商比选 */}
        {activeTab === 'sourcing' && (
          <div className="tab-content">
            {phase === 'running' && !result ? (
              <div className="right-empty-state">
                <div className="spinner-ring" />
                <p className="empty-title">正在筛选合规供应商与比选…</p>
                <p className="empty-desc">系统正在核验供应商资质、信用评级并关联行情参考数据。</p>
              </div>
            ) : !result ? (
              <div className="right-empty-state">
                <div className="empty-icon-box" aria-hidden="true">
                  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
                    <circle cx="8.5" cy="7" r="4" />
                    <polyline points="17 11 19 13 23 9" />
                  </svg>
                </div>
                <p className="empty-title">采购成果面板已就绪</p>
                <p className="empty-desc">
                  在左侧发起供应商寻源、招标书起草或综合评标后，这里将实时呈现合规供应商排行、结构化标书预览与联调状态。
                </p>
              </div>
            ) : (
              <>
                {/* 评标综合排名（含真实分数横向进度条） */}
                {evaluation?.ranking && (
                  <div className="section-card">
                    <div className="section-card-hd">
                      <div>
                        <h4 className="section-card-title">智能评标综合排行</h4>
                        <span className="section-card-meta">
                          按报价分与商务信用综合测算（共 {evaluation.ranking.length} 家投标单位）
                        </span>
                      </div>
                    </div>

                    <div className="panel-notice warn">
                      <strong>人工复核提示：</strong>
                      系统评分仅基于报价与基础信用/资质测算，须经评标委员会人工复核后方可定标。
                    </div>

                    <div className="rank-list">
                      {evaluation.ranking.map((r, idx) => {
                        const scoreNum = Math.max(0, Math.min(100, Number(r.total) || 0));
                        return (
                          <div key={`${r.supplier}-${idx}`} className="rank-row">
                            <div className="rank-main">
                              <div className="rank-name-line">
                                <span className="rank-company">{r.supplier}</span>
                                <span className={`credit-pill credit-${r.credit}`}>{r.credit}</span>
                                {idx === 0 && <span className="recommend-pill">优先推荐</span>}
                              </div>
                              <div className="rank-meta-line">
                                <span>报价 ¥{Number(r.price).toLocaleString('zh-CN')}</span>
                                <span>· 价格分 {r.price_score}</span>
                                <span>· 商务分 {r.biz_score}</span>
                              </div>
                            </div>
                            <div className="rank-score-col">
                              <div className="score-bar-track">
                                <div
                                  className="score-bar-fill"
                                  style={{ width: `${scoreNum}%` }}
                                />
                              </div>
                              <span className="score-num">{r.total}分</span>
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    {evaluation.advice && (
                      <div className="advice-note">{evaluation.advice}</div>
                    )}
                  </div>
                )}

                {/* 供应商寻源比选表 */}
                {Array.isArray(suppliers) && (
                  <div className="section-card">
                    <div className="section-card-hd">
                      <div>
                        <h4 className="section-card-title">
                          {meta?.material ? `${meta.material} 供应商比选名单` : '合规供应商比选名单'}
                        </h4>
                        <span className="section-card-meta">
                          共匹配 {suppliers.length} 家供应商（联系方式已脱敏）
                        </span>
                      </div>
                    </div>

                    {meta?.sourcing_relaxed && meta?.relax_note && (
                      <div className="panel-notice info">{meta.relax_note}</div>
                    )}

                    {suppliers.length === 0 ? (
                      <p className="empty-inline">暂未匹配到符合条件的供应商，建议放宽地区或资质条件重试。</p>
                    ) : (
                      <div className="supplier-list">
                        {suppliers.map((s, idx) => {
                          const qb = qualBadgeInfo(s.qualification, isHazmatMaterial(meta?.material));
                          return (
                            <div key={`${s.company_name}-${idx}`} className="supplier-row">
                              <div className="supplier-row-top">
                                <div className="supplier-name-group">
                                  <span className="supplier-name">{s.company_name}</span>
                                  <span className={`qual-pill ${qb.tone}`} title={s.qualification}>
                                    {qb.label}
                                  </span>
                                </div>
                                <div className="supplier-right-tags">
                                  <span className={`credit-pill credit-${s.credit_rating}`}>
                                    {s.credit_rating}
                                  </span>
                                  {idx === 0 && suppliers.length > 1 && (
                                    <span className="recommend-pill">优先考察</span>
                                  )}
                                </div>
                              </div>

                              <div className="supplier-meta">
                                <span>{s.province} · {s.city}</span>
                                <span>主营：{s.main_products}</span>
                              </div>
                              <div className="supplier-qual-line">
                                <span>资质：{s.qualification || '未登记'}</span>
                                <span className="mono">{s.contact}</span>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}

                {/* 标书速览入口卡片（当同时生成标书时，呼应设计稿右侧下方预览） */}
                {docText && (
                  <div className="section-card tender-teaser-card">
                    <div className="section-card-hd">
                      <div>
                        <h4 className="section-card-title">智能招标文件预览</h4>
                        <div className="teaser-badges">
                          {reflection ? (
                            <span
                              className={`status-pill-sm ${
                                reflection.passed && unfixedIssues === 0 ? 'ok' : 'warn'
                              }`}
                            >
                              {reflection.passed && unfixedIssues === 0
                                ? '✓ 合规自检通过'
                                : `⚠ ${unfixedIssues} 项待确认`}
                            </span>
                          ) : (
                            <span className="status-pill-sm ok">已生成初稿</span>
                          )}
                        </div>
                      </div>
                      <button
                        type="button"
                        className="btn-subtle-sm"
                        onClick={() => onTabChange('tender')}
                      >
                        打开完整标书与导出 →
                      </button>
                    </div>
                    <div className="tender-teaser-excerpt">
                      {renderMarkdownBlocks(docText.split('\n').slice(0, 14).join('\n'))}
                    </div>
                  </div>
                )}

                {/* 仅行情/历史查询而无供应商名单时的展示 */}
                {!Array.isArray(suppliers) && !evaluation?.ranking && !docText && (market || hist) && (
                  <div className="section-card">
                    <div className="section-card-hd">
                      <h4 className="section-card-title">行情与历史标案参考</h4>
                      <button
                        type="button"
                        className="btn-inline-link"
                        onClick={() => onTabChange('linkage')}
                      >
                        查看联调详情 →
                      </button>
                    </div>
                    {market?.available && profile && forecast ? (
                      <div className="kpi-grid">
                        <div className="kpi-card">
                          <div className="kpi-label">ChemPrice 最新价</div>
                          <div className="kpi-value">¥{profile.latest_price}</div>
                          <div className="kpi-sub">{profile.unit} · {profile.latest_date}</div>
                        </div>
                        <div className="kpi-card">
                          <div className="kpi-label">区间趋势</div>
                          <div className="kpi-value">{forecast.trend}</div>
                          <div className="kpi-sub">涨跌 {forecast.change_pct}%</div>
                        </div>
                        <div className="kpi-card">
                          <div className="kpi-label">下期预测</div>
                          <div className="kpi-value is-accent">¥{forecast.predict_next}</div>
                          <div className="kpi-sub">均价 ¥{forecast.avg}</div>
                        </div>
                      </div>
                    ) : market?.degraded ? (
                      <div className="panel-notice warn">
                        <strong>行情服务降级：</strong>
                        {market.degrade_message}
                      </div>
                    ) : null}

                    {hist?.found && (
                      <div className="hist-summary-box">
                        <span>历史标案 <strong>{hist.record_count}</strong> 条</span>
                        <span>
                          中标均价 <strong>{hist.avg_unit_price !== null ? `¥${hist.avg_unit_price}/${hist.common_unit}` : '暂无'}</strong>
                        </span>
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {/* TAB 2: 标书预览 */}
        {activeTab === 'tender' && (
          <div className="tab-content">
            {!docText ? (
              <div className="right-empty-state">
                <p className="empty-title">暂无招标文件初稿</p>
                <p className="empty-desc">
                  在左侧输入起草标书的需求（例如“找华东危化证甲醇供应商并起草100吨招标书”），生成的完整标书将在此支持人工复核与导出。
                </p>
              </div>
            ) : (
              <div className="section-card">
                <div className="section-card-hd">
                  <div>
                    <h4 className="section-card-title">智能招标文件预览</h4>
                    <div className="teaser-badges">
                      {reflection ? (
                        <span
                          className={`status-pill-sm ${
                            reflection.passed && unfixedIssues === 0 ? 'ok' : 'warn'
                          }`}
                        >
                          {reflection.passed && unfixedIssues === 0
                            ? '✓ 条款核验通过'
                            : `⚠ 含 ${unfixedIssues} 项待确认`}
                        </span>
                      ) : (
                        <span className="status-pill-sm ok">初稿已就绪</span>
                      )}
                    </div>
                  </div>
                  <div className="doc-toolbar-btns">
                    <button
                      type="button"
                      className="btn-subtle-sm"
                      disabled={!docConfirmed}
                      title={!docConfirmed ? '请先勾选下方人工核对确认后再导出' : '导出 Markdown 文件'}
                      onClick={handleDownloadDoc}
                    >
                      导出 .md
                    </button>
                    <button
                      type="button"
                      className="btn-subtle-sm"
                      disabled={!docConfirmed}
                      title={!docConfirmed ? '请先勾选下方人工核对确认后再复制' : '复制标书全文'}
                      onClick={handleCopyDoc}
                    >
                      {copied ? '已复制 ✓' : '复制'}
                    </button>
                  </div>
                </div>

                {/* 人工复核门禁（保留原合规保护） */}
                <div className="review-gate">
                  <div className="review-gate-text">
                    <strong>合规复核提示：</strong>
                    本招标公告为辅助生成的初稿，对外发布前请由采购经办人与法务核对技术规格、预算限价、危化资质与截止日期。
                  </div>
                  <label className="review-check">
                    <input
                      type="checkbox"
                      checked={docConfirmed}
                      onChange={(e) => setDocConfirmed(e.target.checked)}
                    />
                    <span>我已人工核对标书关键条款、预算与资质要求</span>
                  </label>
                </div>

                <article className="doc-paper">{renderMarkdownBlocks(docText)}</article>
              </div>
            )}
          </div>
        )}

        {/* TAB 3: 联调与断点 */}
        {activeTab === 'linkage' && (
          <div className="tab-content">
            {/* ChemPrice 行情联调状态 */}
            <div className="section-card">
              <div className="section-card-hd">
                <div>
                  <h4 className="section-card-title">ChemPrice 行情联调状态</h4>
                  <span className="section-card-meta">跨项目 REST API 价格联动与降级保护</span>
                </div>
                <span
                  className={`status-pill-sm ${
                    market?.degraded
                      ? 'warn'
                      : market?.available || sysStatus?.project_a_configured
                        ? 'ok'
                        : 'warn'
                  }`}
                >
                  {market?.degraded
                    ? '已降级兜底'
                    : market?.available
                      ? '联调正常'
                      : sysStatus?.project_a_configured
                        ? '已配置'
                        : '本地模式'}
                </span>
              </div>

              {market?.available && profile && forecast ? (
                <div className="kpi-grid">
                  <div className="kpi-card">
                    <div className="kpi-label">参考均价</div>
                    <div className="kpi-value">¥{profile.latest_price}</div>
                    <div className="kpi-sub">{profile.unit}</div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">走势涨跌</div>
                    <div className="kpi-value">{forecast.trend}</div>
                    <div className="kpi-sub">{forecast.change_pct}%</div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label">下期预测</div>
                    <div className="kpi-value is-accent">¥{forecast.predict_next}</div>
                    <div className="kpi-sub">均价 ¥{forecast.avg}</div>
                  </div>
                </div>
              ) : market?.degraded ? (
                <div className="panel-notice warn">
                  <strong>已自动触发降级：</strong>
                  {market.degrade_message}
                </div>
              ) : (
                <p className="empty-inline">
                  {sysStatus?.project_a_configured
                    ? '已配置 ChemPrice 行情接口，发起涉及原料定价的寻源或标书任务时会自动拉取实时参考价。'
                    : '当前未配置 ChemPrice 地址，系统将自动使用本地历史标案均价作为定价依据。'}
                </p>
              )}

              {hist?.found && (
                <div className="hist-summary-box">
                  <span>本地历史标案：<strong>{hist.record_count}</strong> 条</span>
                  <span>
                    中标均价：
                    <strong>
                      {hist.avg_unit_price !== null
                        ? `¥${hist.avg_unit_price}/${hist.common_unit}`
                        : '暂无'}
                    </strong>
                    {hist.min_unit_price !== null &&
                      `（${hist.min_unit_price}~${hist.max_unit_price}）`}
                  </span>
                </div>
              )}
            </div>

            {/* 长任务断点续跑记录 */}
            <div className="section-card">
              <div className="section-card-hd">
                <div>
                  <h4 className="section-card-title">长任务断点记录</h4>
                  <span className="section-card-meta">
                    SQLite 分步落盘，失败或中断的任务可一键从最近成功步骤恢复
                  </span>
                </div>
                <button type="button" className="btn-subtle-sm" onClick={onRefreshRuns}>
                  刷新
                </button>
              </div>

              {!Array.isArray(runs) || runs.length === 0 ? (
                <p className="empty-inline">暂无已落盘的长任务记录，执行一次寻源或起草任务后将自动记录。</p>
              ) : (
                <div className="runs-list">
                  {runs.slice(0, 8).map((r) => (
                    <div key={r.run_id} className="run-row">
                      <div className="run-row-main">
                        <div className="run-query" title={r.query}>
                          {r.query}
                        </div>
                        <div className="run-meta">
                          <span className="mono">{r.run_id}</span>
                          <span>· {formatRunTime(r.updated_at)}</span>
                        </div>
                      </div>
                      <div className="run-row-right">
                        <span
                          className={`status-pill-sm ${
                            r.status === 'completed'
                              ? 'ok'
                              : r.status === 'failed'
                                ? 'err'
                                : 'warn'
                          }`}
                        >
                          {r.status === 'completed'
                            ? '已完成'
                            : r.status === 'failed'
                              ? '失败'
                              : '进行中'}
                        </span>
                        {r.status !== 'completed' && (
                          <button
                            type="button"
                            className="btn-subtle-sm"
                            disabled={running}
                            onClick={() => onResumeRun(r)}
                          >
                            续跑
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
