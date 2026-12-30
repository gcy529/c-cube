---
name: grounded-answer
description: 防幻觉·有据回答技能（Lite 版免费）：先查再答不凭印象，结论+依据+置信度三件套输出，允许回答"不知道"；内置错题本，回答前自动检索历史错误避免重犯，犯错即记录。专为免费/普通大模型设计，把"聪明"转移到确定性脚本与流程上，降低幻觉。不提供任何违法能力。
metadata:
  builtin_skill_version: "1.0.0-lite"
  license: "MIT"
  qwenpaw:
    emoji: "🧭"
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
