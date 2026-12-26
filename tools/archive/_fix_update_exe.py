"""exe 版更新引导：检测到更新时告诉用户下载新 exe，不走源码替换。"""
from __future__ import annotations
import io
import sys
from pathlib import Path

UPD = Path(__file__).resolve().parent.parent / "valotalk" / "update_ui.py"
u = io.open(UPD, encoding="utf-8").read()
n = 0

# ============ 更新弹窗加 exe 模式判断 ============
old = '''    def _worker(self) -> None:
        """只改字段，绝不碰 tkinter。"""
        def progress(done: int, total: int) -> None:
            self._pct = int(done * 100 / max(total, 1))
            self._prog_label = f"{done}/{total}"

        try:
            staging = self.updater.download(self.info, progress=progress)'''
new = '''    @staticmethod
    def _is_frozen() -> bool:
        """是否在 PyInstaller exe 里运行。"""
        return getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS")

    def _worker(self) -> None:
        """只改字段，绝不碰 tkinter。"""
        def progress(done: int, total: int) -> None:
            self._pct = int(done * 100 / max(total, 1))
            self._prog_label = f"{done}/{total}"

        # ★ exe 版不能用源码替换更新（exe 本身不会被替换），
        #   改为引导用户下载新 exe。
        if self._is_frozen():
            self._state = "done"
            return

        try:
            staging = self.updater.download(self.info, progress=progress)'''
if old in u:
    u = u.replace(old, new, 1); n += 1

# ============ 完成文案：exe 版改提示 ============
old2 = '''        elif self._state == "done":'''
new2 = '''        elif self._state == "done":
            if self._is_frozen():
                try:
                    self._status.configure(
                        text=f"发现新版本 v{self.info.version}\\n\\n"
                             "exe 版请到 GitHub 下载新安装包覆盖。\\n\\n"
                             "下载地址：github.com/LinDS-9A/ValoTalk/releases")
                except Exception:
                    pass'''
if old2 in u:
    u = u.replace(old2, new2, 1); n += 1

io.open(UPD, "w", encoding="utf-8", newline="\n").write(u)
print("改了", n, "处")
