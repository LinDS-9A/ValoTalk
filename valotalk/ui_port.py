"""界面抽象端口（UiPort）。

后端业务逻辑（识别 / 翻译 / OCR / TTS / 采集 / 遥控 / 热键 / 托盘 / 更新）
只面向本端口读写界面状态，不再直接持有某一套具体控件引用。

- ``TkUiPort``：现有 Tkinter 界面实现，把调用转发到 App 上已有的控件，
  行为与迁移前完全一致。
- ``WebUiPort``：本地 Web 界面实现，用内存字典保存状态，供 PyWebView 桥接读取；
  本期先占位，随界面逐步接通。

新增界面渠道时，实现本接口并在 App 里换绑即可，后端动作方法不用改。
"""
from __future__ import annotations

from typing import Any, Optional


class UiPort:
    """界面端口接口。所有方法默认空实现，子类按需覆盖。"""

    # ---- 顶栏状态 / 电平 / 日志 ----
    def set_status(self, text: str, color: str) -> None:
        raise NotImplementedError

    def get_status(self) -> tuple[str, str]:
        raise NotImplementedError

    def set_meter(self, text: str) -> None:
        raise NotImplementedError

    def append_log(self, line: str) -> None:
        raise NotImplementedError

    # ---- 下拉选择（设备 / 服务器 / 音色 / 风格 / OCR 档位）----
    def set_options(self, select: str, options: list[str]) -> None:
        raise NotImplementedError

    def get_select(self, select: str) -> str:
        raise NotImplementedError

    def set_select(self, select: str, value: str) -> None:
        raise NotImplementedError

    # ---- 开关 / 取值变量 ----
    def get_var(self, name: str) -> Any:
        raise NotImplementedError

    def set_var(self, name: str, value: Any) -> None:
        raise NotImplementedError

    # ---- 卡片 / 提示文字 ----
    def set_label(self, name: str, text: str) -> None:
        raise NotImplementedError

    def set_dev_hint(self, text: str, color: str) -> None:
        raise NotImplementedError

    def set_asr_mode(self, text: str, color: str) -> None:
        raise NotImplementedError

    # ---- 按钮 ----
    def set_start_enabled(self, on: bool) -> None:
        raise NotImplementedError

    def set_update_busy(self, on: bool) -> None:
        raise NotImplementedError

    # ---- 覆盖层 ----
    def set_click_through(self, on: bool) -> None:
        raise NotImplementedError

    # ---- 桥接读取快照 ----
    def snapshot(self) -> dict:
        return {}


class TkUiPort(UiPort):
    """转发到 App 上现有 Tk 控件；控件懒解析，端口可在控件创建前构造。"""

    # 下拉控件名 → App 属性名
    _SELECT = {
        "game": "cb_game",
        "mic": "cb_mic",
        "tts": "cb_tts",
        "server": "cb_server",
        "voice": "cb_voice",
        "style": "cb_style",
        "ocr_speed": "cb_ocr_speed",
    }

    def __init__(self, app) -> None:
        self.app = app

    def _w(self, name: str) -> Optional[Any]:
        return getattr(self.app, name, None)

    # ---- 顶栏状态 / 电平 / 日志 ----
    def set_status(self, text: str, color: str) -> None:
        w = self._w("state_lbl")
        if w is not None:
            w.configure(text=text, foreground=color)

    def get_status(self) -> tuple[str, str]:
        w = self._w("state_lbl")
        if w is None:
            return ("", "#1D1D1F")
        return (w.cget("text"), w.cget("foreground"))

    def set_meter(self, text: str) -> None:
        w = self._w("meter_lbl")
        if w is not None:
            w.configure(text=text)

    def append_log(self, line: str) -> None:
        w = self._w("txt")
        if w is not None:
            w.append(line)

    # ---- 下拉选择 ----
    def set_options(self, select: str, options: list[str]) -> None:
        w = self._w(self._SELECT.get(select, ""))
        if w is not None:
            w["values"] = options

    def get_select(self, select: str) -> str:
        w = self._w(self._SELECT.get(select, ""))
        return w.get() if w is not None else ""

    def set_select(self, select: str, value: str) -> None:
        w = self._w(self._SELECT.get(select, ""))
        if w is not None and value:
            w.set(value)

    # ---- 开关 / 取值变量 ----
    def get_var(self, name: str) -> Any:
        w = self._w(name)
        return w.get() if w is not None else None

    def set_var(self, name: str, value: Any) -> None:
        w = self._w(name)
        if w is not None:
            w.set(value)

    # ---- 卡片 / 提示文字 ----
    def set_label(self, name: str, text: str) -> None:
        w = self._w(name)
        if w is not None:
            w.set_text(text)

    def set_dev_hint(self, text: str, color: str) -> None:
        w = self._w("_dev_hint")
        if w is not None:
            w.configure(text=text, fg=color)

    def set_asr_mode(self, text: str, color: str) -> None:
        w = self._w("asr_mode_lbl")
        if w is not None:
            w.configure(text=text, fg=color)

    # ---- 按钮 ----
    def set_start_enabled(self, on: bool) -> None:
        w = self._w("btn_start")
        if w is not None:
            w.set_enabled(on)

    def set_update_busy(self, on: bool) -> None:
        w = self._w("btn_update")
        if w is not None:
            w.set_enabled(not on)
            w.set_text("检查中…" if on else "检查更新")

    # ---- 覆盖层 ----
    def set_click_through(self, on: bool) -> None:
        w = self._w("overlay")
        if w is not None:
            w.set_click_through(on)

    # ---- 桥接快照 ----
    def snapshot(self) -> dict:
        sel = {k: self.get_select(k) for k in self._SELECT}
        return {
            "status": "",
            "meter": "",
            "log_tail": [],
            "selects": sel,
        }


class WebUiPort(UiPort):
    """内存字典实现，供本地 Web 桥接读取；本期先占位。"""

    def __init__(self) -> None:
        self._status = "● 未启动"
        self._status_color = "#E5484D"
        self._meter = ""
        self._log: list[str] = []
        self._selects: dict[str, str] = {}
        self._options: dict[str, list[str]] = {}
        self._vars: dict[str, Any] = {}
        self._dev_hint = ""
        self._asr_mode = ""

    def set_status(self, text: str, color: str) -> None:
        self._status, self._status_color = text, color

    def get_status(self) -> tuple[str, str]:
        return (self._status, self._status_color)

    def set_meter(self, text: str) -> None:
        self._meter = text

    def append_log(self, line: str) -> None:
        self._log.append(line)
        if len(self._log) > 800:
            self._log = self._log[-500:]

    def set_options(self, select: str, options: list[str]) -> None:
        self._options[select] = list(options)
        if self._selects.get(select) not in options and options:
            self._selects[select] = options[0]

    def get_select(self, select: str) -> str:
        return self._selects.get(select, "")

    def set_select(self, select: str, value: str) -> None:
        self._selects[select] = value

    def get_var(self, name: str) -> Any:
        return self._vars.get(name)

    def set_var(self, name: str, value: Any) -> None:
        self._vars[name] = value

    def set_label(self, name: str, text: str) -> None:
        self._vars[name] = text

    def set_dev_hint(self, text: str, color: str) -> None:
        self._dev_hint = text

    def set_asr_mode(self, text: str, color: str) -> None:
        self._asr_mode = text

    def set_start_enabled(self, on: bool) -> None:
        self._vars["start_enabled"] = on

    def set_update_busy(self, on: bool) -> None:
        self._vars["update_busy"] = on

    def set_click_through(self, on: bool) -> None:
        self._vars["click_through"] = on

    def snapshot(self) -> dict:
        return {
            "status": self._status,
            "status_color": self._status_color,
            "meter": self._meter,
            "log_tail": self._log[-100:],
            "selects": dict(self._selects),
            "options": dict(self._options),
            "vars": dict(self._vars),
        }
