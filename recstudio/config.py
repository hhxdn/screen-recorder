"""配置管理：默认值、按平台差异、JSON 持久化（原子写入）。"""

from __future__ import annotations

import copy
import json
import os
import sys


def _is_mac() -> bool:
    return sys.platform == "darwin"


def _is_win() -> bool:
    return os.name == "nt"


def default_hotkeys() -> dict:
    """快捷键默认值：mac 用 Command，Windows 用 Ctrl+Alt（避免与系统快捷键冲突）。"""
    if _is_mac():
        return {
            "toggle_record": "cmd+shift+r",   # 开始 / 停止录制
            "toggle_pause": "cmd+shift+p",    # 暂停 / 继续
            "toggle_overlay": "cmd+shift+o",  # 显示 / 隐藏悬浮窗
        }
    return {
        "toggle_record": "ctrl+alt+r",
        "toggle_pause": "ctrl+alt+p",
        "toggle_overlay": "ctrl+alt+o",
    }


def default_output_dir() -> str:
    """默认录像保存目录：mac 用 ~/Movies，Windows 用 ~/Videos。"""
    home = os.path.expanduser("~")
    name = "RecStudio"
    if _is_win():
        return os.path.join(home, "Videos", name)
    return os.path.join(home, "Movies", name)


def defaults() -> dict:
    """返回一份完整的默认配置（深拷贝，调用方可随意修改）。"""
    cfg = {
        # 当前录制来源模式：screen 全屏 / region 固定区域 / window 应用窗口 / camera 摄像头
        "mode": "screen",
        "screen": {
            "display": 0,        # 显示器序号（0 主屏）
            "device_index": None,  # avfoundation 视频设备号，None 表示自动探测
        },
        "region": {
            "x": 100, "y": 100, "w": 1280, "h": 720,
            "display": 0,
        },
        "window": {
            "id": None, "title": "", "owner": "",
        },
        "camera": {
            "index": None, "name": "", "size": "1280x720", "mirror": False,
        },
        "video": {
            "fps": 30,
            "bitrate_mbps": 8.0,
            "encoder": "auto",     # auto / hardware / x264
            "preset": "veryfast",
            "keyint_sec": 2,
        },
        "audio": {
            "mode": "none",        # none / mic / system / both
            "mic": "",             # 设备名（mac 为设备序号字符串，Win 为 dshow 名称）
            "system": "",          # 系统声音设备（mac 需 BlackHole 类回环设备）
            "bitrate_kbps": 192,
            "mic_gain": 100,       # 麦克风音量百分比
            "mic_delay_ms": 0,     # 音频延迟补偿
        },
        "output": {
            "dir": default_output_dir(),
            "container": "mp4",    # mp4 / mkv
            "template": "{date}_{time}_{mode}",
        },
        "ui": {
            "show_overlay": True,      # 录制时显示悬浮窗
            "show_mouse": True,        # 录制鼠标指针
            "preview": False,          # 空闲时抓帧预览（占 CPU）
            "minimize_on_record": False,
            "overlay_pos": None,       # [x, y]，None 表示右上角默认位置
            "window_geometry": "1180x760",
        },
        "hotkeys": default_hotkeys(),
        "ffmpeg": {"path": "auto"},
        # 最近录制记录（最多保留 8 条）
        "history": [],
    }
    return copy.deepcopy(cfg)


def deep_merge(base: dict, patch: dict) -> dict:
    """把 patch 合并进 base（只覆盖已知键，未知键忽略，避免旧配置污染）。"""
    for key, val in (patch or {}).items():
        if key not in base:
            continue
        if isinstance(base[key], dict) and isinstance(val, dict):
            deep_merge(base[key], val)
        else:
            base[key] = val
    return base


def config_path() -> str:
    """配置文件位置：放在用户配置目录，不污染程序目录。"""
    if _is_win():
        root = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif _is_mac():
        root = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        root = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    folder = os.path.join(root, "RecStudio")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "settings.json")


def load() -> dict:
    """读取配置；文件缺失或损坏时回落到默认值。"""
    cfg = defaults()
    path = config_path()
    try:
        with open(path, "r", encoding="utf-8") as fp:
            deep_merge(cfg, json.load(fp))
    except (OSError, ValueError):
        pass
    # 老配置里空的快捷键用默认值兜底
    for k, v in default_hotkeys().items():
        if not cfg["hotkeys"].get(k):
            cfg["hotkeys"][k] = v
    return cfg


def save(cfg: dict) -> None:
    """原子写配置，避免断电/崩溃写出半个 JSON。"""
    path = config_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(cfg, fp, indent=2, ensure_ascii=False)
    os.replace(tmp, path)