# RecStudio · 录屏

> **别再为了录一段屏去装一个三斤重的软件了。**
> 零依赖、单进程、双击就跑的跨平台录屏神器 —— macOS / Windows 通吃，OBS 的活儿它全干，OBS 的体重它一点不沾。

<p align="center">
  <img src="assets/screenshot-main.png" width="880" alt="RecStudio 主界面">
</p>

<p align="center">
  <a href="https://gitee.com/hhxdn/screen-recorder"><img alt="gitee" src="https://img.shields.io/badge/Gitee-hhxdn%2Fscreen--recorder-c71d23?style=flat-square"></a>
  <a href="https://github.com/hhxdn/screen-recorder"><img alt="github" src="https://img.shields.io/badge/GitHub-hhxdn%2Fscreen--recorder-181717?style=flat-square&logo=github"></a>
  <img alt="platform" src="https://img.shields.io/badge/platform-macOS%20%7C%20Windows-111?style=flat-square">
  <img alt="python" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="deps" src="https://img.shields.io/badge/dependencies-ZERO-brightgreen?style=flat-square">
  <img alt="engine" src="https://img.shields.io/badge/engine-FFmpeg%209.1-007808?style=flat-square">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-blue?style=flat-square">
</p>

---

## 一句话说清楚它是什么

**RecStudio 是一个只有一套源码、一个 ffmpeg、一份 Python 标准库的桌面录屏工具。**

没有 Electron 的两百兆运行时不请自来，没有 PySide 的安装地狱，没有「先装驱动再装插件再装解码器」的三连击。
你下载、解压、双击 —— 它已经在录了。

```bash
# 国内走 Gitee
git clone https://gitee.com/hhxdn/screen-recorder.git
# 海外走 GitHub
# git clone https://github.com/hhxdn/screen-recorder.git

cd screen-recorder && python3 tools/setup_ffmpeg.py && python3 main.py
```

---

## 凭什么说它好用

### 1. 四路来源，一个界面点完

| 来源 | 说明 | 底层 |
| --- | --- | --- |
| **全屏录制** | 整块显示器，自动识别 Retina，逻辑 1440×900 就录 2880×1800 | avfoundation / gdigrab |
| **固定区域** | 一键全屏框选，鼠标一拖就定；坐标宽高手填也行，改一个数字立刻生效 | crop 滤镜精确裁切 |
| **应用窗口** | 下拉列表列出所有可见窗口，按应用分组，锁定一个窗口就只录它 | CoreGraphics / EnumWindows |
| **摄像头** | 独立摄像头录制，画中画素材、真人出镜、Vlog 口播随手就来 | nv12 直取，不转格式 |

### 2. 声音想怎么来就怎么来

不录 / 麦克风 / 系统声音 / **麦克风 + 系统声音实时混音**。
两路声音走 `amix` 在 FFmpeg 内部合成，不是录完再拿另一个软件拼 —— 一次录制，一轨输出。

### 3. 暂停？真的暂停

绝大多数轻量录屏工具的「暂停」是这样的：停止录制 → 保存 → 下次再开一个新的文件 → 用完你自己去剪。
**RecStudio 的暂停是物理暂停。**

- 按下暂停：进程挂起（macOS/Linux `SIGSTOP`，Windows `NtSuspendProcess`），一帧不写，一点 CPU 不吃
- 按下继续：进程唤醒，同一路流接着走
- 按下停止：读出整段视频的真实 PTS 时间戳，**精确找出暂停造成的时间空洞，按帧剪掉**

录 3 秒、暂停 2.5 秒、再录 2.5 秒 —— 成片 4.6 秒，暂停那 2.5 秒连一帧残影都留不下。

> 为什么不用「暂停时关掉设备、继续时重开」这种朴素做法？
> 因为 macOS 释放屏幕采集设备要 1~5 秒，抢时间重开必失败，反复失败还会把系统采集栈搞成僵尸。
> 我们踩完这个坑之后的结论是：**设备只开一次，进程挂起才是正解。**

### 4. 硬件编码，帧率码率你说了算

| 参数 | 范围 | 默认 |
| --- | --- | --- |
| 帧率 | 15 / 24 / 30 / 60 fps | 30 |
| 比特率 | 0.2 ~ 20 Mbps | 8 |
| 关键帧间隔 | 1 ~ 10 秒 | 2 |
| 编码器 | 自动（硬件优先）/ 强制 libx264 | 自动 |
| 容器 | mp4 / mkv / mov | mp4 |

macOS 走 `h264_videotoolbox`，Windows 走 `h264_mf`，硬编不可用自动回落 `libx264 veryfast`。
**画面卡了不会静默失败** —— 4 秒看门狗盯着首帧，出不来就自动重启采集；音频设备被占用就自动切成「只录画面」重试一次。工具该自己扛的事，别让人扛。

### 5. 悬浮窗、鼠标指针、全局快捷键，一个都不少

- **悬浮窗**：录制时右上角浮一条，计时 + 暂停 + 停止，位置随手拖，下次还在原处
- **鼠标指针**：采集层直接开关（`-capture_cursor`），不是后期叠个假鼠标
- **全局快捷键**：`⌘⇧R` 开始/停止、`⌘⇧P` 暂停/继续、`⌘⇧O` 显隐悬浮窗 —— 主窗口最小化了照样管用，键位自己改
- **输出目录**：随便指，文件名模板 `{date}_{time}_{mode}` 自动排好，重名自动加序号

### 6. 零依赖，是真的零

没有 `requirements.txt`，没有 `pip install`，没有虚拟环境。
界面是 tkinter 自绘的（原生控件在 mac 上背景色会给你脸色看，所以我们自己画），
快捷键是 ctypes 直接读 CoreGraphics / `GetAsyncKeyState`（不引 PyObjC、不引 pywin32），
采集编码是 FFmpeg 命令行（不引 av、不引 cv2）。

**只有 Python 3.9+ 和一份 ffmpeg。** 就这样。

---

## 实测数据（不是吹的，是跑出来的）

| 场景 | 分辨率 | 帧率 | 码率 | 结果 |
| --- | --- | --- | --- | --- |
| 全屏录制（Retina） | 2880×1800 | 30 fps | 8 Mbps | ✅ 出片正常 |
| 固定区域 + 麦克风 | 1280×800 | 30 fps | 6 Mbps | ✅ AAC 48k 立体声 190 kbps |
| 摄像头 | 1280×720 | 25 fps 原生 | 8 Mbps | ✅ 出片正常 |
| 暂停回归（录3s/停2.5s/录2.5s） | 1600×1000 | 30 fps | — | ✅ 成片 4.6s，暂停段零残留 |
| 预览抓帧（四路来源） | 640 宽 | — | — | ✅ 平均 0.7s/张 |

测试机：Intel Mac / macOS 13.7.8 / Retina 缩放（逻辑 1440×900，采集 2880×1800）/ FFmpeg 9.1。

---

## 装上它（两条路，都不超过一分钟）

### 路线 A：下载即用（推荐）

到 [Gitee Releases](https://gitee.com/hhxdn/screen-recorder/releases) 或 [GitHub Releases](https://github.com/hhxdn/screen-recorder/releases) 下载对应系统的压缩包，解压后：

- **macOS**：双击 `run.command`
- **Windows**：双击 `run.bat`

包里已经带好 FFmpeg，不用再配任何环境。

### 路线 B：源码跑

```bash
git clone https://gitee.com/hhxdn/screen-recorder.git   # 或 GitHub 同名仓库
cd screen-recorder
python3 tools/setup_ffmpeg.py    # 自动按系统下载 FFmpeg 到 bin/
python3 main.py                  # macOS 也可直接双击 run.command
```

### 首次运行要给的权限（只给一次，之后别再烦你）

- **macOS**：系统设置 → 隐私与安全性 → **屏幕录制 / 麦克风 / 摄像头** 勾选运行它的终端；要用全局快捷键再勾 **辅助功能 / 输入监控**。**改完必须重启程序。**
- **Windows**：屏幕采集走 GDI，不用额外授权；麦克风首次会弹一次系统权限框。

---

## 三分钟上手

1. 左边点一个来源 —— 全屏 / 区域 / 窗口 / 摄像头
2. 想录声音就在「声音」里选麦克风或系统声音
3. 点底部红色 **开始录制**，右上角悬浮窗开始走秒
4. 点 **停止**，文件已经在你的输出目录里躺好了

参数想调？点右上角 **设置**，视频、音频、输出、快捷键分四页，改完立即生效（还有「应用」按钮可以先试不落盘）。

<p align="center">
  <img src="shots/录制中-悬浮窗.jpg" width="760" alt="录制中的悬浮窗与状态">
</p>

---

## 命令行（给自动化和 CI 用）

```bash
python3 main.py --selftest        # 打印 ffmpeg、显示器、摄像头、音频设备清单
python3 main.py --record 10       # 无界面录 10 秒全屏，直接出文件
python3 main.py --record 5 --mode region   # 指定来源
```

`--selftest` 的输出长这样：

```
RecStudio v1.0.0
平台：macOS
ffmpeg：/…/bin/ffmpeg
ffmpeg 版本：9.1
摄像头：FaceTime HD Camera(0)
屏幕设备：Capture screen 0(1)
音频设备：Apowersoft Audio Device(0), Built-in Microphone(1)
显示器 0：1440x900 @0x  scale=2.0
```

---

## 它是怎么搭起来的

```
screen-recorder/
├── main.py                 入口：GUI / --selftest / --record
├── run.command             macOS 启动（自动挑带 Tk 的 python3）
├── run.bat                 Windows 启动
├── bin/ffmpeg              采集与编码内核
├── recstudio/
│   ├── app.py              主窗口：三栏布局 + 底部控制条 + 状态机
│   ├── recorder.py         录制内核：单进程采集 / 挂起暂停 / PTS 空洞剪辑
│   ├── devices.py          设备枚举：avfoundation · dshow · wasapi
│   ├── windows.py          窗口枚举：CoreGraphics · EnumWindows
│   ├── platform_utils.py   显示器 · Retina scale · 路径 · ffmpeg 定位
│   ├── region_select.py    全屏框选遮罩
│   ├── overlay.py          录制悬浮窗
│   ├── settings_dialog.py  四页设置对话框
│   ├── hotkeys.py          全局快捷键（纯 ctypes 轮询）
│   ├── theme.py            深色主题
│   └── widgets.py          自绘控件：开关 / 下拉 / 卡片 / 滚动区
├── tools/setup_ffmpeg.py   一键装 FFmpeg
└── docs/使用说明.md         逐功能使用手册
```

**核心只有一个原则：设备只开一次，其余的坑都在 FFmpeg 的参数里填平。**

几个硬啃下来的坑，写在这里免得后来人再摔：

1. **Retina 不是分辨率问题，是 API 问题** —— `CGDisplayPixelsWide` 在缩放模式下返回逻辑宽度 1440，看着对，录出来糊一半。得用 `CGDisplayCopyDisplayMode` + `CGDisplayModeGetPixelWidth` 算出 2.0 的 scale，再拿像素值去裁。
2. **`-pixel_format nv12` 不能省** —— avfoundation 默认回退 uyvy422，会连带把音频配置一起搞崩，报的错还驴唇不对马嘴（"audio format is not supported"）。
3. **mac 上音频输入必须排在视频输入前面** —— `1:1` 单输入合并屏幕+麦克风，从 bash 跑三次三次成功，从 Python 子进程跑 100% 失败。拆成两个独立输入、音频先开，稳。
4. **`-thread_queue_size` 要放在 `-f` 前面** —— 放后面 ffmpeg 9 直接甩你 "cannot be applied to input url"。最后干脆全删了，用不上。
5. **打死不重开设备** —— 见上文，mac 释放采集设备 1~5 秒，重开就是自找。

---

## 快捷键一览

| 功能 | macOS | Windows |
| --- | --- | --- |
| 开始 / 停止录制 | `⌘ ⇧ R` | `Ctrl Shift R` |
| 暂停 / 继续 | `⌘ ⇧ P` | `Ctrl Shift P` |
| 显示 / 隐藏悬浮窗 | `⌘ ⇧ O` | `Ctrl Shift O` |

全部可在 设置 → 快捷键 里改成你顺手的一组。

---

## 常见问题

**录出来是黑的 / 提示没画面**
屏幕录制权限没给。macOS：隐私与安全性 → 屏幕录制，勾上后**重启程序**（改完不重启等于没改）。

**没声音**
先看「声音」有没有选「不录制声音」；选麦克风还要确认下拉里选的是真设备。mac 想录系统声音需要一个虚拟音频设备（BlackHole、Apowersoft 之类）作为输入。

**窗口模式录到了别的窗口**
mac 的窗口录制是按窗口位置裁剪屏幕。窗口被遮挡，录到的是遮挡物 —— 这是 avfoundation 的边界，不是 bug。要录干净请让窗口单独在前面，或用全屏。

**Windows 上录某个窗口黑屏**
部分开了 GPU 合成的窗口（Chrome 之类）GDI 抓不到，关掉该应用的硬件加速，或改用全屏录制。

**Windows 部分没验证过？**
仓库里的 Windows 分支按 API 写完并避开了已知参数坑（`h264_mf` 不认 `-sc_threshold`、wasapi 用 `default` 回环、dshow 列举用 dummy 输入），但开发机是 Intel Mac，**还没在真 Windows 机上跑过回归**。欢迎提 issue 打脸。

更多细节看 [docs/使用说明.md](docs/使用说明.md)。

---

## 路线图

- [x] 四路来源 / 四路声音 / 挂起式暂停 / PTS 精确剪辑
- [x] 悬浮窗 / 鼠标开关 / 帧率码率 / 模板命名 / 全局快捷键
- [ ] Windows 实机回归（就差一台机器）
- [ ] 多显示器分别录制 GUI 选择
- [ ] 画中画（摄像头叠在屏幕角上，一次输出）
- [ ] 录制前倒计时

---

## License

MIT —— 随便用、随便改、随便商用，别来问我。