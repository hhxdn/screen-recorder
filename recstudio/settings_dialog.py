"""设置窗口：左侧分页 + 右侧内容，布局参考 OBS 的设置对话框。"""

from __future__ import annotations

import copy
import os
import tkinter as tk
from tkinter import filedialog

from . import __version__, config as config_mod, devices, platform_utils, theme, widgets
from .hotkeys import normalize_combo


class KeyCapture(tk.Label):
    """点击后进入捕获态，按下组合键即写入。"""

    def __init__(self, master, combo="", on_change=None):
        super().__init__(master, text=normalize_combo(*_split(combo)) or "点击设置",
                         bg=theme.PANEL_SUNKEN, fg=theme.TEXT, padx=12, pady=6,
                         font=theme.ui_font(12), cursor="hand2",
                         highlightthickness=1, highlightbackground=theme.BORDER)
        self._combo = combo
        self.on_change = on_change
        self._capturing = False
        self.bind("<Button-1>", self._begin)
        self.bind("<KeyPress>", self._on_key)
        self.bind("<FocusOut>", lambda e: self._end(False))

    def _begin(self, _e=None):
        self._capturing = True
        self.configure(text="请按下组合键…", fg=theme.ACCENT,
                       highlightbackground=theme.ACCENT)
        self.focus_set()

    def _end(self, commit: bool):
        if not self._capturing:
            return
        self._capturing = False
        self.configure(text=normalize_combo(*_split(self._combo)) or "点击设置",
                       fg=theme.TEXT, highlightbackground=theme.BORDER)

    def _on_key(self, event):
        if not self._capturing:
            return "break"
        keysym = (event.keysym or "").lower()
        # 纯修饰键不作为主键
        if keysym in ("shift_l", "shift_r", "control_l", "control_r", "alt_l", "alt_r",
                      "meta_l", "meta_r", "super_l", "super_r", "caps_lock", "command",
                      "option", "fn", "cmd"):
            return "break"
        if keysym == "escape":
            self._end(True)
            return "break"
        from .hotkeys import modifier_state
        mods = modifier_state()
        key = keysym
        if len(keysym) == 1:
            key = keysym.lower()
        elif keysym.startswith("f") and keysym[1:].isdigit():
            key = keysym
        self._combo = "+".join(sorted(mods) + [key]) if mods else key
        if self.on_change:
            self.on_change(self._combo)
        self._end(True)
        return "break"

    def get(self) -> str:
        return self._combo

    def set(self, combo: str):
        self._combo = combo
        self.configure(text=normalize_combo(*_split(combo)) or "点击设置")


def _split(combo: str):
    from .hotkeys import parse_combo
    return parse_combo(combo)


class SettingsDialog(tk.Toplevel):
    """设置对话框。cfg 为工作副本，点「确定/应用」后回传给 on_save。"""

    TABS = [("general", "通用"), ("video", "视频"), ("audio", "音频"),
            ("hotkeys", "快捷键"), ("about", "关于")]

    def __init__(self, master, cfg: dict, ffmpeg: str, on_save=None):
        super().__init__(master)
        self.title("设置")
        self.configure(bg=theme.PANEL)
        self.transient(master)
        self.geometry("860x600")
        self.minsize(760, 520)
        self.cfg = copy.deepcopy(cfg)   # 改副本，取消即丢弃
        self.ffmpeg = ffmpeg
        self.on_save = on_save
        self.device_info = devices.list_devices(ffmpeg)

        self._build()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    def _build(self):
        body = tk.Frame(self, bg=theme.PANEL)
        body.pack(fill="both", expand=True)

        # 左侧分页
        nav = tk.Frame(body, bg=theme.BG, width=170)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        self._nav_buttons = {}
        for key, label in self.TABS:
            btn = tk.Label(nav, text="  " + label, bg=theme.BG, fg=theme.TEXT_DIM,
                           font=theme.ui_font(12), anchor="w", padx=16, pady=11,
                           cursor="hand2")
            btn.pack(fill="x")
            btn.bind("<Button-1>", lambda e, k=key: self._show(k))
            self._nav_buttons[key] = btn

        # 右侧内容
        self.content = tk.Frame(body, bg=theme.PANEL)
        self.content.pack(side="left", fill="both", expand=True)
        self.pages = {}
        for key, _label in self.TABS:
            page = widgets.ScrollFrame(self.content, bg=theme.PANEL)
            self.pages[key] = page

        # 底部按钮
        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", side="bottom")
        widgets.FlatButton(bar, "取消", command=self.destroy, padx=18, pady=8).pack(
            side="right", padx=(6, 14), pady=10)
        widgets.FlatButton(bar, "应用", command=self._apply, padx=18, pady=8).pack(
            side="right", padx=6, pady=10)
        widgets.FlatButton(bar, "确定", command=self._ok, bg=theme.ACCENT,
                           hover=theme.ACCENT_DARK, padx=18, pady=8).pack(
            side="right", padx=6, pady=10)

        self._build_general()
        self._build_video()
        self._build_audio()
        self._build_hotkeys()
        self._build_about()
        self._show("general")

    def _show(self, key):
        for k, page in self.pages.items():
            page.pack_forget()
            bg = theme.PANEL_HI if k == key else theme.BG
            fg = theme.TEXT if k == key else theme.TEXT_DIM
            self._nav_buttons[k].configure(bg=bg, fg=fg)
        self.pages[key].pack(fill="both", expand=True, padx=18, pady=14)

    def _section(self, page, title):
        tk.Label(page.inner, text=title, bg=theme.PANEL, fg=theme.ACCENT,
                 font=theme.ui_font(11, True), anchor="w").pack(fill="x", pady=(12, 2))
        line = tk.Frame(page.inner, bg=theme.BORDER, height=1)
        line.pack(fill="x", pady=(0, 6))

    # ---------------- 通用 ----------------
    def _build_general(self):
        page = self.pages["general"]
        parent = page.inner
        out = self.cfg["output"]

        self._section(page, "保存位置")
        holder = widgets.row(parent, "录制文件目录")
        self.dir_entry = widgets.Entry(holder, width=34)
        self.dir_entry.insert(0, out["dir"])
        self.dir_entry.pack(side="left")
        widgets.FlatButton(holder, "浏览…", command=self._pick_dir, padx=10, pady=4).pack(
            side="left", padx=6)
        widgets.FlatButton(holder, "打开", command=lambda: platform_utils.open_in_file_manager(
            self.dir_entry.get() or out["dir"]), padx=10, pady=4).pack(side="left")

        holder = widgets.row(parent, "文件名模板", "可用变量：{date} {time} {mode}")
        self.template_entry = widgets.Entry(holder, width=28)
        self.template_entry.insert(0, out["template"])
        self.template_entry.pack(side="left")

        holder = widgets.row(parent, "容器格式", "mp4 兼容性好，mkv 意外中断更安全")
        self.container_dd = widgets.Dropdown(holder, ["mp4", "mkv"], out["container"], width=10)
        self.container_dd.pack(side="left")

        self._section(page, "录制时行为")
        self.sw_overlay = self._toggle(parent, "显示录制悬浮窗",
                                       "录制时在桌面右上角显示计时与控制条",
                                       self.cfg["ui"]["show_overlay"])
        self.sw_mouse = self._toggle(parent, "录制鼠标指针",
                                     "关闭后画面里不出现鼠标光标",
                                     self.cfg["ui"]["show_mouse"])
        self.sw_preview = self._toggle(parent, "空闲时预览画面",
                                       "每 2 秒抓一帧做预览，会占用少量 CPU",
                                       self.cfg["ui"]["preview"])
        self.sw_minimize = self._toggle(parent, "开始录制时最小化主窗口",
                                        "避免把自己的界面录进视频",
                                        self.cfg["ui"]["minimize_on_record"])

    def _toggle(self, parent, label, hint, value):
        holder = widgets.row(parent, label, hint)
        sw = widgets.ToggleSwitch(holder, value)
        sw.pack()
        return sw

    def _pick_dir(self):
        path = filedialog.askdirectory(initialdir=self.dir_entry.get() or os.path.expanduser("~"))
        if path:
            self.dir_entry.delete(0, "end")
            self.dir_entry.insert(0, path)

    # ---------------- 视频 ----------------
    def _build_video(self):
        page = self.pages["video"]
        parent = page.inner
        v = self.cfg["video"]

        self._section(page, "画面")
        holder = widgets.row(parent, "帧速率", "桌面录制建议 30，游戏/演示可 60")
        self.fps_dd = widgets.Dropdown(holder, ["15", "24", "25", "30", "50", "60"],
                                       str(v["fps"]), width=8)
        self.fps_dd.pack(side="left")
        tk.Label(holder, text="fps", bg=theme.PANEL, fg=theme.TEXT_DIM,
                 font=theme.ui_font(11)).pack(side="left", padx=6)

        holder = widgets.row(parent, "视频比特率", "数值越大越清晰、文件越大")
        self.bitrate_entry = widgets.Entry(holder, width=8)
        self.bitrate_entry.insert(0, ("%g" % float(v["bitrate_mbps"])))
        self.bitrate_entry.pack(side="left")
        tk.Label(holder, text="Mbps", bg=theme.PANEL, fg=theme.TEXT_DIM,
                 font=theme.ui_font(11)).pack(side="left", padx=6)
        presets = tk.Frame(holder, bg=theme.PANEL)
        presets.pack(side="left", padx=(8, 0))
        for mb in (4, 8, 12, 20):
            widgets.FlatButton(presets, str(mb), padx=7, pady=3,
                               command=lambda m=mb: self._set_bitrate(m)).pack(side="left", padx=2)

        self._section(page, "编码")
        holder = widgets.row(parent, "编码器", "自动 = 优先硬件编码，失败自动回落 x264")
        self.encoder_dd = widgets.Dropdown(holder, ["自动（推荐）", "硬件加速", "软件 x264"],
                                           {"auto": "自动（推荐）", "hardware": "硬件加速",
                                            "x264": "软件 x264"}.get(v["encoder"], "自动（推荐）"),
                                           width=14)
        self.encoder_dd.pack(side="left")

        holder = widgets.row(parent, "x264 预设", "越快 CPU 占用越低，画质略降")
        self.preset_dd = widgets.Dropdown(holder, ["ultrafast", "superfast", "veryfast",
                                                   "faster", "fast", "medium"],
                                          v["preset"], width=12)
        self.preset_dd.pack(side="left")

        holder = widgets.row(parent, "关键帧间隔", "影响拖动进度条与拼接精度")
        self.keyint_entry = widgets.Entry(holder, width=6)
        self.keyint_entry.insert(0, str(v.get("keyint_sec", 2)))
        self.keyint_entry.pack(side="left")
        tk.Label(holder, text="秒", bg=theme.PANEL, fg=theme.TEXT_DIM,
                 font=theme.ui_font(11)).pack(side="left", padx=6)

        self._section(page, "摄像头")
        holder = widgets.row(parent, "摄像头分辨率", "仅摄像头录制模式生效")
        self.camsize_dd = widgets.Dropdown(holder, ["640x480", "1280x720", "1920x1080"],
                                           self.cfg["camera"].get("size", "1280x720"), width=12)
        self.camsize_dd.pack(side="left")

    def _set_bitrate(self, mb):
        self.bitrate_entry.delete(0, "end")
        self.bitrate_entry.insert(0, str(mb))

    # ---------------- 音频 ----------------
    def _build_audio(self):
        page = self.pages["audio"]
        parent = page.inner
        a = self.cfg["audio"]

        self._section(page, "声音来源")
        holder = widgets.row(parent, "录制声音", "纯画面可选「不录制声音」")
        self.audio_mode_dd = widgets.Dropdown(
            holder, ["不录制声音", "麦克风", "系统声音", "麦克风 + 系统声音"],
            {"none": "不录制声音", "mic": "麦克风",
             "system": "系统声音", "both": "麦克风 + 系统声音"}.get(a["mode"], "不录制声音"),
            width=16)
        self.audio_mode_dd.pack(side="left")

        holder = widgets.row(parent, "麦克风设备")
        self.mic_dd = widgets.Dropdown(holder, self._audio_names(), a.get("mic", ""), width=26)
        self.mic_dd.pack(side="left")

        holder = widgets.row(parent, "系统声音设备",
                             "macOS 需安装 BlackHole / Apowersoft 等回环设备；Windows 用 wasapi 回环")
        self.sys_dd = widgets.Dropdown(holder, self._audio_names(), a.get("system", ""), width=26)
        self.sys_dd.pack(side="left")

        widgets.FlatButton(parent, "刷新设备列表", command=self._refresh_devices,
                           padx=10, pady=4).pack(anchor="w", pady=(2, 8))

        self._section(page, "音频参数")
        holder = widgets.row(parent, "音频码率")
        self.abitrate_dd = widgets.Dropdown(holder, ["96", "128", "192", "256", "320"],
                                            str(a.get("bitrate_kbps", 192)), width=8)
        self.abitrate_dd.pack(side="left")
        tk.Label(holder, text="kbps", bg=theme.PANEL, fg=theme.TEXT_DIM,
                 font=theme.ui_font(11)).pack(side="left", padx=6)

        holder = widgets.row(parent, "麦克风音量", "100% 为原始音量，可放大到 200%")
        self.mic_gain = tk.Scale(holder, from_=0, to=200, orient="horizontal",
                                 bg=theme.PANEL, fg=theme.TEXT, troughcolor=theme.PANEL_SUNKEN,
                                 highlightthickness=0, bd=0, length=200,
                                 font=theme.ui_font(10), sliderrelief="flat",
                                 activebackground=theme.ACCENT)
        self.mic_gain.set(int(a.get("mic_gain", 100)))
        self.mic_gain.pack(side="left")

    def _audio_names(self):
        """mac 用设备序号做值（avfoundation 需要序号），Windows 用 dshow 设备名。"""
        names = []
        for idx, name, _uid in self.device_info["audio"]:
            names.append(("%s" % idx) if platform_utils.IS_MAC else name)
        return names or [""]

    def _refresh_devices(self):
        self.device_info = devices.list_devices(self.ffmpeg)
        names = self._audio_names()
        self.mic_dd.set_values(names, keep=False)
        self.sys_dd.set_values(names, keep=False)
        # 摄像头列表同步回主界面由主窗口刷新
        self.cfg["_refresh_camera"] = True

    # ---------------- 快捷键 ----------------
    def _build_hotkeys(self):
        page = self.pages["hotkeys"]
        parent = page.inner
        hk = self.cfg["hotkeys"]

        self._section(page, "全局快捷键")
        tk.Label(parent, text="点击右侧按键框后直接按下想要的组合键；全局生效（程序在后台也能触发）。",
                 bg=theme.PANEL, fg=theme.TEXT_DIM, font=theme.ui_font(11),
                 wraplength=520, justify="left", anchor="w").pack(fill="x", pady=(0, 8))

        self.key_record = self._keyrow(parent, "开始 / 停止录制", hk.get("toggle_record", ""))
        self.key_pause = self._keyrow(parent, "暂停 / 继续", hk.get("toggle_pause", ""))
        self.key_overlay = self._keyrow(parent, "显示 / 隐藏悬浮窗", hk.get("toggle_overlay", ""))

        self._section(page, "权限提示")
        tips = ("macOS：全局快捷键需要在「系统设置 → 隐私与安全性 → 输入监控 / 辅助功能」中\n"
                "勾选运行本程序的终端（或打包后的 App），授权后需重启程序。\n"
                "Windows：无需额外授权；若与其他软件冲突，换一组组合键即可。")
        tk.Label(parent, text=tips, bg=theme.PANEL, fg=theme.TEXT_FAINT,
                 font=theme.ui_font(11), justify="left", anchor="w",
                 wraplength=520).pack(fill="x", pady=4)

    def _keyrow(self, parent, label, combo):
        holder = widgets.row(parent, label)
        cap = KeyCapture(holder, combo)
        cap.pack(side="left")
        return cap

    # ---------------- 关于 ----------------
    def _build_about(self):
        page = self.pages["about"]
        parent = page.inner
        tk.Label(parent, text="RecStudio 录屏", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.ui_font(18, True), anchor="w").pack(fill="x", pady=(6, 2))
        tk.Label(parent, text="版本 %s · 跨平台 FFmpeg 录屏工具" % __version__,
                 bg=theme.PANEL, fg=theme.TEXT_DIM, font=theme.ui_font(11),
                 anchor="w").pack(fill="x")

        self._section(page, "运行环境")
        info = [
            ("操作系统", platform_utils.IS_MAC and "macOS" or
             (platform_utils.IS_WIN and "Windows" or "Linux")),
            ("FFmpeg", self.ffmpeg or "未找到"),
            ("FFmpeg 版本", platform_utils.ffmpeg_version(self.ffmpeg)),
            ("配置文件", config_mod.config_path()),
        ]
        for k, val in info:
            line = tk.Frame(parent, bg=theme.PANEL)
            line.pack(fill="x", pady=2)
            tk.Label(line, text=k, width=12, anchor="w", bg=theme.PANEL,
                     fg=theme.TEXT_DIM, font=theme.ui_font(11)).pack(side="left")
            tk.Label(line, text=str(val), anchor="w", bg=theme.PANEL, fg=theme.TEXT,
                     font=theme.ui_font(11), wraplength=430, justify="left").pack(side="left")

        self._section(page, "macOS 权限")
        tk.Label(parent, text=("① 屏幕录制：系统设置 → 隐私与安全性 → 屏幕录制\n"
                               "② 麦克风：系统设置 → 隐私与安全性 → 麦克风\n"
                               "③ 全局快捷键：输入监控 / 辅助功能\n"
                               "授权后请重启本程序；首次开始录制时系统会弹出授权框。"),
                 bg=theme.PANEL, fg=theme.TEXT_FAINT, font=theme.ui_font(11),
                 justify="left", anchor="w", wraplength=520).pack(fill="x", pady=4)

    # ------------------------------------------------------------------
    def _collect(self) -> dict:
        """把界面值写回 cfg。"""
        cfg = self.cfg
        cfg["output"]["dir"] = self.dir_entry.get().strip() or config_mod.default_output_dir()
        cfg["output"]["template"] = self.template_entry.get().strip() or "{date}_{time}_{mode}"
        cfg["output"]["container"] = self.container_dd.get()

        cfg["ui"]["show_overlay"] = self.sw_overlay.get()
        cfg["ui"]["show_mouse"] = self.sw_mouse.get()
        cfg["ui"]["preview"] = self.sw_preview.get()
        cfg["ui"]["minimize_on_record"] = self.sw_minimize.get()

        try:
            cfg["video"]["fps"] = int(self.fps_dd.get())
        except ValueError:
            cfg["video"]["fps"] = 30
        try:
            cfg["video"]["bitrate_mbps"] = max(0.5, float(self.bitrate_entry.get()))
        except ValueError:
            cfg["video"]["bitrate_mbps"] = 8.0
        cfg["video"]["encoder"] = {"自动（推荐）": "auto", "硬件加速": "hardware",
                                   "软件 x264": "x264"}.get(self.encoder_dd.get(), "auto")
        cfg["video"]["preset"] = self.preset_dd.get()
        try:
            cfg["video"]["keyint_sec"] = max(1, int(float(self.keyint_entry.get() or 2)))
        except ValueError:
            cfg["video"]["keyint_sec"] = 2
        cfg["camera"]["size"] = self.camsize_dd.get()

        cfg["audio"]["mode"] = {"不录制声音": "none", "麦克风": "mic",
                                "系统声音": "system",
                                "麦克风 + 系统声音": "both"}.get(self.audio_mode_dd.get(), "none")
        cfg["audio"]["mic"] = self.mic_dd.get()
        cfg["audio"]["system"] = self.sys_dd.get()
        try:
            cfg["audio"]["bitrate_kbps"] = int(self.abitrate_dd.get())
        except ValueError:
            cfg["audio"]["bitrate_kbps"] = 192
        cfg["audio"]["mic_gain"] = int(self.mic_gain.get())

        cfg["hotkeys"]["toggle_record"] = self.key_record.get()
        cfg["hotkeys"]["toggle_pause"] = self.key_pause.get()
        cfg["hotkeys"]["toggle_overlay"] = self.key_overlay.get()
        return cfg

    def _apply(self):
        cfg = self._collect()
        if self.on_save:
            self.on_save(cfg)
        self.cfg = copy.deepcopy(cfg)
        return cfg

    def _ok(self):
        self._apply()
        self.destroy()