"""ValoTalk 本地 Web 界面壳（PyWebView）。

后端 `App` 以 ``mode="web"`` 构造，界面读写走 `WebUiPort`；本桥接只做
JS ↔ Python 的基本类型转发。旧 Tkinter 入口 ``python -m valotalk`` 不受影响。

注意：桥接对象上持有后端 App / webview Window 引用时，必须用下划线前缀
（`_app` / `_window`）。PyWebView 会递归遍历 API 对象的非下划线属性来枚举
可暴露方法；下划线属性会被跳过，避免把整个 App 对象图乃至 WinForms 控件
/WebView2 控制器挖出来，在非 UI 线程上触发 COM 线程亲和性异常。
"""
from __future__ import annotations

import os
import sys
import threading
import time

import webview

from . import capture
from . import ui_theme as ui_theme
from . import PRERELEASE, __version__
from . import winapi
from .ocr import ChatOCR
from .voice_catalog import (
    LABEL_BY_SERVER, LABEL_BY_VOICE, SERVER_CHOICES,
    STYLE_PRESETS, VOICE_CATALOG_BY_LANG, preset_for,
)
from .app import App

# 识别模型可选档位（与 Tk 顶栏下拉一致）
MODEL_CHOICES = ["tiny", "base", "small", "medium"]

# 热键规格：key → 标签、是否语音相关（语音关闭后隐藏）
_HOTKEY_SPECS = [
    ("ptt", "说中文（发语音）", True),
    ("ptt_clip", "说中文（复制）", False),
    ("toggle_click_through", "穿透", False),
    ("clear_overlay", "清屏", False),
    ("toggle_mute_outgoing", "静音", True),
    ("review_subtitles", "回看", False),
]
_HOTKEY_DEFAULTS = {
    "ptt": "f2", "ptt_clip": "f7", "toggle_click_through": "f3",
    "clear_overlay": "f4", "toggle_mute_outgoing": "f5", "review_subtitles": "f6",
}

# 设备下拉 kind → 配置键
_DEVICE_KEY = {
    "game": "audio.game_output_device",
    "mic": "audio.mic_device",
    "tts": "audio.tts_output_device",
}


class Bridge:
    """JS ↔ Python 桥接。方法只收发 dict/list/str/bool/int 等基本类型。"""

    def __init__(self, app: App) -> None:
        self._app = app
        self._window: webview.Window | None = None
        self._tray_icon = None
        # 更新流程状态机：idle/checking/new/downloading/applying/done/failed/latest/fail
        self._upd = {"state": "idle", "pct": 0, "label": "", "error": "",
                     "info": None, "info_obj": None}
        # 按键检测探针：stop 事件 + 钩子 + 轮询线程
        self._probe = {"stop": threading.Event(), "hook": None, "thread": None}

    # ---- 状态读取（前端轮询）----
    def get_state(self) -> dict:
        snap = self._app.ui.snapshot()
        return {
            "running": bool(self._app._running),
            "status": snap.get("status", ""),
            "status_color": snap.get("status_color", "#1D1D1F"),
            "meter": snap.get("meter", ""),
            "log_tail": snap.get("log_tail", []),
        }

    # ---- 启停 ----
    def start(self) -> dict:
        self._app.start()
        if self._app.mode == "web":
            # 常驻托盘：确保图标存在即可，不隐藏 Web 主窗
            self._ensure_tray()
        return {"ok": True, "running": bool(self._app._running)}

    def stop(self) -> dict:
        self._app.stop()
        # 常驻托盘：停止采集不移除托盘图标
        return {"ok": True, "running": bool(self._app._running)}

    # ---- 系统托盘（pystray 独立线程，常驻）----
    def _ensure_tray(self):
        if self._tray_icon is not None:
            return self._tray_icon
        try:
            import pystray
            from PIL import Image
        except Exception as e:
            self._app.log(f"[托盘] pystray 未安装，托盘图标不可用：{e}")
            return None
        try:
            icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "assets", "icon.png")
            if os.path.exists(icon_path):
                img = Image.open(icon_path).resize((64, 64))
            else:
                img = Image.new("RGB", (64, 64), (10, 124, 255))
            menu = pystray.Menu(
                pystray.MenuItem("ValoTalk", None, enabled=False),
                pystray.MenuItem("显示主窗口", self._tray_show),
                pystray.MenuItem("停止", self._tray_stop),
                pystray.MenuItem("退出", self._tray_quit),
            )
            self._tray_icon = pystray.Icon("ValoTalk", img, "ValoTalk", menu)
            threading.Thread(target=self._tray_icon.run, daemon=True).start()
        except Exception as e:
            self._app.log(f"[托盘] 创建图标失败：{e}")
            self._tray_icon = None
        return self._tray_icon

    def hide_to_tray(self) -> dict:
        """隐藏主窗、保留常驻托盘图标。"""
        self._ensure_tray()
        if self._window is not None:
            try:
                self._window.hide()
            except Exception:
                pass
        return {"ok": True}

    def _hide_tray(self) -> None:
        icon = self._tray_icon
        self._tray_icon = None
        if icon:
            try:
                icon.stop()
            except Exception:
                pass

    def _tray_show(self, _icon=None, _item=None) -> None:
        def _do() -> None:
            if self._window is not None:
                try:
                    self._window.restore()
                    self._window.show()
                except Exception:
                    pass
            # 常驻：还原主窗后不移除托盘图标
        self._app.root.after(0, _do)

    def _tray_stop(self, _icon=None, _item=None) -> None:
        self._app.root.after(0, self.stop)

    def _tray_quit(self, _icon=None, _item=None) -> None:
        def _do() -> None:
            self._hide_tray()
            self._app.shutdown()
        self._app.root.after(0, _do)

    # ---- 主窗口关闭（顶栏 X）----
    def close_app(self) -> dict:
        mode = str(self._app._get("ui.close_action", "quit") or "quit")
        if mode == "hide":
            # 隐藏到托盘，保留常驻图标；真正退出走托盘「退出」
            self.hide_to_tray()
            self._app.log("已隐藏到托盘，可从托盘右键「退出」关闭程序。")
            return {"ok": True, "hidden": True}
        self._hide_tray()
        try:
            self._app.shutdown()
        except Exception:
            pass
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass
        return {"ok": True, "hidden": False}

    # ---- 主页配置（设备 / 服务器 / 音色 / 风格 / 模型 / 开关）----
    def get_settings(self) -> dict:
        app = self._app
        voice_on = app._voice_enabled()
        lang = str(app._get("asr.lang_teammates", "en") or "en")
        group_key = "ja" if lang.startswith("ja") else "en"

        real_out = [d["name"] for d in capture.list_real_outputs()]
        virt_out = [d["name"] for d in capture.list_virtual_outputs()]
        real_in = [d["name"] for d in capture.list_real_inputs()]

        voice_group = VOICE_CATALOG_BY_LANG.get(group_key, [])
        voice_labels = [lab for _s, lab in voice_group]
        voice_val = LABEL_BY_VOICE.get(str(app._get("tts.voice", "")), "")
        if voice_val and voice_val not in voice_labels:
            voice_labels = [voice_val] + voice_labels
        if not voice_val and voice_labels:
            voice_val = voice_labels[0]

        flags = {
            "team": bool(app.flags.get("team", True)),
            "me": bool(app.flags.get("me", True)),
            "chat": bool(app.flags.get("chat", True)),
            "orig": bool(app._get("overlay.show_original", True)),
            "through": bool(app._get("overlay.click_through", True)),
            "cpu": str(app._get("asr.device", "auto")) == "cpu",
            "clip": bool(app._get("translate.copy_to_clipboard", True)),
        }

        # OCR 线程档位
        threads = int(app._get("ocr.onnx_threads", ChatOCR.DEFAULT_THREADS)
                      or ChatOCR.DEFAULT_THREADS)
        ocr_labels = [ChatOCR.SPEED_CHOICES[k]
                      for k in sorted(ChatOCR.SPEED_CHOICES)]
        ocr_val = ChatOCR.SPEED_CHOICES.get(
            threads, ChatOCR.SPEED_CHOICES[ChatOCR.DEFAULT_THREADS])

        style_val = preset_for(
            str(app._get("tts.voice", "") or ""),
            str(app._get("tts.pitch", "+0Hz") or "+0Hz"),
            str(app._get("tts.rate", "+0%") or "+0%"),
        ) or "原声（不调）"

        app.ui.set_select("voice", voice_val)
        app.ui.set_select("server", LABEL_BY_SERVER.get(lang, list(SERVER_CHOICES)[0]))
        app.ui.set_select("style", style_val)
        app.ui.set_select("ocr_speed", ocr_val)

        return {
            "voice_enabled": voice_on,
            "model_options": MODEL_CHOICES,
            "model": str(app._get("asr.model", "small") or "small"),
            "devices": {
                "game": {"options": real_out,
                          "value": app._get("audio.game_output_device", "") or ""},
                "mic": {"options": real_in,
                         "value": app._get("audio.mic_device", "") or ""},
                "tts": {"options": virt_out,
                         "value": app._get("audio.tts_output_device", "") or ""},
            },
            "server": {
                "options": list(SERVER_CHOICES.keys()),
                "value": LABEL_BY_SERVER.get(lang, list(SERVER_CHOICES)[0]),
            },
            "voice": {"options": voice_labels, "value": voice_val},
            "style": {"options": list(STYLE_PRESETS.keys()), "value": style_val},
            "ocr_speed": {"options": ocr_labels, "value": ocr_val},
            "flags": flags,
            "remote": self._remote_state(),
            "region": self._region_state(),
        }

    def set_device(self, kind: str, name: str) -> dict:
        app = self._app
        key = _DEVICE_KEY.get(kind)
        if key and name:
            app._set(key, name)
            app.ui.set_select(kind, name)
        return {"ok": True}

    def set_server(self, label: str) -> dict:
        app = self._app
        app.ui.set_select("server", label)
        self._safe(app._on_server_change, "切换服务器")
        return {"ok": True}

    def set_voice_label(self, label: str) -> dict:
        app = self._app
        app.ui.set_select("voice", label)
        self._safe(app._on_voice_change, "切换音色")
        return {"ok": True}

    def set_style(self, name: str) -> dict:
        app = self._app
        app.ui.set_select("style", name)
        self._safe(app._on_style_change, "切换风格")
        return {"ok": True}

    def set_model(self, size: str) -> dict:
        app = self._app
        app.ui.set_var("model_var", size)
        self._safe(app._on_model_change, "切换模型")
        return {"ok": True}

    def set_flag(self, name: str, value: bool) -> dict:
        app = self._app
        value = bool(value)
        try:
            if name in ("team", "me", "chat"):
                app._set_flag(name, value)
            elif name == "orig":
                app._set("overlay.show_original", value)
            elif name == "clip":
                app._set("translate.copy_to_clipboard", value)
            elif name == "through":
                app.ui.set_var("v_through", value)
                app._on_through_toggle()
            elif name == "cpu":
                app.ui.set_var("v_cpu", value)
                app._on_cpu_toggle()
        except Exception as e:
            app.log(f"[web] 开关 {name} 失败: {e}")
        return {"ok": True}

    def refresh_devices(self) -> dict:
        self._safe(lambda: self._app._refresh_devices(initial=False), "刷新设备")
        return {"ok": True}

    # ---- 手机遥控 ----
    def _remote_state(self) -> dict:
        rc = self._app.remote
        return {"enabled": bool(self._app._get("remote.enabled", False)),
                "url": rc.url, "ip": rc.ip, "port": rc.port}

    def set_remote(self, on: bool) -> dict:
        app = self._app
        if on:
            def work() -> None:
                try:
                    app.remote.token = app._ensure_remote_token()
                    url = app.remote.start()
                    if url:
                        app._set("remote.enabled", True)
                        app.log(f"[手机] 遥控已开启：{app.remote.ip}:{app.remote.port}")
                    else:
                        app._set("remote.enabled", False)
                        app.log(f"[手机] 遥控启动失败：{app.remote.error}")
                except Exception as e:
                    app.log(f"[手机] 开启异常：{e}")
            threading.Thread(target=work, daemon=True).start()
        else:
            try:
                app.remote.stop()
            except Exception as e:
                app.log(f"[手机] 关闭异常：{e}")
            app._set("remote.enabled", False)
            app.log("[手机] 遥控已关闭（端口已释放）")
        return {"ok": True}

    def get_remote_qr(self) -> dict:
        app = self._app
        url = app.remote.url
        if not url:
            return {"ok": False, "error": "遥控还没开启"}
        try:
            import base64
            import io
            import qrcode
            qr = qrcode.QRCode(box_size=8, border=1,
                               error_correction=qrcode.constants.ERROR_CORRECT_M)
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="#000000",
                                back_color="#FFFFFF").convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            b64 = base64.b64encode(buf.getvalue()).decode()
            return {"ok": True,
                    "data_url": f"data:image/png;base64,{b64}", "url": url}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---- 设备动作 / OCR 档位 ----
    def detect_devices(self) -> dict:
        self._safe(self._app._device_selfcheck, "设备检测")
        return {"ok": True}

    def preview_voice(self) -> dict:
        self._safe(self._app._preview_voice, "试听音色")
        return {"ok": True}

    def set_ocr_speed(self, label: str) -> dict:
        app = self._app
        app.ui.set_select("ocr_speed", label)
        self._safe(app._on_ocr_speed_change, "切换 OCR 档位")
        return {"ok": True}

    # ---- 模型配置库 ----
    def get_profiles(self) -> dict:
        app = self._app
        items = [{"name": p["name"], "base_url": p["base_url"],
                  "has_key": bool(p["api_key"])} for p in app.profiles.all()]
        asr = dict(app.profiles.asr_pick())
        llm = dict(app.profiles.llm_pick())
        return {"profiles": items, "names": app.profiles.names(),
                "asr": {"profile": asr.get("profile", ""),
                        "model": asr.get("model", ""),
                        "enabled": bool(asr.get("enabled", True))},
                "llm": {"profile": llm.get("profile", ""),
                        "model": llm.get("model", ""),
                        "enabled": bool(llm.get("enabled", True))}}

    def add_profile(self, name: str, base_url: str, api_key: str) -> dict:
        app = self._app
        url = (base_url or "").strip()
        key = (api_key or "").strip()
        if not url:
            app.log("[模型] 地址不能为空（例 https://api.deepseek.com/v1）")
            return {"ok": False, "error": "地址不能为空"}
        if not key:
            app.log("[模型] 密钥不能为空")
            return {"ok": False, "error": "密钥不能为空"}
        if not url.startswith("http"):
            url = "https://" + url
        final = app.profiles.add((name or "").strip(), url, key)
        if len(app.profiles.names()) == 1:
            app._set("models.asr", {"profile": final,
                "model": app._default_model_for(url, "asr"), "enabled": True})
            app._set("models.llm", {"profile": final,
                "model": app._default_model_for(url, "llm"), "enabled": True})
            app.profiles.apply_all(save=False)
            app.asr_cloud.close()
        app.log(f"[模型] 已添加「{final}」：{url}")
        return {"ok": True, "name": final}

    def del_profile(self, name: str) -> dict:
        app = self._app
        if app.profiles.remove(name):
            app.profiles.apply_all(save=False)
            app.asr_cloud.close()
            self._safe(app._refresh_asr_mode_label, "刷新识别线路")
            app.log(f"[模型] 已删除「{name}」")
        return {"ok": True}

    def set_pick(self, kind: str, profile: str, model: str, enabled: bool) -> dict:
        app = self._app
        if kind not in ("asr", "llm"):
            return {"ok": False, "error": "kind 非法"}
        pick = dict(app.profiles.asr_pick() if kind == "asr"
                    else app.profiles.llm_pick())
        if profile:
            pick["profile"] = profile
        if model is not None:
            pick["model"] = model
        if enabled is not None:
            pick["enabled"] = bool(enabled)
        app._set(f"models.{kind}", pick)
        self._safe(lambda: app._apply_pick(kind), f"应用 {kind} 选择")
        return {"ok": True}

    # ---- 热键配置 ----
    def get_hotkeys(self) -> dict:
        app = self._app
        hk = app._get("hotkeys", {}) or {}
        items = [{
            "key": key, "label": label, "voice": voice,
            "value": str(hk.get(key, _HOTKEY_DEFAULTS[key]) or "").upper(),
        } for key, label, voice in _HOTKEY_SPECS]
        return {"choices": list(winapi.HOTKEY_CHOICES), "items": items}

    def set_hotkey(self, key: str, value: str) -> dict:
        app = self._app
        if key not in _HOTKEY_DEFAULTS:
            return {"ok": False, "error": "非法键位"}
        val = (value or "").strip().lower()
        if not val:
            return {"ok": False, "error": "键位为空"}
        current = {k: str(app._get("hotkeys." + k, "") or "").strip().lower()
                   for k in _HOTKEY_DEFAULTS}
        current[key] = val
        vals = list(current.values())
        dup = sorted({v for v in vals if vals.count(v) > 1})
        if dup:
            return {"ok": False, "error": f"{dup[0].upper()} 已被其他功能占用"}
        if val == "v":
            return {"ok": False, "error": "V 是游戏开麦键，不能占用"}
        app._set("hotkeys." + key, val, save=False)
        app.cfg.save()
        self._safe(app._bind_hotkeys, "重绑热键")
        app.log(f"[快捷键] {key} → {val.upper()}")
        return {"ok": True, "value": val.upper()}

    # ---- 按键检测探针 ----
    def start_key_probe(self) -> dict:
        p = self._probe
        if p["thread"] is not None and p["thread"].is_alive():
            return {"ok": True, "running": True}
        p["stop"] = threading.Event()
        hook = winapi.MouseHook()
        hook.bind(0x05)
        hook.bind(0x06)
        hook_ok = hook.start()
        p["hook"] = hook
        t = threading.Thread(target=self._probe_loop, name="key-probe", daemon=True)
        p["thread"] = t
        t.start()
        return {"ok": True, "running": True, "hook": bool(hook_ok)}

    def stop_key_probe(self) -> dict:
        self._probe["stop"].set()
        return {"ok": True}

    def _probe_loop(self) -> None:
        p = self._probe
        hook = p["hook"]
        names = {v: k.upper() for k, v in winapi.VK.items()}
        deadline = time.time() + 30
        last_vk = 0
        try:
            while not p["stop"].is_set():
                if time.time() > deadline:
                    self._push_probe({"kind": "timeout"})
                    break
                if hook is not None:
                    for vk, down in hook.drain():
                        if down:
                            name = "MOUSE4" if vk == 0x05 else "MOUSE5"
                            self._push_probe({"kind": "mouse", "vk": vk, "name": name,
                                              "hint": "鼠标侧键，推荐用在 FPS 里"})
                for vk in range(0x01, 0xFF):
                    if winapi.user32.GetAsyncKeyState(vk) & 0x8000:
                        if vk != last_vk:
                            last_vk = vk
                            self._push_probe({"kind": "key", "vk": vk, "name": names.get(vk, "?"),
                                              "hint": self._probe_hint(vk)})
                        break
                    if last_vk == vk:
                        last_vk = 0
                p["stop"].wait(0.025)
        finally:
            if hook is not None:
                hook.stop()
            self._push_probe({"kind": "done"})

    @staticmethod
    def _probe_hint(vk: int) -> str:
        if vk == 0x71:
            return "这就是 F2，程序能识别 ✓"
        if vk == 0x32:
            return "这是数字 2！键盘没发出 F2 —— 游戏会切枪，程序也认不到"
        if 0x70 <= vk <= 0x7B:
            return "F 区键，可以选"
        if vk in (0x05, 0x06):
            return "鼠标侧键，推荐用在 FPS 里"
        return ""

    def _push_probe(self, payload: dict) -> None:
        win = self._window
        if win is None:
            return
        try:
            import json
            win.evaluate_js(
                f"window.onProbe && window.onProbe({json.dumps(payload, ensure_ascii=False)})")
        except Exception as e:
            self._app.log(f"[web] 按键探测回推失败: {e}")

    # ---- 字幕字号 / 位置 ----
    def _overlay_alive(self) -> bool:
        ov = self._app.overlay
        if ov is None:
            return False
        return bool(getattr(ov, "is_alive", lambda: True)())

    def get_subtitle(self) -> dict:
        app = self._app
        return {
            "font_size": int(app._get("overlay.font_size", 19) or 19),
            "x": int(app._get("overlay.x", -1) or -1),
            "y": int(app._get("overlay.y", -1) or -1),
            "min": 12, "max": 48,
            "live": self._overlay_alive(),
        }

    def adj_font(self, delta: int) -> dict:
        app = self._app
        if self._overlay_alive():
            app._adj_font(int(delta))
            return {"ok": True, "font_size": app.overlay.font_size()}
        cur = int(app._get("overlay.font_size", 19) or 19)
        new = max(12, min(48, cur + int(delta)))
        app._set("overlay.font_size", new)
        app.log(f"[字幕] 字号 {cur} → {new}")
        return {"ok": True, "font_size": new}

    def nudge(self, direction: str) -> dict:
        app = self._app
        if self._overlay_alive():
            app._nudge(direction)
            return {"ok": True, "x": app.overlay.x, "y": app.overlay.y}
        app.log(f"[字幕] 位置微调 {direction}（原生置顶窗接入后生效）")
        return {"ok": True}

    def reset_subtitle_pos(self) -> dict:
        app = self._app
        if self._overlay_alive():
            app._reset_subtitle_pos()
            return {"ok": True, "x": app.overlay.x, "y": app.overlay.y}
        app._set("overlay.x", -1, save=False)
        app._set("overlay.y", -1)
        app.log("[字幕] 已贴回屏幕下方居中（原生置顶窗接入后生效）")
        return {"ok": True}

    # ---- 聊天区域框选 ----
    def _region_state(self) -> dict:
        app = self._app
        r = app._get("ocr.region", [0, 0, 0, 0]) or [0, 0, 0, 0]
        ok = len(r) == 4 and r[2] > r[0] and r[3] > r[1]
        text = (f"{r[0]},{r[1]} → {r[2]},{r[3]}（{r[2]-r[0]}×{r[3]-r[1]}）"
                if ok else "未设置")
        return {"region": r, "set": ok, "text": text}

    def pick_region(self) -> dict:
        app = self._app
        host = getattr(app, "overlay", None)
        if host is None or not hasattr(host, "pick_region"):
            return {"ok": False, "error": "字幕线程未就绪"}

        def done(region) -> None:
            if region is not None:
                app._set("ocr.region", region)
                try:
                    app.differ.reset()
                except Exception:
                    pass
                app.log(f"聊天区域已设置：({region[0]},{region[1]}) - "
                        f"({region[2]},{region[3]})")
            else:
                app.log("已取消框选")
            self._push_region(self._region_state())

        host.pick_region(on_done=done)
        return {"ok": True}

    def _push_region(self, state: dict) -> None:
        """选区结果主动推到 Web 页面（evaluate_js 内部编组到 UI 线程）。"""
        win = self._window
        if win is None:
            return
        try:
            import json
            payload = json.dumps(state, ensure_ascii=False)
            win.evaluate_js(
                f"window.onRegionPicked && window.onRegionPicked({payload})")
        except Exception as e:
            self._app.log(f"[web] 选区回推失败: {e}")

    def get_region(self) -> dict:
        return self._region_state()

    # ---- 公告条（常驻顶栏下方，轻量轮询，只取公告文本）----
    def get_announce(self) -> dict:
        return {"announce": self._app._load_announce()}

    # ---- 关于页 ----
    def get_about(self) -> dict:
        app = self._app
        here = os.path.dirname(os.path.abspath(__file__))

        def _data_url(name: str) -> str:
            path = os.path.join(here, "assets", name)
            if not os.path.exists(path):
                return ""
            try:
                import base64
                with open(path, "rb") as f:
                    return "data:image/png;base64," + base64.b64encode(f.read()).decode()
            except Exception:
                return ""

        sponsor_url = _data_url("sponsor.png")
        qq_qr_url = _data_url("qq_group.png")
        channel = str(app._get("update.channel", "stable") or "stable").lower()
        return {
            "version": __version__,
            "prerelease": bool(PRERELEASE),
            "render_mode": "lite" if ui_theme.is_lite() else "glass",
            "channel": ("lite" if channel.startswith("lite")
                        else "beta" if channel.startswith("beta")
                        else "stable"),
            "voice_enabled": app._voice_enabled(),
            "cloud_fallback": bool(app._get("asr.cloud_fallback", False)),
            "close_action": str(app._get("ui.close_action", "quit") or "quit"),
            "announce": app._load_announce(),
            "thanks": app._read_local_thanks(),
            "sponsor_exists": bool(sponsor_url),
            "sponsor_url": sponsor_url,
            "qq_qr_exists": bool(qq_qr_url),
            "qq_qr_url": qq_qr_url,
        }

    def set_render_mode(self, label: str) -> dict:
        app = self._app
        mode = "lite" if "简约" in label else "glass"
        app._set("ui.render_mode", mode)
        ui_theme.set_mode(mode)
        app.log(f"[界面] 已切到{'简约' if mode == 'lite' else '毛玻璃'}外观")
        return {"ok": True}

    def set_channel(self, label: str) -> dict:
        app = self._app
        if "轻量" in label:
            ch = "lite"
        elif "beta" in label.lower():
            ch = "beta"
        else:
            ch = "stable"
        app._set("update.channel", ch)
        name = {"lite": "轻量版", "beta": "Beta版", "stable": "正式版"}.get(ch, ch)
        app.log(f"[更新] 线路切到{name}")
        return {"ok": True}

    def set_close_action(self, label: str) -> dict:
        app = self._app
        mode = "hide" if "托盘" in label else "quit"
        app._set("ui.close_action", mode)
        app.log(f"[界面] 顶栏 ✕ → {'隐藏到托盘' if mode == 'hide' else '退出程序'}")
        return {"ok": True}

    def set_voice(self, on: bool) -> dict:
        app = self._app
        on = bool(on)
        app._set("tts.enabled", on)
        self._safe(app._apply_voice_ui, "语音开关显隐")
        self._safe(app._bind_hotkeys, "重绑热键")
        app.log(f"[语音] 中译英语音 → {'开' if on else '关'}"
                + ("（保留译文与复制）" if not on else ""))
        return {"ok": True}

    def set_fallback(self, on: bool) -> dict:
        app = self._app
        on = bool(on)
        app._set("asr.cloud_fallback", on)
        app.log(f"[识别] 云端失败回退本地 → {'开' if on else '关'}")
        return {"ok": True}

    # ---- 页面导航 ----
    def show_page(self, key: str) -> dict:
        return {"ok": True, "page": key}

    # ---- 自动更新（Web 弹窗状态机）----
    @staticmethod
    def _is_frozen() -> bool:
        return bool(getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS"))

    def _upd_snapshot(self) -> dict:
        u = self._upd
        return {"state": u["state"], "pct": u["pct"], "label": u["label"],
                "error": u["error"], "info": u["info"], "frozen": self._is_frozen(),
                "current": __version__}

    def check_update(self) -> dict:
        app = self._app
        if getattr(app, "_upd_checking", False):
            return {"ok": True, "busy": True}
        app._upd_checking = True
        self._upd = {"state": "checking", "pct": 0, "label": "检查中…", "error": "",
                     "info": None, "info_obj": None}

        def run() -> None:
            try:
                info = app.updater.check()
                err = app.updater.last_error
            except Exception as e:
                info, err = None, f"{type(e).__name__}: {e}"
            app._upd_checking = False
            if info is not None:
                self._upd["state"] = "new"
                self._upd["info_obj"] = info
                self._upd["info"] = {"version": info.version, "notes": info.notes or "",
                                     "prerelease": bool(info.prerelease)}
                self._upd["label"] = ""
                app.log(f"[更新] 发现新版本 v{info.version}")
            elif err:
                self._upd["state"] = "fail"
                self._upd["error"] = str(err)
                app.log(f"[更新] 检查失败：{err}")
            else:
                self._upd["state"] = "latest"
                app.log("[更新] 已是最新版本")

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True, "busy": True}

    def update_status(self) -> dict:
        return self._upd_snapshot()

    def update_now(self) -> dict:
        u = self._upd
        app = self._app
        info = u.get("info_obj")
        if info is None or u["state"] not in ("new", "failed"):
            return {"ok": False, "error": "暂无可更新版本"}
        u["state"] = "downloading"
        u["pct"] = 0
        u["label"] = "连接中"
        u["error"] = ""

        def progress(done: int, total: int) -> None:
            u["pct"] = int(done * 100 / max(total, 1))
            u["label"] = f"{done}/{total}"

        def run() -> None:
            try:
                staging = app.updater.download(info, progress=progress)
                if staging is None:
                    u["state"] = "failed"
                    u["error"] = app.updater.last_error or "下载失败"
                    return
                u["state"] = "applying"
                u["label"] = "正在覆盖文件…"
                u["pct"] = 100
                if not app.updater.apply(staging):
                    u["state"] = "failed"
                    u["error"] = app.updater.last_error or "覆盖失败"
                    return
                u["state"] = "done"
                app.log("[更新] 下载完成，已覆盖文件")
            except Exception as e:
                u["state"] = "failed"
                u["error"] = f"{type(e).__name__}: {e}"

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    def update_cancel(self) -> dict:
        try:
            self._app.updater.cancel()
            self._app.updater.discard_pending()
        except Exception:
            pass
        if self._upd["state"] in ("downloading", "applying"):
            self._upd["state"] = "new"
        return {"ok": True}

    def update_later(self) -> dict:
        info = self._upd.get("info_obj")
        if info is not None:
            self._app._set("update.skipped_version", info.version)
        self._upd["state"] = "idle"
        return {"ok": True}

    def update_restart(self) -> dict:
        upd = self._app.updater
        if getattr(upd, "frozen", False):
            ok = upd.restart_for_update()
            if not ok:
                return {"ok": False, "error": upd.last_error}
            # 与 close_app 一致：停掉后台线程并销毁主窗，进程退出后批处理才好交换
            try:
                self._app.shutdown()
            except Exception:
                pass
            if self._window is not None:
                try:
                    self._window.destroy()
                except Exception:
                    pass
            return {"ok": True}
        self._safe(self._app._restart_for_update, "重启")
        return {"ok": True}

    def update_open_page(self) -> dict:
        import webbrowser
        webbrowser.open("https://github.com/LinDS-9A/ValoTalk/releases")
        return {"ok": True}

    def open_github(self) -> dict:
        self._safe(self._app._open_github, "打开 GitHub")
        return {"ok": True}

    def open_website(self) -> dict:
        import webbrowser
        webbrowser.open("https://valotalk.me")
        return {"ok": True}

    def open_guide(self) -> dict:
        import webbrowser
        webbrowser.open("https://valotalk.me/guide.html")
        return {"ok": True}

    def show_qr(self) -> dict:
        return {"ok": True}

    def _safe(self, fn, label: str) -> None:
        try:
            fn()
        except Exception as e:
            self._app.log(f"[web] {label}失败: {e}")


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    index = os.path.join(here, "web", "index.html")

    app = App(mode="web")
    bridge = Bridge(app)
    win = webview.create_window(
        "ValoTalk",
        index,
        js_api=bridge,
        width=1024,
        height=768,
        min_size=(880, 660),
        frameless=True,
        easy_drag=True,
    )
    bridge._window = win
    win.events.closed += lambda: app.shutdown()

    # 常驻托盘：启动即创建图标，退出时再移除
    bridge._ensure_tray()

    # web 模式不进 Tk mainloop；这里只打启动日志
    app.run()
    try:
        webview.start(gui="edgechromium")
    finally:
        bridge._hide_tray()
        app.shutdown()


if __name__ == "__main__":
    main()
