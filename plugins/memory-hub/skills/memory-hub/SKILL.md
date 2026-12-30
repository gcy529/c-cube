---
name: memory-hub
description: "免费记忆系统中枢技能（本地分层记忆 profile/*.md + 薄索引 INDEX.md + 关键词片段召回 recall + 跨角色共享错题与决策命中率 + 熟手子代花名册与角色档案）。当需要记住用户偏好/红线、开工前查历史坑、多角色共享记忆、派子代前查熟手花名册、子代收工回流经验时使用。全本地标准库零依赖，不上传。"
license: GPL-3.0
metadata:
  author: "gcy5 (韭菜超先生)"
  source: "https://github.com/gcy529/c-cube"
  community-bundle: "memory-hub-0.1.0"
---

# 记忆中枢 · 分层记忆 + 错题闭环 + 熟手子代团队（社区版）

## 一句话定位

一套**全本地、跨角色共享**的长期记忆底座：模仿系统自带分层记忆的分层文件结构（画像 / 偏好 / 红线 / 项目结论），平时只带一份薄目录 `INDEX.md`，细节按需精准召回；同时把四个技能的踩坑、用户纠正、子代经验和团队熟手句柄统一收口到一个共享目录里。

- 脚本：`scripts/memory_hub.py`（相对本技能目录；下文记作 `python3 scripts/memory_hub.py`，跨目录调用请换绝对路径）
- 环境：Python 3.10+ 纯标准库，不联网、零第三方依赖
- 数据根目录：环境变量 `MEMORY_HUB_HOME` / `MEMORY_GROUNDED_HOME` / `AI_MEMORY_HUB_HOME`（任一指定即可，`MEMORY_HUB_HOME` 优先级最高），默认 **`~/.memory-hub`**。**多个角色、多个子代只要指向同一个根目录，就共享同一份全局记忆、错题、决策与花名册。**
- 并发安全：跨平台文件锁（Linux/macOS `fcntl.flock`；Windows `msvcrt.locking` 重试降级）+ 临时文件原子替换写入。

## 零、插件全局注入时的 global / project 两命名空间（防串项目）

- 通过宿主插件钩子（CC hooks 或 DSH Cordis）自动运行时，**global 全局规矩/画像/错题**存在数据根 `~/.memory-hub`（也就是直接跑本脚本 `memory_hub.py` 读写的默认库），**project 项目专属规矩/错题**存在 `~/.memory-hub/projects/<项目绝对路径hash>/` 子库中，按当前工作目录向上找 `.git` 定位项目根自动隔离。
- 手动写一条“只在某项目生效”的规矩：`python3 ../../scripts/engine/hook_bridge.py remember "A项目报价底线五万" --scope project --cwd /路径/到/A项目`（`--scope global` 则写全局，所有项目共享）。
- 手动查看自动捕获但尚未确认入库的错题草稿并确认：`python3 ../../scripts/engine/hook_bridge.py drafts` → `python3 ../../scripts/engine/hook_bridge.py promote`（防报错噪音污染正式错题本）。
- 检索「global + 当前项目」合并上下文：`python3 ../../scripts/engine/hook_bridge.py recall "<关键词>" --cwd /当前项目路径`。
- 注：以上 `../../scripts/...` 仅在**完整插件包**目录结构下存在；如果你只把 5 个技能文件夹单独拷进 `~/.cursor/skills/` 这类纯技能目录，忽略本小节，直接用本目录的 `scripts/memory_hub.py` 读写共享全局库即可。

## 一、库内文件结构（全部人可读）

```text
$MEMORY_HUB_HOME（默认 ~/.memory-hub，插件钩子模式下）
├── profile/
│   ├── user.md            # 用户画像/硬事实
│   ├── preferences.md     # 偏好与沟通规矩（如：闲聊别挂置信度尾巴）
│   ├── rules.md           # 行为红线/经验教训规则
│   └── projects.md        # 项目当前有效结论与路径指针
├── INDEX.md               # 薄索引（一句话摘要+文件指针+关键词，平时只带它）
├── roster.md              # 团队子代花名册（角色/领域/平台句柄/档案目录/复用次数）
├── roles/<角色>/archive.md # 角色专属经验档案（防换沙箱失忆）
└── store.json             # 结构化正本（脚本维护）
```

每条记忆都标注 `[source:user]`（用户原话）或 `[source:inferred]`（推断）与日期：

- **用户原话永远优先**：`inferred` 不得覆盖 `user`；推断与同主题用户原话冲突时，保留原话不动，记为「待决冲突」显示在 markdown 与召回提示里。
- 重复条目自动合并去重、合并标签；用户再次亲口确认（`--source user`）可把推断升级为原话。

## 二、日常闭环命令速查

```bash
# 自检（只输出干净的 SELF-TEST OK (...)）
python3 scripts/memory_hub.py --self-test

# 0. 查看命令行帮助（若主脚本 --help 在特定宿主封装下被吞成空 JSON，完整插件包可用 ../../scripts/mh.py --help）
python3 ../../scripts/mh.py --help

# 1. 薄目录与精准召回（recall 只输出命中片段，绝不整库倒出）
python3 scripts/memory_hub.py index
python3 scripts/memory_hub.py recall 篇幅 置信度
python3 scripts/memory_hub.py recall DNS 污染

# 2. 开工包：主角色开工、子代派活必跑（薄索引+相关偏好/红线+相关错题+角色档案指针）
python3 scripts/memory_hub.py context "给路由器换 DNS 方案" --role "网络熟手"

# 3. 写记忆 / 收工回流（learn 一条命令同时刷新 store、分层 md 与薄索引）
python3 scripts/memory_hub.py mem-add "闲聊不要挂置信度尾巴" --kind preference --source user --tags 篇幅
python3 scripts/memory_hub.py learn "把未生效配置文件的 8.8.8.8 当成 DNS 污染" --kind mistake \
  --fix "先确认 noresolv 与实际解析链路" --category 网络排障 --tags DNS,noresolv --role 网络熟手
python3 scripts/memory_hub.py learn "用户原话定的新规矩" --kind rule --source user --tags 规则

# 4. 答前查错题（check 同时召回相关记忆红线；mistake-check 只查错题）
python3 scripts/memory_hub.py check DNS
python3 scripts/memory_hub.py add 网络排障 "错误做法" "正确做法" --tags DNS

# 5. 决策与本地命中率（复盘数据，本地统计）
python3 scripts/memory_hub.py decision-add "升级固件后 OpenClash 能正常拉起" --confidence 80% --role 网络熟手
python3 scripts/memory_hub.py decision-resolve hit --note "实测通过"
python3 scripts/memory_hub.py stats

# 6. 熟手子代花名册与角色档案
python3 scripts/memory_hub.py roster-assign "排查路由器 DNS 异常" --domain "DNS排障"
python3 scripts/memory_hub.py roster-save --role "网络熟手" --domain "路由器与DNS排障" --handle "task-123" --note "熟 OpenClash"
python3 scripts/memory_hub.py roster-save --role "晨报员" --domain "每日晨报" --handle "task-cron" --scheduled-duty
python3 scripts/memory_hub.py role-note "网络熟手" "JCG 路由器 noresolv=1，DNS 实际走 7874"
python3 scripts/memory_hub.py roster-list
```

## 三、主角色与子代的硬纪律（写进流程，不靠记性）

1. **开工先跑 `context <任务>`**：拿到薄索引与命中片段再动手，不凭印象答。
2. **派子代必塞开工包**：调用 `context --role <角色>` 把结果放进子代任务说明里（适配平台差异见 `multi-model-team-orchestrator` 末尾跨平台章节）。
3. **收工必回流 `learn` / `role-note`**：用户纠正、自检发现的错误写错题；通用结论写角色档案；不让你手下的子代经验“用完即扔”。
4. **答前查错题**：同类任务先 `check` 或 `recall`。
5. **回答偏好硬规矩（库主人明确要求）**：**允许说不知道/待验证**；依据和置信度**只在重要或拿不准的结论上简短标注，日常闲聊不挂长尾巴**。

## 四、熟手子代花名册规则

- 派活前先 `roster-assign`：同领域命中返回 `mode=reuse` + 原平台句柄 `handle` + 开工包，优先用平台发消息/续跑能力发给原熟手。
- 平台不支持持久句柄时，`roster-assign` 返回的 `briefing` + 该角色 `roles/<角色>/archive.md` 一起喂给新会话子代，即可还原熟手上下文。
- 用满 5 次（`--direction-change` 可表示方向大变）自动合并压缩备注并保留累计统计；花名册超 30 人自动精简，不无限膨胀。
- `--scheduled-duty` 标记的定时职责角色不会被 `roster-assign` 塞杂活。

## 五、Pro 边界与隐私

- **零上传、零云同步**：所有读写都在本机 `MEMORY_HUB_HOME`（默认 `~/.memory-hub`）目录。`export <路径>` 只导出本地 JSON 备份文件，绝不联网。
- **不做 Pro 收费能力**：官方云端同步、跨成员团队共享、定时自动整理推送、辩论审计报告、运行环境定时自毁拦截等属于作者 Pro 方向，本包未实现也不模拟（跨设备自建的本地文件夹同步办法见第六节）。
- **预留扩展接口**：Python 模块级 `SYNC_HOOKS = {"before_write": [], "after_write": []}` 可供本地第三方同步器挂接回调；命令 `hooks` 可查看声明。谁接入外部同步器，责任与隐私边界由接入者自负。

## 六、无宿主钩子 / 非 MCP 环境下的兜底与已知边界（必读）

外部实测评估指出：本社区版是「本地优先、零依赖」实现，以下边界提前说清楚，并给出立刻可用的补法：

1. **没有宿主 Hook 时，自动注入不会发生**（如只拷技能文件夹、非 CC/DSH 宿主、只用 MCP 接入）。此时**不要把规则只写在文档里指望它自动生效**，模型必须手动跑三步闭环：
   - 开工：`python3 scripts/memory_hub.py context "当前任务" --role <角色>`，把输出当开工约束读入；
   - 答前/动手前：`python3 scripts/memory_hub.py check "任务关键词"`；
   - 收工或用户刚纠正你时：立即 `learn` / `mem-add`（**记忆不会替你自动沉淀，必须显式调用一次写入命令**）。
   - 想走标准 MCP 通道让模型主动调记忆工具：完整插件包自带 `../../mcp/local_mcp_server.py`（配置见 `../../mcp/README.md`），它同样属于「模型主动调用」，仍需配合上面三步纪律。
2. **明文存储与哈希的边界（别误读为加密）**：
   - `store.json` 和 `profile/*.md` 都是**明文**（方便人直接查看、备份、`grep`）；哈希只用于违禁词库防明文敏感词外泄/防误触，**不加密用户记忆**。
   - **严禁把密码、Token、私钥、验证码写进记忆**（这类凭据放系统钥匙串/加密保险箱）。
   - 共享电脑/多用户 Linux 机器上，建议把 `MEMORY_HUB_HOME` 放到仅本人账户可读的私有目录（如 `chmod 700 ~/.memory-hub`），本机数据目录被同机其他账户读到不在本软件防护范围内。
3. **召回是关键词/中文双字组重叠，不是向量语义检索**（换来零模型下载、零 API 费）：换个完全不同的说法确实可能漏召回。两个立刻见效的用法：
   - **写入必带 `--tags`**：写记忆/错题时，在 `--tags` 里放 2–4 个**同义词、口语别名、英文缩写或常见叫法**（例如正文写“软路由死机”，tags 写 `软路由,死机,卡死,hang,OpenWrt`）；`score_text` 会直接把显式 tags 并入词袋参与命中，这能明显缓解“换说法搜不到”。
   - **检索多给几个词**：`recall` 的 `keywords` 支持多个词（如 `recall 死机 卡死 重启 OpenWrt`），命中任一相关片段就会按相关度返回，不会整库倒出。
4. **跨设备/手机同步的零代码自建法（非官方云同步）**：
   - 官方 Pro 云同步不在社区版内；但引擎本身读写的就是普通本地文件夹，因此你可以把 `MEMORY_HUB_HOME` **指向你自己的同步盘目录**（如 Syncthing、坚果云同步目录、局域网共享同步文件夹），多台电脑指向同一个同步后的目录即可共用记忆（同步软件负责搬运，本引擎自带文件锁防并发写坏；手机端若需查看，可直接看同步盘里的 `profile/*.md` 纯文本）。
   - 临时搬运则在一端 `export <路径>` 导出 JSON 备份拷过去，或用 `mem-add` 回流要点。
5. **CLI `--help` 兜底**：若直接执行 `memory_hub.py --help` 在你的宿主封装里只得到 `{}` 或空 JSON，在完整插件包下运行 `python3 plugins/memory-hub/scripts/mh.py --help`（相对本技能目录为 `../../scripts/mh.py --help`），它会直接打印完整子命令帮助；纯技能单拷环境则按本文件第二节命令速查表执行即可。

## 七、装完即启用与双自检（MCP 接入通道 + 非 MCP 本地文件通道 + 原生记忆区块）

完整插件包根目录自带 `double_check.py`（纯标准库、不联网）。它专门解决「装完根本没启用」「子代换沙箱后说记忆只有刚刚那点」的问题。

### 原理：两条路殊途同归，共用同一个库

- **有 MCP 的客户端**：把包内 `mcp/local_mcp_server.py` 作为 stdio MCP 服务接入宿主（写入目标 MCP JSON 配置的 `mcpServers["memory-hub-local"]`），模型直接调 6 个 `memory_*` 工具。
- **没 MCP 或不开 MCP 的环境**：不需要写额外服务，直接运行本地脚本（`scripts/engine/memory_hub.py` 或 `scripts/mh.py`）读写本地文件目录，并用 `scripts/hook_entry.py` 做钩子注入。
- **关键事实**：MCP 服务底层也是调同一个 `scripts/engine/memory_hub.py`，两条路读写**同一个 `MEMORY_HUB_HOME`（默认 `~/.memory-hub`）和同一个带文件锁的 `store.json`**，数据天然互通，不是两套孤立库。

### 原生记忆区块热插拔

`double_check.py` 会把最近生效的记忆正文（直接读 `store.json`，不只靠薄索引）+ `INDEX.md` 薄目录，以成对标记块写进原生记忆文件（默认项目 `CLAUDE.md`，可 `--native-file` 指定）：

- 标记为 `<!-- memory-hub:block:start -->` 与 `<!-- memory-hub:block:end -->`，**只替换标记之间的内容，标记外的用户原文不动**；重复刷新幂等不重复追加。
- 热拔出（`tofu_remove`）只移除受管区块，不破坏原文件其余内容。
- 写进 `CLAUDE.md` 的好处是**不依赖钩子重载**，能读原生项目文件的宿主直接看得到；钩子注入则在新开会话（`SessionStart`）自动加载。

### 双自检与自动启用命令

```bash
# 1. 装完或接手旧环境后直接跑这一条：先扫缺口（激活目录/MCP配置/记忆区块），缺什么自动补什么，
#    然后真模拟两套通道自检（MCP 起子进程真握手+tools/list+写入召回；非 MCP 直接跑本地引擎读写+模拟 SessionStart 注入）
python3 plugins/memory-hub/double_check.py

# 2. 明确不接 MCP、只走本地脚本与文件通道
python3 plugins/memory-hub/double_check.py --no-mcp

# 3. 离线自检（全程在系统临时目录模拟，不碰真实 ~/.claude.json、不碰真实 CLAUDE.md；
#    会被 run-self-test.py 的 --self-test 自动扫描规则一并执行）
python3 plugins/memory-hub/double_check.py --self-test

# 常用可选参数：
#   --scope global|workspace   默认 global（装到 ~/.claude/skills/memory-hub）；workspace 装到项目 .claude/skills/memory-hub
#   --project-dir 路径          指定项目目录（影响 .mcp.json 与默认 CLAUDE.md 位置）
#   --mcp-config 路径           指定要合并写入的 MCP JSON 配置文件
#   --native-file 路径          指定记忆区块挂载的原生记忆文件
#   --check-only               只看缺什么、不改动文件
```

注意两点诚实边界：

- 自动写 `.mcp.json` 只合并 `memory-hub-local` 一个键、先备份原文件，不会冲掉其他 MCP；部分宿主对项目级 `.mcp.json` 有首次信任确认提示，按宿主提示确认即可。
- 对**已经开着、未加载过钩子**的旧会话，钩子不会retroactively中途生效；新开会话钩子即加载，而记忆区块已写进原生记忆文件可立即读取。

## 八、大文件分块落盘纪律（防上下文压缩与单次读取截断）

对话上下文会被折叠成摘要，子代沙箱的 `/tmp` 也会被回收。大代码、长文档别只留在对话或临时目录里，按普通工程习惯拆分存放即可：

1. **单文件别写太大**：超长脚本或文档按职责拆成独立小模块文件，避免单次调用读取接口时撞上返回长度上限、丢失中段。
2. **维护一份目录索引**：在 `INDEX.md` 或 README 里写清各文件负责什么、引用或拼装顺序是什么；平时只带目录，用到哪个读哪个。
3. **写完先落盘再推送**：确认文件已写入持久目录或仓库后再提交，不把完整原稿只留在对话消息里。
4. **子代成果要交回仓库**：子代收工前把成果推入远端仓库或持久目录，并在角色档案 `role-note` 里记下文件位置，别只留在临时沙箱。
5. **跨仓库搬运逐文件核对**：确认读取无截断标记再写入目标端；拿不到完整文件就明确标缺，不拿不完整片段硬拼。
