---
name: grounded-answer
description: "防幻觉·有据回答技能（Lite 版免费）：先查再答不凭印象，结论+依据+置信度三件套输出，允许回答'不知道'；内置错题本，回答前自动检索历史错误避免重犯，犯错即记录。专为免费/普通大模型设计，把'聪明'转移到确定性脚本与流程上，降低幻觉。不提供任何违法能力。"
license: GPL-3.0
metadata:
  author: "gcy5 (韭菜超先生)"
  source: "https://gitcode.com/gcy5/c-cube"
  community-bundle: "memory-hub-0.1.0"
---
# 防幻觉 · 有据回答（Lite 版）

## 定位

面向免费/普通大模型的防幻觉技能：用固定流程 + 错题本脚本，让模型"先查证、再回答、答错留痕"。幻觉无法 100% 根除，本技能目标是**大幅减少 + 答错能被发现**。

## 回答协议（每次回答事实类问题前必走）

1. **先查再答**：先检索记忆库（memory_toc 三层检索）→ 用你自己的浏览器/web 能力联网搜索（web_search / web_fetch，无需 API key，直接搜）→ 跑脚本实测，不凭印象回答；查不到就走第 3 条。
2. **答前查错题本**：`python3 scripts/mistakes_ledger.py check <任务关键词>`，有命中先把历史错误作为警示带入，避免重犯。
3. **三件套输出**：结论 + 依据（标注：实测 / 记忆 / 推测）+ 置信度；无依据的结论必须标"推测"。
4. **允许说不知道**：查不到、不确定时直接回答"不知道/待验证"，禁止硬编。
5. **犯错即记录**：发现回答错误时，立刻 `add` 进错题本，并给出正确做法。

## 错题本用法

```
python3 scripts/mistakes_ledger.py add <类别> <错误描述> <正确做法>   # 记录
python3 scripts/mistakes_ledger.py check <任务描述>                    # 答前检索提醒
python3 scripts/mistakes_ledger.py list                                # 全部错题
python3 scripts/mistakes_ledger.py --self-test                         # 自检
```

- 存储为 `mistakes.jsonl`（可用环境变量 `MISTAKES_PATH` 改位置）；
- 匹配为确定性关键词/字组重叠评分，零依赖、离线可用，不依赖模型聪明程度。

## 边界

- 本技能降低幻觉，不保证完全消除；关键结论仍应以实测为准。
- 错题本为用户个人数据，不随技能分发、不上传。

---

## 与「免费记忆系统」记忆中枢闭环衔接（本仓库新增）

> 上方为 上游开源原版技能内容（保留原署名韭菜超先生（gcy5）、原 frontmatter 与许可）。本段把单技能错题本升级为**全团队共享的分层记忆 + 错题 + 决策闭环**。共享脚本路径：相对本技能目录 `../memory-hub/scripts/memory_hub.py`（下文简称 `hub`）。

1. **开工/答前先查共享库（不只查本地 mistakes.jsonl）**
   - 任务开工：`python3 ../memory-hub/scripts/memory_hub.py context "<任务描述>"` 一次拿到薄索引 + 相关偏好/红线片段 + 历史错题。
   - 单题答前：`python3 ../memory-hub/scripts/memory_hub.py recall <关键词...>` 或 `python3 ../memory-hub/scripts/memory_hub.py check <关键词>`（同时查共享错题与用户原话红线）。
2. **共享红线与画像**：用户明确纠正过的规矩写入 `profile/rules.md`（`python3 ../memory-hub/scripts/memory_hub.py learn "<规则>" --kind rule --source user --tags 关键词`）；推断的规则用 `--source inferred`（默认），**推断永远不能覆盖用户原话**，冲突会记为待决。
3. **犯错即回流共享错题（多角色可见）**：`python3 ../memory-hub/scripts/memory_hub.py learn "<错误描述>" --kind mistake --fix "<正确做法>" --category grounded-answer --tags 关键词 --role <你的角色名>`。原版 `scripts/mistakes_ledger.py` 仍可独立离线使用；要跨角色共享请写中枢。
4. **输出与回答硬规矩**：允许直接说“不知道/待验证”；结论+依据+置信度三件套**只在重要或拿不准的结论上简短标注，日常闲聊不要挂长尾巴**（这是库主人的明确偏好，优先级高于机械套模板）。
5. **判断复盘**：重要预测用 `decision-add "<判断>" --confidence 70%` 登记，事后 `decision-resolve <id> hit|miss` 回填，`stats` 看本地命中率。全程本地，不上传。

## 联网核查硬规矩（本社区包内嵌 `scripts/web_check.py` 后新增）

凡涉及**软件新功能、配置变更、版本号、发布日期、平台政策**，必须按以下顺序核查，严禁凭训练印象下结论：

1. **官方一手源优先**：
   - 已知 GitHub 官方仓库时，先跑 `python3 scripts/web_check.py github <owner/repo> --limit 5`（官方 Releases API，免 Key）。
   - 其他情况跑 `python3 scripts/web_check.py search "<关键词>"`（默认 Bing RSS 直链搜索，返回官方优先排序结果；**严禁加 `site:` 语法**，Bing RSS 实测会忽略 `site:`）。注意 Bing RSS 是语义近似召回，冷门词可能混入同名相近站，**引用前必须核对标题与链接是否对应**。可用 `--official-domain <官方域名>` 把你确认的官方域提到最高优先级。
   - 找到官方页面 URL 后，用 `python3 scripts/web_check.py fetch "<官方URL>" --max-chars 4000` 读正文核实原文，不要只看搜索摘要。
   - 找开源项目仓库跑 `python3 scripts/web_check.py repo "<关键词>" --source github`（自动仓库搜索只承诺 GitHub 官方接口 `api.github.com/search/repositories`）。**除 GitHub 外的其他代码托管平台不做后台自动抓取**：若传入了脚本不支持的 `--source` 参数值，会返回 `status: "unsupported_in_free_search"` 与对应 `official_search_url` 提示，应把官方搜索链接直接给用户人工打开查看，或用浏览器/用户指定方式核实，绝不拿别的网站凑数。
2. **CSDN 等转载/内容农场不得当唯一依据**：`csdn.net`、`toutiao.com` 等会被标 `tier: secondary_low_trust`，它们只能当线索，**涉及新功能、版本号、发布日期时绝不能作为唯一依据**；官方链接（`tier: official`）才能拍板。
3. **二手信息显式标注**：引用博客、论坛、自媒体等二手来源且**未拿到官方源印证**时，回答里必须明确写一句「该结论来自二手来源，未经官方源印证」。
4. **失败如实说，绝不伪造**：脚本返回 `search_unavailable`、`rate_limited`、`offline`、`not_found` 或 0 条匹配时，如实告诉用户“暂时查不到/被限流”，并给出返回里的 `official_search_url` / `fallback_url` 让用户可手动核实；**严禁编造版本号、日期或链接来填补失败**。
5. **合规边界一句话**：Bing RSS 返回内容标注个人非商业 RSS 聚合用途，本免费社区版仅供个人自用核查；若后续 Pro 版要大规模商用对外提供搜索服务，应改用正式商业搜索 API 或用户自备搜索 Key。
