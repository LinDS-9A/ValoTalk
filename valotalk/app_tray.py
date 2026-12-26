"""App 的「系统托盘」子系统（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件，不持有独立初始化逻辑；
由 ``app.App`` 多继承混入，行为与原来内联在 App 中保持一致。
"""
from __future__ import annotations

import os
import threading


class TrayMixin:
    # 由 App 注入的状态/控件（这里只声明类型，便于阅读）：
    #   self.root / self.log / self.stop / self.shutdown
    #   self._tray_icon

    # ------------------------------------------------------------ 系统托盘
    def _show_tray(self) -> None:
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
                pass
