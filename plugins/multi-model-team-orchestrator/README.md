# multi-model-team-orchestrator（独立插件）· 多模型 / 多角色协作编排

只装这一个技能、不想要整套记忆插件时的独立安装包。装好后落点内含 `.claude-plugin/plugin.json` 与 `skills/multi-model-team-orchestrator/`（内含 `SKILL.md` 分工与交叉复核编排模板）。

- **纯模板技能**：不含后台钩子、零外部 API token、不自动调起任何外部模型；由宿主模型按 `SKILL.md` 指引拆分角色、组织交叉审查与收敛结论。
- **防呆与去重**：同一作用域已装五合一 `memory-hub` 时默认拒绝重复安装（`--force-duplicate` 可显式放行）；非本安装器建的目录拒绝覆盖/删除。

> 验证状态（2026-12-30）：已由外部实测环境实跑 `install.py --self-test` 通过（输出含 `STANDALONE_SELF_TEST_OK`）。换到新环境首次使用时仍建议先跑一次该自测（只在系统临时目录运行）。

## 快速开始（先克隆仓库）

```bash
git clone https://github.com/gcy529/c-cube.git
cd c-cube

python3 plugins/multi-model-team-orchestrator/install.py --self-test
python3 plugins/multi-model-team-orchestrator/install.py --target cc-skills-dir
# 或工作区：--target cc-workspace --project-dir /你的项目路径
# 或任意目录：--target custom --dest /你的目标目录

python3 plugins/multi-model-team-orchestrator/install.py --status
python3 plugins/multi-model-team-orchestrator/install.py --uninstall
```

许可证：GPL-3.0 · 作者：韭菜超先生（gcy5）· 主仓库：https://github.com/gcy529/c-cube
