"""打发布包：生成 macOS / Windows 两份可直接解压运行的 zip。

用法：
    python3 tools/make_release.py            # 两个平台都打（缺 ffmpeg 的跳过）
    python3 tools/make_release.py macos      # 只打 mac 包

产物落在 dist/ 目录，文件名即发布资产名：
    RecStudio-<版本>-macos-x64.zip
    RecStudio-<版本>-windows-x64.zip
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
sys.path.insert(0, ROOT)

from recstudio import __version__  # noqa: E402

# 打进包里的源码/文档（bin 单独处理，避免把两个平台的 ffmpeg 混在一起）
INCLUDE = ["main.py", "README.md", "LICENSE", "recstudio", "docs", "tools", "assets", "shots"]
MAC_EXTRA = ["run.command"]
WIN_EXTRA = ["run.bat"]


def copy_tree(dst: str, extra: list) -> None:
    """把需要的东西拷进临时目录。"""
    os.makedirs(dst, exist_ok=True)
    for name in INCLUDE + extra:
        src = os.path.join(ROOT, name)
        if not os.path.exists(src):
            continue
        target = os.path.join(dst, name)
        if os.path.isdir(src):
            shutil.copytree(src, target,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, target)


def zip_dir(src_dir: str, out_zip: str, top_name: str) -> str:
    """压缩目录，保留一层顶层文件夹名，解压后不会散一地。"""
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for root, _dirs, files in os.walk(src_dir):
            for fn in files:
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, src_dir)
                zf.write(full, os.path.join(top_name, rel))
    return out_zip


def build(platform_key: str) -> str:
    if platform_key == "macos":
        extra, binary, inner = MAC_EXTRA, "ffmpeg", "ffmpeg"
    else:
        extra, binary, inner = WIN_EXTRA, "ffmpeg.exe", "ffmpeg.exe"

    src_bin = os.path.join(ROOT, "bin", binary)
    if not os.path.exists(src_bin):
        print("跳过 %s：缺少 bin/%s（可先跑 tools/setup_ffmpeg.py）" % (platform_key, binary))
        return ""

    top = "RecStudio-%s-%s-x64" % (__version__, platform_key)
    stage = os.path.join(DIST, "_stage", top)
    if os.path.isdir(stage):
        shutil.rmtree(stage)
    copy_tree(stage, extra)

    # ffmpeg 单独拷，保持可执行位（zip 里用 external_attr 记录）
    os.makedirs(os.path.join(stage, "bin"), exist_ok=True)
    dst_bin = os.path.join(stage, "bin", inner)
    shutil.copy2(src_bin, dst_bin)
    os.chmod(dst_bin, 0o755)

    out_zip = os.path.join(DIST, top + ".zip")
    zip_dir(stage, out_zip, top)
    size_mb = os.path.getsize(out_zip) / 1024 / 1024
    print("已生成 %s（%.1f MB）" % (os.path.basename(out_zip), size_mb))
    return out_zip


def main() -> int:
    parser = argparse.ArgumentParser(description="生成发布压缩包")
    parser.add_argument("targets", nargs="*", default=["macos", "windows"],
                        help="macos / windows，默认两个都打")
    args = parser.parse_args()
    os.makedirs(DIST, exist_ok=True)
    made = [build(t) for t in (args.targets or ["macos", "windows"])]
    made = [m for m in made if m]
    if not made:
        print("没有生成任何包")
        return 1
    print("\n产物：")
    for m in made:
        print("  " + m)
    return 0


if __name__ == "__main__":
    sys.exit(main())