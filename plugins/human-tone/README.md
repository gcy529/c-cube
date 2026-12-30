# human-tone（独立插件）· 去 AI 腔，说人话

只装这一个技能、不想要整套记忆插件时的独立安装包。装好后目录结构为 `<落点>/skills/human-tone/`（内带 `SKILL.md` 与 `scripts/tone_check.py` 本地检测脚本），外加 `<落点>/.claude-plugin/plugin.json`。

- **纯本地、零 API token**：不需要任何大模型 Key；纯技能形态，不挂后台自动钩子。
- **唯一源**：安装时直接复制仓库根目录 `skills/human-tone/`，与五合一 `memory-hub` 内技能同源。
- **防呆与去重**：如果同一作用域已经装了五合一 `memory-hub`（里面已含本技能），默认拒绝重复安装并给出提示；非本安装器创建的目录绝不覆盖、绝不删除。

> 验证状态（2026-12-30）：已由外部实测环境实跑 `install.py --self-test` 通过（输出含 `STANDALONE_SELF_TEST_OK`）。换到新环境首次使用时，仍建议先跑一次该自测（只在系统临时目录进行，不碰真实配置），看到 `STANDALONE_SELF_TEST_OK` 再装。

## 快速开始（先克隆仓库）

```bash
git clone https://github.com/gcy529/c-cube.git
cd c-cube

# 0. 自测（强烈建议先跑，全部在临时目录里测）
python3 plugins/human-tone/install.py --self-test

# 1. 装到全局（默认 ~/.claude/skills/human-tone/，自定义 Claude 目录可加 --claude-home）
python3 plugins/human-tone/install.py --target cc-skills-dir

# 2. 或装到某个项目（<项目>/.claude/skills/human-tone/）
python3 plugins/human-tone/install.py --target cc-workspace --project-dir /你的项目路径

# 3. 或装到任意指定目录（通用 Agent 直接拿去用）
python3 plugins/human-tone/install.py --target custom --dest /你的目标目录

# 查状态 / 卸载（--target 参数和安装时保持一致；custom 模式记得带上同一个 --dest）
python3 plugins/human-tone/install.py --status
python3 plugins/human-tone/install.py --uninstall
```

- 已装五合一 `memory-hub` 但仍坚持单装本包：加 `--force-duplicate`（不建议，自己看清调用名）。
- DSH（Cordis）原生外壳：本独立包暂不伪装支持；DSH 环境直接用 `--target custom --dest <目录>` 或手动复制 `skills/human-tone/`。
- 想要「每次发消息自动召回、工具报错自动记错题、工具前自动拦截」：请装完整五合一插件 [`plugins/memory-hub`](../memory-hub/)。

许可证：GPL-3.0 · 作者：韭菜超先生（gcy5）· 主仓库：https://github.com/gcy529/c-cube
