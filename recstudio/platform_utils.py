"""平台相关工具：ffmpeg 定位、目录、显示器几何信息、打开文件夹。"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import shutil
import subprocess
import sys
import tempfile

IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"

# 程序根目录（main.py 所在目录），用于找 bin/ffmpeg
def app_root() -> str:
    if getattr(sys, "frozen", False):  # PyInstaller 打包后
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def app_data_dir() -> str:
    """放临时文件、日志的目录。"""
    if IS_WIN:
        root = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif IS_MAC:
        root = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        root = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    folder = os.path.join(root, "RecStudio")
    os.makedirs(folder, exist_ok=True)
    return folder


def make_temp_dir(prefix: str = "rec_") -> str:
    base = os.path.join(app_data_dir(), "tmp")
    os.makedirs(base, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefix, dir=base)


def find_ffmpeg(configured: str = "auto") -> str:
    """按优先级定位 ffmpeg 可执行文件。找不到返回空串。"""
    exe = "ffmpeg.exe" if IS_WIN else "ffmpeg"
    candidates = []
    if configured and configured != "auto":
        candidates.append(configured)
    env_path = os.environ.get("RECSTUDIO_FFMPEG")
    if env_path:
        candidates.append(env_path)
    candidates.append(os.path.join(app_root(), "bin", exe))
    candidates.append(os.path.join(app_root(), "bin", "ffmpeg"))
    for path in candidates:
        if path and os.path.isfile(path):
            if not IS_WIN:
                # 确保有执行权限
                try:
                    if not os.access(path, os.X_OK):
                        os.chmod(path, 0o755)
                except OSError:
                    pass
            return path
    return shutil.which("ffmpeg") or ""


def ffmpeg_version(ffmpeg: str) -> str:
    """取 ffmpeg 版本号（用于设置窗口展示）。"""
    if not ffmpeg:
        return "未找到"
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-version"],
                             capture_output=True, text=True, timeout=8).stdout
    except (OSError, subprocess.SubprocessError):
        return "不可用"
    first = (out or "").splitlines()[0] if out else ""
    return first.replace("ffmpeg version ", "").split(" Copyright")[0].strip() or "未知"


def open_in_file_manager(path: str) -> None:
    """在系统文件管理器中打开目录（Windows 资源管理器 / macOS Finder）。"""
    path = os.path.expanduser(path)
    os.makedirs(path, exist_ok=True)
    try:
        if IS_WIN:
            os.startfile(path)  # noqa: S606 - 平台原生打开方式
        elif IS_MAC:
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError:
        pass


# --------------------------------------------------------------------------
# 显示器几何信息
# --------------------------------------------------------------------------
# mac 上 avfoundation 采集到的是「物理像素」，而 Tk 窗口坐标系是「逻辑点」，
# 两者之间差一个 scale（Retina 为 2）。框选区域必须乘上 scale 才能裁到正确位置。

def displays() -> list:
    """返回显示器列表：[{index, x, y, w, h, scale, primary}]，坐标为逻辑点，全局坐标。"""
    if IS_MAC:
        return _mac_displays()
    if IS_WIN:
        return _win_displays()
    return [{"index": 0, "x": 0, "y": 0, "w": 1920, "h": 1080, "scale": 1.0, "primary": True}]


def _mac_displays() -> list:
    class CGPoint(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    class CGSize(ctypes.Structure):
        _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

    class CGRect(ctypes.Structure):
        _fields_ = [("origin", CGPoint), ("size", CGSize)]

    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        count = ctypes.c_uint32(0)
        arr = (ctypes.c_uint32 * 16)()
        # CGGetActiveDisplayList(max, list, &count)
        cg.CGGetActiveDisplayList.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
                                             ctypes.POINTER(ctypes.c_uint32)]
        cg.CGGetActiveDisplayList.restype = ctypes.c_int32
        if cg.CGGetActiveDisplayList(16, arr, ctypes.byref(count)) != 0:
            raise OSError("CGGetActiveDisplayList failed")
        cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
        cg.CGDisplayBounds.restype = CGRect
        cg.CGDisplayPixelsWide.argtypes = [ctypes.c_uint32]
        cg.CGDisplayPixelsWide.restype = ctypes.c_size_t
        cg.CGMainDisplayID.restype = ctypes.c_uint32
        # Retina 缩放下 CGDisplayPixelsWide 返回的是逻辑宽度，真正的采集像素
        # 要看当前显示模式的 pixel width（例如 2880 / 1440 = 2x）
        cg.CGDisplayCopyDisplayMode.argtypes = [ctypes.c_uint32]
        cg.CGDisplayCopyDisplayMode.restype = ctypes.c_void_p
        cg.CGDisplayModeGetPixelWidth.argtypes = [ctypes.c_void_p]
        cg.CGDisplayModeGetPixelWidth.restype = ctypes.c_size_t
        cg.CGDisplayModeGetWidth.argtypes = [ctypes.c_void_p]
        cg.CGDisplayModeGetWidth.restype = ctypes.c_size_t
        cg.CFRelease.argtypes = [ctypes.c_void_p]
        main_id = cg.CGMainDisplayID()
        result = []
        for i in range(count.value):
            did = arr[i]
            rect = cg.CGDisplayBounds(did)
            scale = 1.0
            try:
                mode = cg.CGDisplayCopyDisplayMode(did)
                if mode:
                    px_w = cg.CGDisplayModeGetPixelWidth(mode)
                    pt_w = cg.CGDisplayModeGetWidth(mode)
                    if pt_w:
                        scale = round(float(px_w) / float(pt_w), 3)
                    cg.CFRelease(mode)
            except (AttributeError, OSError):
                pass
            if scale <= 0:
                scale = 1.0
            result.append({
                "index": i,
                "x": rect.origin.x, "y": rect.origin.y,
                "w": rect.size.width, "h": rect.size.height,
                "scale": scale,
                "primary": did == main_id,
            })
        return result or [{"index": 0, "x": 0, "y": 0, "w": 1920, "h": 1080,
                           "scale": 1.0, "primary": True}]
    except (OSError, AttributeError):
        return [{"index": 0, "x": 0, "y": 0, "w": 1920, "h": 1080, "scale": 1.0, "primary": True}]


def _win_displays() -> list:
    """Windows 用 GetSystemMetrics 粗粒度拿多屏信息（够用且不依赖第三方库）。"""
    try:
        user32 = ctypes.windll.user32
        user32.SetProcessDPIAware()
        count = user32.GetSystemMetrics(80)  # SM_CMONITORS
        vx = user32.GetSystemMetrics(76)     # SM_XVIRTUALSCREEN
        vy = user32.GetSystemMetrics(77)     # SM_YVIRTUALSCREEN
        vw = user32.GetSystemMetrics(78)     # SM_CXVIRTUALSCREEN
        vh = user32.GetSystemMetrics(79)     # SM_CYVIRTUALSCREEN
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        dpi_scale = 1.0
        try:
            shcore = ctypes.windll.shcore
            dpi = ctypes.c_uint(96)
            shcore.GetDpiForMonitor(0, 0, ctypes.byref(dpi), ctypes.byref(dpi))
            dpi_scale = dpi.value / 96.0
        except (AttributeError, OSError):
            pass
        if count and count > 1:
            return [{"index": 0, "x": vx, "y": vy, "w": vw, "h": vh,
                     "scale": dpi_scale, "primary": False}]
        return [{"index": 0, "x": 0, "y": 0, "w": sw, "h": sh,
                 "scale": dpi_scale, "primary": True}]
    except (AttributeError, OSError):
        return [{"index": 0, "x": 0, "y": 0, "w": 1920, "h": 1080, "scale": 1.0, "primary": True}]


def display_for_point(x: float, y: float) -> dict:
    """找到包含指定逻辑坐标的显示器。"""
    for d in displays():
        if d["x"] <= x < d["x"] + d["w"] and d["y"] <= y < d["y"] + d["h"]:
            return d
    return displays()[0]


def virtual_screen() -> tuple:
    """所有显示器合成的虚拟桌面范围（逻辑点）：(x, y, w, h)。"""
    ds = displays()
    x0 = min(d["x"] for d in ds)
    y0 = min(d["y"] for d in ds)
    x1 = max(d["x"] + d["w"] for d in ds)
    y1 = max(d["y"] + d["h"] for d in ds)
    return x0, y0, x1 - x0, y1 - y0