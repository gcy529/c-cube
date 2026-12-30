#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
c-cube 独立单技能插件安装器：multi-model-team-orchestrator
- 纯 Python 标准库，不联网、不需要 API token。
- 源技能统一取自仓库根目录 skills/<PLUGIN_ID>/（唯一源，不重复维护脚本副本）。
- 支持三种落点：cc-skills-dir（默认，~/.claude/skills/<id>/）、cc-workspace（<项目>/.claude/skills/<id>/）、custom（--dest 指定任意目录）。
- 自带 --self-test：全部在系统临时目录内验证，绝不改动你的真实配置。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

PLUGIN_ID = "multi-model-team-orchestrator"
HERE = Path(__file__).resolve().parent
PLUGIN_JSON_SRC = HERE / ".claude-plugin" / "plugin.json"
MARKER = ".c-cube-standalone-plugin.json"


class InstallError(Exception):
    pass


def find_skill_source() -> Path:
    for cand in (HERE / "skills" / PLUGIN_ID, HERE.parent.parent / "skills" / PLUGIN_ID):
        if (cand / "SKILL.md").is_file():
            return cand
    raise InstallError(f"找不到源技能目录（期望仓库 skills/{PLUGIN_ID}/SKILL.md 存在）")


def resolve_paths(args):
    if args.target == "cc-skills-dir":
        base = Path(args.claude_home).expanduser() if args.claude_home else (Path.home() / ".claude")
        base = base.resolve()
        return base / "skills" / PLUGIN_ID, base
    if args.target == "cc-workspace":
        proj = Path(args.project_dir).expanduser().resolve() if args.project_dir else Path.cwd()
        base = proj / ".claude"
        return base / "skills" / PLUGIN_ID, base
    if not args.dest:
        raise InstallError("custom 模式必须同时传 --dest <目标目录>")
    return Path(args.dest).expanduser().resolve(), None


def read_marker(target: Path) -> dict:
    m = target / MARKER
    if not m.is_file():
        return {}
    try:
        data = json.loads(m.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def install(target: Path, bundle_base, force_duplicate=False) -> str:
    if bundle_base is not None and not force_duplicate:
        dup = Path(bundle_base) / "skills" / "memory-hub" / "skills" / PLUGIN_ID
        if dup.is_dir():
            raise InstallError(f"检测到五合一 memory-hub 插件已包含 {PLUGIN_ID}，拒绝重复安装（确认要单装可加 --force-duplicate）")
    src = find_skill_source()
    if not PLUGIN_JSON_SRC.is_file():
        raise InstallError("缺少 .claude-plugin/plugin.json")
    if target.exists():
        if read_marker(target).get("plugin_id") != PLUGIN_ID:
            raise InstallError(f"目标目录已存在且非本安装器所建，拒绝覆盖：{target}")
        shutil.rmtree(target)
    (target / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    shutil.copy2(PLUGIN_JSON_SRC, target / ".claude-plugin" / "plugin.json")
    shutil.copytree(src, target / "skills" / PLUGIN_ID, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (target / MARKER).write_text(json.dumps({"plugin_id": PLUGIN_ID, "version": 1}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return str(target)


def uninstall(target: Path) -> str:
    if not target.exists():
        return f"未安装（目录不存在）：{target}"
    if read_marker(target).get("plugin_id") != PLUGIN_ID:
        raise InstallError(f"无本安装器标记，拒绝删除以保护现有目录：{target}")
    shutil.rmtree(target)
    return f"已卸载并清理目录：{target}"


def self_test() -> int:
    checks = 0
    with tempfile.TemporaryDirectory(prefix="c-cube-standalone-") as tmp:
        t = Path(tmp)
        base1 = t / "home with space" / ".claude"
        tg1 = base1 / "skills" / PLUGIN_ID
        install(tg1, base1)
        assert (tg1 / "skills" / PLUGIN_ID / "SKILL.md").is_file()
        assert (tg1 / ".claude-plugin" / "plugin.json").is_file()
        install(tg1, base1)
        uninstall(tg1)
        assert not tg1.exists()
        checks += 1
        proj_base = t / "proj" / ".claude"
        tg2 = proj_base / "skills" / PLUGIN_ID
        install(tg2, proj_base)
        assert (tg2 / "skills" / PLUGIN_ID / "SKILL.md").is_file()
        uninstall(tg2)
        assert not tg2.exists()
        checks += 1
        foreign = t / "custom-foreign"
        foreign.mkdir()
        keep = foreign / "keep.txt"
        keep.write_text("do not touch", encoding="utf-8")
        for op in (lambda: install(foreign, None), lambda: uninstall(foreign)):
            try:
                op()
                raise AssertionError("expected refusal")
            except InstallError:
                pass
        assert keep.read_text(encoding="utf-8") == "do not touch"
        checks += 1
        mb_base = t / "claude-with-mh" / ".claude"
        dup = mb_base / "skills" / "memory-hub" / "skills" / PLUGIN_ID
        dup.mkdir(parents=True)
        tg4 = mb_base / "skills" / PLUGIN_ID
        try:
            install(tg4, mb_base)
            raise AssertionError("expected duplicate refusal")
        except InstallError:
            pass
        install(tg4, mb_base, force_duplicate=True)
        uninstall(tg4)
        checks += 1
        tg5 = t / "any-custom-dir" / "pkg"
        install(tg5, None)
        assert (tg5 / "skills" / PLUGIN_ID / "SKILL.md").is_file()
        uninstall(tg5)
        assert not tg5.exists()
        checks += 1
    print(f"STANDALONE_SELF_TEST_OK ({PLUGIN_ID}, {checks} groups)")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=f"{PLUGIN_ID} 独立插件安装器（纯本地标准库）")
    p.add_argument("--target", choices=["cc-skills-dir", "cc-workspace", "custom"], default="cc-skills-dir")
    p.add_argument("--claude-home", default=None)
    p.add_argument("--project-dir", default=None)
    p.add_argument("--dest", default=None)
    p.add_argument("--force-duplicate", action="store_true")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--install", action="store_true", help="安装（默认动作）")
    g.add_argument("--uninstall", action="store_true")
    g.add_argument("--status", action="store_true")
    g.add_argument("--self-test", action="store_true")
    args = p.parse_args(argv)
    if args.self_test:
        try:
            return self_test()
        except Exception as e:
            print(f"SELF_TEST_FAILED: {e}", file=sys.stderr)
            return 1
    try:
        target, base = resolve_paths(args)
        if args.uninstall:
            msg = uninstall(target)
        elif args.status:
            ok = read_marker(target).get("plugin_id") == PLUGIN_ID
            msg = ("已安装" if ok else "未安装（或无本安装器标记）") + f"：{target}"
        else:
            msg = "安装完成：" + install(target, base, args.force_duplicate)
        print(msg)
        return 0
    except InstallError as e:
        print(f"[拒绝操作] {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
