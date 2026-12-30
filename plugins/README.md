# plugins/ 插件目录总览与维护规约

`plugins/` 下共 5 个互相独立的插件，按需任选，不要求全装：

| 目录 | 形态 | 适合谁 | 说明 |
| --- | --- | --- | --- |
| `memory-hub/` | 五合一完整插件（Hooks + 引擎 + 5 技能 + 本地 MCP stdio） | 用 Claude Code / DSH，要自动注入、工具前拦截、错题草稿的用户 | 见 `memory-hub/README.md` |
| `human-tone/` | 纯技能独立包 | 只想去 AI 腔、说人话 | 见 `human-tone/README.md` |
| `grounded-answer/` | 纯技能独立包 | 只要防幻觉核查与错题本 | 见 `grounded-answer/README.md` |
| `ban-violence-crime/` | 纯技能自查独立包 | 只要本地词库自查脚本（无 PreToolUse 钩子） | 见 `ban-violence-crime/README.md` |
| `multi-model-team-orchestrator/` | 纯技能模板独立包 | 只要多角色分工与交叉复核编排模板 | 见 `multi-model-team-orchestrator/README.md` |

## 为什么 4 个独立插件的 `install.py` 各自约 179 行、存在近似代码？

这是**有意的可移植性取舍，不是漏抽公共模块**：

1. 用户经常只单独下载/拷走 `plugins/<名字>/` 这一个文件夹（不进完整仓库）运行 `install.py`；如果它 import 上级目录或隔壁公共模块，单文件夹拷走就会直接报 `ModuleNotFoundError`。
2. 因此每个独立包都保持「单文件零依赖自包含」：标准库实现、自带 `--self-test`（只在系统临时目录跑）、自带防重复安装与非本器目录保护。
3. **后续维护一致性规约**：凡是要改 4 份安装器的公共逻辑（如参数名、防呆规则、退出码约定），改完必须对 4 个目录跑一遍统一核对，四行全出 `STANDALONE_SELF_TEST_OK` 才算交付：

```bash
for p in human-tone grounded-answer ban-violence-crime multi-model-team-orchestrator; do
  python3 "plugins/$p/install.py" --self-test || exit 1
done
```

另外，`memory-hub` 新增了两个自检脚本（由包内 `run-self-test.py` 自动发现并执行，无需手改计数）：

- `plugins/memory-hub/mcp/local_mcp_server.py --self-test`：本地 MCP stdio 服务器的工具读写自检；
- `plugins/memory-hub/scripts/mh.py --self-test`：CLI 友好前门 `--help` 输出与透传自检。
