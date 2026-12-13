"""自绘控件：tk 原生控件在mac/Win上样式差异大，这里统一成扁平深色风格。"""

from __future__ import annotations

import tkinter as tk

from . import theme


class FlatButton(tk.Label):
    """扁平按钮：用 Label 实现，避免 tk.Button 在 macOS 上忽略背景色。"""

    def __init__(self, master, text="", command=None, bg=None, fg=None,
                 hover=None, padx=14, pady=7, font=None, anchor="center",
                 radius_hint=True, **kwargs):
        self._bg = bg or theme.PANEL_HI
        self._hover = hover or theme.BORDER
        self._fg = fg or theme.TEXT
        self._command = command
        self._enabled = True
        super().__init__(master, text=text, bg=self._bg, fg=self._fg,
                         padx=padx, pady=pady,
                         font=font or theme.ui_font(12, True),
                         anchor=anchor, cursor="hand2", **kwargs)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    def _on_enter(self, _e=None):
        if self._enabled:
            self.configure(bg=self._hover)

    def _on_leave(self, _e=None):
        if self._enabled:
            self.configure(bg=self._bg)

    def _on_click(self, _e=None):
        if self._enabled and self._command:
            self._command()

    def set_text(self, text: str) -> None:
        self.configure(text=text)

    def set_enabled(self, enabled: bool) -> None:
        """禁用态变灰且不响应点击。"""
        self._enabled = enabled
        self.configure(bg=self._bg if enabled else theme.PANEL,
                       fg=self._fg if enabled else theme.TEXT_FAINT,
                       cursor="hand2" if enabled else "arrow")

    def set_colors(self, bg=None, hover=None, fg=None) -> None:
        if bg:
            self._bg = bg
        if hover:
            self._hover = hover
        if fg:
            self._fg = fg
        self.configure(bg=self._bg, fg=self._fg)


class ToggleSwitch(tk.Canvas):
    """开关：OBS 设置里常见的滑动开关。"""

    def __init__(self, master, value: bool = True, command=None, width=44, height=24):
        super().__init__(master, width=width, height=height, bg=theme.PANEL,
                         highlightthickness=0, bd=0)
        self._on = bool(value)
        self._command = command
        # 注意：不能叫 self._w（tkinter Widget 内部用它存控件路径名）
        self._sw, self._sh = width, height
        self._draw()
        self.bind("<Button-1>", self._toggle)
        self.configure(cursor="hand2")

    def _draw(self):
        self.delete("all")
        track = theme.ACCENT if self._on else theme.BORDER
        r = self._sh / 2
        self.create_oval(0, 0, self._sh, self._sh, fill=track, outline=track)
        self.create_oval(self._sw - self._sh, 0, self._sw, self._sh, fill=track, outline=track)
        self.create_rectangle(r, 0, self._sw - r, self._sh, fill=track, outline=track)
        knob_x = self._sw - self._sh + 2 if self._on else 2
        self.create_oval(knob_x, 2, knob_x + self._sh - 4, self._sh - 2,
                         fill="#ffffff", outline="")

    def _toggle(self, _e=None):
        self._on = not self._on
        self._draw()
        if self._command:
            self._command(self._on)

    def get(self) -> bool:
        return self._on

    def set(self, value: bool):
        self._on = bool(value)
        self._draw()


class Dropdown(tk.Frame):
    """下拉选择：自绘弹出列表，长设备名也不会被截断成原生 combobox 的白底。"""

    def __init__(self, master, values=None, value="", on_change=None, width=26, height=30):
        super().__init__(master, bg=theme.PANEL)
        self._values = list(values or [])
        self._value = value or (self._values[0] if self._values else "")
        self._on_change = on_change
        self._popup = None
        self._label = tk.Label(self, text=self._display(), bg=theme.PANEL_SUNKEN,
                               fg=theme.TEXT, anchor="w", padx=10,
                               font=theme.ui_font(12), cursor="hand2",
                               highlightthickness=1, highlightbackground=theme.BORDER)
        self._label.configure(width=width, height=1)
        self._label.pack(fill="x", ipady=6)
        self._arrow = tk.Label(self._label, text="▾", bg=theme.PANEL_SUNKEN,
                               fg=theme.TEXT_DIM, font=theme.ui_font(11))
        self._arrow.place(relx=1.0, rely=0.5, anchor="e", x=-8)
        self._label.bind("<Button-1>", self._open)
        self._label.bind("<Enter>", lambda e: self._label.configure(highlightbackground=theme.ACCENT))
        self._label.bind("<Leave>", lambda e: self._label.configure(highlightbackground=theme.BORDER))

    def _display(self) -> str:
        return self._value if self._value else "（未选择）"

    def set_values(self, values, keep=True):
        """刷新可选项；keep=True 时尽量保留当前值。"""
        self._values = list(values or [])
        if keep and self._value not in self._values:
            self._value = self._values[0] if self._values else ""
        elif not keep:
            self._value = self._values[0] if self._values else ""
        self._label.configure(text=self._display())

    def get(self) -> str:
        return self._value

    def set(self, value: str):
        self._value = value or ""
        self._label.configure(text=self._display())

    def _open(self, _e=None):
        if self._popup is not None:
            self._close()
            return
        if not self._values:
            return
        top = tk.Toplevel(self)
        top.overrideredirect(True)
        top.configure(bg=theme.BORDER)
        x = self._label.winfo_rootx()
        y = self._label.winfo_rooty() + self._label.winfo_height() + 2
        w = self._label.winfo_width()
        rows = min(len(self._values), 12)
        h = rows * 26 + 4
        # 屏幕下方空间不足时向上弹出
        if y + h > self.winfo_screenheight() - 20:
            y = self._label.winfo_rooty() - h - 2
        top.geometry("%dx%d+%d+%d" % (w, h, x, y))
        listbox = tk.Listbox(top, bg=theme.PANEL_SUNKEN, fg=theme.TEXT,
                             selectbackground=theme.ACCENT, selectforeground="#ffffff",
                             activestyle="none", bd=0, highlightthickness=0,
                             font=theme.ui_font(12))
        listbox.pack(fill="both", expand=True, padx=1, pady=1)
        for val in self._values:
            listbox.insert("end", val)
        if self._value in self._values:
            idx = self._values.index(self._value)
            listbox.selection_set(idx)
            listbox.see(idx)

        def choose(_e=None):
            sel = listbox.curselection()
            if sel:
                self.set(self._values[sel[0]])
                if self._on_change:
                    self._on_change(self._value)
            self._close()

        listbox.bind("<<ListboxSelect>>", choose)
        listbox.bind("<Return>", choose)
        top.bind("<Escape>", lambda e: self._close())
        self._popup = top
        try:
            top.attributes("-topmost", True)
            top.grab_set()
        except tk.TclError:
            pass
        listbox.focus_set()

    def _close(self):
        if self._popup is not None:
            try:
                self._popup.grab_release()
                self._popup.destroy()
            except tk.TclError:
                pass
            self._popup = None


class Entry(tk.Entry):
    """深色输入框。"""

    def __init__(self, master, textvariable=None, width=24, **kwargs):
        super().__init__(master, textvariable=textvariable, width=width,
                         bg=theme.PANEL_SUNKEN, fg=theme.TEXT,
                         insertbackground=theme.ACCENT, relief="flat",
                         highlightthickness=1, highlightbackground=theme.BORDER,
                         highlightcolor=theme.ACCENT, font=theme.ui_font(12), **kwargs)
        self.configure(disabledbackground=theme.PANEL, disabledforeground=theme.TEXT_FAINT)


class Card(tk.Frame):
    """带标题的面板容器，对齐 OBS 的 dock 风格。"""

    def __init__(self, master, title="", pad=12, **kwargs):
        super().__init__(master, bg=theme.PANEL, highlightthickness=1,
                         highlightbackground=theme.BORDER, **kwargs)
        self.header = None
        if title:
            self.header = tk.Frame(self, bg=theme.PANEL)
            self.header.pack(fill="x", padx=pad, pady=(pad, 0))
            tk.Label(self.header, text=title, bg=theme.PANEL, fg=theme.TEXT_DIM,
                     font=theme.ui_font(11, True), anchor="w").pack(side="left")
        self.body = tk.Frame(self, bg=theme.PANEL)
        self.body.pack(fill="both", expand=True, padx=pad, pady=(6 if title else pad, pad))


class ScrollFrame(tk.Frame):
    """可滚动容器（设置页内容多时用）。"""

    def __init__(self, master, bg=None, **kwargs):
        bg = bg or theme.PANEL
        super().__init__(master, bg=bg, **kwargs)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vbar = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview,
                                 bg=bg, troughcolor=bg, bd=0, highlightthickness=0,
                                 activebackground=theme.PANEL_HI)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        # 不显示原生滚动条：macOS 上它是一根突兀的白条，靠滚轮滚动即可
        self._vbar_visible = False
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind_all("<MouseWheel>", self._on_wheel, add="+")

    def _on_inner(self, _e=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)

    def _on_wheel(self, event):
        # 只有鼠标在容器内才滚动，避免抢别处的滚轮
        try:
            widget = self.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, KeyError):
            return
        if widget is None:
            return
        parent = widget
        inside = False
        while parent is not None:
            if parent is self:
                inside = True
                break
            parent = getattr(parent, "master", None)
        if inside:
            delta = -1 if event.delta > 0 else 1
            self.canvas.yview_scroll(delta * 2, "units")


def row(parent, label, hint="", bg=None) -> tk.Frame:
    """一行「标签 + 右侧控件」，返回右侧容器。"""
    bg = bg or theme.PANEL
    line = tk.Frame(parent, bg=bg)
    line.pack(fill="x", pady=5)
    left = tk.Frame(line, bg=bg)
    left.pack(side="left", anchor="w")
    tk.Label(left, text=label, bg=bg, fg=theme.TEXT, font=theme.ui_font(12)).pack(anchor="w")
    if hint:
        tk.Label(left, text=hint, bg=bg, fg=theme.TEXT_FAINT,
                 font=theme.ui_font(10)).pack(anchor="w", pady=(1, 0))
    right = tk.Frame(line, bg=bg)
    right.pack(side="right", anchor="e")
    return right