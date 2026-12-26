"""打包「源码更新包」供软件内更新使用。

产出：``dist/ValoTalk-v<版本>.zip``，内部结构和 ``updater._extract_zip`` 的
白名单严格对齐（顶层目录可被剥掉，只取 ``valotalk/`` + 根目录文件）。

用法（在仓库根目录）：
    .venv\\Scripts\\python.exe tools\\make_source_zip.py

注意：
- 只打包源码与资源，不含 config.json / models / cache / logs / .venv / __pycache__。
- 这是给「源码版」老用户在线更新用的轻量包；exe 发布包仍由 PyInstaller
  （``tools/build_exe.py`` + ``ValoTalk.spec``）单独打包。
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 根目录随包附带的文件（updater 白名单里认的 + 安装参考）
ROOT_FILES = (
    "run.bat",
    "README.md",
    "CHANGELOG.md",
    "requirements.txt",
    "config.example.json",
)

# 明确排除的目录/文件名
EXCLUDE_DIRS = {"__pycache__", "models", "cache", "logs", ".venv",
                "dist", "dist2", "dist_final", "dist_new", "dist_v2",
                "build2", "build", ".git"}
EXCLUDE_SUFFIX = {".pyc", ".bak", ".npy", ".onnx", ".mp3", ".wav"}


def _iter_package_files():
    valotalk = ROOT / "valotalk"
    for p in valotalk.rglob("*"):
        if not p.is_file():
            continue
        if any(part in EXCLUDE_DIRS for part in p.relative_to(ROOT).parts):
            continue
        if p.suffix in EXCLUDE_SUFFIX:
            continue
        yield p
    for name in ROOT_FILES:
        p = ROOT / name
        if p.is_file():
            yield p


def main() -> None:
    from valotalk import __version__

    out_dir = ROOT / "dist"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"ValoTalk-v{__version__}.zip"

    files = list(_iter_package_files())
    prefix = f"ValoTalk-v{__version__}"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            arc = f"{prefix}/{p.relative_to(ROOT).as_posix()}"
            z.write(p, arc)

    print(f"✅ 源码更新包：{out}")
    print(f"   {len(files)} 个文件，"
          f"{out.stat().st_size / 1024:.0f} KB")
    print("   校验：解压后顶层目录可被 updater 自动剥掉，只取 valotalk/ 与根目录文件。")


if __name__ == "__main__":
    main()
