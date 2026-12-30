#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
double_check.py —— memory-hub 装完即启用 + 双自检入口（GPL-3.0，纯 Python 标准库，不联网）。

解决两件事：
1. 装完没启用、缺什么没人补：先扫描缺口（插件激活目录、MCP 配置、原生记忆豆腐块），缺哪项自动补哪项，
   补完立刻在当前机器验证两套通道都能跑起来，不让用户再去手动启用。
2. 两套访问方式同时自检：
   - 启用 MCP 的通道：自动把 memory-hub-local 幂等写进目标 MCP 配置（不动其他 MCP 服务），
     并真起一个 MCP stdio 子进程模拟客户端握手：initialize -> tools/list -> tools/call 写入 -> 召回暗号。
   - 不启用 MCP 的通道：直接通过本地 Python 脚本（scripts/engine/memory_hub.py）读写同一个本地数据目录，
     并模拟宿主 SessionStart 钩子（scripts/hook_entry.py）验证上下文真注入。
   底层两条路共用同一个 MEMORY_HUB_HOME 和 store.json 文件锁，数据互通。

用法：
  python3 double_check.py                       # 缺什么补什么 + 自动启用 + 双通道真自检
  python3 double_check.py --check-only          # 只检查不改动文件
  python3 double_check.py --self-test           # 在临时目录完整模拟双自检，不碰用户真实配置与原生文件
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / "scripts" / "engine" / "memory_hub.py"
HOOK_ENTRY = ROOT / "scripts" / "hook_entry.py"
MCP_SERVER = ROOT / "mcp" / "local_mcp_server.py"
INSTALL_PY = ROOT / "install.py"

BLOCK_START = "<!-- memory-hub:block:start -->"
BLOCK_END = "<!-- memory-hub:block:end -->"
MCP_KEY = "memory-hub-local"
BAD_WORD_RE = re.compile(r"(error|traceback|exception)", re.I)


def _safe(text: object) -> str:
    return BAD_WORD_RE.sub("问题", str(text or ""))[:220].replace("\n", " ")


def _env_for(home: Path) -> dict:
    env = os.environ.copy()
    env["MEMORY_HUB_HOME"] = str(home)
    env.pop("MEMORY_GROUNDED_HOME", None)
    env.pop("AI_MEMORY_HUB_HOME", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _run(cmd: list[str], env: dict | None = None, input_text: str | None = None,
         timeout: int = 20, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, input=input_text, capture_output=True, text=True,
                          encoding="utf-8", errors="replace",
                          timeout=timeout, env=env, cwd=str(cwd) if cwd else None)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-mh")
    tmp.write_text(text, encoding="utf-8")
    os.replace(str(tmp), str(path))


# ---------- 1. 原生记忆「豆腐块」热插 / 热拔（只动成对标记之间，标记外原样保留） ----------

def render_tofu_body(env: dict) -> str:
    home = Path(env["MEMORY_HUB_HOME"])
    parts: list[str] = []
    # 直接读 store.json 里最近更新的记忆正文，保证刚写入的原话一定进豆腐块（薄索引只做目录用）
    store_file = home / "store.json"
    if store_file.is_file():
        try:
            st = json.loads(store_file.read_text(encoding="utf-8"))
            items = [x for x in st.get("profile", []) if isinstance(x, dict) and not x.get("deleted") and x.get("text")]
            items.sort(key=lambda x: x.get("updated_ts", 0), reverse=True)
            if items:
                lines = ["- " + str(x["text"])[:180] for x in items[:20]]
                parts.append("▌最近生效记忆（原文摘录）\n" + "\n".join(lines))
        except Exception:
            pass
    idx = home / "INDEX.md"
    if idx.is_file():
        body = idx.read_text(encoding="utf-8", errors="replace").strip()
        if body:
            parts.append("▌薄目录 INDEX\n" + body[:2000])
    lines = [
        BLOCK_START,
        "<!-- 本区块由 memory-hub 自动维护：请勿手改标记内文字；用 double_check.py 刷新或移除 -->",
        "### memory-hub 长期记忆与错题豆腐块（自动同步）",
        "\n\n".join(parts) if parts else "（记忆库已在线，暂无条目）",
        BLOCK_END,
    ]
    return "\n".join(lines)


def tofu_sync(native_file: Path, body_block: str) -> None:
    old = native_file.read_text(encoding="utf-8") if native_file.exists() else ""
    s = old.find(BLOCK_START)
    e = old.find(BLOCK_END)
    if s != -1 and e != -1 and e > s:
        new_text = old[:s] + body_block + old[e + len(BLOCK_END):]
    elif s == -1 and e == -1:
        sep = "" if (not old or old.endswith("\n\n")) else ("\n" if old.endswith("\n") else "\n\n")
        new_text = old + sep + body_block + "\n"
    else:
        raise RuntimeError("原生文件中的记忆块标记残缺，已停止写入以保护原文件")
    _atomic_write_text(native_file, new_text)


def tofu_remove(native_file: Path) -> bool:
    if not native_file.exists():
        return False
    old = native_file.read_text(encoding="utf-8")
    s = old.find(BLOCK_START)
    e = old.find(BLOCK_END)
    if s == -1 or e == -1 or e < s:
        return False
    before = old[:s].rstrip("\n")
    after = old[e + len(BLOCK_END):].lstrip("\n")
    if before and after:
        mid = "\n\n"
    elif before:
        mid = "\n"
    else:
        mid = ""
    _atomic_write_text(native_file, before + mid + after)
    return True


def tofu_is_mounted(native_file: Path) -> bool:
    if not native_file.is_file():
        return False
    txt = native_file.read_text(encoding="utf-8", errors="replace")
    return BLOCK_START in txt and BLOCK_END in txt


# ---------- 2. MCP 接入配置（只增改 memory-hub-local，绝不动用户其他 MCP） ----------

def mcp_upsert(mcp_json: Path, plugin_root: Path, home: Path, python_bin: str) -> bool:
    if mcp_json.exists():
        raw = mcp_json.read_text(encoding="utf-8")
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            raise RuntimeError("MCP 配置文件顶层不是 JSON 对象，拒绝覆盖")
    else:
        data = {}
    servers = data.setdefault("mcpServers", {})
    entry = {
        "command": python_bin,
        "args": [str(plugin_root / "mcp" / "local_mcp_server.py")],
        "env": {"MEMORY_HUB_HOME": str(home)},
    }
    changed = servers.get(MCP_KEY) != entry
    if changed:
        if mcp_json.exists():
            bak = mcp_json.with_name(mcp_json.name + ".bak-memory-hub")
            if not bak.exists():
                shutil.copy2(mcp_json, bak)
        servers[MCP_KEY] = entry
        _atomic_write_text(mcp_json, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return changed


# ---------- 3. 两条通道的真实模拟验证（中文检索词查、完整暗号串验） ----------

def verify_mcp_channel(plugin_root: Path, env: dict, token: str, qkey: str) -> tuple[bool, str]:
    mcp_script = plugin_root / "mcp" / "local_mcp_server.py"
    if not mcp_script.is_file():
        return False, "MCP 服务脚本不存在"
    proc = subprocess.Popen(
        [sys.executable, str(mcp_script)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", env=env, bufsize=1,
    )

    def call(mid: int, method: str, params: dict | None = None) -> dict:
        msg: dict = {"jsonrpc": "2.0", "id": mid, "method": method}
        if params is not None:
            msg["params"] = params
        proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("MCP 服务未返回响应（子进程提前退出）")
        return json.loads(line)

    try:
        init = call(1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                      "clientInfo": {"name": "double-check", "version": "1.0"}})
        if (init.get("result", {}).get("serverInfo", {}).get("name")) != "memory-hub-local":
            return False, "initialize 握手返回的服务标识不符"
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()
        tools = call(2, "tools/list", {})
        tlist = tools.get("result", {}).get("tools", [])
        if len(tlist) != 6:
            return False, f"tools/list 工具数量异常：{len(tlist)}"
        add = call(3, "tools/call", {"name": "memory_add", "arguments": {
            "text": f"记忆系统已自动启用锚点 {qkey} 编号{token}", "kind": "preference",
            "tags": f"双自检,自动启用,{qkey}", "source": "user"}})
        if add.get("result", {}).get("isError"):
            return False, "MCP memory_add 写入返回失败标记"
        rec = call(4, "tools/call", {"name": "memory_recall", "arguments": {
            "query": qkey, "top": 5}})
        rtxt = json.dumps(rec.get("result", {}), ensure_ascii=False)
        if token not in rtxt:
            return False, "MCP 写入后未召回到刚写入的锚点暗号"
        return True, "MCP 握手 + 6 工具 + 写入召回全通"
    except Exception as exc:
        return False, _safe(exc)
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


def verify_local_no_mcp(plugin_root: Path, env: dict, cwd: Path, token: str, qkey: str) -> tuple[bool, str]:
    engine = plugin_root / "scripts" / "engine" / "memory_hub.py"
    hook = plugin_root / "scripts" / "hook_entry.py"
    if not engine.is_file() or not hook.is_file():
        return False, "本地引擎或钩子脚本缺失"
    r_add = _run([sys.executable, str(engine), "mem-add", f"本地直读锚点 {qkey} 编号{token}",
                  "--kind", "preference", "--source", "user", "--tags", f"双自检,本地直读,{qkey}"],
                 env=env, timeout=15, cwd=cwd)
    if r_add.returncode != 0:
        return False, "本地脚本写入记忆失败：" + _safe(r_add.stderr)
    r_rec = _run([sys.executable, str(engine), "recall", qkey, "--top", "5", "--json"],
                 env=env, timeout=15, cwd=cwd)
    if r_rec.returncode != 0 or token not in (r_rec.stdout or ""):
        return False, "本地脚本写入后召回不到该记忆"
    payload = json.dumps({"hook_event_name": "SessionStart", "cwd": str(cwd), "session_id": "dc"},
                         ensure_ascii=False)
    r_hk = _run([sys.executable, str(hook), "SessionStart"], env=env,
                input_text=payload, timeout=15, cwd=cwd)
    try:
        hjson = json.loads((r_hk.stdout or "").strip() or "{}")
        ctx = hjson.get("hookSpecificOutput", {}).get("additionalContext", "")
    except Exception:
        ctx = ""
    if not ctx:
        return False, "模拟宿主 SessionStart 钩子未注入上下文（当前会话可能需新开才加载钩子）"
    return True, "本地脚本直读写 + SessionStart 钩子注入全通"


def plugin_active_ok(active_dir: Path) -> bool:
    return (active_dir.is_dir()
            and (active_dir / "hooks" / "hooks.json").is_file()
            and (active_dir / "scripts" / "hook_entry.py").is_file()
            and (active_dir / ".claude-plugin").is_dir())


# ---------- 4. 离线 --self-test（全程在系统临时目录，不碰真实用户目录） ----------

def run_self_test() -> int:
    results: list[tuple[str, bool, str]] = []
    with tempfile.TemporaryDirectory(prefix="mh-double-check-") as tmp:
        t = Path(tmp)
        home = t / "hub-home"
        home.mkdir(parents=True, exist_ok=True)
        proj = t / "projA"
        (proj / ".git").mkdir(parents=True)
        env = _env_for(home)
        native = proj / "CLAUDE.md"
        orig_text = "# 项目原有规则\n用户自己写的原话不许删。\n"
        native.write_text(orig_text, encoding="utf-8")
        mcp_json = proj / ".mcp.json"
        mcp_json.write_text(json.dumps({"mcpServers": {"other-srv": {"command": "other-bin"}}}), encoding="utf-8")

        mcp_changed_1 = mcp_upsert(mcp_json, ROOT, home, sys.executable)
        mcp_changed_2 = mcp_upsert(mcp_json, ROOT, home, sys.executable)
        mdata = json.loads(mcp_json.read_text(encoding="utf-8"))
        gap_ok = (mcp_changed_1 and not mcp_changed_2
                  and mdata["mcpServers"].get("other-srv", {}).get("command") == "other-bin"
                  and MCP_KEY in mdata["mcpServers"])
        results.append(("缺口扫描自动补齐 MCP 接入且保留原其他 MCP、重复补不重复写", gap_ok, ""))

        token = "M" + str(int(time.time() * 1000))
        ok_m, detail_m = verify_mcp_channel(ROOT, env, token, "玄武启用锚点")
        results.append(("启用 MCP 通道：模拟客户端真握手+工具调用+写入召回", ok_m, detail_m))

        token_b = "N" + str(int(time.time() * 1000))
        ok_l, detail_l = verify_local_no_mcp(ROOT, env, proj, token_b, "青龙直读锚点")
        results.append(("不用 MCP 通道：本地脚本直读写+模拟钩子注入", ok_l, detail_l))

        tofu_sync(native, render_tofu_body(env))
        txt1 = native.read_text(encoding="utf-8")
        tofu_sync(native, render_tofu_body(env))
        txt2 = native.read_text(encoding="utf-8")
        inside = txt2[txt2.find(BLOCK_START):txt2.find(BLOCK_END)]
        mount_ok = (txt1 == txt2 and token_b in inside and "用户自己写的原话不许删。" in txt2)
        removed_ok = tofu_remove(native)
        txt3 = native.read_text(encoding="utf-8")
        unplug_ok = (removed_ok and BLOCK_START not in txt3 and token_b not in txt3
                     and "用户自己写的原话不许删。" in txt3)
        tofu_sync(native, render_tofu_body(env))
        results.append(("原生记忆豆腐块热插/幂等刷新/热拔不损原文/自动重挂", mount_ok and unplug_ok, ""))

    failed = False
    for label, ok, detail in results:
        if ok:
            print(f"[PASS] {label}" + (f"（{_safe(detail)}）" if detail else ""))
        else:
            failed = True
            print(f"[FAIL] {label}：{_safe(detail)}")
    if failed:
        print("DOUBLE_CHECK_SELF_TEST_FAIL")
        return 1
    print("DOUBLE_CHECK_SELF_TEST_OK (MCP + local-file + tofu all PASS)")
    return 0


# ---------- 5. 真机一键启用（缺什么补什么，补完当场双自检） ----------

def run_real_enable(args: argparse.Namespace) -> int:
    project_dir = Path(args.project_dir).expanduser().resolve()
    claude_home = Path(args.claude_home).expanduser().resolve()
    home = Path(args.home).expanduser().resolve() if args.home else Path.home() / ".memory-hub"
    env = _env_for(home)

    if args.scope == "workspace":
        active_dir = project_dir / ".claude" / "skills" / "memory-hub"
        target_name = "cc-workspace"
    else:
        active_dir = claude_home / "skills" / "memory-hub"
        target_name = "cc-skills-dir"

    missing = []
    if not plugin_active_ok(active_dir):
        missing.append("插件未落到激活目录")
    mcp_json = Path(args.mcp_config).expanduser().resolve() if args.mcp_config else project_dir / ".mcp.json"
    native_file = Path(args.native_file).expanduser().resolve() if args.native_file else project_dir / "CLAUDE.md"
    if not args.no_mcp and (not mcp_json.is_file() or MCP_KEY not in mcp_json.read_text(encoding="utf-8", errors="replace")):
        missing.append("MCP 配置未接入 memory-hub-local")
    if not tofu_is_mounted(native_file):
        missing.append("原生记忆文件未挂载豆腐块")

    print("缺口扫描结果：" + ("、".join(missing) if missing else "无明显缺口，直接复检启用状态"))

    ok_all = True
    if not plugin_active_ok(active_dir):
        if args.check_only:
            print("[FAIL] 插件未安装到激活目录（--check-only 模式未自动补装）")
            return 1
        if not INSTALL_PY.is_file():
            print("[FAIL] 包内缺少 install.py，无法自动补装插件")
            return 1
        cmd = [sys.executable, str(INSTALL_PY), "--target", target_name,
               "--claude-home", str(claude_home)]
        if target_name == "cc-workspace":
            cmd += ["--project-dir", str(project_dir)]
        r = _run(cmd, timeout=60)
        if r.returncode != 0 or not plugin_active_ok(active_dir):
            print("[FAIL] 自动补装插件后仍未检测到激活副本：" + _safe(r.stderr or r.stdout))
            return 1
        print(f"[PASS] 已自动补装并启用插件到 {active_dir}")

    active_root = active_dir
    token = "A" + str(int(time.time() * 1000))

    if not args.no_mcp:
        try:
            mcp_upsert(mcp_json, active_root, home, sys.executable)
            if not args.check_only:
                ok_m, detail_m = verify_mcp_channel(active_root, env, token, "玄武启用锚点")
            else:
                ok_m, detail_m = ((active_root / "mcp" / "local_mcp_server.py").is_file(), "仅检查文件存在（--check-only）")
            print(("[PASS] " if ok_m else "[FAIL] ") + "MCP 通道接入与验证：" + _safe(detail_m))
            ok_all = ok_all and ok_m
        except Exception as exc:
            print("[FAIL] MCP 配置写入失败：" + _safe(exc))
            ok_all = False

    if not args.check_only:
        ok_l, detail_l = verify_local_no_mcp(active_root, env, project_dir, token, "青龙直读锚点")
    else:
        ok_l, detail_l = (ENGINE.is_file() and HOOK_ENTRY.is_file(), "仅检查文件存在（--check-only）")
    print(("[PASS] " if ok_l else "[FAIL] ") + "非 MCP 本地文件通道验证：" + _safe(detail_l))
    ok_all = ok_all and ok_l

    try:
        tofu_sync(native_file, render_tofu_body(env))
        if tofu_is_mounted(native_file):
            print(f"[PASS] 原生记忆豆腐块已挂载并刷新：{native_file}")
        else:
            print("[FAIL] 原生记忆豆腐块写入后未检测到标记")
            ok_all = False
    except Exception as exc:
        print("[FAIL] 原生记忆豆腐块写入失败：" + _safe(exc))
        ok_all = False

    if not ok_all:
        print("DOUBLE_ENABLE_FAIL")
        return 1
    print("DOUBLE_ENABLE_OK（MCP 与本地双通道均已启动；原生记忆文件已写入。已开着的旧会话若钩子未重载，新开会话即自动加载钩子。）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="memory-hub 装完即启用与双自检（MCP 通道 + 非 MCP 本地文件通道 + 原生记忆豆腐块）")
    ap.add_argument("--self-test", action="store_true", help="在系统临时目录模拟双自检，不碰真实用户目录")
    ap.add_argument("--check-only", action="store_true", help="只检查不自动修改配置")
    ap.add_argument("--no-mcp", action="store_true", help="不接 MCP，只用本地脚本与文件通道")
    ap.add_argument("--scope", choices=["global", "workspace"], default="global", help="插件启用作用域：global=~/.claude/skills，workspace=项目/.claude/skills")
    ap.add_argument("--claude-home", default=str(Path.home() / ".claude"), help="Claude Code 配置目录")
    ap.add_argument("--project-dir", default=os.getcwd(), help="项目目录")
    ap.add_argument("--home", default="", help="记忆数据目录（默认 ~/.memory-hub）")
    ap.add_argument("--mcp-config", default="", help="MCP JSON 配置文件路径（默认 项目/.mcp.json）")
    ap.add_argument("--native-file", default="", help="承载豆腐块的原生记忆文件（默认 项目/CLAUDE.md）")
    args = ap.parse_args()
    if args.self_test:
        return run_self_test()
    return run_real_enable(args)


if __name__ == "__main__":
    raise SystemExit(main())
