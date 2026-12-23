#!/usr/bin/env bash
# Linux 打包脚本。产出与当前机器架构匹配的单文件可执行程序。
#
# 重要：PyInstaller **不支持交叉编译**。要产出 ARM64 包就必须在 ARM64 机器上
# 执行本脚本（树莓派 4/5、ARM 云服务器、QEMU 用户态模拟均可），
# 要产出 x86_64 包就在 x86_64 机器上执行。
#
#   ./build.sh              # 打包当前架构
#   ./build.sh --no-window  # 不打包 tkinter，仅命令行版（体积更小）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

NO_WINDOW=0
for arg in "$@"; do
    case "$arg" in
        --no-window) NO_WINDOW=1 ;;
        *) echo "未知参数: $arg" >&2; exit 2 ;;
    esac
done

# ---- 架构识别 ----------------------------------------------------------
ARCH_RAW="$(uname -m)"
case "$ARCH_RAW" in
    x86_64|amd64)   ARCH_TAG="x86_64" ;;
    aarch64|arm64)  ARCH_TAG="aarch64" ;;
    armv7l|armv7)   ARCH_TAG="armv7" ;;
    armv6l)         ARCH_TAG="armv6" ;;
    *)              ARCH_TAG="$ARCH_RAW" ;;
esac

PY="${PYTHON:-python3}"
echo "==> 架构: $ARCH_TAG ($(uname -s))"
echo "==> Python: $($PY --version 2>&1)"

if ! $PY -c "import tkinter" 2>/dev/null; then
    echo "!! 当前 Python 缺少 tkinter，图形界面无法运行。" >&2
    echo "   Debian/Ubuntu: sudo apt install python3-tk" >&2
    echo "   RHEL/Fedora  : sudo dnf install python3-tkinter" >&2
    if [ "$NO_WINDOW" -eq 0 ]; then
        echo "   将改用命令行模式继续打包。--no-window 可显式跳过本提示。" >&2
        NO_WINDOW=1
    fi
fi

# ---- 安装 PyInstaller --------------------------------------------------
if ! $PY -m PyInstaller --version >/dev/null 2>&1; then
    echo "==> 安装 PyInstaller…"
    $PY -m pip install --upgrade pyinstaller
fi

DIST="dist/apikey-probe-${ARCH_TAG}"
NAME="apikey-probe"
if [ "$NO_WINDOW" -eq 1 ]; then
    # 注意：不能用 ${NO_WINDOW:+-cli}，因为 "0" 也是非空字符串，会误判。
    DIST="${DIST}-cli"
    NAME="apikey-probe-cli"
fi

echo "==> 清理旧产物"
rm -rf build "${NAME}.spec"

# ---- 组装入口 ----------------------------------------------------------
ENTRY="main.py"
if [ "$NO_WINDOW" -eq 1 ]; then
    # 命令行版：绕过 GUI 导入
    cat > .build_entry.py <<'PYEOF'
import sys
from main import main
sys.exit(main())
PYEOF
    ENTRY=".build_entry.py"
fi

echo "==> 打包中（单文件模式，ARM 上可能需要 1-3 分钟）…"
$PY -m PyInstaller \
    --noconfirm --clean --onefile \
    --name "$NAME" \
    --distpath "dist" \
    --workpath "build" \
    --specpath "build" \
    --hidden-import tkinter \
    --hidden-import tkinter.ttk \
    --hidden-import tkinter.font \
    --hidden-import tkinter.messagebox \
    --hidden-import tkinter.filedialog \
    "$ENTRY"

rm -f .build_entry.py

OUT="dist/${NAME}"
if [ ! -f "$OUT" ]; then
    echo "!! 打包失败：未生成 $OUT" >&2
    exit 1
fi

chmod +x "$OUT"
mkdir -p "$DIST"
mv "$OUT" "$DIST/"
rmdir dist 2>/dev/null || true

echo
echo "==> 完成: $DIST/${NAME}"
ls -lh "$DIST/${NAME}"
echo
echo "提示：该二进制只能在 $ARCH_TAG 架构上运行，其它架构请在对应机器上重新打包。"
