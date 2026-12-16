"""PyInstaller 打包脚本：把 ValoTalk 打成单个 exe。

产出：dist/ValoTalk.exe（含 Python 运行时 + 全部依赖库）
用户双击即用，不需要装 Python。

模型文件（925MB）不打进 exe —— 首次启动时自动下载到 models/。
"""
from __future__ import annotations
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENV = os.path.join(ROOT, ".venv")
PY = os.path.join(VENV, "Scripts", "python.exe")
DIST = os.path.join(ROOT, "dist2")
BUILD = os.path.join(ROOT, "build2")


def main():
    # 清理旧产物
    for d in (DIST, BUILD):
        if os.path.exists(d):
            shutil.rmtree(d)

    spec = os.path.join(ROOT, "ValoTalk.spec")
    cmd = [
        PY, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        spec,
    ]
    print("运行:", " ".join(cmd))
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode != 0:
        print("打包失败")
        sys.exit(1)

    exe = os.path.join(DIST, "ValoTalk", "ValoTalk.exe")
    if os.path.exists(exe):
        size = os.path.getsize(exe) / 1024 / 1024
        print(f"\n✅ 打包成功: {exe}  ({size:.1f} MB)")
    else:
        # PyInstaller 可能用不同名字
        for f in os.listdir(os.path.join(DIST, "ValoTalk")):
            if f.endswith(".exe"):
                size = os.path.getsize(os.path.join(DIST, "ValoTalk", f)) / 1024 / 1024
                print(f"\n✅ 打包成功: dist/ValoTalk/{f}  ({size:.1f} MB)")
                break


if __name__ == "__main__":
    main()
