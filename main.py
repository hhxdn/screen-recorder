#!/usr/bin/env python3
"""RecStudio 启动入口。

用法：
    python3 main.py                 # 打开图形界面
    python3 main.py --selftest      # 只检查 ffmpeg 与设备（不开窗口）
    python3 main.py --record 5      # 无界面录制 5 秒到输出目录，用于自动化自测
"""

from __future__ import annotations

import argparse
import os
import sys
import time

# 允许用 `python3 main.py` 直接跑（不依赖安装成包）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from recstudio import __version__, config as config_mod, devices, platform_utils, recorder  # noqa: E402


def selftest() -> int:
    """打印环境信息，确认 ffmpeg 与采集设备可用。"""
    ffmpeg = platform_utils.find_ffmpeg(config_mod.load()["ffmpeg"].get("path", "auto"))
    print("RecStudio v%s" % __version__)
    print("平台：%s" % ("macOS" if platform_utils.IS_MAC else
                       ("Windows" if platform_utils.IS_WIN else "Linux")))
    print("ffmpeg：%s" % (ffmpeg or "未找到"))
    print("ffmpeg 版本：%s" % platform_utils.ffmpeg_version(ffmpeg))
    if not ffmpeg:
        return 2
    info = devices.list_devices(ffmpeg)
    print("摄像头：%s" % (", ".join("%s(%s)" % (n, i) for i, n, _ in info["video"]) or "无"))
    print("屏幕设备：%s" % (", ".join("%s(%s)" % (n, i) for i, n, _ in info["screens"]) or "无"))
    print("音频设备：%s" % (", ".join("%s(%s)" % (n, i) for i, n, _ in info["audio"]) or "无"))
    for d in platform_utils.displays():
        print("显示器 %d：%dx%d @%.0fx  scale=%s" % (d["index"], d["w"], d["h"], d["x"], d["scale"]))
    return 0


def headless_record(seconds: float, mode: str = "screen") -> int:
    """无界面录制，用于 CI/自测：录完打印文件路径与大小。"""
    cfg = config_mod.load()
    cfg["mode"] = mode
    ffmpeg = platform_utils.find_ffmpeg(cfg["ffmpeg"].get("path", "auto"))
    if not ffmpeg:
        print("未找到 ffmpeg", file=sys.stderr)
        return 2
    rec = recorder.SegmentRecorder(cfg, ffmpeg, emit=lambda k, d=None: None)
    path = rec.start()
    print("录制中 → %s" % path)
    # 等第一帧写入后再开始计秒，否则 ffmpeg 启动预热的一秒多会被算进录制时长
    deadline = time.time() + 10
    while time.time() < deadline and rec.progress.get("time", 0) <= 0:
        time.sleep(0.1)
    try:
        time.sleep(seconds)
    finally:
        final = rec.stop()
    if final and os.path.exists(final):
        print("完成：%s（%.1f MB）" % (final, os.path.getsize(final) / 1024 / 1024))
        return 0
    print("未生成文件", file=sys.stderr)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="RecStudio 录屏工具")
    parser.add_argument("--selftest", action="store_true", help="检查环境与设备")
    parser.add_argument("--record", type=float, default=0, help="无界面录制指定秒数")
    parser.add_argument("--mode", default="screen",
                        choices=["screen", "region", "window", "camera"], help="录制来源")
    args = parser.parse_args()

    if args.selftest:
        return selftest()
    if args.record > 0:
        return headless_record(args.record, args.mode)

    from recstudio.app import MainWindow
    app = MainWindow()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())