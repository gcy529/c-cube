# ban-violence-crime（独立插件）· 内容安全本地自查

只装这一个技能、不想要整套记忆插件时的独立安装包。装好后落点内含 `.claude-plugin/plugin.json` 与 `skills/ban-violence-crime/`（带 `SKILL.md` 与 `scripts/ban_violation_detect.py`、`scripts/keywords_vault.py` 本地规则词库）。

- **边界说清楚**：本独立包是**纯技能自查形态**（模型按 `SKILL.md` 指引主动调用本地检测脚本，命中风险时脚本命令行返回非零退出码），**不挂载后台自动拦截钩子**。如果你要的是「工具调用前由 PreToolUse 钩子强制自动拦截」，请装完整的五合一 [`plugins/memory-hub`](../memory-hub/)。
- **零 API token**：词库与匹配全在本地完成，不上传任何内容。
- **防呆与去重**：同一作用域已装五合一 `memory-hub` 时默认拒绝重复安装（`--force-duplicate` 可显式放行）；非本安装器建的目录拒绝覆盖/删除。

> 验证状态（2026-12-30）：已由外部实测环境实跑 `install.py --self-test` 通过（输出含 `STANDALONE_SELF_TEST_OK`；测的是安装器复制/卸载流程，词库初始化仍按 `SKILL.md` 说明操作，密钥别贴给陌生人）。换到新环境仍建议先跑一遍 `--self-test`（只在系统临时目录进行）。

## 快速开始（先克隆仓库）

```bash
git clone https://github.com/gcy529/c-cube.git
cd c-cube

python3 plugins/ban-violence-crime/install.py --self-test
python3 plugins/ban-violence-crime/install.py --target cc-skills-dir
# 或工作区：--target cc-workspace --project-dir /你的项目路径
# 或任意目录：--target custom --dest /你的目标目录

python3 plugins/ban-violence-crime/install.py --status
python3 plugins/ban-violence-crime/install.py --uninstall
```

许可证：GPL-3.0 · 作者：韭菜超先生（gcy5）· 主仓库：https://github.com/gcy529/c-cube
