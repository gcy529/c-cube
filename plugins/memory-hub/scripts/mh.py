#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mh.py —— memory-hub 命令行友好前门（解决部分封装下主引擎 --help 被吞成空 JSON 的问题）。

用法：
  python3 mh.py --help          # 正常打印 argparse 帮助文本（子命令清单与说明）
  python3 mh.py                 # 不带参数也打印帮助文本，退出码 0
  python3 mh.py recall <关键词>  # 其余子命令原样透传给 engine/memory_hub.py，保留退出码与标准输入输出
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
ENGINE = HERE.parent / "engine" / "memory_hub.py"


def _load_parser() -> argparse.ArgumentParser:
    spec = importlib.util.spec_from_file_location("_mh_cli_engine_for_help", ENGINE)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load engine module: " + str(ENGINE))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.build_parser()


def help_text() -> str:
    return _load_parser().format_help()


def run_self_test() -> int:
    txt = help_text()
    assert txt.strip() != "{}" and "recall" in txt and "learn" in txt and "context" in txt
    r = subprocess.run([sys.executable, str(HERE), "--help"], capture_output=True, text=True, timeout=10)
    assert r.returncode == 0 and "recall" in r.stdout and r.stdout.strip() != "{}"
    r0 = subprocess.run([sys.executable, str(HERE)], capture_output=True, text=True, timeout=10)
    assert r0.returncode == 0 and "recall" in r0.stdout
    old_home = os.environ.get("MEMORY_HUB_HOME")
    try:
        with tempfile.TemporaryDirectory(prefix="mh-cli-selftest-") as tmp:
            os.environ["MEMORY_HUB_HOME"] = tmp
            ri = subprocess.run([sys.executable, str(ENGINE), "index", "--json"], capture_output=True, text=True, timeout=10)
            assert ri.returncode == 0
    finally:
        if old_home is None:
            os.environ.pop("MEMORY_HUB_HOME", None)
        else:
            os.environ["MEMORY_HUB_HOME"] = old_home
    print("MH_CLI_SELF_TEST_OK")
    return 0


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] == "--self-test":
        return run_self_test()
    if not argv or argv[0] in ("-h", "--help", "help"):
        if argv and argv[0] == "help" and len(argv) >= 2:
            return subprocess.call([sys.executable, str(ENGINE), argv[1], "--help"])
        sys.stdout.write(help_text())
        return 0
    return subprocess.call([sys.executable, str(ENGINE), *argv])


if __name__ == "__main__":
    raise SystemExit(main())
