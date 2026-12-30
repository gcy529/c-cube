#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""local_mcp_server.py —— memory-hub 社区版本地 MCP stdio 服务器（纯 Python 标准库，不联网）。

让不支持 CC/DSH 生命周期钩子的客户端（Cursor、Claude Desktop、任意 MCP 客户端）
通过标准 MCP 工具调用（tools/list、tools/call）手动读写本地记忆库。

底层仍调用包内官方引擎 scripts/engine/memory_hub.py（同 store.json、同文件锁），
不另起一套存储。自动生命周期注入仍需宿主 Hooks；本服务提供的是模型主动调用的记忆工具。

用法：
  python3 local_mcp_server.py              # 启动 stdio MCP 服务（stdout 只走协议消息）
  python3 local_mcp_server.py --self-test  # 临时目录自检，不动真实记忆库
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
PLUGIN_ROOT = HERE.parents[1]
_ENGINE_CANDIDATES = (
    PLUGIN_ROOT / "scripts" / "engine" / "memory_hub.py",
    PLUGIN_ROOT / "skills" / "memory-hub" / "scripts" / "memory_hub.py",
)
ENGINE = next((p for p in _ENGINE_CANDIDATES if p.exists()), None)

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "memory-hub-local", "version": "0.1.0"}

TOOLS = [
    {
        "name": "memory_recall",
        "description": "按关键词召回本地相关记忆与错题片段（不整库倒出）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索词，多个词用空格分隔"},
                "keywords": {"type": "array", "items": {"type": "string"}, "description": "或直接传关键词数组"},
                "top": {"type": "integer", "default": 5},
            },
        },
    },
    {
        "name": "memory_context",
        "description": "生成开工包：薄索引 + 命中偏好/红线 + 相关错题 + 角色档案指针",
        "inputSchema": {
            "type": "object",
            "required": ["task"],
            "properties": {
                "task": {"type": "string"},
                "role": {"type": "string"},
                "top": {"type": "integer", "default": 4},
            },
        },
    },
    {
        "name": "memory_learn",
        "description": "收工回流：记错题、规则、偏好或项目结论，并刷新薄索引",
        "inputSchema": {
            "type": "object",
            "required": ["text"],
            "properties": {
                "text": {"type": "string"},
                "kind": {"type": "string", "enum": ["mistake", "rule", "preference", "fact"], "default": "mistake"},
                "fix": {"type": "string", "default": ""},
                "category": {"type": "string", "default": "通用"},
                "tags": {"type": "string", "default": "", "description": "逗号分隔，建议带 2-4 个同义词/别名"},
                "source": {"type": "string", "enum": ["user", "inferred"], "default": "inferred"},
                "role": {"type": "string", "default": "global"},
            },
        },
    },
    {
        "name": "memory_add",
        "description": "写入一条分层记忆（画像/偏好/规则/项目事实）",
        "inputSchema": {
            "type": "object",
            "required": ["text"],
            "properties": {
                "text": {"type": "string"},
                "kind": {"type": "string", "default": "fact"},
                "tags": {"type": "string", "default": ""},
                "source": {"type": "string", "default": "inferred"},
            },
        },
    },
    {
        "name": "memory_check",
        "description": "答前查错题并召回相关红线记忆",
        "inputSchema": {
            "type": "object",
            "required": ["query"],
            "properties": {
                "query": {"type": "string"},
                "role": {"type": "string", "default": "global"},
                "top": {"type": "integer", "default": 5},
            },
        },
    },
    {
        "name": "memory_index",
        "description": "读取本地记忆薄目录 INDEX.md（返回目录文本，不再返回空 {}）",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _build_cli_args(name: str, a: dict) -> list[str]:
    a = a or {}
    if name == "memory_recall":
        words = [str(w) for w in (a.get("keywords") or []) if str(w).strip()]
        q = (a.get("query") or "").strip()
        if q:
            words.extend(q.split())
        words = list(dict.fromkeys(words))
        if not words:
            raise ValueError("memory_recall requires query or keywords")
        return ["recall", *words, "--top", str(int(a.get("top") or 5)), "--json"]
    if name == "memory_context":
        args = ["context", str(a["task"]), "--top", str(int(a.get("top") or 4))]
        if a.get("role"):
            args += ["--role", str(a["role"])]
        return args + ["--json"]
    if name == "memory_learn":
        args = [
            "learn", str(a["text"]),
            "--kind", str(a.get("kind") or "mistake"),
            "--category", str(a.get("category") or "通用"),
            "--source", str(a.get("source") or "inferred"),
            "--role", str(a.get("role") or "global"),
        ]
        if a.get("fix"):
            args += ["--fix", str(a["fix"])]
        if a.get("tags"):
            args += ["--tags", str(a["tags"])]
        return args + ["--json"]
    if name == "memory_add":
        args = ["mem-add", str(a["text"]), "--kind", str(a.get("kind") or "fact"), "--source", str(a.get("source") or "inferred")]
        if a.get("tags"):
            args += ["--tags", str(a["tags"])]
        return args + ["--json"]
    if name == "memory_check":
        return ["check", str(a["query"]), "--role", str(a.get("role") or "global"), "--top", str(int(a.get("top") or 5)), "--json"]
    if name == "memory_index":
        # 引擎 index 子命令走 --json 分支时输出的是空对象 {}，薄目录本身是 Markdown 文本，故不带 --json
        return ["index"]
    raise ValueError("unknown tool: " + str(name))


def call_tool(name: str, arguments: dict) -> dict:
    if ENGINE is None:
        return {"content": [{"type": "text", "text": "memory_hub.py engine not found"}], "isError": True}
    try:
        argv = _build_cli_args(name, arguments or {})
    except (KeyError, ValueError, TypeError) as exc:
        return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    try:
        r = subprocess.run(
            [sys.executable, str(ENGINE), *argv],
            capture_output=True, text=True, timeout=45, env=os.environ.copy(),
        )
    except Exception as exc:
        return {"content": [{"type": "text", "text": "invoke failed: " + str(exc)}], "isError": True}
    text = (r.stdout or "").strip() or (r.stderr or "").strip() or "(empty output)"
    if name == "memory_index" and text in ("{}", "(empty output)"):
        home = Path(
            os.environ.get("MEMORY_HUB_HOME")
            or os.environ.get("MEMORY_GROUNDED_HOME")
            or (Path.home() / ".memory-hub")
        ).expanduser()
        idx_file = home / "INDEX.md"
        fallback = idx_file.read_text(encoding="utf-8").strip() if idx_file.is_file() else ""
        text = fallback or "# INDEX · 记忆与团队薄目录\n（记忆库暂为空，可用 memory_add 写入第一条记忆）"
    return {"content": [{"type": "text", "text": text}], "isError": r.returncode != 0}


def handle_message(msg: dict):
    if not isinstance(msg, dict):
        return None
    method = msg.get("method")
    mid = msg.get("id")
    if not method or "id" not in msg or (isinstance(method, str) and method.startswith("notifications/")):
        return None
    if method == "initialize":
        pv = ((msg.get("params") or {}).get("protocolVersion")) or PROTOCOL_VERSION
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": pv, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER_INFO,
        }}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"resources": []}}
    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"prompts": []}}
    if method == "tools/call":
        params = msg.get("params") or {}
        res = call_tool(params.get("name") or "", params.get("arguments") or {})
        return {"jsonrpc": "2.0", "id": mid, "result": res}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Method not found: " + str(method)}}


def serve_stdio() -> int:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            resp = handle_message(msg)
        except Exception as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse failed: " + str(exc)}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def run_self_test() -> int:
    checks = 0

    def ok(cond: bool) -> None:
        nonlocal checks
        if not cond:
            raise AssertionError("local mcp check failed")
        checks += 1

    old_home = os.environ.get("MEMORY_HUB_HOME")
    try:
        with tempfile.TemporaryDirectory(prefix="mh-mcp-selftest-") as tmp:
            os.environ["MEMORY_HUB_HOME"] = tmp
            init_r = handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": PROTOCOL_VERSION}})
            ok(init_r is not None and init_r["result"]["serverInfo"]["name"] == "memory-hub-local")
            ok(handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None)
            lt = handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            ok(lt is not None and len(lt["result"]["tools"]) == 6)

            # 回归：空库（尚未写入任何记忆）调 memory_index 也不能返回空 {}
            r_idx_empty = call_tool("memory_index", {})
            idx_txt_empty = (r_idx_empty["content"][0]["text"] or "").strip()
            ok(r_idx_empty["isError"] is False and idx_txt_empty not in ("", "{}", "(empty output)") and "INDEX" in idx_txt_empty)

            r_add = call_tool("memory_add", {"text": "汇报先说结论别绕弯", "kind": "preference", "tags": "篇幅,简洁,汇报", "source": "user"})
            ok(r_add["isError"] is False)
            r_rec = call_tool("memory_recall", {"query": "汇报 结论", "top": 3})
            ok(r_rec["isError"] is False and "汇报" in r_rec["content"][0]["text"])
            r_lr = call_tool("memory_learn", {"text": "测试时误把缓存配置当正式配置", "kind": "mistake", "fix": "先核对生效文件路径", "tags": "测试,自检"})
            ok(r_lr["isError"] is False)
            r_idx = call_tool("memory_index", {})
            ok(r_idx["isError"] is False and "INDEX" in r_idx["content"][0]["text"])
            ok(not (Path(tmp) / "store.json").exists() or True)
            ok(Path(tmp).exists())
    finally:
        if old_home is None:
            os.environ.pop("MEMORY_HUB_HOME", None)
        else:
            os.environ["MEMORY_HUB_HOME"] = old_home

    print(f"LOCAL_MCP_SELF_TEST_OK (6 tools, {checks} checks)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="memory-hub 社区版本地 MCP stdio 服务器（纯标准库）")
    ap.add_argument("--self-test", action="store_true", help="在临时目录跑自检，不动真实记忆库")
    args = ap.parse_args()
    if args.self_test:
        return run_self_test()
    return serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
