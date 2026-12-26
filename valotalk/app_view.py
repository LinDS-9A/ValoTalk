"""App 的「界面辅助 / 字幕字号位置 / 简约模式」子系统（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件，不持有独立初始化逻辑；
由 ``app.App`` 多继承混入，行为与原来内联在 App 中保持一致。
"""
from __future__ import annotations

import tkinter as tk

from . import ui_theme as ui, winapi


class ViewMixin:
    # 由 App 注入的状态/控件（这里只声明类型，便于阅读）：
    #   self.root / self.log / self._set / self._get / self.overlay
    #   self.font_lbl / self.pos_lbl / self.v_clip / self._repaint_all

    # ------------------------------------------------------------ 分区 / 卡片
    def _section(self, parent, title: str, first: bool = False):
        """开一张独立的分区悬浮卡片，返回装内容的普通 Frame。

        每个分区自己是一张 RoundCard，卡片之间留白，像参考里的 clear
        glass 那样浮在安静背景上；不再共用一个大框、靠分隔线分区。
        first 参数保留兼容旧调用，现在各卡片天然独立，无需分隔线。
        """
        card = ui.RoundCard(parent, pad=14)
        card.pack(fill="x", padx=10, pady=(6, 10))
        ui.GlassLabel(card.body, text=title, fg=ui.TEXT2,
                      font=(ui.FONT, 9, "bold"), anchor="w").pack(
            fill="x", pady=(0, 8))
        box = ui.GlassFrame(card.body)
        box.pack(fill="x")
        box._card = card          # 供需要刷新整卡高度的分区（权限告警）取用
        return box

    def _tint_all_cards(self) -> None:
        """把所有玻璃卡片里的子控件按位置重着色（内部渐变）。"""
        def walk(w):
            for c in w.winfo_children():
                if isinstance(c, ui.RoundCard):
                    try:
                        c.tint()
                    except Exception:
                        pass
                walk(c)
        try:
            walk(self.root)
        except Exception:
            pass

    # ------------------------------------------------------------ 剪贴板
    def _on_clip_toggle(self) -> None:
        """切换剪贴板模式：翻译完自动复制，按 Ctrl+V 发聊天。"""
        val = bool(self.v_clip.get())
        self._set("translate.copy_to_clipboard", val)
        self.log("剪贴板模式：" + ("开（翻译完自动复制，Ctrl+V 发聊天）"
                                 if val else "关"))

    # ------------------------------------------------------------ 字幕大小/位置
    def _adj_font(self, delta: int) -> None:
        cur = self.overlay.font_size()
        new = self.overlay.set_font_size(cur + delta)
        try:
            self.font_lbl.configure(text=str(new))
        except Exception:
            pass
        if new == cur:
            self.log(f"[字幕] 字号已是{'最小' if delta < 0 else '最大'} {new}")
            return
        self.overlay.preview()
        self.log(f"[字幕] 字号 {cur} → {new}")

    def _nudge(self, direction: str) -> None:
        step = 20
        fn = {"up": self.overlay.nudge_up, "down": self.overlay.nudge_down,
              "left": self.overlay.nudge_left, "right": self.overlay.nudge_right}
        fn.get(direction, self.overlay.nudge_down)(step)
        self._refresh_pos_label()
        self.overlay.preview()

    def _reset_subtitle_pos(self) -> None:
        self.overlay.reset_position()
        self._refresh_pos_label()
        self.log("[字幕] 已贴回屏幕下方居中")

    def _refresh_pos_label(self) -> None:
        try:
            self.pos_lbl.configure(text=f"{self.overlay.x},{self.overlay.y}")
        except Exception:
            pass

    # ------------------------------------------------------------ 简约模式
    def _maybe_lite_on_game(self) -> None:
        """游戏在前台时自动切「简约」渲染，切回来恢复「毛玻璃」。

        只在真正变化时切（避免每帧都调 set_mode + 重绘）。
        """
        try:
            # 用 ValoTalk 自己是否在前台来判断：不在前台 = 游戏在前台
            hwnd_app = winapi.top_level_hwnd(self.root)
            game_active = not winapi.is_foreground(hwnd_app)
        except Exception:
            return
        want = "lite" if game_active else "glass"
        if ui.is_lite() == (want == "lite"):
            return                              # 已经是目标状态
        if not self._get("ui.auto_lite_on_game", True):
            return                              # 用户关了自动切换
        ui.set_mode(want)
        try:
            self._repaint_all()
        except Exception:
            pass
        self.log(f"[性能] 游戏{'在' if game_active else '不在'}前台 → "
                 f"切到{'简约' if want == 'lite' else '毛玻璃'}渲染")
