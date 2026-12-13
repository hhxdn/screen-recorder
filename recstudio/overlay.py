"""录制悬浮窗：置顶小窗，显示计时并提供暂停/停止，可拖动。"""

from __future__ import annotations

import tkinter as tk

from . import theme


class RecordingOverlay(tk.Toplevel):
    """始终置顶的录制状态条。"""

    def __init__(self, master, on_pause=None, on_stop=None, pos=None, elapsed=0.0):
        super().__init__(master)
        self.on_pause = on_pause
        self.on_stop = on_stop
        self._elapsed = elapsed
        self._paused = False
        self._drag = None
        self._blink = True

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        try:
            self.attributes("-alpha", 0.96)
        except tk.TclError:
            pass
        self.configure(bg=theme.BG)

        outer = tk.Frame(self, bg=theme.BG, highlightthickness=1,
                         highlightbackground=theme.REC)
        outer.pack(fill="both", expand=True)

        self.dot = tk.Canvas(outer, width=14, height=14, bg=theme.BG,
                             highlightthickness=0, bd=0)
        self.dot.pack(side="left", padx=(12, 6), pady=10)
        self._dot_id = self.dot.create_oval(3, 3, 12, 12, fill=theme.REC, outline="")

        self.time_label = tk.Label(outer, text="00:00:00", bg=theme.BG, fg="#ffffff",
                                   font=theme.mono_font(15))
        self.time_label.pack(side="left", padx=(0, 14))

        # 暂停 / 继续
        self.pause_btn = tk.Label(outer, text="❙❙", bg=theme.PANEL_HI, fg=theme.TEXT,
                                  font=theme.ui_font(11), padx=10, pady=4, cursor="hand2")
        self.pause_btn.pack(side="left", padx=(0, 6), pady=8)
        self.pause_btn.bind("<Button-1>", lambda e: self._toggle_pause())
        self.pause_btn.bind("<Enter>", lambda e: self.pause_btn.configure(bg=theme.BORDER))
        self.pause_btn.bind("<Leave>", lambda e: self.pause_btn.configure(bg=theme.PANEL_HI))

        # 停止
        self.stop_btn = tk.Label(outer, text="■", bg=theme.REC, fg="#ffffff",
                                 font=theme.ui_font(11), padx=10, pady=4, cursor="hand2")
        self.stop_btn.pack(side="left", padx=(0, 12), pady=8)
        self.stop_btn.bind("<Button-1>", lambda e: self.on_stop and self.on_stop())
        self.stop_btn.bind("<Enter>", lambda e: self.stop_btn.configure(bg=theme.REC_DARK))
        self.stop_btn.bind("<Leave>", lambda e: self.stop_btn.configure(bg=theme.REC))

        # 拖动：整条都可拖
        for widget in (outer, self.time_label, self.dot):
            widget.bind("<ButtonPress-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)

        self._place(pos)
        self._tick()

    # ------------------------------------------------------------------
    def _place(self, pos):
        self.update_idletasks()
        w = self.winfo_reqwidth()
        if pos and len(pos) == 2 and pos[0] is not None:
            x, y = int(pos[0]), int(pos[1])
        else:
            x = self.winfo_screenwidth() - w - 32
            y = 40
        self.geometry("+%d+%d" % (x, y))

    def _drag_start(self, event):
        self._drag = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def _drag_move(self, event):
        if not self._drag:
            return
        x = event.x_root - self._drag[0]
        y = event.y_root - self._drag[1]
        self.geometry("+%d+%d" % (x, y))

    def position(self):
        return [self.winfo_x(), self.winfo_y()]

    # ------------------------------------------------------------------
    def _toggle_pause(self):
        self._paused = not self._paused
        self.pause_btn.configure(text="▶" if self._paused else "❙❙")
        self.dot.itemconfigure(self._dot_id,
                               fill=theme.WARN if self._paused else theme.REC)
        if self.on_pause:
            self.on_pause()

    def set_paused(self, paused: bool):
        """外部（快捷键/主按钮）改变暂停状态时同步显示。"""
        if self._paused != paused:
            self._paused = paused
            self.pause_btn.configure(text="▶" if paused else "❙❙")
            self.dot.itemconfigure(self._dot_id,
                                   fill=theme.WARN if paused else theme.REC)

    def set_time(self, seconds: float):
        self._elapsed = seconds
        self.time_label.configure(text=theme.fmt_duration(seconds))

    def _tick(self):
        # 呼吸灯：录制中闪烁，暂停时常亮
        if not self._paused:
            self._blink = not self._blink
            self.dot.itemconfigure(self._dot_id,
                                   fill=theme.REC if self._blink else theme.REC_DARK)
        self.after(600, self._tick)