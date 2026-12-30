# C-Cube: An AI Toolbox with Offline Memory, Rules, and Skills

[简体中文](README.md) ｜ [繁體中文](README.zh-TW.md) ｜ English

Give your AI assistant a **local-first offline memory system** (plain-text files, zero network uploads, zero token cost for recall) plus clear guardrails and ready-to-use skills/plugins.

## Quick Start

Paste this prompt into your AI coding assistant:

```text
Please clone https://github.com/gcy529/c-cube, read README.md and plugins/memory-hub/安装说明.md, install the memory-hub plugin and skills, run the self-tests, and report the results.
```

## Layout, Self-Check & Optional Security Scan

- `plugins/memory-hub/`: the offline memory hub plugin
- `skills/`: standalone skills
- Self-tests: `python plugins/memory-hub/skills/memory-hub/scripts/memory_hub.py --self-test` and `python plugins/memory-hub/install.py --self-test`.
- Optional full-repo security scan: `python plugins/memory-hub/security_audit.py` (uses NVIDIA SkillSpector with `--no-llm` across the whole repo, cleans up temporary environments afterward).

## License & Attribution

GPL-3.0 ｜ Author: 韭菜超先生 (gcy5) ｜ Official repo: https://github.com/gcy529/c-cube

**If a company or big tech team pulls and uses this project, please give credit where credit is due**: keep the author attribution and repo link, and a short public thank-you/attribution note would mean a lot to us!
