"""系统托盘：替代悬浮控制条，右键菜单停止/显示窗口。"""
from __future__ import annotations
import io
import threading
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "valotalk" / "app.py"
a = io.open(APP, encoding="utf-8").read()
n = 0

# ============ 1) start() 后显示托盘（不是悬浮条）============
old = '''        # ★ 点开始后隐藏主窗口，只留小控制条 —— UI 渲染不占 CPU
        self._show_mini_bar()'''
new = '''        # ★ 点开始后隐藏主窗口，程序挂到系统托盘
        self._show_tray()'''
if old in a:
    a = a.replace(old, new, 1); n += 1

# ============ 2) stop() 后移除托盘 ============
old2 = '''        self._hide_mini_bar()'''
new2 = '''        self._hide_tray()'''
if old2 in a:
    a = a.replace(old2, new2, 1); n += 1

# ============ 3) 替换 _show_mini_bar 和 _hide_mini_bar ============
old3 = '''    def _show_mini_bar(self) -> None:
        """隐藏主窗口，显示小悬浮控制条（状态 + 停止 + 点击还原）。"""
        if getattr(self, "_mini_bar", None):
            return
        self.root.withdraw()              # 隐藏主窗口（不渲染 = 不占 CPU）
        top = tk.Toplevel(self.root)
        top.title("")
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg="#1E1E2E")

        frame = tk.Frame(top, bg="#1E1E2E", padx=8, pady=5)
        frame.pack()

        # 状态指示
        self._mini_status = tk.Label(
            frame, text="● 运行中", bg="#1E1E2E", fg="#34d399",
            font=(ui.FONT, 9, "bold"))
        self._mini_status.pack(side="left", padx=(0, 10))

        # 停止按钮
        stop_btn = tk.Label(
            frame, text="■ 停止", bg="#E5484D", fg="#FFFFFF",
            font=(ui.FONT, 8, "bold"), padx=8, pady=2, cursor="hand2")
        stop_btn.pack(side="left", padx=(0, 6))
        stop_btn.bind("<Button-1>", lambda _e: self.stop())

        # 还原主窗口
        show_btn = tk.Label(
            frame, text="▲ 窗口", bg="#3A3A4E", fg="#FFFFFF",
            font=(ui.FONT, 8, "bold"), padx=8, pady=2, cursor="hand2")
        show_btn.pack(side="left")
        show_btn.bind("<Button-1>", lambda _e: self._hide_mini_bar())

        # 定位到屏幕右下角
        top.update_idletasks()
        w, h = top.winfo_width(), top.winfo_height()
        sw = top.winfo_screenwidth()
        sh = top.winfo_screenheight()
        top.geometry(f"+{sw - w - 20}+{sh - h - 60}")

        # 拖动
        def _drag_start(e):
            top._dx = e.x_root - top.winfo_x()
            top._dy = e.y_root - top.winfo_y()

        def _drag_move(e):
            top.geometry(f"+{e.x_root - top._dx}+{e.y_root - top._dy}")

        frame.bind("<Button-1>", _drag_start)
        frame.bind("<B1-Motion>", _drag_move)
        for w2 in frame.winfo_children():
            w2.bind("<Button-1>", _drag_start, add="+")
            w2.bind("<B1-Motion>", _drag_move, add="+")

        self._mini_bar = top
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
new3 = '''    def _show_tray(self) -> None:
        """隐藏主窗口，程序挂到系统托盘（右下角图标）。

        右键 → 菜单（停止 / 显示窗口 / 退出）
        双击 → 显示主窗口
        不挡游戏画面、不会误触。
        """
        self.root.withdraw()
        if getattr(self, "_tray_icon", None):
            return
        try:
            import pystray
            from PIL import Image
        except Exception:
            self.log("[托盘] pystray 未安装，无法显示系统托盘")
            return

        # 用图标文件，没有就画一个简单的
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "assets", "icon.png")
        if os.path.exists(icon_path):
            icon_img = Image.open(icon_path).resize((64, 64))
        else:
            icon_img = Image.new("RGB", (64, 64), (10, 124, 255))

        menu = pystray.Menu(
            pystray.MenuItem("ValoTalk 运行中", None, enabled=False),
            pystray.MenuItem("显示主窗口", self._tray_show_window),
            pystray.MenuItem("停止", self._tray_stop),
            pystray.MenuItem("退出", self._tray_quit),
        )
        self._tray_icon = pystray.Icon("ValoTalk", icon_img, "ValoTalk", menu)
        threading.Thread(target=self._tray_icon.run, daemon=True).start()

    def _tray_show_window(self, _icon=None, _item=None) -> None:
        """从托盘还原主窗口。"""
        def _do():
            self.root.deiconify()
            self.root.lift()
            self._hide_tray()
        self.root.after(0, _do)

    def _tray_stop(self, _icon=None, _item=None) -> None:
        """从托盘停止运行。"""
        self.root.after(0, self.stop)

    def _tray_quit(self, _icon=None, _item=None) -> None:
        """从托盘退出程序。"""
        self.root.after(0, self.shutdown)

    def _hide_tray(self) -> None:
        """移除系统托盘图标。"""
        icon = getattr(self, "_tray_icon", None)
        self._tray_icon = None
        if icon:
            try:
                icon.stop()
            except Exception:
                pass'''
if old3 in a:
    a = a.replace(old3, new3, 1); n += 1

io.open(APP, "w", encoding="utf-8", newline="\n").write(a)
print("改了", n, "处")
