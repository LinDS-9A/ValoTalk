"""在 App 启动时提升进程优先级到最高。"""
from __future__ import annotations
import io
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "valotalk" / "app.py"
a = io.open(APP, encoding="utf-8").read()
n = 0

# ============ 在 _show_loading 后提升优先级 ============
old = '''        self.root = tk.Tk()
        # ★ 先创建窗口 + 显示加载提示（秒开），UI 在 idle 时再建
        self._show_loading()
        self.root.after_idle(self._build_ui_and_finish)'''
new = '''        self.root = tk.Tk()

        # ★ 提升进程优先级到最高（Realtime），优先级大于游戏。
        #   确保 SendInput 模拟按键、音频采集、OCR/ASR 都不被游戏抢走 CPU。
        try:
            winapi.set_process_priority_max()
            winapi.set_thread_priority_max()
        except Exception:
            pass

        # ★ 先创建窗口 + 显示加载提示（秒开），UI 在 idle 时再建
        self._show_loading()
        self.root.after_idle(self._build_ui_and_finish)'''
if old in a:
    a = a.replace(old, new, 1); n += 1

io.open(APP, "w", encoding="utf-8", newline="\n").write(a)
print("改了", n, "处")
