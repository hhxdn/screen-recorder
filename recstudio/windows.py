"""窗口枚举：用于「应用 / 窗口录屏」。

macOS：通过 CoreGraphics 的 CGWindowListCopyWindowInfo（纯 ctypes，无需 PyObjC）。
Windows：通过 user32 的 EnumWindows + GetWindowRect。
坐标统一为「逻辑点」，与 Tk 的坐标系一致；裁切时再乘显示器 scale。
"""

from __future__ import annotations

import ctypes
import ctypes.util

from .platform_utils import IS_MAC, IS_WIN


# --------------------------------------------------------------------------
# macOS
# --------------------------------------------------------------------------
_kCFStringEncodingUTF8 = 0x08000100
_kCGWindowListOptionOnScreenOnly = 1 << 0
_kCGWindowListExcludeDesktopElements = 1 << 4


class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class _CGRect(ctypes.Structure):
    _fields_ = [("origin", _CGPoint), ("size", _CGSize)]


def _mac_list_windows() -> list:
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    except OSError:
        return []

    # --- 函数原型 ---
    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFDictionaryGetValue.restype = ctypes.c_void_p
    cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    cf.CFNumberGetValue.restype = ctypes.c_bool
    cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    cf.CFStringGetCString.restype = ctypes.c_bool
    cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
    cf.CFStringGetLength.restype = ctypes.c_long
    cf.CFStringGetLength.argtypes = [ctypes.c_void_p]
    cf.CFArrayGetCount.restype = ctypes.c_long
    cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
    cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
    cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    cg.CGRectMakeWithDictionaryRepresentation.restype = ctypes.c_bool
    cg.CGRectMakeWithDictionaryRepresentation.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CGRect)]

    def cfstr(text: str):
        return cf.CFStringCreateWithCString(None, text.encode("utf-8"), _kCFStringEncodingUTF8)

    def cfstr_to_py(ref) -> str:
        if not ref:
            return ""
        length = cf.CFStringGetLength(ref)
        size = length * 4 + 1
        buf = ctypes.create_string_buffer(size)
        if cf.CFStringGetCString(ref, buf, size, _kCFStringEncodingUTF8):
            return buf.value.decode("utf-8", "replace")
        return ""

    def cfnum_to_int(ref) -> int:
        if not ref:
            return 0
        out = ctypes.c_int32(0)
        cf.CFNumberGetValue(ref, 3, ctypes.byref(out))  # kCFNumberSInt32Type = 3
        return int(out.value)

    # 预建 key，避免每行都创建 CFString
    keys = {k: cfstr(k) for k in
            ("kCGWindowNumber", "kCGWindowOwnerName", "kCGWindowName",
             "kCGWindowBounds", "kCGWindowLayer")}

    arr_ref = cg.CGWindowListCopyWindowInfo(
        _kCGWindowListOptionOnScreenOnly | _kCGWindowListExcludeDesktopElements, 0)
    if not arr_ref:
        return []

    result = []
    try:
        count = cf.CFArrayGetCount(arr_ref)
        for i in range(count):
            d = cf.CFArrayGetValueAtIndex(arr_ref, i)
            if not d:
                continue
            layer = cfnum_to_int(cf.CFDictionaryGetValue(d, keys["kCGWindowLayer"]))
            if layer != 0:  # 只要普通应用窗口，跳过菜单栏/悬浮面板/壁纸
                continue
            owner = cfstr_to_py(cf.CFDictionaryGetValue(d, keys["kCGWindowOwnerName"]))
            title = cfstr_to_py(cf.CFDictionaryGetValue(d, keys["kCGWindowName"]))
            num = cfnum_to_int(cf.CFDictionaryGetValue(d, keys["kCGWindowNumber"]))
            rect = _CGRect()
            bounds_ref = cf.CFDictionaryGetValue(d, keys["kCGWindowBounds"])
            if not bounds_ref or not cg.CGRectMakeWithDictionaryRepresentation(bounds_ref, ctypes.byref(rect)):
                continue
            w, h = rect.size.width, rect.size.height
            if w < 80 or h < 60:
                continue
            if owner in ("Window Server", "Dock", "Control Center", "RecStudio"):
                continue
            result.append({
                "id": num,
                "owner": owner or "未知应用",
                "title": title or "",
                "x": rect.origin.x, "y": rect.origin.y, "w": w, "h": h,
            })
    finally:
        cf.CFRelease(arr_ref)
        for k in keys.values():
            cf.CFRelease(k)
    # 同一应用的窗口排在一起
    result.sort(key=lambda it: (it["owner"].lower(), -it["w"] * it["h"]))
    return result


# --------------------------------------------------------------------------
# Windows
# --------------------------------------------------------------------------
def _win_list_windows() -> list:
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        return []

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_long * 4)]
    user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32,
                                                   ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    found = []

    def proc_name(hwnd) -> str:
        pid = ctypes.c_uint32(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_uint32(1024)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                import os
                return os.path.splitext(os.path.basename(buf.value))[0]
        finally:
            kernel32.CloseHandle(handle)
        return ""

    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        rect = (ctypes.c_long * 4)()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        left, top, right, bottom = rect[0], rect[1], rect[2], rect[3]
        w, h = right - left, bottom - top
        if w < 80 or h < 60:
            return True
        found.append({
            "id": int(hwnd if isinstance(hwnd, int) else ctypes.cast(hwnd, ctypes.c_void_p).value or 0),
            "owner": proc_name(hwnd) or "未知应用",
            "title": title,
            "x": left, "y": top, "w": w, "h": h,
        })
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(cb), 0)
    except (AttributeError, OSError):
        return []
    found.sort(key=lambda it: (it["owner"].lower(), -it["w"] * it["h"]))
    return found


def list_windows() -> list:
    """返回当前可见窗口列表（已按应用名分组排序）。"""
    if IS_MAC:
        return _mac_list_windows()
    if IS_WIN:
        return _win_list_windows()
    return []


def windows_need_permission_note() -> str:
    """mac 上需要有「屏幕录制」权限才能拿到窗口标题。"""
    if IS_MAC:
        return "若窗口列表为空，请到 系统设置 → 隐私与安全性 → 屏幕录制 中授权后重启程序。"
    return ""