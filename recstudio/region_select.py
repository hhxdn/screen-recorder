"""固定区域选择器：全屏半透明遮罩上拖拽出录制框。"""

from __future__ import annotations

import tkinter as tk

from . import theme
from .platform_utils import virtual_screen


class RegionSelector(tk.Toplevel):
    """拖拽框选区域；返回逻辑坐标（全局），与 Tk 坐标系一致。"""

    def __init__(self, master, on_done=None, on_cancel=None):
        super().__init__(master)
        self.on_done = on_done
        self.on_cancel = on_cancel
        self._start = None
        self._rect_id = None
        self._size_id = None

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        try:
            self.attributes("-alpha", 0.28)   # 半透明，看得见底下的画面
        except tk.TclError:
            pass
        self.configure(bg="#000000")
        vx, vy, vw, vh = virtual_screen()
        self.geometry("%dx%d+%d+%d" % (vw, vh, vx, vy))
        self.canvas = tk.Canvas(self, bg="#000000", highlightthickness=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)

        tip = "拖动鼠标选择区域  ·  Enter 确认  ·  Esc 取消"
        self.canvas.create_text(vw // 2, 40, text=tip, fill="#ffffff",
                                font=theme.ui_font(15, True))

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Double-Button-1>", lambda e: self._confirm())
        self.bind("<Return>", lambda e: self._confirm())
        self.bind("<Escape>", lambda e: self._cancel())
        self.bind("<Motion>", self._on_hover)
        self.focus_force()
        self.grab_set()
        self._hint_id = None

    # ------------------------------------------------------------------
    def _on_press(self, event):
        self._start = (event.x, event.y)
        if self._rect_id:
            self.canvas.delete(self._rect_id)
        self._rect_id = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y,
            outline=theme.ACCENT, width=2, dash=(6, 4))

    def _on_drag(self, event):
        if not self._start or not self._rect_id:
            return
        x0, y0 = self._start
        self.canvas.coords(self._rect_id, x0, y0, event.x, event.y)
        self._show_size(x0, y0, event.x, event.y)

    def _on_release(self, event):
        if not self._start:
            return
        x0, y0 = self._start
        w, h = abs(event.x - x0), abs(event.y - y0)
        if w < 20 or h < 20:  # 误触，重置
            self._start = None
            if self._rect_id:
                self.canvas.delete(self._rect_id)
                self._rect_id = None
            return
        self._show_size(x0, y0, event.x, event.y)

    def _on_hover(self, event):
        """未拖拽时显示光标坐标，方便对齐。"""
        if self._start:
            return
        if self._hint_id:
            self.canvas.delete(self._hint_id)
        self._hint_id = self.canvas.create_text(
            event.x + 14, event.y + 14, text="%d, %d" % (event.x, event.y),
            fill="#ffffff", font=theme.ui_font(11), anchor="nw")

    def _show_size(self, x0, y0, x1, y1):
        if self._size_id:
            self.canvas.delete(self._size_id)
        w, h = abs(x1 - x0), abs(y1 - y0)
        self._size_id = self.canvas.create_text(
            (x0 + x1) // 2, min(y0, y1) - 16,
            text="%d × %d" % (w, h), fill="#ffffff", font=theme.ui_font(12, True))

    # ------------------------------------------------------------------
    def _confirm(self):
        if not self._start or not self._rect_id:
            self._cancel()
            return
        coords = self.canvas.coords(self._rect_id)
        if len(coords) < 4:
            self._cancel()
            return
        x0, y0, x1, y1 = coords
        vx, vy, _vw, _vh = virtual_screen()
        x, y = int(min(x0, x1)) + vx, int(min(y0, y1)) + vy
        w, h = int(abs(x1 - x0)), int(abs(y1 - y0))
        self._close()
        if w >= 20 and h >= 20 and self.on_done:
            self.on_done(x, y, w, h)

    def _cancel(self):
        self._close()
        if self.on_cancel:
            self.on_cancel()

    def _close(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()