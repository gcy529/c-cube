#!/usr/bin/env bash
# 本地一键安装包装脚本（透传参数给 install.py，零联网）
# 例：bash install-local.sh --target cc-skills-dir
#     bash install-local.sh --target dsh
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  exec python3 "$HERE/install.py" "$@"
elif command -v python >/dev/null 2>&1; then
  exec python "$HERE/install.py" "$@"
else
  echo "未找到 python3 / python，请先安装 Python 3.10 或更高版本。" >&2
  exit 1
fi
