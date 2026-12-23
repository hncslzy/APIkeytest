#!/usr/bin/env bash
# 源码直接运行（无需打包）。自动挑选合适的 Python 解释器。
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for py in "${PYTHON:-}" python3 python; do
    [ -z "$py" ] && continue
    if command -v "$py" >/dev/null 2>&1; then exec "$py" main.py "$@"; fi
done
echo "未找到 Python 3，请先安装。" >&2
exit 1
