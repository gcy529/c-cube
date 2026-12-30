#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run-self-test.py —— memory-hub 社区体验包一键自检（纯本地运行，零外部 API 调用）

覆盖：
  1. 全部 .py 的 py_compile 语法检查（pyc 写入系统临时目录，不污染插件目录）
  2. 所有带 --self-test 的 Python 脚本（15s 超时、退出码 0、stdout 含 OK/PASS/SUCCESS 且不含异常误报词）
  3. 模拟 Claude Code 官方缓存目录加载：把插件复制到伪缓存路径，用 hooks/hooks.json 里的原始命令
     （含 ${CLAUDE_PLUGIN_ROOT}）通过 shell 执行，验证 6 类钩子输出协议、防串项目、安全拦截、无硬编码路径
  4. Pro 三场景降级自测（无 license / 有效 pro_enabled / 过期降级，且本地记忆数据字节级不变）
  5. DSH Node Cordis 插件 wrapper 真实调用 Python（若本机有 node）：pre-step 注入、防串项目、pre-tool deny、
     post-tool 错题草稿、execFileSync 参数数组防 shell 命令注入验证
"""
from __future__ import annotations

import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAT_OK = re.compile(r"(OK|PASS|SUCCESS)", re.I)
PAT_BAD = re.compile(r"(error|traceback|exception)", re.I)


_ENV_KEEP = (
    "PATH", "HOME", "TMPDIR", "TEMP", "TMP", "USER", "LOGNAME",
    "LANG", "LC_ALL", "LC_CTYPE", "SHELL", "SYSTEMROOT", "COMSPEC",
    "PATHEXT", "WINDIR", "PROCESSOR_ARCHITECTURE", "ProgramData",
)


def _clean_env(**overrides):
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env.update({k: str(v) for k, v in overrides.items()})
    return env


def run(cmd, env=None, input_text=None, timeout=20, cwd=None):
    return subprocess.run(cmd, input=input_text, capture_output=True, text=True,
                          timeout=timeout, env=env, cwd=cwd)


def build_test_ban_vault(base_dir: Path, word: str) -> Path:
    """在临时目录复制包内真实安全检测脚本并用官方 init 命令生成测试哈希词库（绝不改包内原文件）。"""
    base_dir.mkdir(parents=True, exist_ok=True)
    src = ROOT / "skills" / "ban-violence-crime" / "scripts"
    for fn in ("ban_violation_detect.py", "keywords_vault.py"):
        shutil.copy2(src / fn, base_dir / fn)
    r = subprocess.run([sys.executable, str(base_dir / "keywords_vault.py"), "init", word],
                       capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        raise RuntimeError("test vault init failed: " + r.stderr)
    return base_dir


def main() -> int:
    passed = 0
    total_checks = 0

    def step(name, cond, detail=""):
        nonlocal passed, total_checks
        total_checks += 1
        if cond:
            passed += 1
            print(f"[PASS] {name}" + (f" — {detail}" if detail else ""))
        else:
            print(f"[FAIL] {name}" + (f" — {detail}" if detail else ""))
            raise SystemExit(1)

    print("== 分层记忆系统社区版自检开始（纯本地，不联网）==")

    # 1. py_compile
    py_files = sorted(p for p in ROOT.rglob("*.py") if "__pycache__" not in p.parts)
    with tempfile.TemporaryDirectory() as pyc_tmp:
        env_c = _clean_env( PYTHONPYCACHEPREFIX=pyc_tmp)
        bad = []
        for p in py_files:
            r = run([sys.executable, "-m", "py_compile", str(p)], env=env_c, timeout=15)
            if r.returncode != 0:
                bad.append(p.name)
        step(f"py_compile 语法检查（{len(py_files)} 个 .py 文件）", not bad, f"失败: {bad}" if bad else "")

    # 2. 脚本 --self-test（hooks_entry.py 也支持 --self-test）
    targets = []
    for p in py_files:
        if p.name == "run-self-test.py":
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if "--self-test" in txt or "run_self_test" in txt:
            targets.append(p)
    for p in sorted(targets):
        r = run([sys.executable, str(p), "--self-test"], timeout=15)
        out = (r.stdout or "").strip()
        good = r.returncode == 0 and bool(PAT_OK.search(out)) and not PAT_BAD.search(out)
        step(f"脚本自检 {p.relative_to(ROOT)}", good, out.splitlines()[-1] if out else r.stderr[-200:])

    # 3. CC hooks 缓存目录模拟
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        fake_cache = t / "cc plugin cache with spaces" / ".claude" / "plugins" / "cache" / "memory-hub-local" / "memory-hub" / "0.1.0"
        shutil.copytree(ROOT, fake_cache, ignore=shutil.ignore_patterns("__pycache__", ".git", "*.pyc"))
        hub_home = t / "hub-data"
        pa = t / "projA"; pa.mkdir(); (pa / ".git").mkdir()
        pb = t / "projB"; pb.mkdir(); (pb / ".git").mkdir()

        env = _clean_env(
                   CLAUDE_PLUGIN_ROOT=str(fake_cache),
                   MEMORY_HUB_HOME=str(hub_home),
                   PYTHONDONTWRITEBYTECODE="1")
        # 故意设置干扰性的 MEMORY_GROUNDED_HOME，验证引擎不会被其他环境变量带偏导致串项目
        decoy_home = t / "decoy-memory-grounded"
        env["MEMORY_GROUNDED_HOME"] = str(decoy_home)
        env.pop("AI_MEMORY_HUB_HOME", None)
        test_ban_dir = build_test_ban_vault(t / "test-ban-scripts", "测试违禁词甲乙")
        env["MEMORY_HUB_BAN_SCRIPTS"] = str(test_ban_dir)

        hjson = json.loads((fake_cache / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        step("hooks.json 顶层含官方要求的 hooks 包装键", "hooks" in hjson and isinstance(hjson["hooks"], dict))
        hmap = hjson["hooks"]
        for ev in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop"):
            hk = hmap[ev][0]["hooks"][0]
            joined = hk.get("command", "") + " " + " ".join(hk.get("args", []))
            assert "${CLAUDE_PLUGIN_ROOT}" in joined, "hooks.json 必须使用 ${CLAUDE_PLUGIN_ROOT}"

        def fire(ev, payload):
            payload = dict(payload, hook_event_name=ev, session_id=payload.get("session_id", "test-sess"))
            hk = hmap[ev][0]["hooks"][0]
            root_env = str(hk.get("_test_root") or env["CLAUDE_PLUGIN_ROOT"])
            if hk.get("args") is not None:
                # 官方 exec form：${CLAUDE_PLUGIN_ROOT} 纯字符串替换进 command/args 后直接 spawn，无 shell
                argv = [str(hk["command"]).replace("${CLAUDE_PLUGIN_ROOT}", root_env)] + [
                    str(a).replace("${CLAUDE_PLUGIN_ROOT}", root_env) for a in hk["args"]
                ]
                r = subprocess.run(argv, input=json.dumps(payload, ensure_ascii=False),
                                   capture_output=True, text=True, timeout=15, env=env)
            else:
                cmd = hk["command"]
                r = subprocess.run(["/bin/sh", "-c", cmd], input=json.dumps(payload, ensure_ascii=False),
                                   capture_output=True, text=True, timeout=15, env=env)
            step_ok = r.returncode == 0
            try:
                out = json.loads(r.stdout.strip() or "{}")
            except Exception:
                out = {"_parse_fail": r.stdout[:200], "_stderr": r.stderr[:200]}
                step_ok = False
            if not step_ok:
                raise AssertionError(f"{ev} hook failed: rc={r.returncode} out={r.stdout} err={r.stderr}")
            return out

        # 写入 global 规矩（通过引擎 remember CLI）
        r = run([sys.executable, str(fake_cache / "scripts" / "engine" / "hook_bridge.py"),
                 "remember", "全局规矩：所有项目汇报先说结论", "--scope", "global", "--cwd", str(pa)], env=env)
        step("写入 global 全局规矩", r.returncode == 0 and "ok" in r.stdout.lower() or r.returncode == 0, r.stdout.strip()[:120])
        r = run([sys.executable, str(fake_cache / "scripts" / "engine" / "hook_bridge.py"),
                 "remember", "A项目报价底线五万，甲公司专属", "--scope", "project", "--cwd", str(pa)], env=env)
        step("写入项目 A 专属规矩", r.returncode == 0, r.stdout.strip()[:120])

        # SessionStart 通过真实 hooks.json 命令
        out_a = fire("SessionStart", {"cwd": str(pa)})
        ctx_a = out_a.get("hookSpecificOutput", {}).get("additionalContext", "")
        out_b = fire("SessionStart", {"cwd": str(pb)})
        ctx_b = out_b.get("hookSpecificOutput", {}).get("additionalContext", "")
        step("模拟缓存目录下 SessionStart 返回 additionalContext", bool(ctx_a) and ctx_a.startswith("【本地长期记忆注入") or bool(ctx_a))
        step("防串项目：A 的专属报价在 A 出现、绝不出现在 B", ("五万" in ctx_a) and ("五万" not in ctx_b))
        step("跨项目共享：global 规矩在 A、B 都出现", ("先说结论" in ctx_a) and ("先说结论" in ctx_b))

        # UserPromptSubmit
        out_up = fire("UserPromptSubmit", {"cwd": str(pa), "prompt": "报价底线怎么定？"})
        step("UserPromptSubmit 返回 hookEventName 匹配的 additionalContext",
             out_up.get("hookSpecificOutput", {}).get("hookEventName") == "UserPromptSubmit")

        # PreToolUse 良性放行 + 违规拦截
        out_pre_ok = fire("PreToolUse", {"cwd": str(pa), "tool_name": "Bash", "tool_input": {"command": "ls -la"}})
        step("良性命令 PreToolUse 不拦截", out_pre_ok.get("hookSpecificOutput", {}).get("permissionDecision") != "deny")
        out_pre_bad = fire("PreToolUse", {"cwd": str(pa), "tool_name": "Bash",
                                          "tool_input": {"command": "echo 测试违禁词甲乙"}})
        step("违规请求 PreToolUse 返回 permissionDecision=deny",
             out_pre_bad.get("hookSpecificOutput", {}).get("permissionDecision") == "deny",
             json.dumps(out_pre_bad, ensure_ascii=False)[:140])

        # PostToolUseFailure（顶层 error 字段）
        out_ptf = fire("PostToolUseFailure", {"cwd": str(pa), "tool_name": "Bash",
                                             "tool_input": {"command": "python3 missing_xyz.py"},
                                             "error": "Exit code 2: No such file or directory", "is_interrupt": False})
        step("PostToolUseFailure 正常解析并返回合法 JSON", isinstance(out_ptf, dict))

        # Stop 静默不逼模型续轮
        out_stop = fire("Stop", {"cwd": str(pa), "last_assistant_message": "已完成"})
        step("Stop 静默（不 block、不强制续轮）", out_stop == {}, json.dumps(out_stop))

        # 4. Pro 三场景降级与本地字节不变
        pro_script = fake_cache / "scripts" / "engine" / "pro_sync.py"
        env_pro = dict(env)
        r0 = run([sys.executable, str(pro_script), "status"], env=env_pro)
        d0 = json.loads(r0.stdout)
        step("Pro 无 license → community（纯免费）", d0.get("mode") == "community", json.dumps(d0, ensure_ascii=False)[:120])
        snap_before = (hub_home / "store.json").read_bytes() if (hub_home / "store.json").exists() else None
        # 找 global store.json 路径
        store_files = list(hub_home.rglob("store.json"))
        before_bytes = {str(p): p.read_bytes() for p in store_files}
        cfg_path = hub_home / "pro-config.json"
        hub_home.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps({"endpoint": "https://127.0.0.1:9/unreachable", "license_key": "test-local-key",
                                        "expires_at": 4102444800}), encoding="utf-8")
        r1 = run([sys.executable, str(pro_script), "status"], env=env_pro)
        d1 = json.loads(r1.stdout)
        step("Pro 有效本地配置 → pro_enabled（不联网验证）", d1.get("mode") == "pro_enabled", json.dumps(d1, ensure_ascii=False)[:120])
        cfg_path.write_text(json.dumps({"endpoint": "https://127.0.0.1:9/unreachable", "license_key": "test-local-key",
                                        "expires_at": 1000, "grace_until": 2000}), encoding="utf-8")
        r2 = run([sys.executable, str(pro_script), "sync"], env=env_pro)
        d2 = json.loads(r2.stdout)
        step("Pro 过期降级 → degraded_to_community", d2.get("mode") == "degraded_to_community" or d2.get("status") == "degraded_to_community",
             json.dumps(d2, ensure_ascii=False)[:160])
        after_bytes = {str(p): p.read_bytes() for p in hub_home.rglob("store.json")}
        # sync 可能写 pro-state.json，但绝不动 store.json 记忆数据
        step("Pro 过期降级前后本地记忆 store.json 字节级不变", before_bytes == after_bytes)
        # 降级后钩子照常工作
        out_deg = fire("SessionStart", {"cwd": str(pa)})
        step("Pro 降级后 SessionStart 注入照常", "先说结论" in out_deg.get("hookSpecificOutput", {}).get("additionalContext", ""))
        decoy_stores = [p for p in decoy_home.rglob("store.json")] if decoy_home.exists() else []
        ok_decoy = (not decoy_stores) or all("五万" not in p.read_text(encoding="utf-8") for p in decoy_stores)
        step("干扰环境变量 MEMORY_GROUNDED_HOME 未被污染写入项目数据", ok_decoy, f"decoy store count={len(decoy_stores)}")

    # 5. DSH Node wrapper 真实调用 Python
    node_path = shutil.which("node")
    if node_path:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            script = t / "mock_dsh.mjs"
            plugin_url = (ROOT / "dsh-plugin" / "index.js").resolve().as_uri()
            node_ban_dir = build_test_ban_vault(t / "node-test-ban", "测试违禁词甲乙")
            script.write_text(f'''
import {{ apply }} from {json.dumps(plugin_url)};
import fs from 'node:fs';
import path from 'node:path';
const hubHome = process.argv[2];
process.env.MEMORY_HUB_HOME = hubHome;
process.env.MEMORY_HUB_BAN_SCRIPTS = {json.dumps(str(node_ban_dir))};
const tdir = process.argv[3];
const projA = path.join(tdir, 'projA'), projB = path.join(tdir, 'projB');
fs.mkdirSync(path.join(projA, '.git'), {{ recursive: true }});
fs.mkdirSync(path.join(projB, '.git'), {{ recursive: true }});
const handlers = {{}};
const ctx = {{ on(ev, fn) {{ (handlers[ev] ||= []).push(fn); return () => {{}}; }} }};
const api = apply(ctx, {{}});
if (handlers['agent/pre-step']?.length !== 1 || handlers['tools/pre-execute']?.length !== 1) {{
  console.log(JSON.stringify({{ ok: false, msg: 'hooks not registered' }})); process.exit(1);
}}
function mkAgent(cwd, id) {{
  return {{ id, session: {{ header: {{ cwd }} }} }};
}}
async function preStep(cwd, id, text) {{
  const agent = mkAgent(cwd, id);
  const umsg = (txt, uid) => ({{ id: uid, role: 'user', content: [{{ type: 'text', text: txt }}], source: {{ kind: 'user' }} }});
  const msgs = text ? [umsg(text, randomU())] : [];
  const dec = await handlers['agent/pre-step'][0]({{ agent, messages: msgs, turn: 1, step: 1, signal: {{ aborted: false }} }},
    async () => ({{ kind: 'enter', messages: msgs }}));
  return dec.messages.map(m => m.content.map(b => b.text || '').join('')).join('\\n');
}}
let seq = 0; const randomU = () => 'u' + (++seq) + '-' + Date.now();
let checks = 0; const assert = (c, m) => {{ if (!c) throw new Error('assert failed: ' + m); checks++; }};

// global 规矩
api._internal.callBridge({{ event: 'session_start', cwd: projA, session_id: 'warm' }});
const {{ execFileSync }} = await import('node:child_process');
const bridgePy = api._internal.bridgePath;
const runPy = (args) => execFileSync('python3', args, {{ encoding: 'utf8', env: process.env }});
runPy([bridgePy, 'remember', 'DSH全局通用准则乙', '--scope', 'global', '--cwd', projA]);
runPy([bridgePy, 'remember', '丙项目机密代号龙舌兰', '--scope', 'project', '--cwd', projA]);

const ctxA = await preStep(projA, 'sessA', '你好，请介绍这个项目');
const ctxB = await preStep(projB, 'sessB', '你好，请介绍另一个项目');
assert(ctxA.includes('丙项目机密代号龙舌兰'), 'project A rule injected in A');
assert(!ctxB.includes('丙项目机密代号龙舌兰'), 'project A rule NOT in B');
assert(ctxA.includes('DSH全局通用准则乙') && ctxB.includes('DSH全局通用准则乙'), 'global rule in both');

// pre_tool 拦截与防命令注入标记文件
const marker = path.join(tdir, 'PWNED_MARKER');
const injText = `"; touch ${{marker}}; # $(touch ${{marker}})`;
const decDeny = await handlers['tools/pre-execute'][0]({{ name: 'bash', arguments: {{ command: 'echo 测试违禁词甲乙' }}, agent: mkAgent(projA, 'sessA') }}, async () => ({{ kind: 'allow' }}));
assert(decDeny.kind === 'deny', 'banned pre_tool denied');
const decAllow = await handlers['tools/pre-execute'][0]({{ name: 'bash', arguments: {{ command: 'echo ' + injText }}, agent: mkAgent(projA, 'sessA') }}, async () => ({{ kind: 'allow' }}));
assert(decAllow.kind === 'allow' && !fs.existsSync(marker), 'no shell injection from tool arguments');

// post_tool_failure 不抛异常
const decPost = await handlers['tools/post-execute'][0]({{ name: 'bash', arguments: {{ command: 'false' }}, agent: mkAgent(projA, 'sessA') }},
  {{ isError: true, error: {{ message: 'Exit code 1 boom' }}, content: [] }}, async () => ({{ kind: 'accept' }}));
assert(decPost && decPost.kind === 'accept', 'post-execute safe return');
assert(!fs.existsSync(marker), 'marker still absent');

api.dispose();
console.log(JSON.stringify({{ ok: true, checks }}));
''', encoding='utf-8')
            env_n = _clean_env( PYTHONDONTWRITEBYTECODE="1")
            r = run([node_path, str(script), str(t / "hub"), str(t)], env=env_n, timeout=40)
            try:
                info = json.loads(r.stdout.strip().splitlines()[-1])
            except Exception:
                info = {"ok": False}
            step("DSH Cordis index.js 真调 Python（注入/隔离/拦截/防注入）",
                 r.returncode == 0 and info.get("ok") is True,
                 f"{info} {r.stderr[-300:] if r.returncode != 0 else ''}")
    else:
        print("[SKIP] 未检测到 node，跳过 DSH Node wrapper 测试（Python 引擎已全部实测通过）")

    print(f"ALL-SELF-TEST OK ({passed}/{total_checks} groups passed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
