"""采集设备枚举：macOS 用 avfoundation，Windows 用 dshow。"""

from __future__ import annotations

import re
import subprocess

from .platform_utils import IS_MAC, IS_WIN


def _run(ffmpeg: str, args: list) -> str:
    """执行 ffmpeg 并合并 stderr（设备列表打在 stderr 上）。"""
    try:
        proc = subprocess.run([ffmpeg, "-hide_banner"] + args,
                              capture_output=True, text=True, timeout=15)
        return (proc.stderr or "") + (proc.stdout or "")
    except (OSError, subprocess.SubprocessError):
        return ""


def list_avfoundation(ffmpeg: str) -> dict:
    """解析 `-f avfoundation -list_devices true` 的输出。

    返回 {"video": [(index, name, uid)], "audio": [...]}。
    """
    text = _run(ffmpeg, ["-f", "avfoundation", "-list_devices", "true", "-i", ""])
    video, audio = [], []
    section = None
    # 形如：[AVFoundation indev @ 0x..] [0] FaceTime HD Camera  [uid:xxx]
    pat = re.compile(r"\]\s+\[(\d+)\]\s+(.*?)(?:\s+\[uid:([^\]]+)\])?\s*$")
    for line in text.splitlines():
        if "AVFoundation video devices" in line:
            section = "video"
            continue
        if "AVFoundation audio devices" in line:
            section = "audio"
            continue
        m = pat.search(line)
        if not m or section is None:
            continue
        idx = int(m.group(1))
        name = (m.group(2) or "").strip()
        uid = (m.group(3) or "").strip()
        (video if section == "video" else audio).append((idx, name, uid))
    return {"video": video, "audio": audio}


def list_dshow(ffmpeg: str) -> dict:
    """解析 `-f dshow -list_devices true` 输出，区分 video / audio。"""
    text = _run(ffmpeg, ["-f", "dshow", "-list_devices", "true", "-i", "dummy"])
    video, audio = [], []
    pat = re.compile(r'"([^"]+)"\s+\((video|audio)\)', re.I)
    for line in text.splitlines():
        m = pat.search(line)
        if not m:
            continue
        name, kind = m.group(1), m.group(2).lower()
        (video if kind == "video" else audio).append((len(video if kind == "video" else audio), name, ""))
    return {"video": video, "audio": audio}


def list_devices(ffmpeg: str) -> dict:
    """统一入口：返回 {"video": [...], "audio": [...], "screens": [...]}。"""
    if not ffmpeg:
        return {"video": [], "audio": [], "screens": []}
    if IS_MAC:
        raw = list_avfoundation(ffmpeg)
        screens = [v for v in raw["video"] if v[1].lower().startswith("capture screen")]
        cams = [v for v in raw["video"] if v not in screens]
        return {"video": cams, "audio": raw["audio"], "screens": screens}
    if IS_WIN:
        raw = list_dshow(ffmpeg)
        return {"video": raw["video"], "audio": raw["audio"], "screens": []}
    return {"video": [], "audio": [], "screens": []}


def screen_device_index(ffmpeg: str, display_index: int) -> int | None:
    """mac 上「Capture screen N」对应的 avfoundation 视频设备号。"""
    if not IS_MAC:
        return None
    raw = list_avfoundation(ffmpeg)
    for idx, name, _uid in raw["video"]:
        if name.strip().lower() == "capture screen %d" % display_index:
            return idx
    # 只有一个屏幕设备时直接用它兜底
    screens = [v for v in raw["video"] if v[1].lower().startswith("capture screen")]
    if screens:
        return screens[min(display_index, len(screens) - 1)][0]
    return None


def camera_device_index(ffmpeg: str, name: str = "") -> int | None:
    """按名字找摄像头序号；名字为空则返回第一个摄像头。"""
    if not ffmpeg:
        return None
    info = list_devices(ffmpeg)
    cams = info["video"]
    if not cams:
        return None
    if name:
        for idx, nm, _uid in cams:
            if nm == name:
                return idx
    return cams[0][0]