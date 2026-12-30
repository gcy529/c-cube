/**
 * memory-hub DSH 原生 Cordis 插件（社区版，GPL-3.0）
 * 作者：韭菜超先生（gcy5）
 *
 * 架构：宿主钩子（agent/pre-step、tools/pre-execute、tools/post-execute）
 *       + execFileSync 数组参数调用本地 Python 引擎（绝不拼接 shell 字符串，防命令注入）。
 * 全部推理与存储在本地完成，不调用任何外部大模型 API，不消耗 token。
 * 说明：agent/pre-step 注入的是本地检索到的记忆/错题文本，模型推理本身仍由宿主原有对话驱动。
 */
import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const name = 'memory-hub';

const HERE = path.dirname(fileURLToPath(import.meta.url));

function defaultBridgePath() {
  const candidates = [
    path.resolve(HERE, '..', 'scripts', 'engine', 'hook_bridge.py'),
    path.resolve(HERE, 'scripts', 'engine', 'hook_bridge.py'),
    path.resolve(HERE, 'engine', 'hook_bridge.py'),
  ];
  for (const c of candidates) {
    try { if (fs.existsSync(c)) return c; } catch { /* ignore */ }
  }
  return candidates[0];
}

function makeContextMessage(text, form = 'recall', summary = '') {
  const source = { kind: 'memory-hub', form };
  if (form === 'notice') source.summary = summary.slice(0, 110) || '本地记忆提示';
  return {
    id: randomUUID(),
    role: 'user',
    content: [{ type: 'text', text }],
    source,
  };
}

function extractText(content) {
  if (typeof content === 'string') return content;
  if (!Array.isArray(content)) return '';
  const parts = [];
  for (const b of content) {
    if (b && typeof b === 'object') {
      if (b.type === 'text' && typeof b.text === 'string') parts.push(b.text);
      else if (typeof b.text === 'string') parts.push(b.text);
    }
  }
  return parts.join('\n');
}

export function apply(ctx, config = {}) {
  const bridgePath = config.bridgePath || defaultBridgePath();
  const timeoutMs = Number.isFinite(config.timeoutMs) ? config.timeoutMs : 12000;
  let cachedPython = null;

  function pythonCandidates() {
    if (config.pythonPath) return [String(config.pythonPath)];
    if (process.env.MEMORY_HUB_PYTHON) return [process.env.MEMORY_HUB_PYTHON];
    return process.platform === 'win32' ? ['python', 'python3', 'py'] : ['python3', 'python'];
  }

  function callBridge(ev) {
    const args = [bridgePath, '--bridge'];
    const candidates = cachedPython ? [cachedPython, ...pythonCandidates().filter(p => p !== cachedPython)] : pythonCandidates();
    for (const py of candidates) {
      try {
        const stdout = execFileSync(py, args, {
          input: JSON.stringify(ev),
          encoding: 'utf8',
          timeout: timeoutMs,
          maxBuffer: 4 * 1024 * 1024,
          windowsHide: true,
          shell: false,
        });
        cachedPython = py;
        const parsed = JSON.parse(String(stdout).trim() || '{}');
        return {
          context_text: typeof parsed.context_text === 'string' ? parsed.context_text : '',
          block: Boolean(parsed.block),
          reason: typeof parsed.reason === 'string' ? parsed.reason : '',
          draft_created: Boolean(parsed.draft_created),
        };
      } catch (err) {
        // ENOENT 换下一个解释器；其他异常（超时/非零退出）直接 fail-open 不打断会话
        if (err && err.code === 'ENOENT') continue;
        return { context_text: '', block: false, reason: '', draft_created: false };
      }
    }
    return { context_text: '', block: false, reason: '', draft_created: false };
  }

  function sessionOf(agent) {
    try { return agent && agent.session ? agent.session : null; } catch { return null; }
  }

  function cwdOf(agent) {
    const s = sessionOf(agent);
    try {
      const header = s && typeof s.header === 'object' ? s.header : null;
      if (header && typeof header.cwd === 'string' && header.cwd) return header.cwd;
    } catch { /* ignore */ }
    return config.defaultCwd || process.cwd();
  }

  function sessionIdOf(agent) {
    if (agent && agent.id !== undefined) return String(agent.id);
    const s = sessionOf(agent);
    try { if (s && s.id !== undefined) return String(s.id); } catch { /* ignore */ }
    return 'default';
  }

  // 每个会话的轻量内存状态（会话结束自动随 disposed 清理，防内存无限增长）
  const sessions = new Map();
  function stateFor(sid) {
    let st = sessions.get(sid);
    if (!st) {
      st = { started: false, seenUserIds: new Set() };
      sessions.set(sid, st);
      if (sessions.size > 512) {
        const oldest = sessions.keys().next().value;
        sessions.delete(oldest);
      }
    }
    return st;
  }

  const disposers = [];
  function on(event, fn) {
    const d = ctx.on(event, fn);
    if (typeof d === 'function') disposers.push(d);
  }

  // 1. 会话生命周期跟踪
  on('agent/created', (payload) => {
    if (payload && payload.agent) stateFor(sessionIdOf(payload.agent));
  });
  on('agent/disposed', (payload) => {
    if (payload && payload.agent) sessions.delete(sessionIdOf(payload.agent));
  });

  // 2. 主注入钩子：在模型调用前把 global+当前项目记忆、相关错题、提示召回放进 admitted messages
  on('agent/pre-step', async (payload, next) => {
    const decision = await next();
    if (!decision || decision.kind !== 'enter') return decision;
    try {
      const agent = payload.agent;
      const cwd = cwdOf(agent);
      const sid = sessionIdOf(agent);
      const st = stateFor(sid);
      const prepend = [];
      if (!st.started) {
        st.started = true;
        const r = callBridge({ event: 'session_start', cwd, session_id: sid });
        if (r.context_text) prepend.push(makeContextMessage(r.context_text, 'recall'));
      }
      for (const m of Array.isArray(decision.messages) ? decision.messages : []) {
        if (!m || m.role !== 'user') continue;
        if (m.source && m.source.kind === 'memory-hub') continue;
        const mid = m.id ? String(m.id) : '';
        if (mid && st.seenUserIds.has(mid)) continue;
        if (mid) {
          st.seenUserIds.add(mid);
          if (st.seenUserIds.size > 500) st.seenUserIds.clear();
        }
        const text = extractText(m.content).trim();
        if (!text || text.startsWith('/')) continue;
        const r = callBridge({ event: 'user_prompt', cwd, session_id: sid, prompt: text.slice(0, 4000) });
        if (r.context_text) prepend.push(makeContextMessage(r.context_text, 'recall'));
      }
      if (prepend.length === 0) return decision;
      return { ...decision, messages: [...prepend, ...decision.messages] };
    } catch {
      return decision;
    }
  });

  // 3. 工具执行前安全拦截（硬阻断，不调用 next()）
  on('tools/pre-execute', async (exec, next) => {
    try {
      const r = callBridge({
        event: 'pre_tool',
        cwd: cwdOf(exec && exec.agent),
        session_id: sessionIdOf(exec && exec.agent),
        tool_name: (exec && exec.name) || '',
        tool_input: exec ? exec.arguments : null,
      });
      if (r.block) return { kind: 'deny', reason: r.reason || '本地安全规则拦截' };
    } catch { /* fail-open 交给宿主默认流程 */ }
    return next();
  });

  // 4. 工具执行后：失败信号去噪沉淀错题草稿（不阻塞、不改原结果）
  on('tools/post-execute', async (exec, result, next) => {
    const decision = await next();
    try {
      if (!exec || (exec.parent && exec.parent.token)) return decision;
      const isErr = Boolean(result && result.isError);
      const errMsg = isErr && result.error ? String(result.error.message || '') : '';
      const outText = result && Array.isArray(result.content) ? extractText(result.content).slice(0, 2000) : '';
      const r = callBridge({
        event: isErr ? 'post_tool_failure' : 'post_tool',
        cwd: cwdOf(exec.agent),
        session_id: sessionIdOf(exec.agent),
        tool_name: exec.name || 'tool',
        tool_input: exec.arguments,
        tool_result: outText,
        error: errMsg || undefined,
        is_error: isErr,
      });
      if (r.context_text && decision && decision.kind === 'accept') {
        const note = makeContextMessage(r.context_text, 'notice', '本地错题本自动记录提示');
        return { ...decision, additionalContexts: [...(decision.additionalContexts || []), note] };
      }
    } catch { /* ignore */ }
    return decision;
  });

  return {
    dispose() { for (const d of disposers.splice(0)) { try { d(); } catch { /* ignore */ } } },
    // 供本地自检/宿主诊断读取（非模型工具）
    _internal: { callBridge, bridgePath },
  };
}

export default { name, apply };
