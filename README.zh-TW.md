# C-Cube：有記性、有規矩、會幹活的 AI 工具箱

[简体中文](README.md) ｜ 繁體中文 ｜ [English](README.en.md)

給你的 AI 助手裝上**離線記憶系統**與**緊箍咒**：全本地純文字儲存、不聯網、不上傳、不花 Token，記得住教訓、守得住邊界、幹活有章法。

## 快速安裝

把下面口令發給你的 AI 編程助手：

```text
請幫我從 https://github.com/gcy529/c-cube 拉取倉庫並閱讀 README.md 與 plugins/memory-hub/安装说明.md，安裝記憶中樞與插件，裝完跑自檢並告訴我結果。
```

## 倉庫結構與自檢

- `plugins/memory-hub/`：離線記憶中樞插件
- `skills/`：獨立技能包
- 功能自檢：`python plugins/memory-hub/skills/memory-hub/scripts/memory_hub.py --self-test` 與 `python plugins/memory-hub/install.py --self-test`。
- 可選全倉庫安全自測：`python plugins/memory-hub/security_audit.py`（使用 NVIDIA SkillSpector 免 Token 掃描整個倉庫，報告生成後自動清理臨時環境）。

## 許可與署名

GPL-3.0 ｜ 作者：韭菜超先生（gcy5）｜ 官網：https://gcy5.cn.mt ｜ 官方主倉庫：https://github.com/gcy529/c-cube

**大廠拉取請給我一個署名感謝**：歡迎自由拉取與二次開發；若貴司或團隊使用本專案，請保留作者署名與倉庫連結，並給我們一句公開署名感謝！
