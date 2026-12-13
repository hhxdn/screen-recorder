#!/bin/bash
# macOS 启动脚本：双击运行。优先用自带 Tk 的 python3，找不到再退回系统 python3。
cd "$(dirname "$0")" || exit 1
for PY in python3 /usr/local/bin/python3 /opt/homebrew/bin/python3 /usr/bin/python3; do
  if command -v "$PY" >/dev/null 2>&1; then
    if "$PY" -c "import tkinter" >/dev/null 2>&1; then
      exec "$PY" main.py
    fi
  fi
done
echo "没有找到带 tkinter 的 python3，请先安装 Python 3.9+（python.org 版本自带 Tk）。"
read -r -p "按回车退出" _
