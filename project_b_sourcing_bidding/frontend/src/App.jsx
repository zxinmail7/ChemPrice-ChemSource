import React, { useEffect, useRef, useState } from 'react';
import { fetchAgentStatus, getSavedToken, saveToken, streamAgentRun } from './api/client';
import ChatInput from './components/ChatInput';
import ExecutionTrace from './components/ExecutionTrace';
import ResultPanel from './components/ResultPanel';

export default function App() {
  const isDebugMode =
    typeof window !== 'undefined' &&
    new URLSearchParams(window.location.search).get('debug') === '1';

  const [sysStatus, setSysStatus] = useState(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [tokenInput, setTokenInput] = useState(getSavedToken);
  const [query, setQuery] = useState(
    '帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书'
  );
  const [presetParams, setPresetParams] = useState({});
  const [enableReflection, setEnableReflection] = useState(true);

  const [phase, setPhase] = useState('idle');
  const [mode, setMode] = useState(null);
  const [plan, setPlan] = useState(null);
  const [steps, setSteps] = useState([]);
  const [reflection, setReflection] = useState(null);
  const [result, setResult] = useState(null);
  const [warnings, setWarnings] = useState([]);
  const [errorMsg, setErrorMsg] = useState('');

  const abortRef = useRef(null);

  const refreshStatus = async () => {
    const st = await fetchAgentStatus();
    setSysStatus(st);
    setAuthRequired(Boolean(st.unauthorized));
    return st;
  };

  useEffect(() => {
    refreshStatus();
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

  const handleQueryChange = (text, nextParams) => {
    setQuery(text);
    if (nextParams !== undefined) {
      setPresetParams(nextParams);
    }
  };

  const handleCancel = () => {
    abortRef.current?.abort();
  };

  const handleSubmit = async (submitQuery, submitParams = {}) => {
    const clean = (submitQuery || '').trim();
    if (!clean) return;

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setPhase('running');
    setMode(null);
    setPlan(null);
    setSteps([]);
    setReflection(null);
    setResult(null);
    setWarnings([]);
    setErrorMsg('');

    await streamAgentRun(
      {
        query: clean,
        params: submitParams,
        enableReflection,
      },
      {
        onPlan: (data) => {
          setMode(data.mode);
          setPlan(data.plan);
          const initSteps = (data.plan?.steps || []).map((s) => ({
            ...s,
            status: 'pending',
            summary: s.purpose,
          }));
          setSteps(initSteps);
        },
        onStepStart: (stepDef) => {
          setSteps((prev) =>
            prev.map((s) =>
              s.step_id === stepDef.step_id ? { ...s, status: 'running' } : s
            )
          );
        },
        onStepEnd: (stepRec) => {
          setSteps((prev) => {
            const exists = prev.some((s) => s.step_id === stepRec.step_id);
            if (!exists) return [...prev, stepRec];
            return prev.map((s) =>
              s.step_id === stepRec.step_id ? { ...s, ...stepRec } : s
            );
          });
        },
        onReflection: (refl) => {
          setReflection(refl);
        },
        onFinal: (finalPayload) => {
          setMode(finalPayload.mode);
          setPlan(finalPayload.plan);
          setSteps(finalPayload.steps || []);
          setReflection(finalPayload.reflection);
          setResult(finalPayload.result);
          setWarnings(finalPayload.warnings || []);
          setPhase('done');
        },
        onError: (err) => {
          if (err?.status === 401 || err?.code === 'UNAUTHORIZED') {
            setAuthRequired(true);
            setSysStatus((prev) => ({ ...(prev || {}), reachable: true, unauthorized: true }));
          }
          setErrorMsg(err?.message || '请求执行失败');
          setPhase('error');
        },
      },
      controller.signal
    );
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <div className="brand-mark" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 2L20.5 7v10L12 22 3.5 17V7L12 2z" />
              <path d="M9 12l2 2 4-4" />
            </svg>
          </div>
          <div>
            <h1>ChemSource</h1>
            <p>化工采购寻源与智能标书助手</p>
          </div>
        </div>
        <div className="status-pills">
          {isDebugMode && <span className="pill pill-debug">调试模式</span>}
          {sysStatus === null ? (
            <span className="pill">连接检查中...</span>
          ) : sysStatus.unauthorized ? (
            <span className="pill pill-err">需要访问口令</span>
          ) : sysStatus.reachable ? (
            isDebugMode ? (
              <>
                <span className="pill pill-ok">后端 8020 在线</span>
                <span className="pill">
                  {sysStatus.llm?.configured
                    ? `LLM: ${sysStatus.llm.model}`
                    : '规则引擎离线就绪'}
                </span>
                <span className="pill">
                  {sysStatus.project_a_configured ? '已配置项目 A 行情' : '未配置项目 A'}
                </span>
              </>
            ) : (
              <span className="pill pill-ok">服务已就绪</span>
            )
          ) : (
            <span className="pill pill-err">{sysStatus.error || '服务暂未连接'}</span>
          )}
        </div>
      </header>

      <main className="main-container">
        {authRequired && (
          <form className="auth-bar" onSubmit={handleSaveToken}>
            <span className="auth-label">当前服务已启用访问保护，请输入访问口令：</span>
            <input
              type="password"
              className="auth-input"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="输入访问口令"
            />
            <button type="submit" className="btn btn-primary btn-sm">验证</button>
          </form>
        )}

        <ChatInput
          query={query}
          onQueryChange={handleQueryChange}
          enableReflection={enableReflection}
          onToggleReflection={setEnableReflection}
          running={phase === 'running'}
          debugMode={isDebugMode}
          activePresetBids={presetParams}
          onClearPresetBids={() => setPresetParams({})}
          onSubmit={handleSubmit}
          onCancel={handleCancel}
        />

        {!isDebugMode && errorMsg && (
          <div className="user-error-banner">{errorMsg}</div>
        )}

        <div className={`workspace-grid ${isDebugMode ? '' : 'workspace-grid-single'}`}>
          {isDebugMode && (
            <ExecutionTrace
              phase={phase}
              mode={mode}
              plan={plan}
              steps={steps}
              reflection={reflection}
              warnings={warnings}
              errorMsg={errorMsg}
            />
          )}
          <ResultPanel result={result} phase={phase} debugMode={isDebugMode} />
        </div>
      </main>
    </div>
  );
}
