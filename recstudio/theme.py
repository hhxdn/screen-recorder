"""视觉主题：深色、接近 OBS 的配色与字号。"""

from __future__ import annotations

import sys
import tkinter.font as tkfont

# ---- 调色板 ----
BG = "#1e2126"          # 主窗口底色
PANEL = "#262a31"       # 面板
PANEL_HI = "#2f343c"    # 面板高亮/悬停
PANEL_SUNKEN = "#191c21"  # 凹陷区域（预览/输入框）
BORDER = "#3a4048"      # 分割线
TEXT = "#e7eaf0"
TEXT_DIM = "#98a0ac"
TEXT_FAINT = "#6b727c"
ACCENT = "#3d7eff"
ACCENT_DARK = "#2f66d6"
REC = "#f5493d"
REC_DARK = "#c9302a"
OK = "#31c48d"
WARN = "#f5a524"


def ui_font(size: int = 12, bold: bool = False) -> tuple:
    """跨平台字体：mac 用系统无衬线，Windows 用雅黑。"""
    if sys.platform == "darwin":
        family = "Helvetica Neue"
    elif sys.platform.startswith("win"):
        family = "Microsoft YaHei UI"
    else:
        family = "DejaVu Sans"
    return (family, size, "bold") if bold else (family, size)


def mono_font(size: int = 24, bold: bool = True) -> tuple:
    """计时器用的等宽字体，数字跳动不抖。"""
    if sys.platform == "darwin":
        family = "Menlo"
    elif sys.platform.startswith("win"):
        family = "Consolas"
    else:
        family = "DejaVu Sans Mono"
    return (family, size, "bold") if bold else (family, size)


def fmt_duration(seconds: float) -> str:
    """秒 → HH:MM:SS。"""
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return "%02d:%02d:%02d" % (h, m, s)


def fmt_size(num_bytes: float) -> str:
    """字节 → 人类可读。"""
    for unit in ("B", "KB", "MB", "GB"):
        if num_bytes < 1024 or unit == "GB":
            return "%.1f %s" % (num_bytes, unit)
        num_bytes /= 1024.0
    return "%.1f GB" % num_bytes


def install_font_defaults(root) -> None:
    """统一默认字体，避免各处再写一遍。"""
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            font = tkfont.nametofont(name)
            font.configure(family=ui_font()[0], size=12)
        except Exception:  # noqa: BLE001 - 不同 Tk 版本字体名可能缺失
            pass