"""迷你控制条：悬停激活，平时点击穿透。

用户反馈：「有个悬浮窗点不到」——游戏在前台时控制条被设为点击穿透，
用户想点「停止」却点不到。

修复：鼠标不在控制条上时穿透（不干扰游戏），鼠标移到控制条上时
激活（可以点击按钮）。这样两个需求都满足。
"""
from __future__ import annotations
import io
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "valotalk" / "app.py"
a = io.open(APP, encoding="utf-8").read()
n = 0

# ============ 1) _show_mini_bar：加悬停检测 ============
old = '''        self._mini_bar = top
        # ★ 定时检查前台状态：游戏在前台时控制条设为点击穿透，
        #   避免玩家误触到控制条导致鼠标弹出、游戏卡顿。
        self._mini_bar_hwnd = winapi.top_level_hwnd(top)
        self._mini_clickthrough = True          # 默认穿透
        winapi.set_click_through(self._mini_bar_hwnd, True)
        self._mini_bar_check()'''
new = '''        self._mini_bar = top
        # ★ 悬停激活：鼠标不在控制条上时穿透（不干扰游戏），
        #   鼠标移到控制条上时激活（可以点按钮）。
        self._mini_bar_hwnd = winapi.top_level_hwnd(top)
        self._mini_clickthrough = True          # 默认穿透
        winapi.set_click_through(self._mini_bar_hwnd, True)

        # 悬停检测：鼠标进入激活，离开 1 秒后回到穿透
        self._mini_hover = False
        frame.bind("<Enter>", self._on_mini_hover)
        frame.bind("<Leave>", self._on_mini_leave)
        self._mini_bar_check()'''
if old in a:
    a = a.replace(old, new, 1); n += 1

# ============ 2) 加悬停处理方法 ============
old2 = '''    def _mini_bar_check(self) -> None:'''
new2 = '''    def _on_mini_hover(self, _e=None) -> None:
        """鼠标进入控制条 → 激活（可以点击）。"""
        self._mini_hover = True
        if self._mini_clickthrough and self._mini_bar:
            self._mini_clickthrough = False
            winapi.set_click_through(self._mini_bar_hwnd, False)

    def _on_mini_leave(self, _e=None) -> None:
        """鼠标离开控制条 → 延迟回到穿透（给点击留时间）。"""
        self._mini_hover = False
        if self._mini_bar:
            self.root.after(300, self._check_mini_leave)

    def _check_mini_leave(self) -> None:
        if not self._mini_hover and self._mini_bar and not self._mini_clickthrough:
            self._mini_clickthrough = True
            winapi.set_click_through(self._mini_bar_hwnd, True)

    def _mini_bar_check(self) -> None:'''
if old2 in a:
    a = a.replace(old2, new2, 1); n += 1

io.open(APP, "w", encoding="utf-8", newline="\n").write(a)
print("改了", n, "处")
