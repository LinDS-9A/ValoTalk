"""App 的「线程安全 UI 总线 / 状态 / 日志」子系统（混入类）。

后台线程只把可调用对象丢进 ``self._uiq``，由主线程 ``_pump_ui`` 统一消费，
避免跨线程直接碰 Tk 控件。方法只通过 ``self`` 访问 App 状态，行为与内联一致。
"""
from __future__ import annotations

import queue
import time

from . import callouts


class UiBusMixin:
    # 由 App 注入的状态/控件（这里只声明类型，便于阅读）：
    #   self.root / self.overlay / self.state_lbl / self.meter_lbl
    #   self.txt / self.log_lines / self._uiq / self._sources

    def _overlay(self, tag: str, text: str, original: str = "") -> None:
        # 英文队友一口气报三条（"Two B main, spike spotted, rotate B"）时，
        # 译文挤成一行很难扫。拆成多行，一行一个意思。
        # 只对英文源拆 —— 中文队友的话本来就是一个整句，拆了反而碎。
        if tag == "队友" and original and callouts.looks_english(original):
            text = callouts.split_calls(text)
        self._ui_call(self.overlay, "add", tag, text, original)

    def _ui_state(self, text: str, color: str) -> None:
        def apply():
            self.ui.set_status(text, color)
        self._uiq.put(apply)

    def _ui_call(self, obj, method: str, *args) -> None:
        def apply():
            try:
                getattr(obj, method)(*args)
            except Exception:
                pass
        self._uiq.put(apply)

    def _pump_ui(self) -> None:
        for _ in range(40):
            try:
                fn = self._uiq.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass
        # 采集电平：一眼看出有没有真的在收声音。
        # 200ms 刷一次即可 —— 40ms 一次等于每秒重排 25 次界面，白占资源
        now = time.time()
        if now - getattr(self, "_last_meter", 0.0) > 0.2:
            self._last_meter = now
            try:
                game = self._sources.get("game")
                mic = self._sources.get("mic")
                bar = ""
                for name, src in (("游戏", game), ("麦", mic)):
                    if src is None:
                        bar += f"{name} —  "
                    else:
                        p = src.peak
                        n = 0 if p < 0.005 else (1 if p < 0.02 else 2 if p < 0.06
                                                 else 3 if p < 0.15 else 4)
                        bar += f"{name} {'▁▃▅▇█'[n]}  "
                self.ui.set_meter(bar)
            except Exception:
                pass
        self.root.after(40, self._pump_ui)

    def log(self, msg: str) -> None:
        line = time.strftime("%H:%M:%S ") + str(msg)
        self.log_lines.append(line)
        if len(self.log_lines) > 800:
            self.log_lines = self.log_lines[-500:]

        def apply():
            try:
                self.ui.append_log(line)
            except Exception:
                pass

        self._uiq.put(apply)
        try:
            print(line, flush=True)
        except Exception:
            pass
