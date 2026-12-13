"""一键下载 FFmpeg 到 bin/ 目录。

用法：
    python3 tools/setup_ffmpeg.py            # 自动按当前系统选包
    python3 tools/setup_ffmpeg.py --force    # 已存在也重新下载

说明：
    macOS 用 martin-riedl.de 的官方构建（Intel / Apple Silicon 分开），
    Windows 用 gyan.dev 的 essentials 构建（稳定、体积适中）。
    下载后只把 ffmpeg 可执行文件放进 bin/，其余文件不要。
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN_DIR = os.path.join(ROOT, "bin")

URLS = {
    ("darwin", "x86_64"): "https://ffmpeg.martin-riedl.de/redirect/latest/macos/amd64/release/ffmpeg.zip",
    ("darwin", "arm64"): "https://ffmpeg.martin-riedl.de/redirect/latest/macos/arm64/release/ffmpeg.zip",
    ("win32", "any"): "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
}


def target_name() -> str:
    return "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"


def pick_url() -> str:
    if sys.platform == "win32":
        return URLS[("win32", "any")]
    machine = platform.machine().lower()
    key = ("darwin", "arm64") if machine in ("arm64", "aarch64") else ("darwin", "x86_64")
    return URLS[key]


def download(url: str, dest: str) -> None:
    print("下载中：%s" % url)

    def hook(block, block_size, total):
        if total > 0:
            done = min(block * block_size, total)
            sys.stdout.write("\r  %5.1f%%  %.1f / %.1f MB" %
                             (done * 100.0 / total, done / 1048576.0, total / 1048576.0))
            sys.stdout.flush()

    urllib.request.urlretrieve(url, dest, hook)
    print()


def extract_ffmpeg(zip_path: str, out_path: str) -> bool:
    """从 zip 里找出 ffmpeg 可执行文件并解到 out_path。"""
    want = target_name()
    with zipfile.ZipFile(zip_path) as zf:
        candidates = [n for n in zf.namelist()
                      if os.path.basename(n).lower() == want.lower()]
        if not candidates:
            return False
        # 优先没有额外目录层级的那个
        candidates.sort(key=lambda n: n.count("/"))
        with zf.open(candidates[0]) as src, open(out_path, "wb") as dst:
            shutil.copyfileobj(src, dst)
    return True


def make_executable(path: str) -> None:
    if sys.platform == "win32":
        return
    mode = os.stat(path).st_mode
    os.chmod(path, mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def main() -> int:
    parser = argparse.ArgumentParser(description="下载 FFmpeg 到 bin/")
    parser.add_argument("--force", action="store_true", help="已存在也重新下载")
    args = parser.parse_args()

    os.makedirs(BIN_DIR, exist_ok=True)
    out_path = os.path.join(BIN_DIR, target_name())
    if os.path.exists(out_path) and not args.force:
        print("已存在：%s（加 --force 可重新下载）" % out_path)
        return 0

    url = pick_url()
    tmp_fd, tmp_zip = tempfile.mkstemp(suffix=".zip")
    os.close(tmp_fd)
    try:
        download(url, tmp_zip)
        if not extract_ffmpeg(tmp_zip, out_path):
            print("压缩包里没找到 %s，请手动下载。" % target_name())
            return 1
        make_executable(out_path)
    except (urllib.error.URLError, OSError) as exc:
        print("下载失败：%s" % exc)
        print("可手动下载 FFmpeg 后把 ffmpeg（Windows 为 ffmpeg.exe）放到 %s" % BIN_DIR)
        return 1
    finally:
        try:
            os.remove(tmp_zip)
        except OSError:
            pass

    print("完成：%s" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())