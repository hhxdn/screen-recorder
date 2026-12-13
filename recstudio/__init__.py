"""RecStudio —— 跨平台（macOS / Windows）录屏工具。

灵感来自 OBS：左侧来源、中间预览、右侧控制与统计、底部控制条，
内核使用 FFmpeg 完成采集与编码（mac 走 avfoundation，Win 走 gdigrab / dshow）。
"""

__version__ = "1.0.0"
APP_NAME = "RecStudio"
APP_TITLE = "RecStudio 录屏"