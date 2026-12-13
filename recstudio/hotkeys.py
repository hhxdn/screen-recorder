"""全局快捷键：轮询按键状态（mac CoreGraphics / Win GetAsyncKeyState）。

为什么不用事件钩子：避免依赖 PyObjC / pywin32 等第三方库，纯 ctypes 即可，
稳定性足够（50ms 轮询一次，CPU 占用可忽略）。
注意 macOS 需要「输入监控」权限才能读到其它应用按键状态。
"""

from __future__ import annotations

import ctypes
import threading
import time

from .platform_utils import IS_MAC, IS_WIN

# ---------------------------------------------------------------------------
# 键名 → 平台码表
# ---------------------------------------------------------------------------
def has_permission() -> bool:
    """macOS 是否有「辅助功能/输入监控」授权（没有就读不到别处的按键状态）。"""
    if not IS_MAC:
        return True
    try:
        ax = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        ax.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(ax.AXIsProcessTrusted())
    except (OSError, AttributeError):
        return True


_MOD_ALIASES = {
    "cmd": "cmd", "command": "cmd", "meta": "cmd", "super": "cmd", "win": "win",
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "opt": "alt",
    "shift": "shift",
}

# mac 虚拟键码（kVK_*）
_MAC_KEYS = {
    "a": 0x00, "s": 0x01, "d": 0x02, "f": 0x03, "h": 0x04, "g": 0x05, "z": 0x06,
    "x": 0x07, "c": 0x08, "v": 0x09, "b": 0x0B, "q": 0x0C, "w": 0x0D, "e": 0x0E,
    "r": 0x0F, "y": 0x10, "t": 0x11, "1": 0x12, "2": 0x13, "3": 0x14, "4": 0x15,
    "6": 0x16, "5": 0x17, "9": 0x19, "7": 0x1A, "8": 0x1C, "0": 0x1D,
    "o": 0x1F, "u": 0x20, "i": 0x22, "p": 0x23, "l": 0x25, "j": 0x26, "k": 0x28,
    "n": 0x2D, "m": 0x2E, "return": 0x24, "enter": 0x24, "tab": 0x30, "space": 0x31,
    "esc": 0x35, "escape": 0x35, "delete": 0x33, "backspace": 0x33,
    "-": 0x1B, "=": 0x18, ";": 0x29, ",": 0x2B, ".": 0x2F, "/": 0x2C, "\\": 0x2A,
    "[": 0x21, "]": 0x1E, "`": 0x32,
    "f1": 0x7A, "f2": 0x78, "f3": 0x63, "f4": 0x76, "f5": 0x60, "f6": 0x61,
    "f7": 0x62, "f8": 0x64, "f9": 0x65, "f10": 0x6D, "f11": 0x67, "f12": 0x6F,
}

# Windows 虚拟键码
_WIN_KEYS = {
    "space": 0x20, "return": 0x0D, "enter": 0x0D, "esc": 0x1B, "escape": 0x1B,
    "tab": 0x09, "backspace": 0x08, "delete": 0x2E,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}

_WIN_MODS = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "cmd": 0x5B}


def parse_combo(combo: str) -> tuple:
    """把 "cmd+shift+r" 解析成 (mod 集合, 主键名)。"""
    if not combo:
        return set(), ""
    mods, key = set(), ""
    for part in combo.lower().replace(" ", "").split("+"):
        if not part:
            continue
        if part in _MOD_ALIASES:
            mods.add(_MOD_ALIASES[part])
        else:
            key = part
    return mods, key


def normalize_combo(mods: set, key: str) -> str:
    """生成显示用的组合键字符串（mac 用 ⌘ 符号）。"""
    if not key:
        return ""
    order = ["ctrl", "alt", "shift", "cmd", "win"]
    parts = [m for m in order if m in mods]
    if IS_MAC:
        sym = {"ctrl": "ctrl", "alt": "alt", "shift": "shift", "cmd": "cmd", "win": "cmd"}
        parts = [sym.get(m, m) for m in parts]
        return "+".join(parts + [key.upper() if len(key) == 1 else key])
    return "+".join(parts + [key.upper() if len(key) == 1 else key])


_reader = None


def modifier_state() -> set:
    """读取当前真实按下的修饰键（供快捷键录制控件使用）。"""
    global _reader
    if _reader is None:
        _reader = GlobalHotkeys()
    try:
        return _reader._mods_state()
    except (OSError, AttributeError):
        return set()


class GlobalHotkeys:
    """后台线程轮询全局按键，触发已注册的回调。"""

    def __init__(self, on_trigger=None, interval: float = 0.05):
        self.on_trigger = on_trigger or (lambda name: None)
        self.interval = interval
        self._bindings = {}      # name -> (mods, keycode)
        self._down = {}          # name -> bool，用于边沿触发
        self._thread = None
        self._running = False
        self._available = True
        if IS_MAC:
            try:
                self._cg = ctypes.CDLL(
                    "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
                self._cg.CGEventSourceKeyState.restype = ctypes.c_bool
                self._cg.CGEventSourceKeyState.argtypes = [ctypes.c_int32, ctypes.c_uint16]
                self._cg.CGEventSourceFlagsState.restype = ctypes.c_uint64
                self._cg.CGEventSourceFlagsState.argtypes = [ctypes.c_int32]
            except (OSError, AttributeError):
                self._available = False
        elif IS_WIN:
            try:
                self._user32 = ctypes.windll.user32
            except (AttributeError, OSError):
                self._available = False
        else:
            self._available = False

    # ------------------------------------------------------------------
    def register(self, name: str, combo: str) -> bool:
        """注册/更新一条快捷键，返回是否可用。"""
        mods, key = parse_combo(combo)
        if not key:
            self._bindings.pop(name, None)
            return False
        code = self._keycode(key)
        if code is None:
            self._bindings.pop(name, None)
            return False
        self._bindings[name] = (mods, code)
        self._down.setdefault(name, False)
        return True

    def _keycode(self, key: str):
        key = key.lower()
        if IS_MAC:
            return _MAC_KEYS.get(key)
        if IS_WIN:
            if key in _WIN_KEYS:
                return _WIN_KEYS[key]
            if len(key) == 1 and (key.isalpha() or key.isdigit()):
                return ord(key.upper())
        return None

    # ------------------------------------------------------------------
    def _mods_state(self) -> set:
        """当前按下的修饰键集合。"""
        down = set()
        if IS_MAC:
            flags = self._cg.CGEventSourceFlagsState(0)
            if flags & 0x00020000:
                down.add("shift")
            if flags & 0x00040000:
                down.add("ctrl")
            if flags & 0x00080000:
                down.add("alt")
            if flags & 0x00100000:
                down.add("cmd")
            down.discard("win")
            return down
        for name, vk in _WIN_MODS.items():
            if self._user32.GetAsyncKeyState(vk) & 0x8000:
                if name == "win":
                    down.add("win")
                    down.add("cmd")
                else:
                    down.add(name)
        return down

    def _key_state(self, code: int) -> bool:
        if IS_MAC:
            return bool(self._cg.CGEventSourceKeyState(0, code))
        return bool(self._user32.GetAsyncKeyState(code) & 0x8000)

    def _loop(self) -> None:
        while self._running:
            try:
                mods = self._mods_state()
                for name, (need_mods, code) in list(self._bindings.items()):
                    pressed = (need_mods <= mods) and self._key_state(code)
                    was = self._down.get(name, False)
                    if pressed and not was:
                        self.on_trigger(name)
                    self._down[name] = pressed
            except (OSError, AttributeError):
                pass
            time.sleep(self.interval)

    def start(self) -> None:
        if not self._available or self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    @property
    def available(self) -> bool:
        return self._available