import React, { useEffect, useState } from 'react';

function renderMarkdownBlocks(markdown) {
  const lines = (markdown || '').split('\n');
  const blocks = [];
  let listBuf = [];
  let listType = null;

  const flushList = () => {
    if (!listBuf.length) return;
    if (listType === 'ol') {
      blocks.push(
        <ol key={`ol-${blocks.length}`} className="doc-list">
          {listBuf.map((item, idx) => (
            <li key={idx}>{item}</li>
          ))}
        </ol>
      );
    } else {
      blocks.push(
        <ul key={`ul-${blocks.length}`} className="doc-list">
          {listBuf.map((item, idx) => (
            <li key={idx}>{item}</li>
          ))}
        </ul>
      );
    }
    listBuf = [];
    listType = null;
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      flushList();
      continue;
    }
    if (line.startsWith('### ')) {
      flushList();
      blocks.push(<h4 key={`h4-${blocks.length}`} className="doc-h4">{line.slice(4)}</h4>);
    } else if (line.startsWith('## ')) {
      flushList();
      blocks.push(<h3 key={`h3-${blocks.length}`} className="doc-h3">{line.slice(3)}</h3>);
    } else if (line.startsWith('# ')) {
      flushList();
      blocks.push(<h2 key={`h2-${blocks.length}`} className="doc-h2">{line.slice(2)}</h2>);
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
      blocks.push(<p key={`p-${blocks.length}`} className="doc-p">{line}</p>);
    }
  }
  flushList();
  return blocks;
}

export default function ResultPanel({ result, phase, debugMode = false }) {
  const [copied, setCopied] = useState(false);
  const [docConfirmed, setDocConfirmed] = useState(false);
  const docTextCurrent = result?.document || '';

  useEffect(() => {
    setDocConfirmed(false);
    setCopied(false);
  }, [docTextCurrent]);

  if (!result) {
    return (
      <section className="card result-card empty-box">
        <h2>采购产出结果</h2>
        <p className="sub-text">
          {phase === 'running'
            ? '正在为您整理采购方案与数据，请稍候…'
            : '提交需求后，这里将为您展示合规供应商名单、行情参考、评标排名或完整招标文件。'}
        </p>
      </section>
    );
  }

  const { suppliers, market, tender_history: hist, document: docText, evaluation, meta } = result;
  const projectAMarket = market?.market;
  const profile = projectAMarket?.profile;
  const forecast = projectAMarket?.forecast;
  const showHistoryBlock = hist && (hist.found || market?.degraded);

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
    a.download = `${meta?.material || '化工原料'}_招标公告.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <section className="card result-card">
      <div className="card-header">
        <div>
          <h2>采购产出结果</h2>
          <p className="headline-text">{result.headline}</p>
        </div>
        {debugMode && <span className="badge badge-blue">视图：{result.result_type}</span>}
      </div>

      {/* 1. 行情与本地历史价格参考 */}
      {(market || showHistoryBlock) && (
        <div className="result-block">
          <div className="block-title">价格行情与参考依据</div>

          {market?.available && profile && forecast ? (
            <div className="stat-grid">
              <div className="stat-box">
                <div className="stat-label">{debugMode ? '最新市场价（项目 A）' : '最新市场参考价'}</div>
                <div className="stat-value">
                  {profile.latest_price} <span>{profile.unit}</span>
                </div>
                <div className="stat-sub">日期：{profile.latest_date}</div>
              </div>
              <div className="stat-box">
                <div className="stat-label">近期走势与涨跌</div>
                <div className="stat-value">{forecast.trend}</div>
                <div className="stat-sub">累计涨跌：{forecast.change_pct}%</div>
              </div>
              <div className="stat-box">
                <div className="stat-label">下期预测价</div>
                <div className="stat-value">
                  {forecast.predict_next} <span>{profile.unit}</span>
                </div>
                <div className="stat-sub">区间均价：{forecast.avg}</div>
              </div>
            </div>
          ) : (
            market?.degraded && (
              <div className="alert alert-warn">
                <strong>行情服务降级：</strong>
                {market.degrade_message}
              </div>
            )
          )}

          {forecast?.advice && <p className="advice-box">采购建议：{forecast.advice}</p>}

          {hist?.found && (
            <div className="hist-card">
              <div className="hist-row">
                <span>本地历史标案：<strong>{hist.record_count}</strong> 条</span>
                <span>常见规格：<strong>{hist.common_specs?.join('、') || '暂无'}</strong></span>
                <span>
                  历史中标均价：
                  <strong>
                    {hist.avg_unit_price !== null ? `${hist.avg_unit_price} 元/${hist.common_unit}` : '暂无'}
                  </strong>
                  {hist.min_unit_price !== null && `（区间 ${hist.min_unit_price} ~ ${hist.max_unit_price}）`}
                </span>
              </div>
            </div>
          )}
        </div>
      )}

      {/* 2. 供应商寻源表格 */}
      {Array.isArray(suppliers) && (
        <div className="result-block">
          <div className="block-title">推荐供应商名单（共 {suppliers.length} 家）</div>
          {meta?.sourcing_relaxed && meta?.relax_note && (
            <div className="alert alert-info">{meta.relax_note}</div>
          )}
          {suppliers.length === 0 ? (
            <p className="empty-inline">暂未匹配到符合条件的供应商，建议更换原料关键词重试。</p>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>企业名称</th>
                    <th>地区</th>
                    <th>主营产品</th>
                    <th>资质认证</th>
                    <th>信用</th>
                    <th>联系方式</th>
                  </tr>
                </thead>
                <tbody>
                  {suppliers.map((s, idx) => (
                    <tr key={`${s.company_name}-${idx}`}>
                      <td className="td-strong">{s.company_name}</td>
                      <td>{s.province} · {s.city}</td>
                      <td>{s.main_products}</td>
                      <td>{s.qualification}</td>
                      <td>
                        <span className={`credit-badge credit-${s.credit_rating}`}>
                          {s.credit_rating}
                        </span>
                      </td>
                      <td className="mono">{s.contact}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* 3. 智能评标排名表 */}
      {evaluation?.ranking && (
        <div className="result-block">
          <div className="block-title">智能评标综合排名</div>
          <div className="review-banner">
            <strong>人工复核提示：</strong>
            系统评分仅基于报价与基础信用/资质字段自动测算，未涵盖技术标评审、现场考察及异常低价澄清，禁止直接作为定标依据，须经评标委员会人工复核确认。
          </div>
          {evaluation.advice && <div className="advice-box">{evaluation.advice}</div>}
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>排名</th>
                  <th>投标人</th>
                  <th>报价（元）</th>
                  <th>价格分</th>
                  <th>商务分</th>
                  <th>综合总分</th>
                  <th>信用</th>
                </tr>
              </thead>
              <tbody>
                {evaluation.ranking.map((r, idx) => (
                  <tr key={`${r.supplier}-${idx}`}>
                    <td className="td-strong">#{idx + 1}</td>
                    <td className="td-strong">{r.supplier}</td>
                    <td className="mono">{r.price}</td>
                    <td>{r.price_score}</td>
                    <td>{r.biz_score}</td>
                    <td className="td-strong">{r.total}</td>
                    <td>
                      <span className={`credit-badge credit-${r.credit}`}>{r.credit}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* 4. 标书长文本排版 */}
      {docText && (
        <div className="result-block">
          <div className="doc-toolbar">
            <div className="block-title">招标公告初稿（发布前请人工复核）</div>
            <div className="btn-group">
              <button
                type="button"
                className="btn btn-sm"
                disabled={!docConfirmed}
                title={!docConfirmed ? '请先勾选下方人工核对确认后再导出' : undefined}
                onClick={handleCopyDoc}
              >
                {copied ? '已复制 ✓' : '复制标书'}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={!docConfirmed}
                title={!docConfirmed ? '请先勾选下方人工核对确认后再导出' : undefined}
                onClick={handleDownloadDoc}
              >
                下载 .md
              </button>
            </div>
          </div>
          <div className="review-gate">
            <div className="review-gate-text">
              <strong>合规提示：</strong>
              本招标公告为系统辅助生成的初稿，对外发布前请由采购经办人与法务核对技术规格、预算金额、资质要求及截止时间。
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
    </section>
  );
}
