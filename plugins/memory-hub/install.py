#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
install.py —— 免费记忆系统（社区版）本地一键安装/切换/卸载工具（GPL-3.0，作者 韭菜超先生（gcy5））

支持离线安装目标（纯本地文件操作，零联网）：
  1. Claude Code 全局作用域（官方 skills-directory plugin 机制，个人级 Personal）：
       python3 install.py --target cc-skills-dir [--claude-home ~/.claude]
     复制为 ~/.claude/skills/memory-hub/（含 .claude-plugin/plugin.json、hooks/、skills/），
     本机你的所有项目生效，加载为 memory-hub@skills-dir。

  2. Claude Code 当前工作区/项目作用域（官方 skills-directory plugin 机制，项目级 Project）：
       python3 install.py --target cc-workspace [--project-dir /你的项目目录] [--claude-home ~/.claude]
     复制为 <项目>/.claude/skills/memory-hub/，仅该项目会话生效（首次进入需接受官方工作区信任弹窗）。

  3. 在全局与工作区之间一键切换分层记忆插件（只保留目标作用域一份激活副本，避免同名双放）：
       python3 install.py --switch workspace --project-dir /你的项目目录
       python3 install.py --switch global    --project-dir /你的项目目录

  4. 查看安装状态 / 卸载：
       python3 install.py --status --project-dir /你的项目目录
       python3 install.py --target cc-workspace --project-dir /你的项目目录 --uninstall
       python3 install.py --target cc-skills-dir --uninstall
     卸载只移除插件激活目录，不动 ~/.memory-hub/ 记忆库，也不删备份。
     旧版备份统一放在 skills/ 或 plugins/ 之外的 memory-hub-backups/ 目录，避免被宿主当成第二个插件重复扫描。

  5. DSH 全局 Cordis 插件模式：
       python3 install.py --target dsh [--dsh-home /自定义/DSH_HOME] [--uninstall]

  6. 自检（在系统临时目录测试，不碰真实用户目录）：
       python3 install.py --self-test
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PLUGIN_ID = "memory-hub"

IGNORE_PATTERNS = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "*.pyo", ".DS_Store")


def yaml_squote(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def build_entry_block(plugin_index_js: Path, indent: str = "    ") -> str:
    p = str(plugin_index_js.resolve())
    return (f"{indent}- id: {PLUGIN_ID}\n"
            f"{indent}  name: {yaml_squote(p)}\n"
            f"{indent}  config: {{}}\n")


def patch_cordis_text(existing: str, plugin_index_js: Path, remove: bool = False) -> str:
    """幂等更新 cordis.patch.yml：去掉旧的 id: memory-hub 子项（保留其他插件与注释），需要时追加到 insert 块。"""
    lines = (existing or "").splitlines()
    kept: list[str] = []
    skip_indent: int | None = None
    for l in lines:
        stripped = l.lstrip(" ")
        indent_n = len(l) - len(stripped)
        is_item = stripped.startswith("- ") or stripped == "-"
        if skip_indent is not None:
            if is_item and indent_n <= skip_indent:
                skip_indent = None
            elif stripped.startswith("insert:") or (stripped and not l.startswith(" ") and not stripped.startswith("#")):
                skip_indent = None
        if skip_indent is None and is_item and ("id: memory-hub" in stripped or "id:memory-hub" in stripped or '"memory-hub"' in stripped and "id:" in stripped):
            skip_indent = indent_n
            continue
        if skip_indent is None:
            kept.append(l.rstrip())

    # 清掉只剩 '- insert:' 空壳（后面没有 '- id:' 子项）的段
    final: list[str] = []
    n = len(kept)
    for i, l in enumerate(kept):
        if l.strip() == "- insert:":
            j = i + 1
            has_child = False
            while j < n:
                nl = kept[j]
                if nl.strip() == "" or nl.lstrip().startswith("#"):
                    j += 1
                    continue
                # 子项缩进大于段头 0
                if nl.startswith(" ") and (nl.lstrip(" ").startswith("- ")):
                    has_child = True
                break
            if not has_child:
                continue
        final.append(l)

    while final and not final[-1].strip():
        final.pop()

    if not remove:
        # 找到最后一个顶层 '- insert:' 段；找不到则新加一个
        insert_idx = -1
        for i, l in enumerate(final):
            if l.startswith("- ") or (l and not l.startswith(" ") and l.strip().startswith("- ")):
                if l.strip().startswith("- insert"):
                    insert_idx = i
        entry_lines = build_entry_block(plugin_index_js).rstrip("\n").splitlines()
        if insert_idx < 0:
            if final:
                final.append("")
            final.append("- insert:")
            final.extend(entry_lines)
        else:
            # 检查该 insert 段后面是否有其他顶层块
            last_top_idx = -1
            for i, l in enumerate(final):
                if l and not l.startswith(" ") and l.startswith("- "):
                    last_top_idx = i
            if last_top_idx == insert_idx:
                final.extend(entry_lines)
            else:
                # 后接其他段时，插入到最后一个子项之后（紧挨下一个顶层块之前）
                final.insert(last_top_idx, "")
                # 在最后一个顶层块之前插入新 insert 段更稳妥
                block = ["- insert:"] + entry_lines
                final[last_top_idx:last_top_idx] = block + [""]

    result = "\n".join(final).strip("\n")
    return (result + "\n") if result else ""


def backup_dir_for(dst: Path) -> Path:
    """备份目录放在 skills/ 或 plugins/ 的上一级目录下（memory-hub-backups/），绝不留在扫描目录内。"""
    dst = Path(dst)
    return dst.parent.parent / "memory-hub-backups"


def patch_bak_file(patch_file: Path) -> Path:
    return patch_file.parent / (patch_file.name + ".bak")


def _clean_legacy_bak(dst: Path) -> None:
    """清理早期版本直接留在 skills/ 或 plugins/ 里的 memory-hub.bak（仅限本插件完整包）。"""
    legacy = dst.parent / (dst.name + ".bak")
    if legacy.is_dir() and (legacy / ".claude-plugin" / "plugin.json").is_file() and not legacy.is_symlink():
        try:
            data = json.loads((legacy / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        except Exception:
            data = {}
        if data.get("name") == PLUGIN_ID:
            shutil.rmtree(legacy)


def copy_bundle(dst: Path) -> Path | None:
    dst = Path(dst)
    _clean_legacy_bak(dst)
    bak_dir = backup_dir_for(dst)
    bak_dir.mkdir(parents=True, exist_ok=True)
    bak = bak_dir / (dst.name + ".bak")
    if dst.exists():
        if bak.exists():
            shutil.rmtree(bak)
        shutil.move(str(dst), str(bak))
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT, dst, ignore=IGNORE_PATTERNS, dirs_exist_ok=True)
    return bak if bak.exists() else None


def install_cc(claude_home: Path) -> tuple[Path, Path | None]:
    target_root = claude_home.expanduser().resolve() / "skills" / PLUGIN_ID
    bak = copy_bundle(target_root)
    return target_root, bak


def remove_plugin_dir(target: Path) -> bool:
    """安全移除插件激活目录：强制要求目录名为 memory-hub 且父目录名为 skills；符号链接只删链接本身。"""
    target = Path(target)
    if target.name != PLUGIN_ID or target.parent.name != "skills":
        raise ValueError("refuse to remove unexpected path: " + str(target))
    if target.is_symlink():
        target.unlink()
        return True
    if target.is_dir():
        shutil.rmtree(target)
        return True
    return False


def uninstall_cc(claude_home: Path) -> bool:
    return remove_plugin_dir(cc_global_target(claude_home))


def install_dsh(dsh_home: Path) -> tuple[Path, Path]:
    home = dsh_home.expanduser().resolve()
    dst = home / "plugins" / PLUGIN_ID
    copy_bundle(dst)
    patch_file = home / "cordis.patch.yml"
    old = patch_file.read_text(encoding="utf-8") if patch_file.exists() else ""
    if patch_file.exists():
        patch_bak_file(patch_file).write_text(old, encoding="utf-8")
    new_text = patch_cordis_text(old, dst / "dsh-plugin" / "index.js")
    patch_file.write_text(new_text, encoding="utf-8")
    return dst, patch_file


def uninstall_dsh(dsh_home: Path) -> bool:
    home = dsh_home.expanduser().resolve()
    dst = home / "plugins" / PLUGIN_ID
    removed = False
    if dst.exists():
        shutil.rmtree(dst)
        removed = True
    patch_file = home / "cordis.patch.yml"
    if patch_file.exists():
        old = patch_file.read_text(encoding="utf-8")
        new_text = patch_cordis_text(old, dst / "dsh-plugin" / "index.js", remove=True)
        if new_text != old:
            patch_bak_file(patch_file).write_text(old, encoding="utf-8")
            patch_file.write_text(new_text, encoding="utf-8")
            removed = True
    return removed


def cc_global_target(claude_home: Path) -> Path:
    return claude_home.expanduser().resolve() / "skills" / PLUGIN_ID


def cc_workspace_target(project_dir: Path, claude_home: Path | None = None) -> Path:
    p = project_dir.expanduser().resolve()
    if p == Path(p.anchor):
        raise ValueError("拒绝把磁盘根目录当作项目目录：" + str(p))
    proj_claude = (p / ".claude").resolve()
    homes = {Path("~/.claude").expanduser().resolve()}
    if claude_home is not None:
        homes.add(claude_home.expanduser().resolve())
    if proj_claude in homes:
        raise ValueError("项目目录指向了用户主目录（其 .claude 与全局目录重合），如需全局安装请用 --target cc-skills-dir 或 --switch global")
    return p / ".claude" / "skills" / PLUGIN_ID


def uninstall_cc_workspace(project_dir: Path, claude_home: Path | None = None) -> bool:
    return remove_plugin_dir(cc_workspace_target(project_dir, claude_home))


def switch_cc_scope(claude_home: Path, project_dir: Path, to_scope: str) -> dict:
    """在全局（Personal）与工作区（Project）之间切换分层记忆插件，只保留目标处一份激活副本。"""
    if to_scope not in ("global", "workspace"):
        raise ValueError("to_scope must be global or workspace")
    g = cc_global_target(claude_home)
    w = cc_workspace_target(project_dir, claude_home)
    dst, src = (g, w) if to_scope == "global" else (w, g)
    copy_bundle(dst)
    removed = False
    if src.resolve() != dst.resolve():
        removed = remove_plugin_dir(src)
    _clean_legacy_bak(src)
    baks = sorted(str(p / (PLUGIN_ID + ".bak")) for p in (backup_dir_for(dst), backup_dir_for(src)) if (p / (PLUGIN_ID + ".bak")).exists())
    return {
        "to_scope": to_scope,
        "installed_to": str(dst),
        "removed_from": str(src) if removed else None,
        "backups": baks,
    }


def status_cc_scope(claude_home: Path, project_dir: Path) -> dict:
    g = cc_global_target(claude_home)
    try:
        w = cc_workspace_target(project_dir, claude_home)
    except ValueError:
        w = g
    gb = backup_dir_for(g) / (PLUGIN_ID + ".bak")
    wb = backup_dir_for(w) / (PLUGIN_ID + ".bak")
    return {
        "global": {
            "dir": str(g),
            "installed": g.is_dir(),
            "complete": (g / ".claude-plugin" / "plugin.json").is_file() and (g / "hooks" / "hooks.json").is_file(),
            "backup": str(gb) if gb.exists() else None,
        },
        "workspace": {
            "dir": str(w),
            "installed": w.is_dir(),
            "complete": (w / ".claude-plugin" / "plugin.json").is_file() and (w / "hooks" / "hooks.json").is_file(),
            "backup": str(wb) if wb.exists() else None,
        },
        "both_active_warning": g.is_dir() and w.is_dir(),
    }


def _print_switch_result(res: dict) -> None:
    label = "全局（本机所有项目）" if res["to_scope"] == "global" else "当前工作区（仅此项目）"
    print(f"已切换为「{label}」分层记忆插件：{res['installed_to']}")
    if res["removed_from"]:
        print(f"已移除另一作用域的激活副本（避免同名双放）：{res['removed_from']}")
    if res["backups"]:
        print("保留的旧版备份目录（确认不用后可手动删除）：" + "；".join(res["backups"]))
    print("请在 Claude Code 会话里输入 /reload-plugins 或重开会话使其生效（工作区方式首次进入需同意工作区信任弹窗）。")


def run_self_test() -> int:
    import contextlib
    import io
    import json as _json

    checks = 0

    def ok(cond: bool, label: str):
        nonlocal checks
        if not cond:
            raise AssertionError(label)
        checks += 1

    with tempfile.TemporaryDirectory(prefix="mh-install-test-") as tmp:
        t = Path(tmp)
        ch = t / "claude home"
        proj = t / "my project"
        proj.mkdir(parents=True)
        other_skill = ch / "skills" / "other-skill" / "SKILL.md"
        other_skill.parent.mkdir(parents=True)
        other_skill.write_text("keep me", encoding="utf-8")
        hub_data = t / "memory-hub-data"
        hub_data.mkdir()
        (hub_data / "store.json").write_text("{}", encoding="utf-8")

        # existing helpers compatibility
        target, _ = install_cc(ch)
        ok((target / ".claude-plugin" / "plugin.json").is_file(), "cc global creates plugin.json")
        ok((target / "hooks" / "hooks.json").is_file(), "cc global creates hooks.json")
        ok(not list(target.rglob("__pycache__")), "bundle excludes pycache")
        ok(uninstall_cc(ch) is True and not target.exists(), "uninstall_cc cleans global")

        # real CLI main() branches via main(argv)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc1 = main(["--target", "cc-workspace", "--project-dir", str(proj), "--claude-home", str(ch)])
        wt = cc_workspace_target(proj)
        ok(rc1 == 0 and (wt / ".claude-plugin" / "plugin.json").is_file() and (wt / "hooks" / "hooks.json").is_file(), "cc-workspace CLI installs complete bundle")
        ok(not cc_global_target(ch).exists(), "cc-workspace does not touch global")

        with contextlib.redirect_stdout(out):
            rc2 = main(["--target", "cc-skills-dir", "--claude-home", str(ch)])
        ok(rc2 == 0 and cc_global_target(ch).is_dir(), "cc-skills-dir CLI installs global")
        # both active now; switch to global should deduplicate to global only
        with contextlib.redirect_stdout(out):
            rc3 = main(["--switch", "global", "--claude-home", str(ch), "--project-dir", str(proj)])
        ok(rc3 == 0 and cc_global_target(ch).is_dir() and not wt.exists(), "switch global removes workspace active copy")
        ok(other_skill.read_text(encoding="utf-8") == "keep me", "switch keeps unrelated skills intact")

        # switch to workspace
        with contextlib.redirect_stdout(out):
            rc4 = main(["--switch", "workspace", "--claude-home", str(ch), "--project-dir", str(proj)])
        ok(rc4 == 0 and wt.is_dir() and not cc_global_target(ch).exists(), "switch workspace moves plugin and removes global active copy")
        st = status_cc_scope(ch, proj)
        ok(st["workspace"]["installed"] and st["workspace"]["complete"] and not st["global"]["installed"] and not st["both_active_warning"], "status reports workspace only")
        with contextlib.redirect_stdout(out) as s_out:
            rc_s = main(["--status", "--project-dir", str(proj), "--claude-home", str(ch)])
        ok(rc_s == 0 and str(wt) in s_out.getvalue() and "both_active_warning" not in s_out.getvalue(), "CLI --status prints locations")

        # uninstall workspace leaves .bak (if any) and memory data untouched
        ok(list(wt.parent.glob(PLUGIN_ID + "*")) == [wt], "only active copy inside skills/ (no .bak inside skills/)")
        install_cc_workspace_dir(proj, ch)
        bdir_w = backup_dir_for(wt)
        ok((bdir_w / (PLUGIN_ID + ".bak")).is_dir() and not (wt.parent / (PLUGIN_ID + ".bak")).exists(), "backups stored outside skills/ directory")
        with contextlib.redirect_stdout(out):
            rc5 = main(["--target", "cc-workspace", "--project-dir", str(proj), "--claude-home", str(ch), "--uninstall"])
        ok(rc5 == 0 and not wt.exists(), "cc-workspace --uninstall removes workspace active dir")
        ok((bdir_w / (PLUGIN_ID + ".bak")).is_dir(), "uninstall preserves external backups")
        for bad_p, lbl in [(Path("/"), "root"), (ch.parent, "home-collision")]:
            gok = False
            try:
                fake_ch = ch if lbl == "home-collision" else None
                target_probe = cc_workspace_target(bad_p, fake_ch)
                # force home-collision via explicit claude_home equal to bad_p/.claude
                if lbl == "home-collision":
                    cc_workspace_target(bad_p, bad_p / ".claude")
                elif target_probe == cc_workspace_target(bad_p):
                    pass
            except ValueError:
                gok = True
            ok(gok, "workspace guard rejects " + lbl)
        ok(hub_data.joinpath("store.json").is_file() and other_skill.is_file(), "uninstall keeps memory data and unrelated skills")

        # reinstall global then uninstall global
        with contextlib.redirect_stdout(out):
            main(["--switch", "global", "--claude-home", str(ch), "--project-dir", str(proj)])
            rc6 = main(["--target", "cc-skills-dir", "--claude-home", str(ch), "--uninstall"])
        ok(rc6 == 0 and not cc_global_target(ch).exists(), "cc-skills-dir --uninstall removes global active dir")
        ok(st["workspace"]["dir"] == str(wt), "status path consistency")

        # safety guard against removing unexpected directories
        guard_ok = False
        try:
            remove_plugin_dir(t / "random-dir")
        except ValueError:
            guard_ok = True
        ok(guard_ok, "remove_plugin_dir refuses non-skills path")

        # _json imported to ensure json availability if needed by callers
        _ = _json.dumps(st)

        dh = t / "dsh home"
        pre = dh / "cordis.patch.yml"
        pre.parent.mkdir(parents=True, exist_ok=True)
        pre.write_text(
            "- insert:\n"
            "    - id: other-plugin\n"
            "      name: 'other-entry'\n"
            "      config: {}\n"
            "    - id: memory-hub\n"
            "      name: 'old-stale-path'\n"
            "      config: {}\n", encoding="utf-8")
        dst, pf = install_dsh(dh)
        txt1 = pf.read_text(encoding="utf-8")
        ok(txt1.count("id: memory-hub") == 1 and "old-stale-path" not in txt1 and "other-plugin" in txt1, "DSH patch dedup")
        ok("index.js" in txt1 and str(dst / "dsh-plugin" / "index.js") in txt1 and (dst / "scripts" / "engine" / "hook_bridge.py").is_file(), "DSH abs path valid")
        install_dsh(dh)
        txt2 = pf.read_text(encoding="utf-8")
        ok(txt2.count("id: memory-hub") == 1 and patch_bak_file(pf).name == "cordis.patch.yml.bak" and patch_bak_file(pf).is_file() and not (dh / "cordis.patch.patch.yml.bak").exists(), "DSH idempotent + clean bak filename")
        ok((backup_dir_for(dst) / (PLUGIN_ID + ".bak")).is_dir() and not (dst.parent / (PLUGIN_ID + ".bak")).exists(), "DSH backup stored outside plugins/")
        ok(uninstall_dsh(dh) is True and "id: memory-hub" not in pf.read_text(encoding="utf-8") and "other-plugin" in pf.read_text(encoding="utf-8"), "DSH uninstall selective")

    print(f"SELF-TEST OK ({checks} checks)")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" in args:
        return run_self_test()
    p = argparse.ArgumentParser(description="免费记忆系统社区版本地安装/作用域切换器（离线零联网）")
    p.add_argument("--target", choices=["cc-skills-dir", "cc-workspace", "dsh"], help="安装目标：cc-skills-dir=Claude全局，cc-workspace=当前工作区，dsh=DSH")
    p.add_argument("--project-dir", default=".", help="Claude Code 当前工作区/项目目录（cc-workspace / --switch / --status 使用，默认当前目录）")
    p.add_argument("--claude-home", default="~/.claude", help="Claude Code 用户目录（默认 ~/.claude；若设置了官方 CLAUDE_CONFIG_DIR 请显式指向该目录）")
    p.add_argument("--dsh-home", default=os.environ.get("DSH_HOME", "~/.dsh"), help="DSH_HOME 目录（默认环境变量 DSH_HOME 或 ~/.dsh）")
    p.add_argument("--switch", choices=["global", "workspace"], help="在 Claude Code 全局与工作区之间切换本插件（只保留目标处一份激活副本）")
    p.add_argument("--status", action="store_true", help="查看 Claude Code 全局与工作区两处安装状态（不修改任何文件）")
    p.add_argument("--uninstall", action="store_true", help="卸载指定 --target 的激活副本（不动记忆库与 .bak 备份）")
    a = p.parse_args(args)

    chosen = sum(1 for x in (a.target, a.switch, a.status) if x)
    if chosen != 1:
        p.error("请在 --target、--switch、--status 三者中且只给一个")

    ch = Path(a.claude_home)
    proj = Path(a.project_dir)

    if a.status:
        st = status_cc_scope(ch, proj)
        print("Claude Code 全局分层记忆插件目录：", st["global"]["dir"],
              "（已安装=" + ("是" if st["global"]["installed"] else "否") + "）")
        print("Claude Code 工作区分层记忆插件目录：", st["workspace"]["dir"],
              "（已安装=" + ("是" if st["workspace"]["installed"] else "否") + "）")
        gbak = f"；全局备份：{st['global']['backup']}" if st["global"]["backup"] else ""
        wbak = f"；工作区备份：{st['workspace']['backup']}" if st["workspace"]["backup"] else ""
        if gbak or wbak:
            print("现有备份（存放在扫描目录之外，不会被加载）：" + (gbak + wbak).lstrip("；"))
        if st["both_active_warning"]:
            print("提示：全局与工作区同时存在激活副本。官方规则个人级同名内容优先于项目级，建议用 --switch global 或 --switch workspace 切到单一作用域。")
        return 0

    if a.switch:
        res = switch_cc_scope(ch, proj, a.switch)
        _print_switch_result(res)
        return 0

    if a.target == "cc-skills-dir":
        dst = cc_global_target(ch)
        bak = backup_dir_for(dst) / (PLUGIN_ID + ".bak")
        if a.uninstall:
            ok_flag = uninstall_cc(ch)
            print("已卸载全局分层记忆插件：" + str(dst) if ok_flag else "未找到全局已安装副本，无需处理：" + str(dst))
        else:
            dst, _ = install_cc(ch)
            print(f"已安装到全局（Personal，本机你的所有项目生效）：{dst}")
            print("请重开终端会话或输入 /reload-plugins 加载插件外壳；之后日常新增/修改记忆与错题即刻生效，无需重开。")
        if bak.exists():
            print("旧版备份目录（在 skills/ 之外，不参与加载，不需要可手动删除）：" + str(bak))
        st = status_cc_scope(ch, proj)
        print("记忆库 ~/.memory-hub/（或 MEMORY_HUB_HOME 指定目录）未受影响。")
        if a.target == "cc-skills-dir" and not a.uninstall and st["workspace"]["installed"]:
            print(f'提示：检测到该项目工作区也有副本，可用 --switch global --project-dir "{proj}" 清理成仅全局一份。')
    elif a.target == "cc-workspace":
        dst = cc_workspace_target(proj, ch)
        bak = backup_dir_for(dst) / (PLUGIN_ID + ".bak")
        if a.uninstall:
            ok_flag = uninstall_cc_workspace(proj, ch)
            print("已卸载工作区分层记忆插件：" + str(dst) if ok_flag else "未找到该工作区已安装副本，无需处理：" + str(dst))
        else:
            dst, _ = install_cc_workspace_dir(proj, ch)
            print(f"已安装到当前工作区（Project，仅此项目会话生效）：{dst}")
            print("首次进入该项目时，请在 Claude Code 弹出的工作区信任（Workspace Trust）提示中选择信任，项目级钩子插件才会被加载。")
            print("请重开该项目的终端会话或输入 /reload-plugins 加载插件外壳；之后日常新增/修改记忆与错题即刻生效。")
            st = status_cc_scope(ch, proj)
            if st["global"]["installed"]:
                print(f'注意：全局目录 {cc_global_target(ch)} 也装有副本。若只想本工作区用，请运行 --switch workspace --project-dir "{proj}" 移除全局激活副本。')
        if bak.exists():
            print("旧版备份目录（在 skills/ 之外，不参与加载，不需要可手动删除）：" + str(bak))
        print("记忆库 ~/.memory-hub/（或 MEMORY_HUB_HOME 指定目录）未受影响。")
    else:
        dh = Path(a.dsh_home)
        if a.uninstall:
            uninstall_dsh(dh)
            print(f"已卸载 DSH 插件副本并清理 {dh.expanduser() / 'cordis.patch.yml'} 中的 memory-hub 条目（原文件已备份为 .bak）。")
        else:
            dst, pf = install_dsh(dh)
            print(f"已安装 DSH 插件到：{dst}")
            print(f"已更新 Cordis 配置：{pf}（原文件备份为 cordis.patch.yml.bak）")
            print("请重启 DSH 使配置生效。")
    return 0


def install_cc_workspace_dir(project_dir: Path, claude_home: Path | None = None) -> tuple[Path, Path | None]:
    target_root = cc_workspace_target(project_dir, claude_home)
    bak = copy_bundle(target_root)
    return target_root, bak


if __name__ == "__main__":
    sys.exit(main())
