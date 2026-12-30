#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
C-Cube 全仓库安全自测脚本（可选功能，不强制）

默认扫描**整个 C-Cube 仓库根目录**（所有 skills、plugins、脚本一起扫），
不再只扫 memory-hub 子目录。也可以手动指定要扫的目录：
    python plugins/memory-hub/security_audit.py [目标目录]
    python plugins/memory-hub/security_audit.py --target [目标目录]

特点：
1. 临时环境里拉取并运行 NVIDIA 官方 SkillSpector（--no-llm 纯本地静态扫描，免 Token、免 API Key）。
2. 扫描完成后自动生成中文 Markdown 报告《仓库安全自测报告.md》，放在扫描目录根下。
3. 跑完自动清理临时环境（扫描器本体与缓存不留在仓库里），只留报告。
4. 扫不成绝不谎报：失败明确报错并以退出码 3 退出。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
# 默认仓库根：plugins/memory-hub/security_audit.py -> 上三级
DEFAULT_REPO_ROOT = PLUGIN_DIR.parents[1] if PLUGIN_DIR.parent.name == "plugins" else PLUGIN_DIR
REPORT_NAME = "仓库安全自测报告.md"

MIRRORS = [
    "https://github.com/NVIDIA/skillspector.git",
    "https://gh-proxy.com/https://github.com/NVIDIA/skillspector.git",
    "https://ghproxy.net/https://github.com/NVIDIA/skillspector.git",
]


def run(cmd, **kw):
    env = os.environ.copy()
    for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "NVIDIA_API_KEY", "LLM_API_KEY"):
        env.pop(k, None)
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, **kw)


def main() -> int:
    ap = argparse.ArgumentParser(description="C-Cube 全仓库安全自测（默认扫整个仓库）")
    ap.add_argument("pos_target", nargs="?", default=None, help="要扫描的目录（位置参数）")
    ap.add_argument("--target", dest="opt_target", default=None, help="要扫描的目录（等同位置参数）")
    args = ap.parse_args()
    chosen = args.opt_target or args.pos_target or str(DEFAULT_REPO_ROOT)

    target = Path(chosen).resolve()
    if not target.is_dir():
        print(f"[错误] 扫描目录不存在：{target}")
        return 2

    print(f"[1/4] 准备临时隔离环境（扫描范围：{target}）...")
    tmp_root = Path(tempfile.mkdtemp(prefix="c_cube_sec_audit_"))
    venv_dir = tmp_root / "venv"
    repo_dir = tmp_root / "skillspector-src"
    report_json = tmp_root / "report.json"
    report_md = target / REPORT_NAME

    try:
        r = run([sys.executable, "-m", "venv", str(venv_dir)])
        if r.returncode != 0:
            raise RuntimeError(f"创建虚拟环境失败：{r.stderr[-500:]}")
        py_bin = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

        print("[2/4] 拉取 NVIDIA SkillSpector 官方源码（自动尝试镜像）...")
        cloned = False
        last_err = ""
        for url in MIRRORS:
            rr = run(["git", "clone", "--depth", "1", url, str(repo_dir)], timeout=300)
            if rr.returncode == 0:
                cloned = True
                print(f"      下载源成功：{url}")
                break
            last_err = rr.stderr[-300:]
            if repo_dir.exists():
                shutil.rmtree(repo_dir, ignore_errors=True)
        if not cloned:
            raise RuntimeError(f"所有官方/镜像源均拉取失败，最后错误：{last_err}")

        r = run([str(py_bin), "-m", "pip", "install", "--quiet", "-e", str(repo_dir)], timeout=600)
        if r.returncode != 0:
            raise RuntimeError(f"安装 SkillSpector 失败：{r.stderr[-500:]}")

        print("[3/4] 正在扫描整个目标目录（--no-llm 纯静态，不消耗 Token）...")
        r = run([str(py_bin), "-m", "skillspector", "scan", "--no-llm", str(target),
                 "--format", "json", "--output", str(report_json)], timeout=900)
        if not report_json.exists():
            raise RuntimeError(f"未生成扫描结果 JSON。stdout={r.stdout[-400:]} stderr={r.stderr[-400:]}")

        data = json.loads(report_json.read_text(encoding="utf-8", errors="replace"))
        print("[4/4] 正在写出中文报告并清理临时环境...")
        write_markdown_report(data, target, report_md, r.returncode)
    except Exception as e:
        print(f"\n[自测失败] {e}")
        print("临时目录会被清理；本次不生成假装正常的报告。")
        shutil.rmtree(tmp_root, ignore_errors=True)
        return 3

    shutil.rmtree(tmp_root, ignore_errors=True)
    print("\nSECURITY_AUDIT_OK")
    print(f"REPORT_PATH={report_md}")
    print(f"TEMP_ENV_CLEANED={not tmp_root.exists()}")
    print("提示：把这份报告直接发给你的 AI 助手，让它用大白话给你讲有没有风险。")
    return 0


def write_markdown_report(data: dict, target: Path, out: Path, exit_code: int) -> None:
    summary = data.get("summary") or {}
    findings = data.get("findings") or data.get("issues") or []
    score = data.get("score", data.get("risk_score", summary.get("score", "未提供")))
    lines = [
        "# 仓库安全自测报告",
        "",
        f"- 扫描范围：`{target}`（全仓库目录递归扫描）",
        "- 扫描引擎：NVIDIA SkillSpector（`--no-llm` 纯静态正则 + AST，不调用大模型）",
        f"- 综合风险分：{score}",
        f"- 扫描器退出码：{exit_code}（0=干净，1=检出风险项，2=参数/运行错误）",
        f"- 检出条目数：{len(findings)}",
        "",
        "> 注意：静态规则扫描存在误报（例如文档里写了示例命令、脚本里包含清理/删除逻辑）。",
        "> 建议直接把本文件发给 AI 助手，让它逐条结合上下文判断真假风险。",
        "",
        "## 明细",
        "",
    ]
    for i, f in enumerate(findings, 1):
        sev = f.get("severity", "UNKNOWN")
        title = f.get("title") or f.get("message") or f.get("rule_id") or "未命名规则"
        path = f.get("file") or f.get("file_path") or f.get("path") or ""
        desc = f.get("description") or f.get("remediation") or ""
        lines.append(f"### {i}. [{sev}] {title}")
        if path:
            lines.append(f"- 位置：`{path}`")
        if desc:
            lines.append(f"- 说明：{desc}")
        lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
