#!/usr/bin/env sh
# Attention OS 一键安装脚本（零依赖，仅需 Python 3.9+）
# 用法：curl -fsSL https://attention-os.ai/install.sh | sh
set -eu

REPO="${AOS_REPO:-https://github.com/hongapi/attention-os.git}"
INSTALL_DIR="${AOS_INSTALL_DIR:-$HOME/.local/share/attention-os}"
BIN_DIR="${AOS_BIN_DIR:-$HOME/.local/bin}"

if ! command -v python3 >/dev/null 2>&1; then
  echo "错误：需要 Python 3.9+，请先安装 python3。" >&2
  exit 1
fi

python3 -c "import sys; assert sys.version_info >= (3, 9)" 2>/dev/null || {
  echo "错误：Python 版本过低，需要 Python 3.9+。" >&2
  exit 1
}

mkdir -p "$BIN_DIR" "$(dirname "$INSTALL_DIR")"

if [ -d "$INSTALL_DIR/.git" ]; then
  echo "◉ 正在更新 Attention OS..."
  git -C "$INSTALL_DIR" pull --ff-only
elif [ -f "./aos/cli.py" ] && [ "${AOS_LOCAL:-0}" = "1" ]; then
  echo "◉ 正在从当前目录安装 Attention OS..."
  rm -rf "$INSTALL_DIR"
  cp -R . "$INSTALL_DIR"
else
  echo "◉ 正在下载 Attention OS..."
  git clone --depth 1 "$REPO" "$INSTALL_DIR"
fi

chmod +x "$INSTALL_DIR/bin/aos"
ln -sf "$INSTALL_DIR/bin/aos" "$BIN_DIR/aos"

echo ""
echo "  ◉ Attention OS 安装完成！"
echo ""
case ":${PATH}:" in
  *":$BIN_DIR:"*) ;;
  *)
    echo "  请将以下行加入你的 ~/.zshrc 或 ~/.bashrc："
    echo "    export PATH=\"$BIN_DIR:\$PATH\""
    echo ""
    ;;
esac
echo "  快速开始："
echo "    aos dash --lan          # 启动驾驶舱"
echo "    aos run --sleep -- claude"
echo ""
