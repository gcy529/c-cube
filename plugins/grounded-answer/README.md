# grounded-answer（独立插件）· 防幻觉核查与错题本

只装这一个技能、不想要整套记忆插件时的独立安装包。装好后落点内含 `.claude-plugin/plugin.json` 与 `skills/grounded-answer/`（带 `SKILL.md`、`scripts/mistakes_ledger.py` 错题本脚本与 `scripts/web_check.py` 联网核查脚本）。

- **零 API token**：错题本读写纯本地完成；`web_check.py` 只在你主动调用核查时才向你选用的公开搜索源发起请求。
- **错题存储位置**：`mistakes_ledger.py` 默认把错题写在技能自身目录的 `mistakes.jsonl`（也可用环境变量 `MISTAKES_PATH` 指到固定位置，重装技能前建议先导出备份）。
- **防呆与去重**：同一作用域已装五合一 `memory-hub` 时默认拒绝重复安装（可用 `--force-duplicate` 覆盖决定）；非本安装器建的目录拒绝覆盖/卸载。纯技能形态，不含后台自动钩子。

> 验证状态（2026-12-30）：已由外部实测环境实跑 `install.py --self-test` 通过（输出含 `STANDALONE_SELF_TEST_OK`）。换到新环境首次使用时，仍建议先跑一次该自测（只在系统临时目录运行，不动真实配置和错题本），看到 `STANDALONE_SELF_TEST_OK` 再装。

## 快速开始（先克隆仓库）

```bash
git clone https://github.com/gcy529/c-cube.git
cd c-cube

# 0. 自测（全部在临时目录里测）
python3 plugins/grounded-answer/install.py --self-test

# 1. 装到全局（默认 ~/.claude/skills/grounded-answer/）
python3 plugins/grounded-answer/install.py --target cc-skills-dir

# 2. 或装到某个项目（<项目>/.claude/skills/grounded-answer/）
python3 plugins/grounded-answer/install.py --target cc-workspace --project-dir /你的项目路径

# 3. 或装到任意指定目录
python3 plugins/grounded-answer/install.py --target custom --dest /你的目标目录

# 查状态 / 卸载（custom 模式卸载时记得带上同一个 --dest）
python3 plugins/grounded-answer/install.py --status
python3 plugins/grounded-answer/install.py --uninstall
```

- DSH（Cordis）原生外壳：本独立包暂不伪装支持；DSH 环境用 `--target custom --dest <目录>` 或直接复制 `skills/grounded-answer/`。
- 想要完整后台记忆钩子与自动错题草稿：装 [`plugins/memory-hub`](../memory-hub/)。

许可证：GPL-3.0 · 作者：韭菜超先生（gcy5）· 主仓库：https://github.com/gcy529/c-cube
