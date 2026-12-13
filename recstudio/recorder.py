"""录制内核：单进程 FFmpeg 采集 + 真正的「暂停」语义。

设计说明（为什么不用分段拼接）：
    macOS 上 avfoundation 释放屏幕/麦克风设备很慢，暂停后立刻重新打开设备
    经常报 "audio format is not supported" 或直接卡死。因此这里改成：
      1) 整个录制会话只启动一个 ffmpeg 进程，绝不重开设备；
      2) 暂停 = 挂起进程（mac/linux 发 SIGSTOP，Windows 用 NtSuspendProcess），
         恢复 = 唤醒进程；
      3) 停止时如果发生过暂停，用 select/aselect 精确剪掉暂停区间，
         做到「暂停的时间不出现在成片里」。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

from . import devices
from .platform_utils import IS_MAC, IS_WIN, display_for_point, make_temp_dir


class RecorderError(RuntimeError):
    """录制过程中的致命错误（设备不可用、权限被拒等）。"""


class SegmentRecorder:
    """一次录制会话（对外沿用旧类名，供界面层调用）。"""

    def __init__(self, cfg: dict, ffmpeg: str, emit=None):
        self.cfg = cfg
        self.ffmpeg = ffmpeg
        self.emit = emit or (lambda kind, data=None: None)
        self.state = "idle"            # idle / recording / paused / stopping / error
        self.proc = None
        self.tmp_dir = ""
        self.tmp_path = ""
        self.final_path = ""
        self.has_audio = False
        self.pause_ranges = []         # [(start, end)] 媒体时间线上的暂停区间（秒）
        self._stdout_thread = None
        self._stderr_thread = None
        self._err_lines = []
        self._expect_exit = False
        self._force_software = False
        self._retry_count = 0
        self._disable_audio = False
        self._lock = threading.Lock()
        self._start_ts = 0.0           # 录制开始（wall clock）
        self._paused_accum = 0.0       # 累计暂停时长
        self._pause_start_ts = 0.0     # 本次暂停开始的 wall clock
        self.progress = {"time": 0.0, "fps": 0.0, "size": 0, "bitrate": ""}
        self._cmd_preview = []

    # ------------------------------------------------------------------
    # 时长与状态
    # ------------------------------------------------------------------
    @property
    def elapsed(self) -> float:
        """已录制时长（秒，已扣除暂停时间）。"""
        if self.state == "idle" or not self._start_ts:
            return 0.0
        now = time.time()
        paused = self._paused_accum
        if self.state == "paused":
            paused += now - self._pause_start_ts
        return max(0.0, now - self._start_ts - paused)

    def _set_state(self, state: str) -> None:
        self.state = state
        self.emit("state", state)

    # ------------------------------------------------------------------
    # 采集源
    # ------------------------------------------------------------------
    def _video_source(self) -> tuple:
        """返回 (输入参数列表, 裁切参数 dict|None)。"""
        cfg = self.cfg
        mode = cfg["mode"]
        fps = max(1, int(cfg["video"]["fps"]))
        cursor = "1" if cfg["ui"]["show_mouse"] else "0"
        crop = None

        if IS_MAC:
            if mode == "camera":
                idx = cfg["camera"].get("index")
                if idx is None:
                    idx = devices.camera_device_index(self.ffmpeg, cfg["camera"].get("name", ""))
                if idx is None:
                    raise RecorderError("没有检测到摄像头设备")
                # 显式 nv12：避免 avfoundation 像素格式回退导致音频配置失败
                args = ["-f", "avfoundation", "-pixel_format", "nv12",
                        "-framerate", str(fps), "-i", "%d:none" % idx]
                return args, None

            dev = cfg["screen"].get("device_index")
            if dev is None:
                dev = devices.screen_device_index(self.ffmpeg, int(cfg["screen"].get("display", 0)))
            if dev is None:
                raise RecorderError("没有找到屏幕采集设备（请检查屏幕录制权限）")
            args = ["-f", "avfoundation", "-pixel_format", "nv12", "-framerate", str(fps),
                    "-capture_cursor", cursor, "-capture_mouse_clicks", cursor,
                    "-i", "%d:none" % dev]
            return args, self._crop_for_mac(mode)

        # ---------------- Windows ----------------
        if mode == "camera":
            name = cfg["camera"].get("name") or ""
            if not name:
                raise RecorderError("请先在左侧选择摄像头设备")
            args = ["-f", "dshow", "-rtbufsize", "256M", "-framerate", str(fps)]
            if cfg["camera"].get("size"):
                args += ["-video_size", cfg["camera"]["size"]]
            args += ["-i", "video=%s" % name]
            return args, None
        if mode == "window":
            title = (cfg["window"].get("title") or "").strip()
            if not title:
                raise RecorderError("请先在左侧选择一个应用窗口")
            args = ["-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", cursor,
                    "-i", "title=%s" % title]
            return args, None
        if mode == "region":
            r = cfg["region"]
            args = ["-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", cursor,
                    "-offset_x", str(int(r["x"])), "-offset_y", str(int(r["y"])),
                    "-video_size", "%dx%d" % (int(r["w"]), int(r["h"])),
                    "-i", "desktop"]
            return args, None
        args = ["-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", cursor, "-i", "desktop"]
        return args, None

    def _crop_for_mac(self, mode: str):
        """把「逻辑点区域」换算成采集帧里的像素裁切框（Retina 要乘 scale）。"""
        if mode in ("screen", "camera"):
            return None
        if mode == "region":
            r = self.cfg["region"]
            rect = {"x": r["x"], "y": r["y"], "w": r["w"], "h": r["h"]}
        elif mode == "window":
            win = self.cfg["window"]
            bounds = win.get("bounds")
            if bounds:
                rect = {"x": bounds[0], "y": bounds[1], "w": bounds[2], "h": bounds[3]}
            elif all(k in win for k in ("x", "y", "w", "h")):
                rect = {"x": win["x"], "y": win["y"], "w": win["w"], "h": win["h"]}
            else:
                raise RecorderError("窗口信息已失效，请重新选择窗口")
        else:
            return None
        disp = display_for_point(rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2)
        scale = disp.get("scale", 1) or 1
        px = (rect["x"] - disp["x"]) * scale
        py = (rect["y"] - disp["y"]) * scale
        pw = rect["w"] * scale
        ph = rect["h"] * scale
        # yuv420p 要求偶数尺寸，向下取整到偶数
        pw, ph = int(pw) // 2 * 2, int(ph) // 2 * 2
        px, py = int(px) // 2 * 2, int(py) // 2 * 2
        if pw < 16 or ph < 16:
            raise RecorderError("录制区域太小（至少 16x16）")
        return {"x": px, "y": py, "w": pw, "h": ph}

    def _audio_inputs(self) -> list:
        """返回 [{"args": [...], "gain": 百分比}]。"""
        aud = self.cfg["audio"]
        mode = aud.get("mode", "none")
        result = []
        if mode in ("mic", "both"):
            mic = (aud.get("mic") or "").strip()
            if mic:
                if IS_MAC:
                    result.append({"args": ["-f", "avfoundation", "-i", ":%s" % mic],
                                   "gain": aud.get("mic_gain", 100)})
                else:
                    result.append({"args": ["-f", "dshow", "-i", "audio=%s" % mic],
                                   "gain": aud.get("mic_gain", 100)})
        if mode in ("system", "both"):
            sysdev = (aud.get("system") or "").strip()
            if sysdev or IS_WIN:   # Windows 可以用 default 录默认输出设备
                if IS_MAC:
                    result.append({"args": ["-f", "avfoundation", "-i", ":%s" % sysdev],
                                   "gain": 100})
                else:
                    # WASAPI 用设备友好名；没配置时用 default（默认输出设备的回环）
                    result.append({"args": ["-f", "wasapi", "-i", sysdev or "default"],
                                   "gain": 100})
        return result

    def _encoder_args(self) -> list:
        """编码参数：优先硬件，失败回落 libx264。"""
        v = self.cfg["video"]
        bitrate = max(200, int(float(v.get("bitrate_mbps", 8)) * 1000))
        fps = max(1, int(v.get("fps", 30)))
        keyint = max(1, int(v.get("keyint_sec", 2))) * fps
        maxrate = int(bitrate * 1.5)
        bufsize = bitrate * 2
        want = v.get("encoder", "auto")
        hw = None if self._force_software or want == "x264" else \
            ("h264_videotoolbox" if IS_MAC else "h264_mf")
        if hw:
            args = ["-c:v", hw, "-b:v", "%dk" % bitrate, "-maxrate", "%dk" % maxrate,
                    "-bufsize", "%dk" % bufsize, "-pix_fmt", "yuv420p", "-g", str(keyint)]
            if IS_MAC:
                args += ["-realtime", "1", "-allow_sw", "1"]
            # Windows 的 h264_mf 只认 -g / -b:v，不额外加参数
            return args
        return ["-c:v", "libx264", "-preset", v.get("preset", "veryfast"),
                "-b:v", "%dk" % bitrate, "-maxrate", "%dk" % maxrate,
                "-bufsize", "%dk" % bufsize, "-pix_fmt", "yuv420p",
                "-profile:v", "high", "-g", str(keyint)]

    def build_command(self, out_path: str) -> list:
        """拼出完整 ffmpeg 命令（录制与「查看命令」共用）。"""
        if not self.ffmpeg:
            raise RecorderError("未找到 ffmpeg，请先运行 tools/setup_ffmpeg.py")

        video_args, crop = self._video_source()
        audio_list = [] if self._disable_audio else self._audio_inputs()
        self.has_audio = bool(audio_list)

        # mac 上音频输入放前面：先打开音频设备再开屏幕，成功率更高
        if IS_MAC:
            inputs = [a["args"] for a in audio_list] + [video_args]
            video_index = len(audio_list)
            audio_refs = [{"input": i, "gain": a["gain"]} for i, a in enumerate(audio_list)]
        else:
            inputs = [video_args] + [a["args"] for a in audio_list]
            video_index = 0
            audio_refs = [{"input": i + 1, "gain": a["gain"]} for i, a in enumerate(audio_list)]

        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "warning",
               "-progress", "pipe:1", "-stats_period", "0.5", "-y"]
        for args in inputs:
            cmd += args

        # 滤镜：需要裁切或需要混音时才加 filter_complex
        if crop or audio_refs:
            chains = []
            if crop:
                chains.append("[%d:v:0]crop=%d:%d:%d:%d,setsar=1[vout]" %
                              (video_index, crop["w"], crop["h"], crop["x"], crop["y"]))
            for i, ref in enumerate(audio_refs):
                chains.append("[%d:a:0]volume=%.2f[a%d]" %
                              (ref["input"], max(0, int(ref["gain"])) / 100.0, i))
            if len(audio_refs) == 1:
                chains.append("[a0]anull[aout]")
            elif len(audio_refs) > 1:
                mix_in = "".join("[a%d]" % i for i in range(len(audio_refs)))
                chains.append("%samix=inputs=%d:duration=longest:dropout_transition=0:"
                              "normalize=0[aout]" % (mix_in, len(audio_refs)))
            cmd += ["-filter_complex", ";".join(chains)]

        cmd += ["-map", "[vout]" if crop else "%d:v:0" % video_index]
        if audio_refs:
            cmd += ["-map", "[aout]"]
        cmd += self._encoder_args()

        if audio_refs:
            abr = int(self.cfg["audio"].get("bitrate_kbps", 192))
            cmd += ["-c:a", "aac", "-b:a", "%dk" % abr, "-ar", "48000", "-ac", "2"]
        else:
            cmd += ["-an"]

        if self.cfg["output"].get("container", "mp4") == "mp4":
            cmd += ["-movflags", "+faststart"]
        cmd += [out_path]
        self._cmd_preview = cmd
        return cmd

    @property
    def command_preview(self) -> str:
        import shlex
        return " ".join(shlex.quote(x) for x in self._cmd_preview)

    def build_preview_command(self, out_png: str, width: int = 640) -> list:
        """抓一帧做预览，与成片走同一套来源/裁切逻辑。"""
        video_args, crop = self._video_source()
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error"] + video_args
        vf = []
        if crop:
            vf.append("crop=%d:%d:%d:%d" % (crop["w"], crop["h"], crop["x"], crop["y"]))
        if self.cfg["mode"] == "camera":
            # 摄像头刚打开的前几帧常是全黑，丢弃 0.6 秒之后的画面再抓帧
            vf.append("select=gte(t\\,0.6)")
        vf.append("scale=%d:-2" % max(160, int(width)))
        cmd += ["-vf", ",".join(vf), "-frames:v", "1", "-y", out_png]
        return cmd

    # ------------------------------------------------------------------
    # 输出路径
    # ------------------------------------------------------------------
    def _output_target(self) -> str:
        out = self.cfg["output"]
        folder = os.path.expanduser(out.get("dir") or "")
        os.makedirs(folder, exist_ok=True)
        now = time.localtime()
        mode_name = {"screen": "全屏", "region": "区域",
                     "window": "窗口", "camera": "摄像头"}.get(self.cfg["mode"], "录制")
        name = (out.get("template") or "{date}_{time}_{mode}").format(
            date=time.strftime("%Y%m%d", now),
            time=time.strftime("%H%M%S", now),
            mode=mode_name,
        )
        ext = out.get("container", "mp4")
        path = os.path.join(folder, "%s.%s" % (name, ext))
        n = 2
        while os.path.exists(path):
            path = os.path.join(folder, "%s_%d.%s" % (name, n, ext))
            n += 1
        return path

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def start(self) -> str:
        """开始录制，返回最终文件路径（此时还没生成）。"""
        if self.state != "idle":
            raise RecorderError("录制已在进行中")
        if not self.ffmpeg:
            raise RecorderError("未找到 ffmpeg")
        self.tmp_dir = make_temp_dir()
        ext = self.cfg["output"].get("container", "mp4")
        self.tmp_path = os.path.join(self.tmp_dir, "raw.%s" % ext)
        self.final_path = self._output_target()
        self.pause_ranges = []
        self._err_lines = []
        self._retry_count = 0
        self._disable_audio = False
        self._force_software = self.cfg["video"].get("encoder") == "x264"
        self._paused_accum = 0.0
        self._spawn()
        return self.final_path

    def _spawn(self) -> None:
        """启动唯一的采集进程。"""
        cmd = self.build_command(self.tmp_path)
        self._expect_exit = False
        kwargs = {}
        if IS_WIN:
            kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS，不弹控制台
        else:
            kwargs["start_new_session"] = True
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         bufsize=1, universal_newlines=True, **kwargs)
        except OSError as exc:
            raise RecorderError("启动 ffmpeg 失败：%s" % exc)
        # 先不记开始时间，等第一帧真正写入时再对齐（ffmpeg 启动预热约 1 秒）
        self._start_ts = 0.0
        self._paused_accum = 0.0
        self._stdout_thread = threading.Thread(target=self._read_progress, args=(self.proc,), daemon=True)
        self._stderr_thread = threading.Thread(target=self._read_stderr, args=(self.proc,), daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()
        self._set_state("recording")
        threading.Thread(target=self._watchdog, args=(self.proc,), daemon=True).start()

    def _watchdog(self, proc) -> None:
        """启动 4 秒还没出帧 → 判定采集卡住，重启一次采集。"""
        time.sleep(4.0)
        if self.proc is not proc or self.state != "recording":
            return
        if self.progress.get("time", 0) > 0.01 or proc.poll() is not None:
            return
        self.emit("log", "[看门狗] 采集 4 秒无画面，重启采集进程")
        self.emit("warning", "采集无响应，正在重新接管设备")
        with self._lock:
            self._expect_exit = True
        try:
            proc.kill()
        except OSError:
            pass
        if self._retry_count < 1:
            self._retry_count += 1
            time.sleep(2.0)   # 给设备释放留时间
            try:
                self._spawn()
            except RecorderError as exc:
                self._set_state("error")
                self.emit("error", str(exc))

    def _read_progress(self, proc) -> None:
        """解析 ffmpeg -progress 输出（key=value）。"""
        try:
            for line in proc.stdout:
                line = line.strip()
                if "=" not in line:
                    continue
                key, _, val = line.partition("=")
                try:
                    if key == "out_time_us":
                        media = int(val) / 1_000_000
                        self.progress["time"] = media
                        if not self._start_ts and media > 0:
                            # 用媒体时长反推起点，保证界面计时与成片时长一致
                            self._start_ts = time.time() - media
                    elif key == "fps":
                        self.progress["fps"] = float(val)
                    elif key == "total_size":
                        self.progress["size"] = int(val)
                    elif key == "bitrate":
                        self.progress["bitrate"] = val
                except ValueError:
                    continue
                if self.proc is proc:
                    self.emit("stats", dict(self.progress, elapsed=self.elapsed))
        except (ValueError, OSError):
            pass

    def _read_stderr(self, proc) -> None:
        """收集日志；异常退出时按错误类型重试一次。"""
        try:
            for line in proc.stderr:
                line = line.strip()
                if not line:
                    continue
                self._err_lines.append(line)
                if len(self._err_lines) > 300:
                    self._err_lines = self._err_lines[-300:]
                self.emit("log", line)
        except (ValueError, OSError):
            pass
        # 说明：故意不用 finally，避免在 finally 里 return（会吞掉异常）
        if True:
            if self.proc is not proc:
                return
            with self._lock:
                unexpected = (not self._expect_exit) and self.state == "recording"
            if unexpected:
                tail = " | ".join(self._err_lines[-3:]) or ("退出码 %s" % proc.poll())
                low = tail.lower()
                if self._retry_count < 1:
                    self._retry_count += 1
                    if "audio" in low or "format is not supported" in low:
                        self._disable_audio = True
                        note = "音频设备被占用，改为只录画面重试"
                    elif "videotoolbox" in low or "h264_mf" in low or "encoder" in low:
                        self._force_software = True
                        note = "硬件编码失败，改用 libx264 重试"
                    else:
                        note = "采集异常，正在重试"
                    self.emit("log", "[自动重试] %s" % note)
                    self.emit("warning", note)
                    threading.Thread(target=self._retry_spawn, daemon=True).start()
                    return
                self._set_state("error")
                self.emit("error", tail)

    def _retry_spawn(self) -> None:
        time.sleep(2.0)
        try:
            self._spawn()
        except RecorderError as exc:
            self._set_state("error")
            self.emit("error", str(exc))

    # ------------------------------------------------------------------
    # 暂停 / 继续（挂起进程，不重开设备）
    # ------------------------------------------------------------------
    def _signal(self, suspend: bool) -> None:
        proc = self.proc
        if not proc or proc.poll() is not None:
            return
        try:
            if IS_WIN:
                import ctypes
                ntdll = ctypes.windll.ntdll
                kernel32 = ctypes.windll.kernel32
                handle = kernel32.OpenProcess(0x0800, False, proc.pid)  # PROCESS_SUSPEND_RESUME
                if handle:
                    if suspend:
                        ntdll.NtSuspendProcess(handle)
                    else:
                        ntdll.NtResumeProcess(handle)
                    kernel32.CloseHandle(handle)
            else:
                import signal
                proc.send_signal(signal.SIGSTOP if suspend else signal.SIGCONT)
        except (OSError, AttributeError) as exc:
            self.emit("log", "暂停信号发送失败：%s" % exc)

    def pause(self) -> None:
        if self.state != "recording":
            return
        self._pause_start_ts = time.time()
        self._signal(True)
        self._set_state("paused")

    def resume(self) -> None:
        if self.state != "paused":
            return
        now = time.time()
        dur = max(0.0, now - self._pause_start_ts)
        start_at = self.elapsed  # elapsed 在暂停期间是冻结的，正好是暂停起点
        self.pause_ranges.append((start_at, start_at + dur))
        self._paused_accum += dur
        self._signal(False)
        self._set_state("recording")

    def toggle_pause(self) -> None:
        if self.state == "recording":
            self.pause()
        elif self.state == "paused":
            self.resume()

    # ------------------------------------------------------------------
    # 停止与收尾
    # ------------------------------------------------------------------
    def stop(self) -> str:
        """停止录制：必要时剪掉暂停区间，返回最终文件路径。"""
        if self.state in ("idle", "stopping"):
            return ""
        if self.state == "paused":
            # 暂停中直接停止：把这段暂停也算进去（其区间里没有画面）
            dur = max(0.0, time.time() - self._pause_start_ts)
            start_at = self.elapsed
            self.pause_ranges.append((start_at, start_at + dur))
            self._paused_accum += dur
            self._signal(False)
        if not self._start_ts:
            self._start_ts = time.time()
        self._set_state("stopping")
        self._quit_process()
        if not os.path.exists(self.tmp_path) or os.path.getsize(self.tmp_path) < 2048:
            self._cleanup()
            self._set_state("idle")
            raise RecorderError("没有录到任何画面：请检查屏幕录制权限，或设备是否被其他程序占用")
        try:
            final = self._finalize()
        except RecorderError:
            self._cleanup()
            self._set_state("idle")
            raise
        self._cleanup()
        self._set_state("idle")
        self.emit("saved", final)
        return final

    def _quit_process(self) -> None:
        """优雅停止 ffmpeg：发 q 让它写完整的文件尾。"""
        proc = self.proc
        if proc is None:
            return
        with self._lock:
            self._expect_exit = True
        try:
            if proc.poll() is None and proc.stdin:
                proc.stdin.write("q")
                proc.stdin.flush()
            proc.wait(timeout=20)
        except (subprocess.TimeoutExpired, ValueError):
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                proc.kill()
        except OSError:
            pass
        finally:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except (OSError, ValueError):
                pass
        for worker in (self._stdout_thread, self._stderr_thread):
            if worker and worker.is_alive():
                worker.join(timeout=3)
        self.proc = None

    def _detect_pause_gaps(self, path: str) -> list:
        """用 framecrc 只读包（不解码）找 PTS 空洞，得到精确的暂停区间。

        挂起进程期间不会有帧写入，恢复后摄像头/屏幕的 PTS 会直接跳过这段时间，
        因此文件里会出现明显的相邻帧 PTS 跳变，跳变区间就是暂停区间。
        """
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-i", path,
               "-map", "0:v:0", "-c", "copy", "-f", "framecrc", "-"]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=300).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        timebase = None
        pts_list = []
        for line in out.splitlines():
            if line.startswith("#tb"):
                try:
                    timebase = float(line.split(":")[1].strip().split("/")[1])
                except (IndexError, ValueError):
                    timebase = None
                continue
            if not line or line.startswith("#"):
                continue
            parts = [x.strip() for x in line.split(",")]
            if len(parts) < 3 or parts[0] != "0":
                continue
            try:
                pts_list.append(int(parts[2]))
            except ValueError:
                continue
        if not pts_list or not timebase:
            return []
        pts_list.sort()
        gaps = []
        threshold = timebase * 0.5      # 超过 0.5 秒的空洞才算暂停
        prev = pts_list[0]
        for cur in pts_list[1:]:
            if cur - prev > threshold:
                gaps.append((prev / timebase, cur / timebase))
            prev = cur
        return gaps

    def _finalize(self) -> str:
        """有暂停区间就剪掉；没有就直接移动成最终文件。"""
        ext = self.cfg["output"].get("container", "mp4")
        final = self.final_path
        # 优先用文件里真实的 PTS 空洞（精确到帧），探测不到再退回计时估算
        ranges = self._detect_pause_gaps(self.tmp_path)
        if not ranges:
            ranges = [(a, b) for a, b in self.pause_ranges if b - a > 0.05]
        if not ranges:
            try:
                shutil.move(self.tmp_path, final)
            except OSError as exc:
                raise RecorderError("保存文件失败：%s" % exc)
            return final

        # select 表达式：把所有暂停区间都排除
        expr = "+".join("between(t,%.3f,%.3f)" % (a, b) for a, b in ranges)
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", self.tmp_path,
               "-vf", "select='not(%s)',setpts=N/FRAME_RATE/TB" % expr]
        if self.has_audio:
            cmd += ["-af", "aselect='not(%s)',asetpts=N/SR/TB" % expr,
                    "-c:a", "aac", "-b:a", "%dk" % int(self.cfg["audio"].get("bitrate_kbps", 192))]
        else:
            cmd += ["-an"]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
        if ext == "mp4":
            cmd += ["-movflags", "+faststart"]
        cmd += [final]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
            if proc.returncode != 0 or not os.path.exists(final):
                raise RecorderError((proc.stderr or "剪辑失败").strip()[:400])
        except (OSError, subprocess.SubprocessError) as exc:
            raise RecorderError("剪辑录像失败：%s" % exc)
        return final

    def _cleanup(self) -> None:
        if self.tmp_dir and os.path.isdir(self.tmp_dir):
            shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir = ""

    def force_stop(self) -> None:
        """程序退出时的兜底清理。"""
        if self.proc and self.proc.poll() is None:
            try:
                self._signal(False)
                self.proc.kill()
            except OSError:
                pass
        self._cleanup()