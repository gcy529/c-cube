# AI 实用能力与记忆工具箱 · `memory-hub` 分仓记忆与话题插件包

作者：霄舒先森（gcy5）。官网：https://gcy5.cn.mt 。许可：GPL-3.0。
官方主仓库：https://gitcode.com/gcy5/c-cube

完整安装教程（简中 / 繁中 / 英文）、场景速查表、隐私回收、切换与故障步骤直接看本仓根目录：

- 简体中文完整版：`../../README.md`
- 繁體中文首頁：`../../README.zh-TW.md`
- English guide：`../../README.en.md`

## 这个包里有什么

这是一个**双层插件包**：既是 Claude Code 插件（根有 `.claude-plugin/plugin.json`），也可直接装 DSH（Cordis）。

- `.claude-plugin/plugin.json` / `marketplace.json`：插件清单与自带本地市场清单（市场名 `memory-hub-local`）。
- `hooks/hooks.json`：官方契约声明（`SessionStart` 注入摘要、`UserPromptSubmit` 关键词召回、`PreToolUse` 安全拦截、`PostToolUseFailure` 记录排障、`Stop` 静默）。
- `skills/`：内置 5 个技能（`memory-hub`、`grounded-answer`、`human-tone`、`multi-model-team-orchestrator`、`ban-violence-crime`）。
- `scripts/`：`hook_entry.py`（Claude Code 钩子入口）、`web_check.py`（仅主动调用才联网的检索脚本）、`engine/`（记忆与话题引擎 `memory_hub.py`、钩子桥 `hook_bridge.py` 等）。
- `dsh-plugin/`：DSH 插件入口 `index.js`（调用 Python 子进程，不拼 shell 字符串）、`package.json`、`cordis.patch.yml`。
- `install.py`：一键安装 / 作用域切换 / 卸载工具，自带 `--self-test`（27 项检查）。
- `run-self-test.py`：全量自验入口（自动发现所有 `--self-test` 与钩子契约、端到端脚本测试）。
- `安装说明.md`：面向手机扫码和 DSH 插件的补全手改。

## 三种最快安装方式（任选其一）

所有命令都在仓库根目录运行（或者把 `install.py` 的绝对路径加上）：

```bash
# 1. 推荐新手：装到当前项目工作区（只改当前项目，不影响全局）
python3 plugins/memory-hub/install.py -target cc-workspace --project-dir "/你的项目绝对路径"

# 2. 装到全局：本机所有项目生效，位于 ~/.claude/skills/memory-hub/
python3 plugins/memory-hub/install.py -target cc-skills-dir

# 3. 装到 DSH（默认 ~/.dsh，可用 --dsh-home 指定）
python3 plugins/memory-hub/install.py -target dsh
```

也可以同时试用而不改任何落盘，仅本次启动有效：

```bash
claude --plugin-dir "<仓库绝对路径>/plugins/memory-hub"
```

（请传解压后的文件夹路径，不要传 zip；参数以本机 `claude --help` 为准。）

## 查看状态、切换作用域与卸载

```bash
# 查看当前装了什么、装在哪些作用域（不会装）
python3 plugins/memory-hub/install.py --status --project-dir "/你的项目绝对路径"

# 工作区 → 工作区：只把当前工作区这袋搬走（不动记忆库）
python3 plugins/memory-hub/install.py --switch workspace --project-dir "/你的项目绝对路径"

# 工作区 → 全局：只把全局这袋搬走（不动记忆库）
python3 plugins/memory-hub/install.py --switch global --project-dir "/你的项目绝对路径"

# 卸载（默认不动 ~/.memory-hub/ 记忆库，不碰其他技能目录，备份在 skills/ 目录之外）
python3 plugins/memory-hub/install.py -target cc-skills-dir --uninstall
python3 plugins/memory-hub/install.py -target cc-workspace --project-dir "/你的项目绝对路径" --uninstall
python3 plugins/memory-hub/install.py -target dsh --uninstall
```

## 自检

```bash
python3 plugins/memory-hub/install.py --self-test
# 预期：SELF-TEST OK (27 checks)

python3 plugins/memory-hub/run-self-test.py
# 预期最后一行：ALL-SELF-TEST OK (... groups passed)
```

## 装完换皮肤、换开关与存放位置（精简版）

- **只改中文文案和召回词**：在仓库根目录，新开会话即可生效，不用 `/reload-plugins` 也不用重启。因为每次召回都会带起一个 Python 进程读配置。
- **新装或改插件外壳、钩子、切换目标、改插件代码**：需要在会话内执行 `/reload-plugins` 或重开会话；项目级首次进入需要同意 Workspace Trust 信任弹窗。DSH 改配置后重启 DSH。
- **记忆数据位置**：默认在 `~/.memory-hub/`（可用环境变量 `MEMORY_HUB_HOME` 改位置）。全局库在 `~/.memory-hub/store.json`，各项目隔离库在 `~/.memory-hub/projects/<项目哈希>/store.json`。改观的 `INDEX.md`、`rules.md` 等 Markdown 是自动渲染的只读视图，**手改不会入库且会被覆盖**，请用 `scripts/engine/hook_bridge.py` 或 `skills/memory-hub/scripts/memory_hub.py` 写入。

## 社区版边界

本包全部功能本地离线运行、不需要任何外部大模型 API token、不做云端上传，本地记忆永不加锁。
