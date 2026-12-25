/**
 * 封装二期 Agent 后端接口与 SSE 流式事件解析。
 * 所有异常均有友好中文兜底提示，避免页面崩溃。
 */

const TOKEN_STORAGE_KEY = 'chemprocure_api_token';

export function getSavedToken() {
  try {
    return window.sessionStorage.getItem(TOKEN_STORAGE_KEY) || '';
  } catch {
    return '';
  }
}

export function saveToken(token) {
  try {
    if (token) {
      window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

function authHeaders(extra = {}) {
  const token = getSavedToken();
  return token ? { ...extra, 'X-API-Token': token } : { ...extra };
}

export async function fetchAgentStatus() {
  try {
    const resp = await fetch('/api/agent/status', {
      headers: authHeaders(),
    });
    if (resp.status === 401) {
      return { reachable: true, unauthorized: true, error: '需要访问口令验证' };
    }
    if (!resp.ok) {
      return { reachable: false, error: `服务响应状态 ${resp.status}` };
    }
    const data = await resp.json();
    return { reachable: true, unauthorized: false, ...data };
  } catch {
    return {
      reachable: false,
      unauthorized: false,
      error: '服务暂未连接',
    };
  }
}

function dispatchFrame(rawBlock, handlers) {
  const lines = rawBlock.split('\n');
  let eventName = 'message';
  const dataLines = [];

  for (const line of lines) {
    if (line.startsWith('event:')) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trim());
    }
  }

  if (!dataLines.length) return;

  let payload;
  try {
    payload = JSON.parse(dataLines.join('\n'));
  } catch {
    handlers.onError?.({
      code: 'PARSE_ERROR',
      message: '流式事件解析失败，请稍后重试',
    });
    return;
  }

  switch (eventName) {
    case 'plan':
      handlers.onPlan?.(payload);
      break;
    case 'step_start':
      handlers.onStepStart?.(payload);
      break;
    case 'step_end':
      handlers.onStepEnd?.(payload);
      break;
    case 'reflection':
      handlers.onReflection?.(payload);
      break;
    case 'final':
      handlers.onFinal?.(payload);
      break;
    case 'error':
      handlers.onError?.(payload);
      break;
    default:
      break;
  }
}

export async function streamAgentRun(
  { query, params = {}, enableReflection = true },
  handlers = {},
  signal
) {
  let resp;
  try {
    resp = await fetch('/api/agent/stream', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({
        query,
        params,
        enable_reflection: enableReflection,
      }),
      signal,
    });
  } catch (err) {
    if (err?.name === 'AbortError') {
      handlers.onError?.({ code: 'ABORTED', message: '已取消本次执行' });
      return;
    }
    handlers.onError?.({
      code: 'NETWORK_ERROR',
      message: '无法连接后端服务，请确认 8020 端口已启动',
    });
    return;
  }

  if (!resp.ok) {
    if (resp.status === 401) {
      handlers.onError?.({
        code: 'UNAUTHORIZED',
        status: 401,
        message: '接口已开启访问鉴权，请先输入访问口令。',
      });
      return;
    }
    let msg = `请求失败（HTTP ${resp.status}）`;
    try {
      const errJson = await resp.json();
      if (errJson?.detail) {
        msg = typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail);
      }
    } catch {
      // 保留默认状态码提示
    }
    handlers.onError?.({ code: 'HTTP_ERROR', message: msg });
    return;
  }

  if (!resp.body) {
    handlers.onError?.({
      code: 'STREAM_UNSUPPORTED',
      message: '当前浏览器不支持流式读取',
    });
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      buffer = buffer.replace(/\r\n/g, '\n');

      let idx;
      while ((idx = buffer.indexOf('\n\n')) !== -1) {
        const block = buffer.slice(0, idx).trim();
        buffer = buffer.slice(idx + 2);
        if (block) {
          dispatchFrame(block, handlers);
        }
      }
    }

    const tail = buffer.replace(/\r\n/g, '\n').trim();
    if (tail) {
      dispatchFrame(tail, handlers);
    }
  } catch (err) {
    if (err?.name === 'AbortError') {
      handlers.onError?.({ code: 'ABORTED', message: '已取消本次执行' });
    } else {
      handlers.onError?.({
        code: 'STREAM_INTERRUPTED',
        message: '流式传输意外中断，请检查后端服务状态后重试',
      });
    }
  }
}
