#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hook_entry.py —— Claude Code 命令钩子入口（GPL-3.0，作者 gcy5 / 韭菜超先生）
直接在本进程内调用 scripts/engine/hook_bridge.py，避免二次启动 Python 进程。
所有异常本地降级为输出 {} 并以 0 退出（fail-open），绝不打断用户正常会话。
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENGINE_DIR = ROOT / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw and raw.strip() else {}
    except Exception:
        print("{}")
        return 0
    if "--self-test" in sys.argv:
        try:
            import hook_bridge
            return hook_bridge.run_self_test()
        except Exception:
            return 1
    default_event = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        import hook_bridge
        out, code = hook_bridge.cc_handle(payload, default_event)
        print(json.dumps(out, ensure_ascii=False) if out else "{}")
        return code if isinstance(code, int) else 0
    except Exception:
        try:
            import hook_bridge
            hook_bridge.log_hook_exception(sys.exc_info()[1])
        except Exception:
            pass
        print("{}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
