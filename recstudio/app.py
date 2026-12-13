"""主窗口：OBS 风格的三栏布局 + 底部控制条。"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox

from . import (__version__, config as config_mod, devices, hotkeys, overlay as overlay_mod,
               platform_utils, recorder as recorder_mod, region_select, theme, widgets, windows)
from .settings_dialog import SettingsDialog

MODES = [
    ("screen", "⛶", "全屏录制", "录整块显示器画面"),
    ("region", "▭", "固定区域", "只录框选出来的一块"),
    ("window", "❐", "应用窗口", "锁定某个应用窗口"),
    ("camera", "◉", "摄像头", "录制摄像头画面"),
]


class MainWindow(tk.Tk):
    """RecStudio 主窗口。"""

    def __init__(self):
        super().__init__()
        self.cfg = config_mod.load()
        self.ffmpeg = platform_utils.find_ffmpeg(self.cfg["ffmpeg"].get("path", "auto"))
        theme.install_font_defaults(self)

        self.title("RecStudio 录屏 v%s" % __version__)
        self.configure(bg=theme.BG)
        self.geometry(self.cfg["ui"].get("window_geometry") or "1180x760")
        self.minsize(1000, 640)

        self.recorder = None
        self.overlay = None
        self.queue = queue.Queue()
        self._preview_img = None
        self._preview_busy = False
        self._save_busy = False
        self.device_info = {"video": [], "audio": [], "screens": []}
        self.window_list = []

        self._build()
        self._bind_events()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # 后台加载设备/窗口，界面先出来
        self.after(120, self._load_devices_async)
        # 启动全局快捷键
        self.hotkeys = hotkeys.GlobalHotkeys(on_trigger=lambda n: self.queue.put(("hotkey", n)))
        self._apply_hotkeys()
        self.hotkeys.start()
        # 快捷键在 macOS 需要「辅助功能/输入监控」授权，没授权时静默失效，这里明确提示一次
        if platform_utils.IS_MAC and not hotkeys.has_permission():
            self.after(900, lambda: self._set_message(
                "全局快捷键未授权：系统设置 → 隐私与安全性 → 辅助功能 / 输入监控"))

        self.queue_pump()
        self._tick()

    # ==================================================================
    # 界面搭建
    # ==================================================================
    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self._build_header()
        self._build_body()
        self._build_footer()

    # ---------------- 顶栏 ----------------
    def _build_header(self):
        head = tk.Frame(self, bg=theme.BG)
        head.grid(row=0, column=0, sticky="ew")
        inner = tk.Frame(head, bg=theme.BG)
        inner.pack(fill="x", padx=18, pady=(12, 10))

        logo = tk.Canvas(inner, width=26, height=26, bg=theme.BG, highlightthickness=0)
        logo.create_oval(3, 3, 23, 23, outline=theme.REC, width=3)
        logo.create_oval(9, 9, 17, 17, fill=theme.REC, outline="")
        logo.pack(side="left")
        tk.Label(inner, text=" RecStudio", bg=theme.BG, fg=theme.TEXT,
                 font=theme.ui_font(14, True)).pack(side="left")
        tk.Label(inner, text="录屏工具", bg=theme.BG, fg=theme.TEXT_FAINT,
                 font=theme.ui_font(10)).pack(side="left", padx=(8, 0), pady=(3, 0))

        self.ffmpeg_warn = tk.Label(inner, text="", bg=theme.BG, fg=theme.WARN,
                                    font=theme.ui_font(11))
        self.ffmpeg_warn.pack(side="left", padx=16)
        if not self.ffmpeg:
            self.ffmpeg_warn.configure(text="未找到 ffmpeg，请运行 tools/setup_ffmpeg.py")

        widgets.FlatButton(inner, "⚙  设置", command=self.open_settings,
                           padx=14, pady=6).pack(side="right")
        self.status_pill = tk.Label(inner, text="● 就绪", bg=theme.PANEL, fg=theme.OK,
                                    font=theme.ui_font(11, True), padx=12, pady=5)
        self.status_pill.pack(side="right", padx=10)

        tk.Frame(head, bg=theme.BORDER, height=1).pack(fill="x")

    # ---------------- 主区域 ----------------
    def _build_body(self):
        body = tk.Frame(self, bg=theme.BG)
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)

        # 左侧：来源
        left = tk.Frame(body, bg=theme.BG, width=272)
        left.grid(row=0, column=0, sticky="nsw", padx=(14, 8), pady=10)
        left.pack_propagate(False)
        self._build_left(left)

        # 中间：预览
        center = tk.Frame(body, bg=theme.BG)
        center.grid(row=0, column=1, sticky="nsew", pady=10)
        self._build_center(center)

        # 右侧：控制与统计
        right = tk.Frame(body, bg=theme.BG, width=300)
        right.grid(row=0, column=2, sticky="nse", padx=(8, 14), pady=10)
        right.pack_propagate(False)
        self._build_right(right)

    def _build_left(self, parent):
        card = widgets.Card(parent, "录制来源", pad=10)
        card.pack(fill="x")
        self.mode_buttons = {}
        for key, glyph, title, sub in MODES:
            self.mode_buttons[key] = self._mode_row(card.body, key, glyph, title, sub)

        self.props_card = widgets.Card(parent, "来源属性", pad=10)
        self.props_card.pack(fill="x", pady=(10, 0))
        self.props_body = self.props_card.body

        self.audio_card = widgets.Card(parent, "声音", pad=10)
        self.audio_card.pack(fill="x", pady=(10, 0))
        self._build_audio_quick(self.audio_card.body)

        self._refresh_mode_ui()

    def _mode_row(self, parent, key, glyph, title, sub):
        """一行来源选项，选中时左侧出现强调色竖条。"""
        row = tk.Frame(parent, bg=theme.PANEL, cursor="hand2")
        row.pack(fill="x", pady=2)
        bar = tk.Frame(row, bg=theme.PANEL, width=3)
        bar.pack(side="left", fill="y")
        icon = tk.Label(row, text=glyph, bg=theme.PANEL, fg=theme.TEXT_DIM,
                        font=theme.ui_font(15), width=2, cursor="hand2")
        icon.pack(side="left", pady=6)
        box = tk.Frame(row, bg=theme.PANEL)
        box.pack(side="left", fill="x", expand=True)
        t = tk.Label(box, text=title, bg=theme.PANEL, fg=theme.TEXT,
                     font=theme.ui_font(12, True), anchor="w", cursor="hand2")
        t.pack(fill="x")
        s = tk.Label(box, text=sub, bg=theme.PANEL, fg=theme.TEXT_FAINT,
                     font=theme.ui_font(10), anchor="w", cursor="hand2")
        s.pack(fill="x")
        parts = {"row": row, "bar": bar, "icon": icon, "title": t, "sub": s, "box": box}

        def select(_e=None):
            self.cfg["mode"] = key
            self._refresh_mode_ui()

        for widget in (row, bar, icon, box, t, s):
            widget.bind("<Button-1>", select)
            widget.bind("<Enter>", lambda e, k=key: self._hover_mode(k, True))
            widget.bind("<Leave>", lambda e, k=key: self._hover_mode(k, False))
        return parts

    def _hover_mode(self, key, entering):
        if self.cfg["mode"] == key:
            return
        bg = theme.PANEL_HI if entering else theme.PANEL
        for widget in self.mode_buttons[key].values():
            try:
                widget.configure(bg=bg)
            except tk.TclError:
                pass

    def _refresh_mode_ui(self):
        """切换来源模式时更新高亮与属性面板。"""
        current = self.cfg["mode"]
        for key, parts in self.mode_buttons.items():
            active = key == current
            bg = theme.PANEL_HI if active else theme.PANEL
            for name in ("row", "icon", "box", "title", "sub"):
                parts[name].configure(bg=bg)
            parts["bar"].configure(bg=theme.ACCENT if active else bg)
            parts["icon"].configure(fg=theme.ACCENT if active else theme.TEXT_DIM)
        self._render_props()

    def _render_props(self):
        for child in self.props_body.winfo_children():
            child.destroy()
        mode = self.cfg["mode"]
        if mode == "screen":
            self._props_screen()
        elif mode == "region":
            self._props_region()
        elif mode == "window":
            self._props_window()
        else:
            self._props_camera()
        if hasattr(self, "mode_hint"):
            self._update_mode_hint()   # 底部提示条跟随来源变化
        self._refresh_preview(force=True)

    def _props_screen(self):
        displays = platform_utils.displays()
        names = ["显示器 %d（%d×%d）" % (i + 1, int(d["w"]), int(d["h"]))
                 for i, d in enumerate(displays)]
        cur = int(self.cfg["screen"].get("display", 0))
        cur = min(cur, len(names) - 1)
        holder = tk.Frame(self.props_body, bg=theme.PANEL)
        holder.pack(fill="x")

        def on_change(value):
            idx = names.index(value) if value in names else 0
            self.cfg["screen"]["display"] = idx
            self.cfg["screen"]["device_index"] = None
            self._refresh_preview(force=True)

        dd = widgets.Dropdown(holder, names, names[cur], on_change=on_change, width=22)
        dd.pack(fill="x")
        tk.Label(self.props_body, text="整块屏幕，鼠标指针跟随设置", bg=theme.PANEL,
                 fg=theme.TEXT_FAINT, font=theme.ui_font(10), anchor="w").pack(fill="x", pady=(6, 0))

    def _props_region(self):
        r = self.cfg["region"]
        grid = tk.Frame(self.props_body, bg=theme.PANEL)
        grid.pack(fill="x")
        self._region_vars = {}
        for i, (key, label) in enumerate((("x", "X"), ("y", "Y"), ("w", "宽"), ("h", "高"))):
            tk.Label(grid, text=label, bg=theme.PANEL, fg=theme.TEXT_DIM,
                     font=theme.ui_font(10)).grid(row=i // 2, column=(i % 2) * 2, sticky="w",
                                                  padx=(0, 4), pady=3)
            var = tk.StringVar(value=str(int(r.get(key, 0))))
            self._region_vars[key] = var
            entry = widgets.Entry(grid, textvariable=var, width=7)
            entry.grid(row=i // 2, column=(i % 2) * 2 + 1, sticky="w", padx=(0, 10), pady=3)
            entry.bind("<FocusOut>", lambda e: self._apply_region_inputs())
        widgets.FlatButton(self.props_body, "▭  框选区域", command=self.pick_region,
                           bg=theme.PANEL_HI, padx=10, pady=6).pack(fill="x", pady=(8, 0))
        tk.Label(self.props_body, text="也可以直接修改上面的坐标和尺寸", bg=theme.PANEL,
                 fg=theme.TEXT_FAINT, font=theme.ui_font(10), anchor="w").pack(fill="x", pady=(6, 0))

    def _apply_region_inputs(self):
        try:
            for key, var in self._region_vars.items():
                self.cfg["region"][key] = max(16, int(float(var.get())))
        except (ValueError, AttributeError):
            return
        self._refresh_preview(force=True)

    def _props_window(self):
        names = [self._window_label(w) for w in self.window_list]
        cur_id = self.cfg["window"].get("id")
        cur_label = ""
        for w in self.window_list:
            if w["id"] == cur_id:
                cur_label = self._window_label(w)
                break
        if not names:
            names = ["（暂无可选窗口，点刷新）"]

        holder = tk.Frame(self.props_body, bg=theme.PANEL)
        holder.pack(fill="x")

        def on_change(value):
            for w in self.window_list:
                if self._window_label(w) == value:
                    self.cfg["window"].update({"id": w["id"], "title": w["title"],
                                               "owner": w["owner"],
                                               "bounds": [w["x"], w["y"], w["w"], w["h"]]})
                    break
            self._refresh_preview(force=True)

        dd = widgets.Dropdown(holder, names, cur_label or names[0],
                              on_change=on_change, width=24)
        dd.pack(fill="x")
        self._window_dd = dd
        widgets.FlatButton(self.props_body, "↻  刷新窗口列表", command=self._load_windows_async,
                           padx=10, pady=6).pack(fill="x", pady=(8, 0))
        note = windows.windows_need_permission_note()
        if note:
            tk.Label(self.props_body, text=note, bg=theme.PANEL, fg=theme.TEXT_FAINT,
                     font=theme.ui_font(10), wraplength=230, justify="left",
                     anchor="w").pack(fill="x", pady=(6, 0))

    def _window_label(self, w):
        title = w["title"]
        if len(title) > 30:
            title = title[:30] + "…"
        return "%s — %s" % (w["owner"], title) if title else w["owner"]

    def _props_camera(self):
        cams = self.device_info["video"]
        names = [c[1] for c in cams] or ["（未检测到摄像头）"]
        cur_name = self.cfg["camera"].get("name") or names[0]
        if cur_name not in names:
            cur_name = names[0]
        holder = tk.Frame(self.props_body, bg=theme.PANEL)
        holder.pack(fill="x")

        def on_change(value):
            for idx, name, _uid in cams:
                if name == value:
                    self.cfg["camera"]["index"] = idx
                    self.cfg["camera"]["name"] = name
                    break
            self._refresh_preview(force=True)

        widgets.Dropdown(holder, names, cur_name, on_change=on_change, width=22).pack(fill="x")
        if cams and not self.cfg["camera"].get("name"):
            self.cfg["camera"]["name"] = cams[0][1]
            self.cfg["camera"]["index"] = cams[0][0]
        row = tk.Frame(self.props_body, bg=theme.PANEL)
        row.pack(fill="x", pady=(8, 0))
        tk.Label(row, text="分辨率", bg=theme.PANEL, fg=theme.TEXT_DIM,
                 font=theme.ui_font(10)).pack(side="left")

        def size_change(value):
            self.cfg["camera"]["size"] = value
            self._refresh_preview(force=True)

        widgets.Dropdown(row, ["640x480", "1280x720", "1920x1080"],
                         self.cfg["camera"].get("size", "1280x720"),
                         on_change=size_change, width=12).pack(side="right")

    def _build_audio_quick(self, parent):
        modes = {"none": "不录制声音", "mic": "麦克风",
                 "system": "系统声音", "both": "麦克风 + 系统声音"}
        holder = tk.Frame(parent, bg=theme.PANEL)
        holder.pack(fill="x")

        def on_change(value):
            self.cfg["audio"]["mode"] = {v: k for k, v in modes.items()}.get(value, "none")
            self._refresh_audio_devices()

        self.audio_mode_dd = widgets.Dropdown(
            holder, list(modes.values()),
            modes.get(self.cfg["audio"].get("mode", "none"), "不录制声音"),
            on_change=on_change, width=22)
        self.audio_mode_dd.pack(fill="x")
        self.audio_dev_holder = tk.Frame(parent, bg=theme.PANEL)
        self.audio_dev_holder.pack(fill="x", pady=(8, 0))
        self._refresh_audio_devices()

    def _refresh_audio_devices(self):
        for child in self.audio_dev_holder.winfo_children():
            child.destroy()
        mode = self.cfg["audio"].get("mode", "none")
        if mode == "none":
            tk.Label(self.audio_dev_holder, text="当前不采集声音", bg=theme.PANEL,
                     fg=theme.TEXT_FAINT, font=theme.ui_font(10), anchor="w").pack(fill="x")
            return
        names = [("%s" % idx) if platform_utils.IS_MAC else name
                 for idx, name, _uid in self.device_info["audio"]] or [""]
        labels = [name for _idx, name, _uid in self.device_info["audio"]] or ["（无可用设备）"]

        if mode in ("mic", "both"):
            tk.Label(self.audio_dev_holder, text="麦克风", bg=theme.PANEL, fg=theme.TEXT_DIM,
                     font=theme.ui_font(10), anchor="w").pack(fill="x")
            cur = self.cfg["audio"].get("mic") or (names[0] if names else "")
            label = labels[names.index(cur)] if cur in names else labels[0]

            def on_mic(value):
                self.cfg["audio"]["mic"] = names[labels.index(value)] if value in labels else value

            widgets.Dropdown(self.audio_dev_holder, labels, label, on_change=on_mic,
                             width=22).pack(fill="x", pady=(2, 6))
        if mode in ("system", "both"):
            tk.Label(self.audio_dev_holder, text="系统声音设备", bg=theme.PANEL,
                     fg=theme.TEXT_DIM, font=theme.ui_font(10), anchor="w").pack(fill="x")
            cur = self.cfg["audio"].get("system") or (names[0] if names else "")
            label = labels[names.index(cur)] if cur in names else labels[0]

            def on_sys(value):
                self.cfg["audio"]["system"] = names[labels.index(value)] if value in labels else value

            widgets.Dropdown(self.audio_dev_holder, labels, label, on_change=on_sys,
                             width=22).pack(fill="x", pady=(2, 0))

    # ---------------- 中间预览 ----------------
    def _build_center(self, parent):
        wrapper = tk.Frame(parent, bg=theme.BG)
        wrapper.pack(fill="both", expand=True, padx=4)

        head = tk.Frame(wrapper, bg=theme.BG)
        head.pack(fill="x", pady=(0, 8))
        tk.Label(head, text="预览", bg=theme.BG, fg=theme.TEXT_DIM,
                 font=theme.ui_font(11, True)).pack(side="left")
        self.preview_hint = tk.Label(head, text="", bg=theme.BG, fg=theme.TEXT_FAINT,
                                     font=theme.ui_font(10))
        self.preview_hint.pack(side="left", padx=10)
        widgets.FlatButton(head, "↻ 刷新预览", command=lambda: self._refresh_preview(force=True),
                           padx=10, pady=4).pack(side="right")

        frame = tk.Frame(wrapper, bg=theme.PANEL_SUNKEN, highlightthickness=1,
                         highlightbackground=theme.BORDER)
        frame.pack(fill="both", expand=True)
        self.preview_canvas = tk.Canvas(frame, bg=theme.PANEL_SUNKEN, highlightthickness=0, bd=0)
        self.preview_canvas.pack(fill="both", expand=True)
        self.preview_canvas.bind("<Configure>", self._on_preview_resize)
        self._preview_resize_job = None

        # 底部提示条
        bar = tk.Frame(wrapper, bg=theme.BG)
        bar.pack(fill="x", pady=(8, 0))
        self.mode_hint = tk.Label(bar, text="", bg=theme.BG, fg=theme.TEXT_FAINT,
                                  font=theme.ui_font(10), anchor="w")
        self.mode_hint.pack(side="left")
        self.cmd_btn = widgets.FlatButton(bar, "查看录制命令", command=self.show_command,
                                          padx=8, pady=3, font=theme.ui_font(10),
                                          bg=theme.BG, hover=theme.PANEL_HI, fg=theme.TEXT_FAINT)
        self.cmd_btn.pack(side="right")
        self._update_mode_hint()

    def _update_mode_hint(self):
        mode = self.cfg["mode"]
        if mode == "screen":
            d = platform_utils.displays()[min(self.cfg["screen"].get("display", 0),
                                             len(platform_utils.displays()) - 1)]
            text = "整屏 %d×%d（采集分辨率 %d×%d）" % (
                d["w"], d["h"], d["w"] * d["scale"], d["h"] * d["scale"])
        elif mode == "region":
            r = self.cfg["region"]
            text = "区域 %d, %d  %d×%d" % (r["x"], r["y"], r["w"], r["h"])
        elif mode == "window":
            w = self.cfg["window"]
            text = "窗口：%s" % (w.get("owner") or "未选择")
        else:
            text = "摄像头：%s" % (self.cfg["camera"].get("name") or "未选择")
        self.mode_hint.configure(text=text)

    def _on_preview_resize(self, _event=None):
        if self._preview_resize_job:
            self.after_cancel(self._preview_resize_job)
        self._preview_resize_job = self.after(350, lambda: self._refresh_preview(force=False))

    # ---------------- 右侧控制 ----------------
    def _build_right(self, parent):
        card = widgets.Card(parent, "录制控制", pad=12)
        card.pack(fill="x")
        body = card.body

        self.timer_label = tk.Label(body, text="00:00:00", bg=theme.PANEL, fg="#ffffff",
                                    font=theme.mono_font(28), anchor="w")
        self.timer_label.pack(fill="x")

        self.state_label = tk.Label(body, text="就绪", bg=theme.PANEL, fg=theme.TEXT_DIM,
                                    font=theme.ui_font(11), anchor="w")
        self.state_label.pack(fill="x", pady=(0, 8))

        stats = tk.Frame(body, bg=theme.PANEL)
        stats.pack(fill="x")
        self.stat_labels = {}
        rows = [("fps", "帧率"), ("bitrate", "码率"), ("size", "文件大小"), ("mode", "来源")]
        for i, (key, label) in enumerate(rows):
            tk.Label(stats, text=label, bg=theme.PANEL, fg=theme.TEXT_FAINT,
                     font=theme.ui_font(10), anchor="w").grid(row=i, column=0, sticky="w", pady=2)
            val = tk.Label(stats, text="—", bg=theme.PANEL, fg=theme.TEXT,
                           font=theme.ui_font(11), anchor="e")
            val.grid(row=i, column=1, sticky="e", pady=2)
            self.stat_labels[key] = val
        stats.grid_columnconfigure(1, weight=1)

        tk.Frame(body, bg=theme.BORDER, height=1).pack(fill="x", pady=10)
        tk.Label(body, text="输出文件", bg=theme.PANEL, fg=theme.TEXT_FAINT,
                 font=theme.ui_font(10), anchor="w").pack(fill="x")
        self.out_label = tk.Label(body, text=self._output_preview_text(), bg=theme.PANEL,
                                  fg=theme.TEXT_DIM, font=theme.ui_font(10), anchor="w",
                                  wraplength=250, justify="left")
        self.out_label.pack(fill="x", pady=(2, 0))

        recent = widgets.Card(parent, "最近录制", pad=12)
        recent.pack(fill="both", expand=True, pady=(10, 0))
        self.recent_body = recent.body
        self._render_recent()

    def _output_preview_text(self):
        folder = self.cfg["output"].get("dir") or ""
        return os.path.join(folder, "…." + self.cfg["output"].get("container", "mp4"))

    def _render_recent(self):
        for child in self.recent_body.winfo_children():
            child.destroy()
        history = self.cfg.get("history") or []
        if not history:
            tk.Label(self.recent_body, text="还没有录制记录", bg=theme.PANEL,
                     fg=theme.TEXT_FAINT, font=theme.ui_font(10), anchor="w").pack(fill="x")
            return
        for path in history[:6]:
            row = tk.Frame(self.recent_body, bg=theme.PANEL, cursor="hand2")
            row.pack(fill="x", pady=2)
            name = os.path.basename(path)
            lbl = tk.Label(row, text="▸ " + (name[:26] + "…" if len(name) > 26 else name),
                           bg=theme.PANEL, fg=theme.TEXT, font=theme.ui_font(11), anchor="w")
            lbl.pack(side="left", fill="x", expand=True)
            size = ""
            if os.path.exists(path):
                size = theme.fmt_size(os.path.getsize(path))
            tk.Label(row, text=size or "已删除", bg=theme.PANEL, fg=theme.TEXT_FAINT,
                     font=theme.ui_font(9)).pack(side="right")
            for widget in (row, lbl):
                widget.bind("<Button-1>", lambda e, p=path: self._open_file(p))
                widget.bind("<Enter>", lambda e, r=row: r.configure(bg=theme.PANEL_HI))
                widget.bind("<Leave>", lambda e, r=row: r.configure(bg=theme.PANEL))

    def _open_file(self, path):
        if not os.path.exists(path):
            messagebox.showinfo("文件不存在", "该文件已被移动或删除。", parent=self)
            return
        try:
            if platform_utils.IS_WIN:
                os.startfile(path)  # noqa: S606
            elif platform_utils.IS_MAC:
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError:
            platform_utils.open_in_file_manager(os.path.dirname(path))

    # ---------------- 底部控制条 ----------------
    def _build_footer(self):
        foot = tk.Frame(self, bg=theme.BG)
        foot.grid(row=2, column=0, sticky="ew")
        tk.Frame(foot, bg=theme.BORDER, height=1).pack(fill="x")
        inner = tk.Frame(foot, bg=theme.BG)
        inner.pack(fill="x", padx=18, pady=12)

        self.btn_record = widgets.FlatButton(inner, "●  开始录制", command=self.toggle_record,
                                             bg=theme.REC, hover=theme.REC_DARK,
                                             fg="#ffffff", padx=22, pady=11,
                                             font=theme.ui_font(13, True))
        self.btn_record.pack(side="left")

        self.btn_pause = widgets.FlatButton(inner, "❙❙  暂停", command=self.toggle_pause,
                                            padx=16, pady=11)
        self.btn_pause.pack(side="left", padx=8)
        self.btn_pause.set_enabled(False)

        self.btn_stop = widgets.FlatButton(inner, "■  停止", command=self.stop_record,
                                           padx=16, pady=11)
        self.btn_stop.pack(side="left")
        self.btn_stop.set_enabled(False)

        # 中间开关
        mid = tk.Frame(inner, bg=theme.BG)
        mid.pack(side="left", padx=22)
        self.sw_overlay = self._footer_toggle(mid, "悬浮窗", self.cfg["ui"]["show_overlay"],
                                              self._on_toggle_overlay_ui)
        self.sw_mouse = self._footer_toggle(mid, "鼠标指针", self.cfg["ui"]["show_mouse"],
                                            self._on_toggle_mouse)

        # 右侧目录
        right = tk.Frame(inner, bg=theme.BG)
        right.pack(side="right")
        widgets.FlatButton(right, "打开目录", command=lambda: platform_utils.open_in_file_manager(
            self.cfg["output"].get("dir") or ""), padx=12, pady=6).pack(side="right", padx=(8, 0))
        self.footer_dir = tk.Label(right, text=self._short_dir(), bg=theme.BG,
                                   fg=theme.TEXT_FAINT, font=theme.ui_font(10))
        self.footer_dir.pack(side="right")

        self.message = tk.Label(inner, text="", bg=theme.BG, fg=theme.WARN,
                                font=theme.ui_font(10))
        self.message.pack(side="right", padx=16)

    def _footer_toggle(self, parent, label, value, command):
        box = tk.Frame(parent, bg=theme.BG)
        box.pack(side="left", padx=(0, 14))
        sw = widgets.ToggleSwitch(box, value, command=command)
        sw.configure(bg=theme.BG)
        sw.pack(side="left")
        tk.Label(box, text=" " + label, bg=theme.BG, fg=theme.TEXT_DIM,
                 font=theme.ui_font(10)).pack(side="left")
        return sw

    def _short_dir(self):
        path = self.cfg["output"].get("dir") or ""
        home = os.path.expanduser("~")
        if path.startswith(home):
            path = "~" + path[len(home):]
        return path if len(path) <= 42 else "…" + path[-41:]

    # ==================================================================
    # 事件与数据
    # ==================================================================
    def _bind_events(self):
        self.bind("<space>", lambda e: self._space_handler())

    def _space_handler(self):
        # 焦点不在输入框时空格 = 开始/停止
        widget = self.focus_get()
        if isinstance(widget, (tk.Entry, tk.Text)):
            return
        self.toggle_record()

    def _on_toggle_overlay_ui(self, value):
        self.cfg["ui"]["show_overlay"] = value
        if not value and self.overlay:
            self._close_overlay()
        elif value and self.recorder and self.recorder.state != "idle":
            self._show_overlay()

    def _on_toggle_mouse(self, value):
        self.cfg["ui"]["show_mouse"] = value
        if self.recorder and self.recorder.state != "idle":
            self._set_message("鼠标指针设置将在下次录制生效")

    def _set_message(self, text, color=None):
        self.message.configure(text=text, fg=color or theme.WARN)
        if text:
            self.after(6000, lambda: self.message.configure(text=""))

    def _load_devices_async(self):
        def work():
            info = devices.list_devices(self.ffmpeg)
            self.queue.put(("devices", info))
        threading.Thread(target=work, daemon=True).start()

    def _load_windows_async(self):
        def work():
            self.queue.put(("windows", windows.list_windows()))
        threading.Thread(target=work, daemon=True).start()

    def _apply_hotkeys(self):
        hk = self.cfg["hotkeys"]
        for name in ("toggle_record", "toggle_pause", "toggle_overlay"):
            self.hotkeys.register(name, hk.get(name, ""))

    # ==================================================================
    # 消息泵 / 定时刷新
    # ==================================================================
    def queue_pump(self):
        try:
            while True:
                kind, data = self.queue.get_nowait()
                self._handle(kind, data)
        except queue.Empty:
            pass
        self.after(70, self.queue_pump)

    def _handle(self, kind, data):
        if kind == "devices":
            self.device_info = data
            if self.cfg["mode"] == "camera":
                self._render_props()
            self._refresh_audio_devices()
        elif kind == "windows":
            self.window_list = data
            if self.cfg["mode"] == "window":
                self._render_props()
        elif kind == "hotkey":
            self._on_hotkey(data)
        elif kind == "preview":
            # 录制已经开始时才回来的旧预览帧直接丢掉，避免盖掉"正在录制"画面
            if self.recorder and self.recorder.state != "idle":
                pass
            else:
                self._show_preview(data)
        elif kind == "error":
            self._set_message("录制异常：%s" % data, theme.REC)
            self._after_record_failed()
        elif kind == "saved":
            self._on_saved(data)
        elif kind == "stats":
            self._update_stats(data)
        elif kind == "warning":
            self._set_message("提示：%s" % data)
        elif kind == "log":
            pass  # 详细日志仅在调试时使用
        elif kind == "preview_done":
            self._preview_busy = False
        elif kind == "preview_error":
            self._set_message("预览失败：%s" % data)

    def _on_hotkey(self, name):
        if name == "toggle_record":
            self.toggle_record()
        elif name == "toggle_pause":
            self.toggle_pause()
        elif name == "toggle_overlay":
            value = not self.cfg["ui"]["show_overlay"]
            self.cfg["ui"]["show_overlay"] = value
            self.sw_overlay.set(value)
            if value and self.recorder and self.recorder.state != "idle":
                self._show_overlay()
            else:
                self._close_overlay()

    def _tick(self):
        """200ms 刷新计时器与自动分段检查。"""
        rec = self.recorder
        if rec and rec.state != "idle":
            elapsed = rec.elapsed
            self.timer_label.configure(text=theme.fmt_duration(elapsed))
            if self.overlay and self.overlay.winfo_exists():
                self.overlay.set_time(elapsed)
        self.after(200, self._tick)

    def _update_stats(self, stats):
        fps = stats.get("fps", 0) or 0
        self.stat_labels["fps"].configure(text="%.0f" % fps if fps else "—")
        self.stat_labels["bitrate"].configure(text=stats.get("bitrate") or "—")
        self.stat_labels["size"].configure(text=theme.fmt_size(stats.get("size", 0)))
        self.stat_labels["mode"].configure(text={"screen": "全屏", "region": "区域",
                                                 "window": "窗口", "camera": "摄像头"
                                                 }.get(self.cfg["mode"], "—"))

    # ==================================================================
    # 预览
    # ==================================================================
    def _refresh_preview(self, force=False):
        # 界面尚未搭完（初始化阶段 _render_props 会提前调用）时直接跳过
        if not hasattr(self, "preview_canvas"):
            return
        if self.recorder and self.recorder.state != "idle":
            return
        if not force and not self.cfg["ui"].get("preview", False):
            if not self._preview_img:
                self._draw_placeholder()
            return
        if self._preview_busy or not self.ffmpeg:
            return
        width = max(320, self.preview_canvas.winfo_width() - 8)
        self._preview_busy = True
        cfg = self.cfg
        ffmpeg = self.ffmpeg

        def work():
            tmp = os.path.join(platform_utils.app_data_dir(), "preview.png")
            try:
                rec = recorder_mod.SegmentRecorder(cfg, ffmpeg)
                cmd = rec.build_preview_command(tmp, width)
                subprocess.run(cmd, capture_output=True, timeout=25)
                self.queue.put(("preview", tmp))
            except Exception as exc:  # noqa: BLE001 - 预览失败不应影响录制
                self.queue.put(("preview_error", str(exc)))
            finally:
                self.queue.put(("preview_done", None))

        threading.Thread(target=work, daemon=True).start()

    def _show_preview(self, path):
        try:
            img = tk.PhotoImage(file=path)
        except tk.TclError:
            return
        self._preview_img = img
        self.preview_canvas.delete("all")
        w = self.preview_canvas.winfo_width()
        h = self.preview_canvas.winfo_height()
        self.preview_canvas.create_image(w // 2, h // 2, image=img, anchor="center")
        self.preview_hint.configure(text="最后刷新 %s" % __import__("time").strftime("%H:%M:%S"))

    def _draw_placeholder(self):
        self.preview_canvas.delete("all")
        w = self.preview_canvas.winfo_width() or 600
        h = self.preview_canvas.winfo_height() or 380
        self.preview_canvas.create_text(w // 2, h // 2 - 12, text="⛶",
                                       fill=theme.TEXT_FAINT, font=theme.ui_font(40))
        self.preview_canvas.create_text(w // 2, h // 2 + 34,
                                       text="预览已关闭（可在设置 → 通用 中开启，或点右上角刷新）",
                                       fill=theme.TEXT_FAINT, font=theme.ui_font(11))

    # ==================================================================
    # 录制控制
    # ==================================================================
    def pick_region(self):
        self.withdraw()
        self.after(120, lambda: region_select.RegionSelector(
            self, on_done=self._region_done, on_cancel=self._region_cancel))

    def _region_done(self, x, y, w, h):
        self.deiconify()
        self.cfg["region"].update({"x": x, "y": y, "w": w, "h": h})
        self._render_props()
        self._update_mode_hint()
        self._refresh_preview(force=True)

    def _region_cancel(self):
        self.deiconify()

    def toggle_record(self):
        if self.recorder and self.recorder.state not in ("idle",):
            self.stop_record()
        else:
            self.start_record()

    def start_record(self):
        if self._save_busy:
            return
        if not self.ffmpeg:
            messagebox.showerror("缺少 FFmpeg",
                                 "没有找到 ffmpeg。\n请运行 tools/setup_ffmpeg.py 下载，"
                                 "或把 ffmpeg 放到 bin/ 目录。", parent=self)
            return
        if self.cfg["mode"] == "window" and not self.cfg["window"].get("title"):
            messagebox.showwarning("未选择窗口", "请先在左侧「来源属性」里选择一个应用窗口。",
                                   parent=self)
            return
        if self.cfg["mode"] == "camera" and not self.cfg["camera"].get("name"):
            messagebox.showwarning("未选择摄像头", "请先在左侧选择摄像头设备。", parent=self)
            return
        if self.cfg["mode"] == "region" and not self._region_vars_ok():
            return

        rec = recorder_mod.SegmentRecorder(self.cfg, self.ffmpeg, emit=self._emit)
        try:
            rec.start()
        except recorder_mod.RecorderError as exc:
            messagebox.showerror("开始录制失败", self._friendly_error(str(exc)), parent=self)
            rec.force_stop()
            return

        self.recorder = rec
        self.timer_label.configure(text="00:00:00")
        self.state_label.configure(text="录制中", fg=theme.REC)
        self.status_pill.configure(text="● 录制中", fg=theme.REC)
        self.btn_record.set_text("■  停止录制")
        self.btn_record.set_colors(bg=theme.REC, hover=theme.REC_DARK, fg="#ffffff")
        self.btn_pause.set_enabled(True)
        self.btn_stop.set_enabled(True)
        self.btn_pause.set_text("❙❙  暂停")
        self.out_label.configure(text=rec.final_path)
        self._update_mode_hint()
        self._draw_recording_placeholder()
        if self.cfg["ui"].get("show_overlay", True):
            self._show_overlay()
        if self.cfg["ui"].get("minimize_on_record"):
            try:
                self.iconify()
            except tk.TclError:
                pass
        self._set_message("")   # 状态已经由顶部胶囊和右侧面板显示，这里留空

    def _region_vars_ok(self):
        self._apply_region_inputs()
        r = self.cfg["region"]
        return r["w"] >= 16 and r["h"] >= 16

    def _draw_recording_placeholder(self):
        self.preview_canvas.delete("all")
        w = self.preview_canvas.winfo_width() or 600
        h = self.preview_canvas.winfo_height() or 380
        self.preview_canvas.create_oval(w // 2 - 14, h // 2 - 44, w // 2 + 14, h // 2 - 16,
                                        outline=theme.REC, width=3)
        self.preview_canvas.create_oval(w // 2 - 6, h // 2 - 36, w // 2 + 6, h // 2 - 24,
                                        fill=theme.REC, outline="")
        self.preview_canvas.create_text(w // 2, h // 2 + 16, text="正在录制…",
                                       fill=theme.TEXT, font=theme.ui_font(14, True))
        self.preview_canvas.create_text(w // 2, h // 2 + 42, text=self._short_capture_desc(),
                                       fill=theme.TEXT_FAINT, font=theme.ui_font(10))
        self.preview_hint.configure(text="")

    def _short_capture_desc(self):
        mode = self.cfg["mode"]
        if mode == "screen":
            return "全屏"
        if mode == "region":
            r = self.cfg["region"]
            return "区域 %d×%d" % (r["w"], r["h"])
        if mode == "window":
            return self.cfg["window"].get("owner") or "窗口"
        return self.cfg["camera"].get("name") or "摄像头"

    def _emit(self, kind, data=None):
        """录制线程 → 主线程。"""
        self.queue.put((kind, data))

    def toggle_pause(self):
        rec = self.recorder
        if not rec or rec.state not in ("recording", "paused"):
            return
        rec.toggle_pause()
        paused = rec.state == "paused"
        self.btn_pause.set_text("▶  继续" if paused else "❙❙  暂停")
        self.state_label.configure(text="已暂停" if paused else "录制中",
                                   fg=theme.WARN if paused else theme.REC)
        self.status_pill.configure(text="● 已暂停" if paused else "● 录制中",
                                   fg=theme.WARN if paused else theme.REC)
        if self.overlay and self.overlay.winfo_exists():
            self.overlay.set_paused(paused)

    def stop_record(self):
        rec = self.recorder
        if not rec or rec.state in ("idle",) or self._save_busy:
            return
        self._save_busy = True
        self.state_label.configure(text="正在保存…", fg=theme.TEXT_DIM)
        self.status_pill.configure(text="● 保存中", fg=theme.TEXT_DIM)
        self.btn_stop.set_enabled(False)
        self.btn_pause.set_enabled(False)

        def work():
            try:
                path = rec.stop()
                self.queue.put(("saved", path))
            except recorder_mod.RecorderError as exc:
                self.queue.put(("error", str(exc)))
            except Exception as exc:  # noqa: BLE001 - 兜底，避免线程崩掉丢结果
                self.queue.put(("error", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _on_saved(self, path):
        self._save_busy = False
        self._close_overlay()
        self.recorder = None
        self.btn_record.set_text("●  开始录制")
        self.btn_record.set_colors(bg=theme.REC, hover=theme.REC_DARK, fg="#ffffff")
        self.btn_pause.set_enabled(False)
        self.btn_stop.set_enabled(False)
        self.btn_pause.set_text("❙❙  暂停")
        self.state_label.configure(text="就绪", fg=theme.TEXT_DIM)
        self.status_pill.configure(text="● 就绪", fg=theme.OK)
        self.stat_labels["fps"].configure(text="—")
        self.stat_labels["bitrate"].configure(text="—")
        history = [p for p in (self.cfg.get("history") or []) if p != path]
        self.cfg["history"] = ([path] + history)[:8]
        self._render_recent()
        self.out_label.configure(text=path)
        if path and os.path.exists(path):
            self._set_message("已保存：%s（%s）" % (os.path.basename(path),
                                                 theme.fmt_size(os.path.getsize(path))), theme.OK)
        self._refresh_preview(force=False)
        self.deiconify()

    def _after_record_failed(self):
        self._save_busy = False
        self._close_overlay()
        if self.recorder:
            self.recorder.force_stop()
        self.recorder = None
        self.btn_record.set_text("●  开始录制")
        self.btn_record.set_colors(bg=theme.REC, hover=theme.REC_DARK, fg="#ffffff")
        self.btn_pause.set_enabled(False)
        self.btn_stop.set_enabled(False)
        self.state_label.configure(text="出错", fg=theme.REC)
        self.status_pill.configure(text="● 出错", fg=theme.REC)

    def _friendly_error(self, text: str) -> str:
        low = text.lower()
        if "input/output error" in low or "not authorized" in low or "operation not permitted" in low:
            if platform_utils.IS_MAC:
                return ("macOS 拒绝了屏幕采集。请到 系统设置 → 隐私与安全性 → 屏幕录制 "
                        "中勾选本程序（或运行它的终端 / 豆包），然后重启程序再试。")
        if "no such device" in low or "device not found" in low:
            return "采集设备不可用，请检查设备是否被其他程序占用（Zoom/腾讯会议等）。"
        if "permission" in low or "denied" in low:
            return "权限被拒绝：请检查麦克风 / 屏幕录制权限。"
        return text

    # ---------------- 悬浮窗 ----------------
    def _show_overlay(self):
        if self.overlay and self.overlay.winfo_exists():
            return
        if not self.recorder:
            return
        pos = self.cfg["ui"].get("overlay_pos")
        self.overlay = overlay_mod.RecordingOverlay(
            self, on_pause=self.toggle_pause, on_stop=self.stop_record,
            pos=pos, elapsed=self.recorder.elapsed)
        self.overlay.set_paused(self.recorder.state == "paused")

    def _close_overlay(self):
        if self.overlay:
            try:
                self.cfg["ui"]["overlay_pos"] = self.overlay.position()
            except tk.TclError:
                pass
            try:
                self.overlay.destroy()
            except tk.TclError:
                pass
            self.overlay = None

    # ---------------- 设置 / 命令 ----------------
    def open_settings(self):
        SettingsDialog(self, self.cfg, self.ffmpeg, on_save=self._apply_settings)

    def _apply_settings(self, new_cfg):
        refresh_camera = new_cfg.pop("_refresh_camera", False)
        self.cfg = new_cfg
        config_mod.save(self.cfg)
        self.sw_overlay.set(self.cfg["ui"]["show_overlay"])
        self.sw_mouse.set(self.cfg["ui"]["show_mouse"])
        self.footer_dir.configure(text=self._short_dir())
        self.out_label.configure(text=self._output_preview_text())
        self.audio_mode_dd.set({"none": "不录制声音", "mic": "麦克风", "system": "系统声音",
                                "both": "麦克风 + 系统声音"}.get(
                                    self.cfg["audio"]["mode"], "不录制声音"))
        self._refresh_audio_devices()
        self._apply_hotkeys()
        self._update_mode_hint()
        if refresh_camera:
            self._load_devices_async()
        self._refresh_preview(force=True)

    def show_command(self):
        """展示即将执行的 ffmpeg 命令，方便排查。"""
        try:
            rec = recorder_mod.SegmentRecorder(self.cfg, self.ffmpeg)
            out = os.path.join(self.cfg["output"]["dir"], "预览命令." +
                               self.cfg["output"].get("container", "mp4"))
            rec.build_command(out)
            text = rec.command_preview
        except recorder_mod.RecorderError as exc:
            text = "无法生成命令：%s" % exc
        top = tk.Toplevel(self)
        top.title("录制命令")
        top.configure(bg=theme.PANEL)
        top.geometry("860x320")
        box = tk.Text(top, bg=theme.PANEL_SUNKEN, fg=theme.TEXT, bd=0, wrap="char",
                      font=theme.mono_font(10, False), padx=12, pady=12,
                      insertbackground=theme.ACCENT)
        box.pack(fill="both", expand=True, padx=12, pady=(12, 6))
        box.insert("1.0", text)
        box.configure(state="disabled")
        widgets.FlatButton(top, "复制", padx=14, pady=6,
                           command=lambda: (self.clipboard_clear(),
                                            self.clipboard_append(text))).pack(
            side="right", padx=12, pady=(0, 12))

    # ---------------- 关闭 ----------------
    def _on_close(self):
        if self.recorder and self.recorder.state not in ("idle",):
            if not messagebox.askyesno("正在录制", "还在录制，确定退出并丢弃当前录像吗？",
                                       parent=self):
                return
            self.recorder.force_stop()
        self._close_overlay()
        try:
            self.hotkeys.stop()
        except AttributeError:
            pass
        self.cfg["ui"]["window_geometry"] = self.geometry()
        try:
            config_mod.save(self.cfg)
        except OSError:
            pass
        self.destroy()