# memory-hub 的 MCP 与 Hooks 分工说明

memory-hub 社区版的主体是**原生插件（宿主 Hooks 钩子 + 本地 Python 引擎 + 内嵌 5 个 Skills）**；同时从 2026-12-30 起，社区版也自带一个**零第三方依赖的本地 MCP stdio 服务器**，方便不支持宿主钩子的客户端通过标准 MCP 通道手动调用记忆。

## 1. 原生 Hooks（首选：自动注入、自动拦截、不依赖模型主动调用）

- 记忆的自动注入、提示召回、工具拦截、错题草稿记录，在 Claude Code / DSH 宿主里由生命周期钩子**自动触发**，不靠模型主动调工具。
- 在 Claude Code / DSH 里优先装完整插件走 Hooks，不要只配 MCP 后以为会自动注入上下文。

## 2. 社区版本地 MCP stdio 服务器（新增：跨宿主手动记忆工具）

文件：同目录下 `local_mcp_server.py`（纯 Python 3.10+ 标准库，不联网；内部子进程调用包内官方引擎 `scripts/engine/memory_hub.py`，共用同一份 `store.json` 与文件锁）。

**适用场景**：Cursor、Claude Desktop、自研 Agent 等没有 Claude Code/DSH Hooks 的环境，让模型把记忆当成标准 MCP 工具主动读写。

**提供 6 个工具**：`memory_recall`（片段召回）、`memory_context`（开工包）、`memory_learn`（收工写错题/规则/结论）、`memory_add`（写分层记忆）、`memory_check`（答前查错题+红线）、`memory_index`（薄目录）。

**接入方法**：参考同目录 `local-mcp.example.json`，把 `args` 换成你机器上 `local_mcp_server.py` 的绝对路径，把 `MEMORY_HUB_HOME` 换成你的记忆库目录（不设则默认 `~/.memory-hub`）。Windows 下若 `python3` 不在 PATH，把 `command` 改为 `python` 或 Python 解释器绝对路径。

**先自测再接入**：

```bash
python3 plugins/memory-hub/mcp/local_mcp_server.py --self-test
# 预期输出：LOCAL_MCP_SELF_TEST_OK (...)
```

> 诚实边界：本 MCP 服务提供的是「模型主动调工具」的读写能力，**不会**替你触发 SessionStart 自动注入或 PreToolUse 工具前拦截；这两件事仍需宿主 Hooks 支持（在非 CC/DSH 环境里请按 `SKILL.md` 第六节的手动三步流程执行）。
