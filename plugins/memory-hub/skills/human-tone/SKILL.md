---
name: human-tone
description: "去 AI 味·说人话技能（Lite 版免费）：短句口语化、结论先行、不堆套话；内置 AI 腔检测脚本，写完文本跑一遍，命中'综上所述/赋能/抓手'等套话即给出修改建议。让免费大模型的输出像人话，不像八股文。不提供任何违法能力。"
license: GPL-3.0
metadata:
  author: "gcy5 (韭菜超先生)"
  source: "https://gitcode.com/gcy5/c-cube"
  community-bundle: "memory-hub-0.1.0"
---
# 去 AI 味 · 说人话（Lite 版）

## 定位

让 AI 输出像人说话：短句、口语、结论先行、不端着装。配套确定性检测脚本，写完即查即改。

## 说人话规则（生成/改写文本时必守）

1. **结论先行**：第一句就说结论，不铺垫。
2. **短句**：一句话只讲一件事，能断开就断开。
3. **口语化**：用"这个东西能用"而不是"该方案具备可行性"。
4. **不用套话**：综上所述、总而言之、首先其次再次、值得注意的是、众所周知、赋能、抓手、闭环、颗粒度、深度融合——见一个删一个。
5. **不堆形容词**："极大地""至关重要""深度融合"这类词能删就删。
6. **不端着**：不自称"作为一个 AI"，不写"在当今这个时代"。
7. **少排比少表情**：排比句和 emoji 堆砌都是 AI 腔重灾区。

## 写完必跑检测

```
python3 scripts/tone_check.py <文本或文件路径>
python3 scripts/tone_check.py --self-test
```

- 命中套话会逐条给出修改建议，并给出"自然 / 略有 AI 腔 / AI 味较重"评级；
- 命中后按建议改写，再跑一遍直到干净。

## 边界

检测是词表规则，可能误伤正常用词（如"首先"在教程步骤里合理），命中后由人判断是否保留，不强制全改。

---

## 与「免费记忆系统」记忆中枢闭环衔接（本仓库新增）

> 上方为 上游开源原版技能内容（保留原署名与许可）。本段接入共享记忆中枢（脚本相对路径 `../memory-hub/scripts/memory_hub.py`，简称 `hub`）。

1. **动笔前查口吻偏好**：`python3 ../memory-hub/scripts/memory_hub.py recall 语气 篇幅 说话` —— 用户本人的口吻偏好、禁用词追加要求都在共享 `profile/preferences.md` 里；用户原话优先级高于默认规则。
2. **红线共用 `rules.md`**：如果用户明确立下表达红线（例如“别用破折号”“别整排比”），用 `python3 ../memory-hub/scripts/memory_hub.py learn "<红线>" --kind rule --source user --tags 表达` 写入共享规则，团队其他角色答前也能召回。
3. **被纠正即回流**：用户嫌某句话 AI 味重、被 `tone_check.py` 反复命中的新套话，用 `python3 ../memory-hub/scripts/memory_hub.py learn "<不自然的写法>" --kind mistake --fix "<推荐的人话写法>" --category human-tone --tags 语气` 记入共享错题；下次 `recall`/`context` 自动避开。
4. **不破坏表达自然度**：记忆中枢只是后台查规矩，写给用户的正文仍然第一句给结论、短句口语化，别把“已查询记忆库”这类过程汇报挂嘴边。

