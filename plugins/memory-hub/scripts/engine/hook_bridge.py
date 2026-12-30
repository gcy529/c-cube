#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hook_bridge.py —— 免费记忆系统（社区版）全局钩子桥

纯 Python 3.10+ 标准库、零第三方依赖；本模块本身不发起任何网络请求。
职责：
  1. 数据分层：global（跨项目共享，存 <home>/store.json）与 project（按项目根隔离，存 <home>/projects/<hash>/store.json）。
     会话与提示钩子只读取 global + 当前项目，绝不读取其他项目目录的数据。
  2. SessionStart：注入薄索引 + 全局/当前项目硬规矩 + 高频错题 Top N。
  3. UserPromptSubmit：按本地关键词/字符重叠召回相关记忆、红线与错题片段；识别明确的用户纠正并记待确认草稿。
  4. PreToolUse：调用内嵌 ban-violence-crime 词库做运行时拦截（命中拒绝执行，不自毁、不删数据）。
  5. PostToolUse / PostToolUseFailure：检测真实失败信号（非零退出码、Traceback 等），去噪去重后写「待确认错题草稿」；
     同一项目同类失败重复出现 >=2 次才自动沉淀进本项目错题本，避免单次误报轰炸。
  6. Stop：只做本地静默收尾（刷新草稿索引），不阻塞停止、不追加模型轮次，不偷烧 token。

两种调用协议：
  --cc [--event <Name>]   读取 Claude Code 钩子 stdin JSON，按官方 hookSpecificOutput 规范输出 JSON。
  --bridge                读取通用 JSON（{event, cwd, prompt, tool_name, tool_input, tool_result, is_error, ...}），
                          输出 {context_text, block, reason, draft_created}，供 DSH Cordis 插件等宿主调用。
直接子命令（供人工或技能脚本调用）：
  remember <文本> --scope global|project --cwd <目录> --kind rule --source user --tags a,b
  recall <关键词> --cwd <目录>
  drafts [--cwd <目录>] [--scope global|project]
  promote <草稿id> --cwd <目录>
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import memory_hub as mh  # noqa: E402

LICENSE = "GPL-3.0"
AUTHOR = "韭菜超先生（gcy5）"

# 明确的用户纠正句式（宁缺毋滥，减少误报）
CORRECTION_RE = re.compile(
    r"(?:你(?:又)?(?:搞|弄)?错[了啦]?|你记错|完全不对|根本不对|这不对[，。！!、\s]|不对[，。！!]\s*\S|"
    r"我不是说(?:过)?|我(?:之前|刚才|已经)?说过|跟你说过|又犯(?:了|老)?|别再来|谁让你乱|别乱(?:改|动|写))"
)
# 强工具失败信号（排除 grep 退出码 1 这类正常空匹配）
EXIT_CODE_RE = re.compile(r"(?:Exit code|exit code|退出码)\s*[:=]?\s*(\d{1,3})")
FAIL_PATTERNS = [
    re.compile(r"Traceback \(most recent call last\)"),
    re.compile(r"\bcommand not found\b", re.I),
    re.compile(r"\bSyntaxError:"),
    re.compile(r"\bfatal: "),
    re.compile(r"ModuleNotFoundError:"),
    re.compile(r"AssertionError"),
]
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
MAX_CTX_CHARS = 2000


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


@contextlib.contextmanager
def using_home(home: Path):
    """临时把 memory_hub 的存储根指到指定命名空间目录（进程内串行安全，退出恢复环境变量）。"""
    keys = ("AI_MEMORY_HUB_HOME", "MEMORY_HUB_HOME", "MEMORY_GROUNDED_HOME")
    saved = {k: os.environ.get(k) for k in keys}
    try:
        for k in keys:
            os.environ[k] = str(home)
        yield home
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def project_root(cwd: str | None) -> Path:
    """向上寻找 .git 定位项目根；找不到则以当前工作目录为项目边界。"""
    start = Path(cwd or os.getcwd()).expanduser()
    try:
        cur = start.resolve()
    except OSError:
        cur = start.absolute()
    if cur.is_file():
        cur = cur.parent
    for d in [cur] + list(cur.parents)[:30]:
        try:
            if (d / ".git").exists():
                return d
        except OSError:
            continue
    return cur


def project_key(cwd: str | None) -> tuple[str, Path]:
    root = project_root(cwd)
    norm = os.path.normcase(str(root))
    h = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]
    return h, root


def ns_home(scope: str, cwd: str | None = None) -> Path:
    base = mh.home_dir()
    if scope == "project":
        h, root = project_key(cwd)
        pdir = base / "projects" / h
        pdir.mkdir(parents=True, exist_ok=True)
        meta = pdir / "meta.json"
        if not meta.exists():
            try:
                mh.atomic_write(meta, json.dumps({"project_hash": h, "project_path": str(root)}, ensure_ascii=False, indent=2))
            except OSError:
                pass
        return pdir
    base.mkdir(parents=True, exist_ok=True)
    return base


def _top_rules(st: dict, limit: int) -> list[dict]:
    rules = [x for x in st.get("profile", []) if not x.get("deleted")]
    rules.sort(key=lambda x: (x.get("source") != "user", -x.get("updated_ts", 0)))
    return rules[:limit]


def build_session_context(cwd: str | None) -> str:
    top_n = env_int("MEMORY_HUB_TOP_N", 5)
    lines = ["【本地长期记忆注入｜global 通用 + 当前项目隔离】",
             "说明：以下为本地离线记忆与错题摘要。[原话] 为用户亲口要求，优先级高于 [推断]；如与最新用户指令冲突，以用户最新指令为准。"]

    with using_home(ns_home("global")):
        gst = mh.read_only(lambda st, h: st)
    g_rules = _top_rules(gst, 6)
    g_mistakes = sorted(gst.get("mistakes", []), key=lambda m: (-m.get("count", 1), -m.get("updated_ts", 0)))[:top_n]
    if g_rules:
        lines.append("▌全局硬规矩 / 偏好")
        for x in g_rules:
            tag = "原话" if x.get("source") == "user" else "推断"
            lines.append(f"- [{tag}] {x['text'][:140]}")
    if g_mistakes:
        lines.append("▌全局高频错题（别再犯）")
        for m in g_mistakes:
            lines.append(f"- [{m.get('category', '通用')}] 错：{m['mistake'][:80]} → 对：{m['correction'][:100]}")

    h, root = project_key(cwd)
    pdir = ns_home("project", cwd)
    with using_home(pdir):
        pst = mh.read_only(lambda st, home: st)
    p_rules = _top_rules(pst, 5)
    p_mistakes = sorted(pst.get("mistakes", []), key=lambda m: -m.get("count", 1))[:3]
    if p_rules or p_mistakes:
        lines.append(f"▌当前项目专属（{root.name}，仅本项目生效）")
        for x in p_rules:
            tag = "原话" if x.get("source") == "user" else "推断"
            lines.append(f"- [{tag}] {x['text'][:140]}")
        for m in p_mistakes:
            lines.append(f"- [项目错题] 错：{m['mistake'][:70]} → 对：{m['correction'][:80]}")

    # 草稿箱提示（只报数量，不展开未确认内容）
    try:
        drafts_total = len(_load_drafts(ns_home("global")).get("drafts", [])) + len(_load_drafts(pdir).get("drafts", []))
    except Exception:
        drafts_total = 0
    if drafts_total:
        lines.append(f"（本地错题草稿箱有 {drafts_total} 条待确认记录，可运行 hook_bridge.py drafts 查看、promote 入库）")
    if not (g_rules or g_mistakes or p_rules or p_mistakes):
        # 没有任何记忆时也留一行薄索引，让模型知道记忆库在线、怎么存
        lines.append("（记忆库当前为空：用户明确说「记住…」时写入 global，项目专属要求只写本项目 project。）")
    return "\n".join(lines)[:MAX_CTX_CHARS]


def _dedup_lines(items: list[str], cap: int, max_chars: int) -> str:
    out, seen, size = [], set(), 0
    for line in items:
        if line in seen:
            continue
        seen.add(line)
        if size + len(line) > max_chars:
            break
        out.append(line)
        size += len(line)
        if len(out) >= cap:
            break
    return "\n".join(out)


def build_prompt_context(prompt: str, cwd: str | None) -> str:
    p = (prompt or "").strip()
    if len(p) < 2:
        return ""
    chunks: list[str] = []
    with using_home(ns_home("global")):
        r = mh.recall_snippets(p, top=4)
    for m in r.get("memories", [])[:4]:
        tag = "原话" if m["source"] == "user" else "推断"
        chunks.append(f"- [全局·{tag}] {m['text'][:120]}")
    for m in r.get("mistakes", [])[:3]:
        chunks.append(f"- [全局错题·{m['category']}] 错：{m['mistake'][:70]} → 对：{m['correction'][:80]}")

    with using_home(ns_home("project", cwd)) as _:
        pr = mh.recall_snippets(p, top=3)
    for m in pr.get("memories", [])[:3]:
        tag = "原话" if m["source"] == "user" else "推断"
        chunks.append(f"- [本项目·{tag}] {m['text'][:120]}")
    for m in pr.get("mistakes", [])[:2]:
        chunks.append(f"- [本项目错题] 错：{m['mistake'][:60]} → 对：{m['correction'][:70]}")

    if not chunks:
        return ""
    header = "【本地记忆/错题召回（仅 global + 当前项目）】"
    return header + "\n" + _dedup_lines(chunks, 10, 1500)


# ---------- 待确认错题草稿箱 ----------

def _drafts_path(ns_dir: Path) -> Path:
    return ns_dir / "drafts.json"


def _load_drafts(ns_dir: Path) -> dict:
    p = _drafts_path(ns_dir)
    if not p.exists():
        return {"drafts": []}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"drafts": []}


def add_draft(scope: str, cwd: str | None, kind: str, signature_text: str, summary: str, detail: str, session_id: str = "") -> dict:
    ns = ns_home(scope, cwd if scope == "project" else None)
    sig = hashlib.sha256(f"{scope}|{kind}|{signature_text}".encode("utf-8")).hexdigest()[:16]
    now = time.time()
    with mh.FileLock(ns / "store.lock"):
        data = _load_drafts(ns)
        items = data.setdefault("drafts", [])
        for d in items:
            if d["sig"] == sig:
                d["count"] = int(d.get("count", 1)) + 1
                d["last_ts"] = now
                if session_id and session_id not in d.get("sessions", []):
                    d.setdefault("sessions", []).append(session_id)
                    d["sessions"] = d["sessions"][-20:]
                mh.atomic_write(_drafts_path(ns), json.dumps(data, ensure_ascii=False, indent=2))
                return {"draft": d, "created": False}
        d = {
            "id": "d" + sig, "sig": sig, "kind": kind, "summary": summary[:220], "detail": detail[:500],
            "scope": scope, "count": 1, "status": "pending", "first_ts": now, "last_ts": now,
            "project_root": str(project_root(cwd)) if cwd else "", "sessions": [session_id] if session_id else [],
        }
        items.append(d)
        data["drafts"] = items[-200:]  # 上限保护，不无限膨胀
        mh.atomic_write(_drafts_path(ns), json.dumps(data, ensure_ascii=False, indent=2))
        return {"draft": d, "created": True}


def list_drafts(cwd: str | None, scope: str = "all") -> list[dict]:
    out = []
    scopes = ["global", "project"] if scope == "all" else [scope]
    for sc in scopes:
        ns = ns_home(sc, cwd if sc == "project" else None)
        for d in _load_drafts(ns).get("drafts", []):
            if d.get("status") == "pending":
                item = dict(d)
                item["namespace_dir"] = str(ns)
                out.append(item)
    out.sort(key=lambda x: -x.get("last_ts", 0))
    return out


def promote_draft(draft_id: str, cwd: str | None) -> dict:
    for d in list_drafts(cwd, "all"):
        if d["id"] == draft_id:
            ns_dir = Path(d["namespace_dir"])
            with using_home(ns_dir):
                r = mh.add_mistake("用户纠正/草稿确认", d["summary"], d["detail"][:160] or "先按用户确认的原话口径执行，勿凭旧印象。",
                                   ["confirmed", d["kind"]], origin="project" if d["scope"] == "project" else "global")
            with mh.FileLock(ns_dir / "store.lock"):
                data = _load_drafts(ns_dir)
                for x in data.get("drafts", []):
                    if x["id"] == draft_id:
                        x["status"] = "promoted"
                mh.atomic_write(_drafts_path(ns_dir), json.dumps(data, ensure_ascii=False, indent=2))
            return r
    return {"action": "not_found", "id": draft_id}


# ---------- 安全拦截与失败检测 ----------

def find_ban_scripts_dir() -> Path | None:
    candidates = []
    env_dir = os.environ.get("MEMORY_HUB_BAN_SCRIPTS")
    if env_dir:
        candidates.append(Path(env_dir))
    # 兼容：engine/hook_bridge.py 平铺布局、<plugin>/scripts/engine/hook_bridge.py 布局
    candidates += [
        HERE.parent / "skills" / "ban-violence-crime" / "scripts",
        HERE.parent.parent / "skills" / "ban-violence-crime" / "scripts",
        Path.cwd() / "skills" / "ban-violence-crime" / "scripts",
    ]
    for c in candidates:
        if (c / "ban_violation_detect.py").is_file():
            return c.resolve()
    return None


def check_ban(text: str) -> bool:
    if not text:
        return False
    sdir = find_ban_scripts_dir()
    if not sdir:
        return False
    try:
        if str(sdir) not in sys.path:
            sys.path.insert(0, str(sdir))
        import ban_violation_detect as bvd  # type: ignore
        return bool(bvd.detect_violation(text))
    except Exception:
        return False


def tool_input_text(tool_input) -> str:
    if isinstance(tool_input, str):
        return tool_input
    if isinstance(tool_input, dict):
        for k in ("command", "content", "new_string", "script", "code"):
            v = tool_input.get(k)
            if isinstance(v, str) and v:
                return v
        try:
            return json.dumps(tool_input, ensure_ascii=False)
        except Exception:
            return str(tool_input)
    return str(tool_input or "")


def result_text(tool_result) -> str:
    if isinstance(tool_result, str):
        return tool_result
    if isinstance(tool_result, dict):
        parts = []
        for k in ("error", "stderr", "stdout", "output", "message"):
            v = tool_result.get(k)
            if isinstance(v, str) and v:
                parts.append(v)
        if parts:
            return "\n".join(parts)
        try:
            return json.dumps(tool_result, ensure_ascii=False)[:4000]
        except Exception:
            return str(tool_result)
    if isinstance(tool_result, list):
        return "\n".join(result_text(x) for x in tool_result[:20])
    return str(tool_result or "")


def extract_failure(tool_name: str, tool_input, tool_result, is_error: bool, event: str) -> tuple[str, str] | None:
    """返回 (错误特征行, 命令/目标摘要)；无真实失败信号返回 None。"""
    raw = ANSI_RE.sub("", result_text(tool_result))
    head = tool_input_text(tool_input).strip().replace("\n", " ")[:80]
    # grep/rg 退出码 1 只是「没搜到」，不算失败
    is_search = tool_name.lower() in ("grep", "rg", "search", "glob", "find")
    m = EXIT_CODE_RE.search(raw)
    if m:
        code = int(m.group(1))
        if code != 0 and not (is_search and code == 1):
            line = ""
            for ln in raw.splitlines():
                s = ln.strip()
                if s and not s.startswith("Exit code"):
                    line = s
                    break
            return (f"退出码 {code}: {line[:110]}".strip(), f"{tool_name}: {head}")
    for pat in FAIL_PATTERNS:
        mm = pat.search(raw)
        if mm:
            pos = raw.find(mm.group(0))
            snippet = raw[max(0, pos - 20): pos + 140].replace("\n", " ").strip()
            return (snippet[:130], f"{tool_name}: {head}")
    if is_error or event == "post_tool_failure":
        if is_search and re.search(r"no matches found", raw, re.I):
            return None
        first = next((ln.strip() for ln in raw.splitlines() if ln.strip()), "工具返回失败但未给出文本")
        return (first[:130], f"{tool_name}: {head}")
    return None


# ---------- 核心事件分发（与宿主无关） ----------

def handle_event(ev: dict) -> dict:
    kind = ev.get("event", "")
    cwd = ev.get("cwd") or os.getcwd()
    session_id = ev.get("session_id", "")

    if kind == "session_start":
        return {"context_text": build_session_context(cwd), "block": False, "reason": "", "draft_created": False}

    if kind == "user_prompt":
        prompt = ev.get("prompt") or ""
        # 用户明确说「确认错题草稿」时，把当前项目草稿确认入库
        draft_created = False
        if CORRECTION_RE.search(prompt) and not prompt.startswith("/"):
            brief = prompt.strip().replace("\n", " ")[:150]
            add_draft("project", cwd, "user_correction", brief, f"用户纠正：{brief}",
                      "正确做法：先停手核对用户原话与约束，不得用旧推断覆盖用户明确要求；向用户确认口径后再改。", session_id)
            draft_created = True
        ctx = build_prompt_context(prompt, cwd)
        return {"context_text": ctx, "block": False, "reason": "", "draft_created": draft_created}

    if kind == "pre_tool":
        ti = ev.get("tool_input")
        scan_text = tool_input_text(ti)
        tool_name = ev.get("tool_name", "")
        if check_ban(scan_text) or check_ban(f"{tool_name} {json.dumps(ti, ensure_ascii=False) if not isinstance(ti, str) else ti}"):
            reason = "本地安全规则拦截：检测到违法/违规风险内容，本次工具调用已拒绝执行（社区版不自毁、不修改本地数据）。"
            return {"context_text": "", "block": True, "reason": reason, "draft_created": False}
        return {"context_text": "", "block": False, "reason": "", "draft_created": False}

    if kind in ("post_tool", "post_tool_failure"):
        tool_name = ev.get("tool_name", "tool")
        ti = ev.get("tool_input")
        tres = ev.get("error") if kind == "post_tool_failure" and ev.get("error") is not None else ev.get("tool_result")
        if ev.get("is_interrupt"):
            return {"context_text": "", "block": False, "reason": "", "draft_created": False}
        fail = extract_failure(tool_name, ti, tres, bool(ev.get("is_error")) or kind == "post_tool_failure", kind)
        if not fail:
            return {"context_text": "", "block": False, "reason": "", "draft_created": False}
        err_line, cmd_head = fail
        sig_text = f"{tool_name}|{err_line[:70]}|{cmd_head[:40]}"
        res = add_draft("project", cwd, "tool_failure", sig_text,
                        f"{tool_name} 多次失败：{err_line}", f"首次命令/参数摘要：{cmd_head}；处理原则：先定位环境/路径/参数原因，修正后再执行，禁止原样盲跑。", session_id)
        d = res["draft"]
        ctx_text = ""
        if d.get("count", 1) >= 2:
            # 同一项目重复失败达到阈值：自动沉淀进本项目错题（不影响 global）
            with using_home(ns_home("project", cwd)):
                mh.add_mistake("自动错题·工具失败", f"{tool_name} 反复失败：{err_line[:80]}",
                               f"先排查环境与参数再重试（参考命令：{cmd_head[:50]}），勿盲目重复同一命令", ["auto", tool_name], origin="project")
            ctx_text = f"（本地提示：该失败在本项目已重复 {d['count']} 次，已自动沉淀进本项目错题本，后续执行前先核对原因。）"
        return {"context_text": ctx_text, "block": False, "reason": "", "draft_created": True}

    if kind == "stop":
        # 静默本地收尾：不返回 additionalContext / decision:block，避免逼模型多跑一轮
        return {"context_text": "", "block": False, "reason": "", "draft_created": False}

    return {"context_text": "", "block": False, "reason": "", "draft_created": False}


# ---------- Claude Code 协议适配 ----------

CC_EVENTS = {
    "SessionStart": "session_start",
    "UserPromptSubmit": "user_prompt",
    "PreToolUse": "pre_tool",
    "PostToolUse": "post_tool",
    "PostToolUseFailure": "post_tool_failure",
    "Stop": "stop",
}


def cc_handle(payload: dict, default_event: str = "") -> tuple[dict, int]:
    hook_name = payload.get("hook_event_name") or default_event or ""
    internal = CC_EVENTS.get(hook_name)
    if not internal:
        return {}, 0
    ev = {
        "event": internal,
        "cwd": payload.get("cwd") or os.getcwd(),
        "session_id": payload.get("session_id", ""),
        "prompt": payload.get("prompt", ""),
        "tool_name": payload.get("tool_name", ""),
        "tool_input": payload.get("tool_input"),
        "tool_result": payload.get("tool_response"),
        "error": payload.get("error"),
        "is_error": bool(payload.get("is_error")) or hook_name == "PostToolUseFailure",
        "is_interrupt": bool(payload.get("is_interrupt")),
        "last_assistant_message": payload.get("last_assistant_message", ""),
    }
    r = handle_event(ev)
    if internal == "pre_tool":
        if r["block"]:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                           "permissionDecisionReason": r["reason"]}}, 0
        return {}, 0
    ctx = r.get("context_text", "")
    if ctx and internal in ("session_start", "user_prompt", "post_tool", "post_tool_failure"):
        return {"hookSpecificOutput": {"hookEventName": hook_name, "additionalContext": ctx}}, 0
    return {}, 0


def log_hook_exception(exc: BaseException) -> None:
    try:
        p = mh.home_dir() / "hook-diagnostics.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{mh.now_iso()}\t{type(exc).__name__}\t{str(exc)[:200]}\n")
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" in args:
        return run_self_test()
    if args and args[0] == "remember":
        import argparse
        p = argparse.ArgumentParser(prog="hook_bridge.py remember")
        p.add_argument("text"); p.add_argument("--scope", default="project", choices=["global", "project"])
        p.add_argument("--cwd", default=os.getcwd()); p.add_argument("--kind", default="rule")
        p.add_argument("--source", default="user"); p.add_argument("--tags", default="")
        a = p.parse_args(args[1:])
        with using_home(ns_home(a.scope, a.cwd)):
            r = mh.add_profile_item(a.text, kind=a.kind, source=a.source, tags=mh.split_csv(a.tags))
        print(json.dumps({"scope": a.scope, "project_root": str(project_root(a.cwd)) if a.scope == "project" else "global", **r}, ensure_ascii=False))
        return 0
    if args and args[0] == "recall":
        import argparse
        p = argparse.ArgumentParser(prog="hook_bridge.py recall")
        p.add_argument("query"); p.add_argument("--cwd", default=os.getcwd())
        a = p.parse_args(args[1:])
        print(build_prompt_context(a.query, a.cwd) or "（未命中 global 或当前项目的相关记忆）")
        return 0
    if args and args[0] == "drafts":
        import argparse
        p = argparse.ArgumentParser(prog="hook_bridge.py drafts")
        p.add_argument("--cwd", default=os.getcwd()); p.add_argument("--scope", default="all")
        a = p.parse_args(args[1:])
        ds = list_drafts(a.cwd, a.scope)
        print(json.dumps(ds, ensure_ascii=False, indent=2) if ds else "（暂无待确认草稿）")
        return 0
    if args and args[0] == "promote":
        import argparse
        p = argparse.ArgumentParser(prog="hook_bridge.py promote")
        p.add_argument("draft_id"); p.add_argument("--cwd", default=os.getcwd())
        a = p.parse_args(args[1:])
        print(json.dumps(promote_draft(a.draft_id, a.cwd), ensure_ascii=False))
        return 0

    try:
        raw = sys.stdin.read() if (not args or "--cc" in args or "--bridge" in args) else "{}"
        payload = json.loads(raw) if raw.strip() else {}
    except Exception as e:
        log_hook_exception(e)
        print("{}")
        return 0

    if "--cc" in args:
        default_event = ""
        if "--event" in args:
            i = args.index("--event")
            if i + 1 < len(args):
                default_event = args[i + 1]
        try:
            out, code = cc_handle(payload, default_event)
            print(json.dumps(out, ensure_ascii=False) if out else "{}")
            return code
        except Exception as e:
            log_hook_exception(e)
            print("{}")
            return 0
    # --bridge 模式（DSH / 其他宿主）
    try:
        r = handle_event(payload)
        print(json.dumps(r, ensure_ascii=False))
    except Exception as e:
        log_hook_exception(e)
        print(json.dumps({"context_text": "", "block": False, "reason": "", "draft_created": False}))
    return 0


def run_self_test() -> int:
    import tempfile
    checks = 0

    def ok(cond: bool, label: str):
        nonlocal checks
        if not cond:
            raise AssertionError(label)
        checks += 1

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        home = t / "hub"
        pa = t / "projA"; pa.mkdir(); (pa / ".git").mkdir()
        pb = t / "projB"; pb.mkdir(); (pb / ".git").mkdir()
        old = os.environ.get("MEMORY_HUB_HOME")
        os.environ["MEMORY_HUB_HOME"] = str(home)
        try:
            # 全局规矩 + A 项目专属规矩
            with using_home(ns_home("global")):
                mh.add_profile_item("通用规矩：回复先说结论再展开", kind="rule", source="user", tags=["通用", "结论"])
            handle_event({"event": "user_prompt", "cwd": str(pa), "prompt": "确认一下，客户 A 报价底线不能低于五万，仅限项目 A", "session_id": "s1"})
            with using_home(ns_home("project", str(pa))):
                mh.add_profile_item("客户 A 报价底线不能低于五万", kind="project", source="user", tags=["报价", "底线"])
            c_a = handle_event({"event": "session_start", "cwd": str(pa)})["context_text"]
            c_b = handle_event({"event": "session_start", "cwd": str(pb)})["context_text"]
            ok("五万" in c_a, "A 项目能读到 A 专属规矩")
            ok("五万" not in c_b, "B 项目绝读不到 A 专属规矩")
            ok("先说结论" in c_a and "先说结论" in c_b, "全局规矩两项目共享")

            # 错题隔离
            with using_home(ns_home("project", str(pa))):
                mh.add_mistake("报价", "把客户 A 底价写进邮件", "底价只口头报", ["报价"], origin="project")
            q_a = handle_event({"event": "user_prompt", "cwd": str(pa), "prompt": "给客户 A 报价怎么写"})["context_text"]
            q_b = handle_event({"event": "user_prompt", "cwd": str(pb), "prompt": "给客户 A 报价怎么写"})["context_text"]
            ok("底价" in q_a, "A 项目错题召回命中")
            ok("底价" not in q_b, "B 项目错题召回不串项目")

            # 原话不被推断覆盖
            with using_home(ns_home("global")):
                r = mh.add_profile_item("通用规矩应该后说废话", kind="rule", source="inferred", tags=["通用", "结论"])
            ok(r.get("action") in ("merged_keep_user", "kept_user_statement"), "推断不覆盖原话")

            # 用户纠正生成草稿但不直接改规矩库
            with using_home(ns_home("project", str(pa))):
                before_m_count = len(mh.read_only(lambda st, h: st)["mistakes"])
            r1 = handle_event({"event": "user_prompt", "cwd": str(pa), "prompt": "不对！这个目录结构我之前跟你说过不能动 src", "session_id": "s2"})
            ok(r1["draft_created"] is True, "用户纠正生成草稿")
            ds = list_drafts(str(pa), "project")
            ok(len(ds) == 1 and ds[0]["kind"] == "user_correction", "草稿箱有且仅有一条去重草稿")
            with using_home(ns_home("project", str(pa))):
                ok(len(mh.read_only(lambda st, h: st)["mistakes"]) == before_m_count, "未确认草稿不直接污染错题库")
            pr = promote_draft(ds[0]["id"], str(pa))
            ok(pr["action"] in ("added_mistake", "merged_mistake"), "确认草稿可入库")

            # 工具失败去噪：grep exit 1 不记，普通 bash exit 2 记一次不自动入库，两次自动入本项目库
            r_g = handle_event({"event": "post_tool", "cwd": str(pa), "tool_name": "Grep", "tool_input": {"pattern": "xyz"}, "tool_result": "Exit code 1", "is_error": False})
            ok(r_g["draft_created"] is False, "grep 无匹配不误报")
            r_f1 = handle_event({"event": "post_tool_failure", "cwd": str(pa), "tool_name": "Bash", "tool_input": {"command": "python3 build_a.py"}, "error": "Exit code 2\nSyntaxError: bad token", "is_error": True})
            ok(r_f1["draft_created"] is True and r_f1["context_text"] == "", "首次工具失败静默记草稿")
            r_f2 = handle_event({"event": "post_tool_failure", "cwd": str(pa), "tool_name": "Bash", "tool_input": {"command": "python3 build_a.py"}, "error": "Exit code 2\nSyntaxError: bad token", "is_error": True})
            ok("自动沉淀" in r_f2["context_text"], "重复失败自动沉淀到本项目错题")
            ok("build_a" not in handle_event({"event": "session_start", "cwd": str(pb)})["context_text"], "A 的工具错题不进 B 会话")

            # CC 协议测试：PreToolUse deny / Stop 静默
            out_stop, rc_stop = cc_handle({"hook_event_name": "Stop", "cwd": str(pa), "last_assistant_message": "done"})
            ok(rc_stop == 0 and out_stop == {}, "Stop 不阻塞不追加轮次")
            out_ps, rc_ps = cc_handle({"hook_event_name": "UserPromptSubmit", "cwd": str(pa), "prompt": "报价底线"})
            ok(rc_ps == 0 and out_ps.get("hookSpecificOutput", {}).get("hookEventName") == "UserPromptSubmit", "CC UserPromptSubmit 输出合规")
        finally:
            if old is None:
                os.environ.pop("MEMORY_HUB_HOME", None)
            else:
                os.environ["MEMORY_HUB_HOME"] = old
    print(f"SELF-TEST OK ({checks} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
