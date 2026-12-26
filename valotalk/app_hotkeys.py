"""App 的「热键绑定 / PTT 说话键 / 穿透·静音切换」子系统（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件；由 ``app.App`` 多继承混入。
"""
from __future__ import annotations

import numpy as np


class HotkeysMixin:
    # 由 App 注入的状态/控件（仅声明，便于阅读）：
    #   self._get / self._set / self.log / self._ui_state / self._ui_call
    #   self.hotkeys / self.hk_vars / self.hk_combos / self.cfg / self.state_lbl
    #   self.v_through / self.overlay / self.root
    #   self._seg_me / self._me_pcm_buf / self._me_armed / self._me_clip_only
    #   self.flags / self._muted_outgoing

    def _apply_hotkeys(self) -> None:
        """界面改了快捷键后立即重建绑定，不用重启。

        ⚠️ 检测到重复/非法时必须回滚下拉框到旧值 —— 只 log 不改 UI
        的话，下拉框还显示着重复的键，用户以为改成功了。
        """
        hk = {k: (v.get() or "").strip().lower() for k, v in self.hk_vars.items()}
        old = {k: str(self._get("hotkeys." + k, "") or "").strip().lower()
               for k in self.hk_vars}

        def _rollback(changed_key: str):
            """把改错的下拉框拉回旧值。"""
            if changed_key in self.hk_combos:
                try:
                    self.hk_combos[changed_key].set(
                        (old.get(changed_key) or "").upper())
                except Exception:
                    pass

        # 找出哪个键被改了（用于回滚）
        changed = [k for k in hk if hk.get(k) != old.get(k)]

        if not all(hk.values()):
            self.log("[快捷键] 有键位为空，已忽略本次修改")
            for k in changed:
                _rollback(k)
            return
        vals = list(hk.values())
        dup = sorted({v for v in vals if vals.count(v) > 1})
        if dup:
            for k in changed:
                _rollback(k)
            self.log(f"[快捷键] {', '.join(v.upper() for v in dup)} "
                     f"已被其他功能占用，已还原")
            return
        if "v" in vals:
            for k in changed:
                _rollback(k)
            self.log("[快捷键] V 是游戏开麦键，占用会冲突，已还原")
            return
        for k, v in hk.items():
            self._set("hotkeys." + k, v, save=False)
        self.cfg.save()
        self._bind_hotkeys()
        self._refresh_me_label()
        self.log("快捷键已更新：" + "  ".join(f"{k} → {v.upper()}" for k, v in hk.items()))
        self._ui_state(*self.ui.get_status())

    def _bind_hotkeys(self) -> None:
        self.hotkeys.reset()
        hk = self._get("hotkeys", {}) or {}
        voice = self._voice_enabled()
        if voice:
            self.hotkeys.bind("ptt", hk.get("ptt", "f2"),
                              on_press=self._ptt_down, on_release=self._ptt_up)
        self.hotkeys.bind("ptt_clip", hk.get("ptt_clip", "f7"),
                          on_press=self._ptt_clip_down,
                          on_release=self._ptt_clip_up)
        self.hotkeys.bind("through", hk.get("toggle_click_through", "f3"),
                          on_press=self._toggle_through_hotkey)
        self.hotkeys.bind("clear", hk.get("clear_overlay", "f4"),
                          on_press=lambda: self.overlay and self.overlay.clear())
        self.hotkeys.bind("review", hk.get("review_subtitles", "f6"),
                          on_press=lambda: self._ui_call(
                              self, "_review_subtitles"))
        if voice:
            self.hotkeys.bind("mute", hk.get("toggle_mute_outgoing", "f5"),
                              on_press=self._toggle_mute_outgoing)
        self.hotkeys.start()

    def _ptt_down(self) -> None:
        # 语音功能关闭后，语音 PTT 退化为「复制译文」模式
        if not self._voice_enabled():
            self._ptt_clip_down()
            return
        # 按下这一刻从干净缓冲开始
        self._me_pcm_buf = np.array([], dtype=np.float32)
        if self._seg_me is not None:
            try:
                self._seg_me.reset()
            except Exception:
                pass
        self._me_armed = True
        self._me_clip_only = False
        self._ui_state("● 正在听你说…", "#fbbf24")

    def _ptt_up(self) -> None:
        if not self._voice_enabled():
            self._ptt_clip_up()
            return
        self._me_armed = False
        # ★ 用原始缓冲（不过 VAD），避免语音被误判为噪音过滤掉
        seg = getattr(self, "_me_pcm_buf", np.array([], dtype=np.float32))
        self._me_pcm_buf = np.array([], dtype=np.float32)
        if len(seg) == 0:
            seg = self._seg_me.flush() if self._seg_me else None
        if seg is not None and len(seg) > 0:
            if self.flags["me"] and not self._muted_outgoing:
                self._submit_asr("me", seg)
        self._ui_state("● 运行中", "#34d399")

    def _ptt_clip_down(self) -> None:
        """说中文 → 复制译文到剪贴板（不发语音）。按住说，松开翻译+复制。"""
        if self._seg_me is not None:
            try:
                self._seg_me.reset()
            except Exception:
                pass
        self._me_armed = True
        self._me_clip_only = True
        self._ui_state("● 正在听你说…（复制模式）", "#60a5fa")

    def _ptt_clip_up(self) -> None:
        self._me_armed = False
        seg = getattr(self, "_me_pcm_buf", np.array([], dtype=np.float32))
        self._me_pcm_buf = np.array([], dtype=np.float32)
        if len(seg) == 0:
            seg = self._seg_me.flush() if self._seg_me else None
        if seg is not None and len(seg) > 0:
            if self.flags["me"]:
                self._submit_asr("me", seg)
        self._ui_state("● 运行中", "#34d399")

    def _toggle_through_hotkey(self) -> None:
        self.root.after(0, lambda: (
            self.ui.set_var("v_through", not self.ui.get_var("v_through")),
            self._on_through_toggle()))

    def _toggle_mute_outgoing(self) -> None:
        self._muted_outgoing = not self._muted_outgoing
        self.log("英文语音输出：" + ("已暂停" if self._muted_outgoing else "已恢复"))
