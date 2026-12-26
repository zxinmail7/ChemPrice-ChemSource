import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  fetchAgentRuns,
  fetchAgentStatus,
  fetchCost,
  getSavedToken,
  saveToken,
  streamAgentRun,
} from './api/client';
import Sidebar from './components/Sidebar';
import ChatInput from './components/ChatInput';
import ResultPanel from './components/ResultPanel';
import DebugDrawer from './components/DebugDrawer';
import { useTheme } from './hooks/useTheme';

const SESSIONS_STORAGE_KEY = 'chemsource_sessions_v2';

const QUICK_STARTERS = [
  {
    title: '华东甲醇寻源 + 起草标书',
    desc: '筛选危化证供应商、联调行情并生成招标初稿',
    query: '帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书',
    params: {},
  },
  {
    title: '多条件筛选合规液碱供应商',
    desc: '按安全生产许可证与 AA 级以上信用筛选',
    query: '帮我筛选有安全生产许可证、信用AA级以上的液碱供应商',
    params: {},
  },
  {
    title: '甲醇行情与历史中标参考',
    desc: '联动 ChemPrice 参考价与本地历史标案均价',
    query: '查询甲醇近期行情走势和历史采购均价',
    params: {},
  },
  {
    title: '多供应商报价智能评标',
    desc: '附带三家甲醇投标报价，生成综合得分与排行',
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

function createSessionId() {
  return `bsess_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
}

function createMsgId() {
  return `bmsg_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
}

function deriveTitle(q) {
  const clean = String(q || '').trim().replace(/\s+/g, ' ');
  if (!clean) return '新寻源任务';
  return clean.length > 20 ? `${clean.slice(0, 20)}…` : clean;
}

function loadSavedSessions() {
  try {
    const raw = window.localStorage.getItem(SESSIONS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.slice(0, 20) : [];
  } catch {
    return [];
  }
}

function persistSessions(sessions) {
  try {
    window.localStorage.setItem(
      SESSIONS_STORAGE_KEY,
      JSON.stringify(sessions.slice(0, 20))
    );
  } catch {
    // ignore storage quota errors
  }
}

function computeTurnUsage(before, after, elapsedMs) {
  const b = before?.total || {};
  const a = after?.total || {};
  const promptTokens = Math.max(0, Number(a.prompt_tokens || 0) - Number(b.prompt_tokens || 0));
  const completionTokens = Math.max(
    0,
    Number(a.completion_tokens || 0) - Number(b.completion_tokens || 0)
  );
  const totalTokens = Math.max(
    promptTokens + completionTokens,
    Number(a.total_tokens || 0) - Number(b.total_tokens || 0)
  );
  const costCny = Math.max(
    0,
    Number((Number(a.cost_cny || 0) - Number(b.cost_cny || 0)).toFixed(6))
  );
  const calls = Math.max(0, Number(a.calls || 0) - Number(b.calls || 0));
  return {
    promptTokens,
    completionTokens,
    totalTokens,
    costCny,
    calls,
    priced: Boolean(after?.priced),
    elapsedMs: Math.max(1, Math.round(elapsedMs || 0)),
  };
}

function formatUsageInline(u) {
  if (!u) return null;
  if (u.totalTokens > 0) {
    const costPart = u.priced ? `¥${u.costCny.toFixed(4)}` : '未配单价';
    return `↑${u.promptTokens.toLocaleString('zh-CN')} · ↓${u.completionTokens.toLocaleString('zh-CN')} tok · ${costPart}`;
  }
  const sec = (u.elapsedMs / 1000).toFixed(1);
  return `0 tok · 规则直出 · ${sec}s`;
}

function buildSummaryPoints(result) {
  if (!result) return [];
  const points = [];
  const { suppliers, market, tender_history: hist, document: docText, evaluation } = result;

  if (Array.isArray(suppliers)) {
    if (suppliers.length > 0) {
      const topNames = suppliers
        .slice(0, 2)
        .map((s) => s.company_name)
        .join('、');
      points.push({
        label: '供应商比选',
        text: `共匹配 ${suppliers.length} 家合规候选供应商，优先参考：${topNames}。详细资质与信用评级见右侧「供应商比选」。`,
      });
    } else {
      points.push({
        label: '供应商比选',
        text: '当前条件下暂未匹配到符合要求的供应商，建议放宽地区或资质要求重试。',
      });
    }
  }

  if (market?.available && market?.market?.profile) {
    const p = market.market.profile;
    const f = market.market.forecast;
    points.push({
      label: '采购价格联动',
      text: `已联调 ChemPrice 参考价 ¥${p.latest_price}/${p.unit || '吨'}${
        f?.predict_next ? `，下期预测参考价 ¥${f.predict_next}` : ''
      }。`,
    });
  } else if (market?.degraded) {
    points.push({
      label: '价格参考兜底',
      text: `${market.degrade_message || '行情服务暂不可达，已自动回退使用本地历史标案数据。'}`,
    });
  } else if (hist?.found && hist.avg_unit_price !== null) {
    points.push({
      label: '历史标案参考',
      text: `检索到本地历史标案 ${hist.record_count} 条，中标均价 ¥${hist.avg_unit_price}/${hist.common_unit}。`,
    });
  }

  if (evaluation?.ranking?.length > 0) {
    const top = evaluation.ranking[0];
    points.push({
      label: '综合评标建议',
      text: `综合得分首位为 ${top.supplier}（总分 ${top.total} 分，报价 ¥${top.price}）。${evaluation.advice || ''}`,
    });
  }

  if (docText) {
    points.push({
      label: '标书初稿生成',
      text: '已完成结构化招标文件初稿，请在右侧「标书预览」完成人工复核后复制或导出。',
    });
  }

  return points;
}

function renderInlineBold(text) {
  const parts = String(text || '').split(/(\*\*[^*]+\*\*)/g);
  return parts.map((seg, i) => {
    if (seg.startsWith('**') && seg.endsWith('**') && seg.length > 4) {
      return <strong key={i}>{seg.slice(2, -2)}</strong>;
    }
    return <React.Fragment key={i}>{seg}</React.Fragment>;
  });
}

function renderLlmSummary(text) {
  const lines = String(text || '')
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length === 0) return null;

  const blocks = [];
  let bullets = [];
  const flushBullets = (key) => {
    if (bullets.length > 0) {
      blocks.push(
        <ul key={key} className="llm-ul">
          {bullets.map((b, bi) => (
            <li key={bi}>{renderInlineBold(b)}</li>
          ))}
        </ul>
      );
      bullets = [];
    }
  };

  lines.forEach((line, idx) => {
    if (/^[-•*]\s+/.test(line)) {
      bullets.push(line.replace(/^[-•*]\s+/, ''));
    } else if (/^\d+[.、]\s+/.test(line)) {
      bullets.push(line.replace(/^\d+[.、]\s+/, ''));
    } else {
      flushBullets(`ul-${idx}`);
      blocks.push(
        <p key={`p-${idx}`} className="llm-p">
          {renderInlineBold(line)}
        </p>
      );
    }
  });
  flushBullets('ul-end');
  return blocks;
}

function formatMessagePlainText(msg) {
  const lines = [];
  if (msg.result?.headline) lines.push(msg.result.headline);
  if (msg.result?.meta?.llm_summary) {
    lines.push('', msg.result.meta.llm_summary);
    return lines.join('\n');
  }
  const pts = buildSummaryPoints(msg.result);
  pts.forEach((p, idx) => {
    lines.push(`${idx + 1}. ${p.label}：${p.text}`);
  });
  return lines.join('\n');
}

function downloadReport(msg) {
  const lines = [
    '# ChemSource 采购寻源与标书方案报告',
    '',
    `- 生成时间：${new Date().toLocaleString('zh-CN')}`,
  ];
  if (msg.query) lines.push(`- 采购需求：${msg.query}`);
  lines.push('', '## 执行结论', '', formatMessagePlainText(msg));
  if (msg.result?.document) {
    lines.push('', '---', '', msg.result.document);
  }
  const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `ChemSource_采购方案_${Date.now()}.md`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export default function App() {
  const isDebugMode =
    typeof window !== 'undefined' &&
    new URLSearchParams(window.location.search).get('debug') === '1';

  const { isDark, toggleTheme } = useTheme();

  const [sessions, setSessions] = useState(loadSavedSessions);
  const [activeSessionId, setActiveSessionId] = useState(() => {
    const saved = loadSavedSessions();
    return saved[0]?.id || createSessionId();
  });
  const [messages, setMessages] = useState(() => {
    const saved = loadSavedSessions();
    return saved[0]?.messages || [];
  });
  const [selectedMsgId, setSelectedMsgId] = useState(() => {
    const saved = loadSavedSessions();
    const msgs = saved[0]?.messages || [];
    const lastBot = [...msgs].reverse().find((m) => m.role === 'bot');
    return lastBot?.id || null;
  });

  const [sysStatus, setSysStatus] = useState(null);
  const [runs, setRuns] = useState([]);
  const [costData, setCostData] = useState(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [tokenInput, setTokenInput] = useState(getSavedToken);

  const [query, setQuery] = useState('');
  const [presetParams, setPresetParams] = useState({});
  const [enableReflection, setEnableReflection] = useState(true);

  const [phase, setPhase] = useState('idle');
  const [rightTab, setRightTab] = useState('sourcing');
  const [copiedId, setCopiedId] = useState(null);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [debugDrawerOpen, setDebugDrawerOpen] = useState(isDebugMode);

  // Live debug telemetry (only rendered inside ?debug=1 DebugDrawer)
  const [liveMode, setLiveMode] = useState(null);
  const [livePlan, setLivePlan] = useState(null);
  const [liveSteps, setLiveSteps] = useState([]);
  const [liveReflection, setLiveReflection] = useState(null);
  const [liveWarnings, setLiveWarnings] = useState([]);
  const [errorMsg, setErrorMsg] = useState('');

  const abortRef = useRef(null);
  const chatEndRef = useRef(null);

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === activeSessionId) || null,
    [sessions, activeSessionId]
  );

  const selectedTurn = useMemo(() => {
    const botMsgs = messages.filter((m) => m.role === 'bot');
    if (botMsgs.length === 0) return null;
    return botMsgs.find((m) => m.id === selectedMsgId) || botMsgs[botMsgs.length - 1];
  }, [messages, selectedMsgId]);

  const refreshRunsAndCost = useCallback(async (sessIdOverride = null) => {
    const targetSess = sessIdOverride ?? activeSessionId;
    const [rList, cData] = await Promise.all([
      fetchAgentRuns(targetSess, 15),
      fetchCost(),
    ]);
    if (Array.isArray(rList)) setRuns(rList);
    if (cData) setCostData(cData);
  }, [activeSessionId]);

  const refreshStatus = useCallback(async () => {
    const st = await fetchAgentStatus();
    setSysStatus(st);
    setAuthRequired(Boolean(st.unauthorized));
    if (st.reachable && !st.unauthorized) {
      refreshRunsAndCost();
    }
    return st;
  }, [refreshRunsAndCost]);

  useEffect(() => {
    refreshStatus();
  }, [refreshStatus]);

  useEffect(() => {
    if (chatEndRef.current) {
      chatEndRef.current.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [messages.length, phase]);

  const upsertSession = useCallback((sessId, updatedMessages, fallbackTitle) => {
    setSessions((prev) => {
      const existing = prev.find((s) => s.id === sessId);
      const firstUser = updatedMessages.find((m) => m.role === 'user');
      const title =
        existing?.title || deriveTitle(firstUser?.text || fallbackTitle);
      const nextItem = {
        id: sessId,
        title,
        updatedAt: Date.now(),
        messages: updatedMessages,
      };
      const nextList = [nextItem, ...prev.filter((s) => s.id !== sessId)].slice(0, 20);
      persistSessions(nextList);
      return nextList;
    });
  }, []);

  const handleSaveToken = async (e) => {
    e.preventDefault();
    saveToken(tokenInput.trim());
    setErrorMsg('');
    const st = await refreshStatus();
    if (st.unauthorized) {
      setErrorMsg('访问口令校验未通过，请确认后重试。');
    }
  };

  const handleNewSession = () => {
    abortRef.current?.abort();
    setPhase('idle');
    setErrorMsg('');
    setQuery('');
    setPresetParams({});
    setActiveSessionId(createSessionId());
    setMessages([]);
    setSelectedMsgId(null);
    setRightTab('sourcing');
    setLivePlan(null);
    setLiveSteps([]);
    setLiveReflection(null);
    setLiveWarnings([]);
  };

  const handleSelectSession = (id) => {
    abortRef.current?.abort();
    const found = sessions.find((s) => s.id === id);
    if (!found) return;
    setPhase('idle');
    setErrorMsg('');
    setActiveSessionId(found.id);
    setMessages(found.messages || []);
    const lastBot = [...(found.messages || [])].reverse().find((m) => m.role === 'bot');
    setSelectedMsgId(lastBot?.id || null);
  };

  const handleDeleteSession = (id) => {
    setSessions((prev) => {
      const next = prev.filter((s) => s.id !== id);
      persistSessions(next);
      if (id === activeSessionId) {
        if (next.length > 0) {
          setActiveSessionId(next[0].id);
          setMessages(next[0].messages || []);
          const lastBot = [...(next[0].messages || [])].reverse().find((m) => m.role === 'bot');
          setSelectedMsgId(lastBot?.id || null);
        } else {
          setActiveSessionId(createSessionId());
          setMessages([]);
          setSelectedMsgId(null);
        }
      }
      return next;
    });
  };

  const handleCancel = () => {
    abortRef.current?.abort();
    setPhase('idle');
  };

  const handleCopy = async (msg) => {
    try {
      await navigator.clipboard.writeText(formatMessagePlainText(msg));
      setCopiedId(msg.id);
      setTimeout(() => {
        setCopiedId((cur) => (cur === msg.id ? null : cur));
      }, 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  const handleSubmit = async (submitQuery, submitParams = {}, opts = {}) => {
    const clean = String(submitQuery || '').trim();
    if (!clean || phase === 'running') return;

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    const currentSessId = activeSessionId;
    const userMsg = {
      id: createMsgId(),
      role: 'user',
      text: opts.resume ? `[断点续跑] ${clean}` : clean,
      params: submitParams,
    };
    const nextWithUser = [...messages, userMsg];
    setMessages(nextWithUser);
    upsertSession(currentSessId, nextWithUser, clean);

    setQuery('');
    setPresetParams({});
    setPhase('running');
    setLiveMode(null);
    setLivePlan(null);
    setLiveSteps([]);
    setLiveReflection(null);
    setLiveWarnings([]);
    setErrorMsg('');

    const turnStarted = performance.now();
    const beforeCost = costData;
    let receivedTerminal = false;

    await streamAgentRun(
      {
        query: clean,
        params: submitParams,
        enableReflection,
        sessionId: currentSessId,
        runId: opts.runId || null,
        resume: Boolean(opts.resume),
      },
      {
        onPlan: (data) => {
          setLiveMode(data.mode);
          setLivePlan(data.plan);
          const initSteps = (data.plan?.steps || []).map((s) => ({
            ...s,
            status: 'pending',
            summary: s.purpose,
          }));
          setLiveSteps(initSteps);
        },
        onStepStart: (stepDef) => {
          setLiveSteps((prev) =>
            prev.map((s) =>
              s.step_id === stepDef.step_id ? { ...s, status: 'running' } : s
            )
          );
        },
        onStepEnd: (stepRec) => {
          setLiveSteps((prev) => {
            const exists = prev.some((s) => s.step_id === stepRec.step_id);
            if (!exists) return [...prev, stepRec];
            return prev.map((s) =>
              s.step_id === stepRec.step_id ? { ...s, ...stepRec } : s
            );
          });
        },
        onReflection: (refl) => {
          setLiveReflection(refl);
        },
        onFinal: async (finalPayload) => {
          receivedTerminal = true;
          setLiveMode(finalPayload.mode);
          setLivePlan(finalPayload.plan);
          setLiveSteps(finalPayload.steps || []);
          setLiveReflection(finalPayload.reflection);
          setLiveWarnings(finalPayload.warnings || []);

          const elapsedMs = Math.max(1, Math.round(performance.now() - turnStarted));
          const backendUsage = finalPayload?.result?.meta?.turn_usage;
          let turnUsage = null;
          if (backendUsage && typeof backendUsage === 'object') {
            turnUsage = {
              promptTokens: Number(backendUsage.prompt_tokens || 0),
              completionTokens: Number(backendUsage.completion_tokens || 0),
              totalTokens: Number(
                backendUsage.total_tokens ||
                  Number(backendUsage.prompt_tokens || 0) + Number(backendUsage.completion_tokens || 0)
              ),
              costCny: Number(backendUsage.cost_cny || 0),
              calls: Number(backendUsage.calls || 0),
              priced: Boolean(backendUsage.priced),
              elapsedMs,
            };
          } else {
            const afterCost = await fetchCost();
            if (afterCost) setCostData(afterCost);
            turnUsage = computeTurnUsage(beforeCost, afterCost, elapsedMs);
          }

          const botMsg = {
            id: createMsgId(),
            role: 'bot',
            query: clean,
            params: submitParams,
            mode: finalPayload.mode,
            plan: finalPayload.plan,
            steps: finalPayload.steps || [],
            reflection: finalPayload.reflection,
            result: finalPayload.result,
            warnings: finalPayload.warnings || [],
            turnUsage,
          };

          const finalMsgs = [...nextWithUser, botMsg];
          setMessages(finalMsgs);
          setSelectedMsgId(botMsg.id);
          upsertSession(currentSessId, finalMsgs, clean);
          setPhase('done');

          const res = finalPayload.result || {};
          if (Array.isArray(res.suppliers) || res.evaluation?.ranking) {
            setRightTab('sourcing');
          } else if (res.document) {
            setRightTab('tender');
          } else if (res.market || res.tender_history) {
            setRightTab('linkage');
          }

          refreshRunsAndCost(currentSessId);
        },
        onError: (err) => {
          receivedTerminal = true;
          if (err?.code === 'ABORTED') {
            setPhase('idle');
            return;
          }
          if (err?.status === 401 || err?.code === 'UNAUTHORIZED') {
            setAuthRequired(true);
            setSysStatus((prev) => ({ ...(prev || {}), reachable: true, unauthorized: true }));
          }
          setErrorMsg(err?.message || '请求执行失败，请稍后重试。');
          setPhase('error');
        },
      },
      controller.signal
    );

    if (!receivedTerminal && !controller.signal.aborted) {
      setErrorMsg('流式响应意外中断，未收到完整结果，请稍后重试。');
      setPhase('error');
    }
  };

  const handleResumeRun = (runRec) => {
    if (!runRec?.query || !runRec?.run_id) return;
    handleSubmit(runRec.query, {}, { runId: runRec.run_id, resume: true });
  };

  const debugViewPhase = phase === 'running' ? 'running' : selectedTurn ? 'done' : phase;
  const debugViewMode = phase === 'running' ? liveMode : selectedTurn?.mode ?? liveMode;
  const debugViewPlan = phase === 'running' ? livePlan : selectedTurn?.plan ?? livePlan;
  const debugViewSteps = phase === 'running' ? liveSteps : selectedTurn?.steps ?? liveSteps;
  const debugViewReflection =
    phase === 'running' ? liveReflection : selectedTurn?.reflection ?? liveReflection;
  const debugViewWarnings =
    phase === 'running' ? liveWarnings : selectedTurn?.warnings ?? liveWarnings;

  const readyTone = !sysStatus
    ? 'warn'
    : sysStatus.unauthorized
      ? 'warn'
      : sysStatus.reachable
        ? 'ok'
        : 'err';
  const readyLabel = !sysStatus
    ? '检测中'
    : sysStatus.unauthorized
      ? '需口令'
      : sysStatus.reachable
        ? '已就绪'
        : '未连接';

  return (
    <div className="workbench">
      <Sidebar
        sessions={sessions}
        activeSessionId={activeSessionId}
        onNewSession={handleNewSession}
        onSelectSession={handleSelectSession}
        onDeleteSession={handleDeleteSession}
        sysStatus={sysStatus}
        latestMarket={selectedTurn?.result?.market || null}
        runsCount={runs.length}
        costData={costData}
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        debugMode={isDebugMode}
      />

      {/* CENTER MAIN CHAT COLUMN */}
      <main className="center-pane">
        <header className="center-topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="mobile-menu-btn"
              onClick={() => setMobileSidebarOpen(true)}
              aria-label="展开历史侧栏"
            >
              ☰
            </button>
            <h1 className="session-title" title={activeSession?.title || '供应商寻源与标书工作台'}>
              {activeSession?.title || '供应商寻源与招标书工作台'}
            </h1>
            <span className="mode-pill">
              <span className="mode-dot" />
              {isDebugMode ? 'Plan-and-Solve 调试模式' : '智能寻源与标书'}
            </span>
          </div>

          <div className="topbar-right">
            {isDebugMode && (
              <button
                type="button"
                className={`debug-toggle-btn ${debugDrawerOpen ? 'active' : ''}`}
                onClick={() => setDebugDrawerOpen((v) => !v)}
              >
                {debugDrawerOpen ? '收起调试' : '调试面板'}
              </button>
            )}
            <span className={`ready-pill ${readyTone}`}>{readyLabel}</span>
            <button
              type="button"
              className="theme-toggle-btn"
              onClick={toggleTheme}
              title={isDark ? '切换至浅色模式' : '切换至暗黑模式'}
              aria-label={isDark ? '切换至浅色模式' : '切换至暗黑模式'}
            >
              <span aria-hidden="true">{isDark ? '☀️' : '🌙'}</span>
            </button>
          </div>
        </header>

        {authRequired && (
          <form className="auth-banner" onSubmit={handleSaveToken}>
            <span>当前后端已开启接口访问保护，请输入访问口令：</span>
            <div className="auth-banner-inputs">
              <input
                type="password"
                className="auth-input"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                placeholder="输入 API_TOKEN"
              />
              <button type="submit" className="btn-primary-xs">
                验证
              </button>
            </div>
          </form>
        )}

        <div className="chat-scroll">
          {messages.length === 0 && phase !== 'running' ? (
            <div className="welcome-stage">
              <div className="welcome-badge">
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 2L20.5 7v10L12 22 3.5 17V7L12 2z" />
                  <path d="M9 12l2 2 4-4" />
                </svg>
              </div>
              <h2 className="welcome-heading">ChemSource 化工采购寻源与智能标书</h2>
              <p className="welcome-desc">
                支持危化品资质供应商筛选、跨系统行情联动定价、结构化招标文件起草与多供应商综合评标。
              </p>

              <div className="starter-grid">
                {QUICK_STARTERS.map((item) => (
                  <button
                    key={item.title}
                    type="button"
                    className="starter-card"
                    onClick={() => handleSubmit(item.query, item.params)}
                  >
                    <div className="starter-title">{item.title}</div>
                    <div className="starter-desc">{item.desc}</div>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="message-stream">
              {messages.map((m, idx) => {
                if (m.role === 'user') {
                  return (
                    <div key={m.id || idx} className="msg-row user">
                      <div className="user-bubble">{m.text}</div>
                    </div>
                  );
                }

                const isSelected = selectedTurn?.id === m.id;
                const summaryPoints = buildSummaryPoints(m.result);

                return (
                  <div
                    key={m.id || idx}
                    className={`msg-row bot ${isSelected ? 'is-selected' : ''}`}
                    onClick={() => setSelectedMsgId(m.id)}
                  >
                    <div className="bot-answer-wrap">
                      <div className="bot-avatar" aria-hidden="true">
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                          <polyline points="14 2 14 8 20 8" />
                          <line x1="16" y1="13" x2="8" y2="13" />
                          <line x1="16" y1="17" x2="8" y2="17" />
                        </svg>
                      </div>

                      <div className="bot-card">
                        <div className="bot-card-head">
                          <p className="bot-headline">
                            {m.result?.headline || '已完成本次采购寻源与方案整理：'}
                          </p>
                          {m.result?.meta?.llm_summary && (
                            <span className="llm-model-badge">
                              {m.result?.meta?.llm_model || 'LLM'} 综合分析
                            </span>
                          )}
                        </div>

                        {m.result?.meta?.llm_summary ? (
                          <div className="llm-summary-block">
                            {renderLlmSummary(m.result.meta.llm_summary)}
                          </div>
                        ) : (
                          summaryPoints.length > 0 && (
                            <ol className="summary-ol">
                              {summaryPoints.map((pt, pIdx) => (
                                <li key={pIdx}>
                                  <strong>{pt.label}：</strong>
                                  <span>{pt.text}</span>
                                </li>
                              ))}
                            </ol>
                          )
                        )}

                        {m.result?.market?.degraded && (
                          <div className="inline-degrade-tip">
                            已自动切换本地历史标案均价作为参考依据，不影响标书与寻源结果。
                          </div>
                        )}

                        <div className="bot-actions">
                          {m.query && (
                            <button
                              type="button"
                              className="action-btn"
                              disabled={phase === 'running'}
                              onClick={(e) => {
                                e.stopPropagation();
                                handleSubmit(m.query, m.params || {});
                              }}
                              title="重新执行该采购需求"
                            >
                              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                                <polyline points="23 4 23 10 17 10" />
                                <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
                              </svg>
                              <span>重新生成</span>
                            </button>
                          )}

                          <button
                            type="button"
                            className="action-btn"
                            onClick={(e) => {
                              e.stopPropagation();
                              downloadReport(m);
                            }}
                            title="导出方案为 Markdown 文件"
                          >
                            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                              <polyline points="7 10 12 15 17 10" />
                              <line x1="12" y1="15" x2="12" y2="3" />
                            </svg>
                            <span>导出报告</span>
                          </button>

                          <button
                            type="button"
                            className="action-btn"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleCopy(m);
                            }}
                            title="复制结论摘要"
                          >
                            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                              <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                              <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
                            </svg>
                            <span>{copiedId === m.id ? '已复制' : '复制'}</span>
                          </button>

                          {m.turnUsage && (
                            <span
                              className="usage-micro-pill"
                              title={`本次输入 ${m.turnUsage.promptTokens} / 输出 ${m.turnUsage.completionTokens} Token，耗时 ${m.turnUsage.elapsedMs}ms`}
                            >
                              {formatUsageInline(m.turnUsage)}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}

              {phase === 'running' && (
                <div className="msg-row bot">
                  <div className="bot-answer-wrap">
                    <div className="bot-avatar" aria-hidden="true">
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                        <polyline points="14 2 14 8 20 8" />
                      </svg>
                    </div>
                    <div className="bot-card typing-card">
                      <span className="pulse-dot" />
                      <span>正在为您筛选合规供应商并整理采购方案，请稍候…</span>
                    </div>
                  </div>
                </div>
              )}

              {errorMsg && (
                <div className="inline-error-card">
                  <strong>任务执行遇到问题</strong>
                  <p>{errorMsg}</p>
                </div>
              )}

              <div ref={chatEndRef} />
            </div>
          )}
        </div>

        {/* 开发者可折叠调试抽屉（仅 ?debug=1 显示，普通用户端完全隐藏） */}
        {isDebugMode && (
          <DebugDrawer
            open={debugDrawerOpen}
            onClose={() => setDebugDrawerOpen(false)}
            enableReflection={enableReflection}
            onToggleReflection={setEnableReflection}
            running={phase === 'running'}
            sysStatus={sysStatus}
            phase={debugViewPhase}
            mode={debugViewMode}
            plan={debugViewPlan}
            steps={debugViewSteps}
            reflection={debugViewReflection}
            warnings={debugViewWarnings}
            errorMsg={errorMsg}
            turnUsage={selectedTurn?.turnUsage || null}
            costData={costData}
            onRefreshCost={refreshRunsAndCost}
          />
        )}

        <ChatInput
          query={query}
          onQueryChange={setQuery}
          running={phase === 'running'}
          activePresetBids={presetParams}
          onClearPresetBids={() => setPresetParams({})}
          onSubmit={handleSubmit}
          onCancel={handleCancel}
        />
      </main>

      {/* RIGHT INTERACTIVE OUTCOME PANEL */}
      <ResultPanel
        result={selectedTurn?.result || null}
        reflection={selectedTurn?.reflection || null}
        phase={phase}
        activeTab={rightTab}
        onTabChange={setRightTab}
        sysStatus={sysStatus}
        runs={runs}
        onRefreshRuns={refreshRunsAndCost}
        onResumeRun={handleResumeRun}
        costData={costData}
        running={phase === 'running'}
      />
    </div>
  );
}
