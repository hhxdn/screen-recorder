# RecStudio 录屏

跨平台（macOS / Windows）桌面录屏工具，界面与操作参考 OBS：左侧选来源、中间预览、右侧控制、底部大按钮录制。

纯 Python 标准库 + tkinter 自绘深色界面，采集与编码交给 FFmpeg，不依赖任何第三方 Python 包。

![主界面](assets/screenshot-main.png)

## 功能

- 四种录制来源：全屏 / 固定区域 / 指定应用窗口 / 摄像头
- 可选音频：不录、麦克风、系统声音、麦克风 + 系统声音混合
- 暂停 / 继续（录制中途暂停，暂停时长不会出现在成片里）
- 录制悬浮窗：显示时长 + 暂停 + 停止，可开关
- 鼠标指针可显示 / 隐藏
- 帧率（15/24/30/60）、比特率（Mbps）、关键帧间隔可调
- 输出目录、文件名模板、容器格式（mp4 / mkv / mov）可配置
- 全局快捷键：开始 / 停止、暂停 / 继续，可在设置里改键
- 最近录制列表，一键打开文件或所在目录

## 环境要求

| 项目 | 要求 |
| --- | --- |
| Python | 3.9 及以上，自带 tkinter |
| FFmpeg | 放在 `bin/` 目录，或用 `tools/setup_ffmpeg.py` 下载 |

macOS 注意：系统自带的 `/usr/bin/python3` 是 Tk 8.5，在 macOS 13 上常常无法创建窗口，请用 python.org 或 Homebrew 安装的 Python 3（Tk 8.6/9.0）。

## 快速开始

```bash
# 1. 准备 ffmpeg（放到 bin/ffmpeg 或 bin/ffmpeg.exe）
python3 tools/setup_ffmpeg.py

# 2. 启动
python3 main.py          # macOS 也可直接双击 run.command
```

Windows 双击 `run.bat`。

## 首次运行要授权

- **macOS**：系统设置 → 隐私与安全性 → 屏幕录制 / 麦克风 / 摄像头，勾选运行程序的终端（或打包后的 App），**改完要重启程序**。
- **Windows**：屏幕采集走 GDI，无需额外授权；麦克风首次使用会弹系统权限框。

## 命令行参数

```bash
python3 main.py --selftest        # 打印 ffmpeg、显示器、摄像头、音频设备信息
python3 main.py --record 5        # 无界面录 5 秒后退出（默认全屏）
python3 main.py --record 5 --mode region   # 指定来源模式
```

## 工作方式（为什么不直接调系统 API）

整个录制会话只启动 **一个** FFmpeg 进程：

- 屏幕 / 摄像头：macOS 用 `avfoundation`，Windows 用 `gdigrab` / `dshow`
- 系统声音：macOS 用 `avfoundation` 的声音输入，Windows 用 `wasapi`
- 暂停：挂起进程（macOS/Linux `SIGSTOP`，Windows `NtSuspendProcess`），继续时唤醒，绝不重开设备
- 停止：先发 `q` 让 FFmpeg 写完整的文件尾；如果中途暂停过，再用 `select` / `aselect` 把暂停区间剪掉

这样做的原因是 macOS 释放采集设备极慢，暂停时关掉再打开设备十有八九会失败。

## 目录结构

```
screen-recorder/
├── main.py                 入口（含 --selftest / --record）
├── run.command              macOS 启动
├── run.bat                  Windows 启动
├── bin/ffmpeg               FFmpeg 可执行文件
├── recstudio/
│   ├── app.py               主窗口（三栏布局 + 底部控制条）
│   ├── recorder.py          录制内核（单进程 + 挂起暂停 + 停止时剪辑）
│   ├── devices.py           设备枚举（avfoundation / dshow / wasapi）
│   ├── windows.py           窗口枚举（CoreGraphics / EnumWindows）
│   ├── platform_utils.py    显示器、Retina 缩放、路径、ffmpeg 定位
│   ├── region_select.py     全屏框选区域
│   ├── overlay.py           录制悬浮窗
│   ├── settings_dialog.py   设置对话框
│   ├── hotkeys.py           全局快捷键（轮询实现，无需第三方库）
│   ├── theme.py             深色主题
│   └── widgets.py           自绘控件（开关/下拉/卡片/滚动区）
├── docs/使用说明.md
└── tools/setup_ffmpeg.py    下载 FFmpeg
```

## 配置文件

- macOS：`~/Library/Application Support/RecStudio/settings.json`
- Windows：`%APPDATA%\RecStudio\settings.json`

删除该文件即可恢复默认设置。默认输出目录 macOS 为 `~/Movies/RecStudio`，Windows 为 `~/Videos/RecStudio`。

## 已知限制

- macOS 的「应用窗口」是按窗口位置裁剪整个屏幕，窗口被别的窗口遮挡时，录到的是遮挡物。要录窗口内容本身请单独放前台或改用全屏。
- Windows 端代码（`gdigrab` / `dshow` / `wasapi` / `h264_mf` / `NtSuspendProcess`）按 API 编写，尚未在真机上回归验证。
- 系统声音采集：macOS 需要能作为输入设备的方案（如 BlackHole / 声卡驱动）；本机已识别到 Apowersoft Audio Device。