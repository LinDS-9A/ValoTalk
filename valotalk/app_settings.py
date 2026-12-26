"""App 的「设备 / 识别模型 / 音色 / OCR 档位」设置回调子系统（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件，不持有独立初始化逻辑；
由 ``app.App`` 多继承混入，行为与原来内联在 App 中保持一致。
"""
from __future__ import annotations

import threading
import time

from . import capture, ui_theme as ui
from .ocr import ChatOCR
from .voice_catalog import (
    DEFAULT_VOICE, LABEL_BY_VOICE, PREVIEW_TEXT, SERVER_BY_LABEL,
    STYLE_PRESETS, VOICE_BY_LABEL, VOICE_CATALOG, VOICE_CATALOG_BY_LANG,
)


class SettingsMixin:
    # 由 App 注入的状态/控件（这里只声明类型，便于阅读）：
    #   self.log / self._get / self._set / self.root / self.cfg / self.flags
    #   self.asr / self.asr_cloud / self.tts / self.ocr / self.profiles
    #   self.model_var / self.v_cpu / self.v_through / self.chk_me
    #   self.cb_game / self.cb_mic / self.cb_tts / self.cb_server
    #   self.cb_voice / self.cb_style / self.cb_ocr_speed
    #   self.asr_mode_lbl / self._dev_hint / self.overlay

    # ------------------------------------------------------------ 识别模型
    def _on_model_change(self) -> None:
        size = self.ui.get_var("model_var")
        self._set("asr.model", size)
        # 换模型必须重建（旧模型还占着内存）
        self.asr._model = None
        self.asr.loaded = False
        import valotalk.asr as asr_mod
        asr_mod._MODEL = None
        asr_mod._MODEL_KEY = None
        self.log(f"模型切换为 {size}，下次识别时重新加载")
        threading.Thread(
            target=lambda: self.asr.ensure_loaded(
                on_status=lambda s: self.log(f"[模型] {s}")),
            daemon=True,
        ).start()

    def _me_label(self) -> str:
        """跟着语音开关与触发键走；语音关闭后只说译文复制。"""
        if not self._voice_enabled():
            return "我说中文 → 英文译文（复制到剪贴板）"
        key = str(self._get("hotkeys.ptt", "f2") or "f2").upper()
        return f"我说中文 → 英文语音（按住 {key}）"

    def _refresh_me_label(self) -> None:
        try:
            self.ui.set_label("chk_me", self._me_label())
        except Exception:
            pass

    def _on_cpu_toggle(self) -> None:
        """显卡紧张时完全退出 GPU：识别改走 CPU。"""
        dev = "cpu" if self.ui.get_var("v_cpu") else "auto"
        self._set("asr.device", dev)
        self.log(f"识别设备切换为 {dev}，重新加载模型 …")
        if dev == "cpu":
            self.log("  提示：CPU 上 small 很慢（RTF≈1.8），建议把右上角模型改成 base 或 tiny")

        def reload():
            self.asr._model = None
            self.asr.loaded = False
            import valotalk.asr as asr_mod
            asr_mod._MODEL = None
            asr_mod._MODEL_KEY = None
            self.asr.ensure_loaded(on_status=lambda s: self.log(f"[模型] {s}"))

        threading.Thread(target=reload, daemon=True).start()

    def _set_flag(self, name: str, value: bool) -> None:
        self.flags[name] = bool(value)
        self.log(f"开关 {name} → {'开' if value else '关'}")

    # ------------------------------------------------------------ 音频设备
    def _refresh_devices(self, initial: bool = False) -> None:
        # ★ 三个下拉各用各的过滤规则：
        #   游戏输出 → 只真实扬声器/耳机（虚拟设备抓不到队友语音）
        #   我的麦克风 → 只真实麦克风（虚拟麦克风不是用户的嘴）
        #   TTS 输出 → 只虚拟声卡（声音要送进虚拟线缆给游戏当麦克风）
        real_outs = [d["name"] for d in capture.list_real_outputs()]
        virt_outs = [d["name"] for d in capture.list_virtual_outputs()]
        real_ins = [d["name"] for d in capture.list_real_inputs()]
        self.ui.set_options("game", real_outs)
        self.ui.set_options("tts", virt_outs)
        self.ui.set_options("mic", real_ins)
        if initial:
            self._autofill_devices(quiet=True)
        self.log(f"设备：{len(real_outs)} 个真实输出 / "
                 f"{len(virt_outs)} 个虚拟输出 / {len(real_ins)} 个麦克风")

    def _device_selfcheck(self) -> None:
        """设备自检：检测所有音频设备、自动填写、给出诊断建议。

        比让用户自己在几十个设备名里挑靠谱得多 —— 尤其 VB-CABLE 这类
        虚拟设备，名字长、容易选错（选错的表现是"队友听不到"）。
        """
        try:
            outs = capture.list_outputs()
            ins = capture.list_inputs()
        except Exception as e:
            self.log(f"[设备] 枚举失败：{e}")
            return

        lines: list[str] = []
        lines.append(f"检测到 {len(outs)} 个输出设备 / {len(ins)} 个输入设备")

        # ---- 1. 游戏输出（建议物理耳机，不要虚拟线缆）----
        game = capture.guess_game_output()
        if game:
            self._set("audio.game_output_device", game, save=False)
            self.ui.set_select("game", game)
            lines.append(f"✓ 游戏输出 → {game}")
            low = game.lower()
            if any(b in low for b in ("cable", "virtual", "voicemeeter")):
                lines.append("  ⚠ 这是虚拟设备，队友语音可能抓不到。"
                             "建议选物理耳机/扬声器")
        else:
            lines.append("✗ 没找到可用的输出设备")

        # ---- 2. 我的麦克风 ----
        mic = ins[0]["name"] if ins else ""
        if mic:
            self._set("audio.mic_device", mic, save=False)
            self.ui.set_select("mic", mic)
            lines.append(f"✓ 麦克风 → {mic}")
        else:
            lines.append("✗ 没找到麦克风")

        # ---- 3. TTS 输出（VB-Cable 虚拟麦克风）：语音关闭则跳过 ----
        if self._voice_enabled():
            tts = capture.guess_tts_output()
            if tts:
                self._set("audio.tts_output_device", tts, save=False)
                self.ui.set_select("tts", tts)
                lines.append(f"✓ TTS 输出 → {tts}")
            else:
                lines.append("✗ 没找到 VB-CABLE。装一个虚拟声卡才能把英文"
                             "送进游戏麦克风（https://vb-audio.com/Cable/）")

            # ---- 4. 虚拟声卡检查 ----
            has_cable = any("cable" in (o.get("name") or "").lower()
                            for o in outs)
            if has_cable:
                lines.append("✓ 已安装 VB-CABLE")
            else:
                lines.append("⚠ 未检测到 VB-CABLE：只能听译，队友听不到你的英文")

        self.cfg.save()
        for ln in lines:
            self.log(f"[设备] {ln}")
        try:
            ok = sum(1 for ln in lines if ln.startswith("✓"))
            self.ui.set_dev_hint(
                f"已填好 {ok} 项，详见日志" if ok else "有问题，见日志",
                ui.GREEN if ok >= 3 else ui.TEXT3)
        except Exception:
            pass

    def _autofill_devices(self, quiet: bool = False) -> None:
        if not self._get("audio.game_output_device"):
            name = capture.guess_game_output()
            if name:
                self._set("audio.game_output_device", name, save=False)
                self.ui.set_select("game", name)
        if not self._get("audio.mic_device"):
            ins = capture.list_inputs()
            if ins:
                self._set("audio.mic_device", ins[0]["name"], save=False)
                self.ui.set_select("mic", ins[0]["name"])
        if self._voice_enabled() and not self._get("audio.tts_output_device"):
            name = capture.guess_tts_output()
            if name:
                self._set("audio.tts_output_device", name, save=False)
                self.ui.set_select("tts", name)
        self.cfg.save()
        if not quiet:
            self.log("已自动识别设备，可在上面手动改。")

    # ------------------------------------------------------------ 识别线路
    def _refresh_asr_mode_label(self, lang: str = "") -> None:
        """服务器那一行的小字：现在识别走什么、翻译走什么。"""
        lang = lang or str(self._get("asr.lang_teammates", "en") or "en")
        cloud = self._use_cloud_asr(lang)
        # 翻译是 LLM 还是机翻，看 LLM 那一路有没有启用
        llm_pick = self.profiles.llm_pick()
        llm_on = bool(llm_pick.get("enabled", True)) and bool(
            llm_pick.get("profile")) and bool(self._get(
                "translate.llm.api_key", ""))
        ja = lang.startswith("ja")
        trans = "LLM 翻译" if llm_on else (
            "机翻（日服不准）" if ja else "机翻")

        if cloud:
            who = self.asr_cloud.describe() or "云端"
            txt, color = f"☁ {who} + {trans}", ui.BLUE
            tip = "音频会上传到该服务"
        else:
            # 没配 / 没启用 / 云端不可用 —— 都是走本地。
            # 本地 whisper 在 CPU 上实时率约 0.24，打游戏会抢 CPU，
            # 这里必须让用户看见代价（同类工具把「云端、本机占用低」
            # 当核心卖点，说明这是普遍痛点）。
            txt, color = f"本地识别（吃 CPU）+ {trans}", "#B45309"
            tip = ("本地识别会占用 CPU，打游戏掉帧；"
                   "配了云端密钥可显著降低占用")
        try:
            self.ui.set_asr_mode(txt, color)
        except Exception:
            pass
        if tip:
            self.log(f"[识别] {txt}（{tip}）")

    def _maybe_prompt_cloud_asr(self) -> None:
        """首次启动且没配云端识别时，提示一次（只提示一次）。"""
        if bool(self._get("asr.cloud_prompted", False)):
            return
        try:
            lang = str(self._get("asr.lang_teammates", "en") or "en")
            if self._use_cloud_asr(lang):
                self._set("asr.cloud_prompted", True)
                return
        except Exception:
            pass
        self._set("asr.cloud_prompted", True)
        try:
            from .update_ui import NoticeDialog
            NoticeDialog(
                self.root, "要打游戏，建议用云端识别",
                "现在走本机识别：能离线用、音频不外传，"
                "但会占 CPU（打游戏容易掉帧）。\n\n"
                "配一个云端识别的密钥（阿里云百炼 / 硅基流动都行），"
                "识别和翻译都在云端完成，本机几乎不占 CPU。\n\n"
                "在「配置」页 → 翻译 → 填 base_url / 模型 / 密钥，"
                "识别那栏留空就会自动跟随。",
                kind="info")
        except Exception:
            self.log("[提示] 用本地识别会占 CPU，配云端密钥可显著降低占用")

    def _on_server_change(self) -> None:
        label = self.ui.get_select("server")
        lang = SERVER_BY_LABEL.get(label, "en")
        self._set("asr.lang_teammates", lang)
        self._refresh_voice_group(lang)
        name = {"en": "英语", "ja": "日语"}.get(lang, lang)
        self.log(f"游戏服务器：{label} → 队友语音按{name}识别，"
                 f"我说的中文翻成{name}")
        self._refresh_asr_mode_label(lang)

        # 日服切到大模型链路：云端 ASR + LLM 翻译（机翻不懂日语游戏术语）
        if lang.startswith("ja"):
            if self._use_cloud_asr(lang):
                threading.Thread(target=self._warm_cloud_asr, daemon=True).start()
            else:
                self.log("[提示] 未配置 LLM API key，日服无法使用云端识别与 "
                         "LLM 翻译；机翻对日语术语很不准，建议先填 key")
            self.log("[翻译] 日服模式：只走 LLM，不降级到机翻")

    def _warm_cloud_asr(self) -> None:
        if self.asr_cloud.warmed:
            return
        if self.asr_cloud.warmup():
            self.log(f"[云端ASR] {self.asr_cloud.describe()} 已就绪")
        else:
            self.log(f"[云端ASR] 预热失败：{self.asr_cloud.last_error}")

    # ------------------------------------------------------------ TTS 音色
    def _refresh_voice_group(self, lang: str) -> None:
        """切换服务器时把音色列表换成对应语言的，并自动选默认音色。"""
        group = VOICE_CATALOG_BY_LANG.get(lang) or VOICE_CATALOG
        try:
            self.ui.set_options("voice", [lab for _s, lab in group])
        except Exception:
            return
        cur = str(self._get("tts.voice", ""))
        if not cur.startswith(lang + "-"):
            default = DEFAULT_VOICE.get(lang, group[0][0])
            self._set("tts.voice", default)
            self.ui.set_select("voice", LABEL_BY_VOICE.get(default, default))
            self.log(f"TTS 音色已切换为 {default}")
        else:
            self.ui.set_select("voice", LABEL_BY_VOICE.get(cur, cur))

    def _on_voice_change(self) -> None:
        voice = VOICE_BY_LABEL.get(self.ui.get_select("voice"), "")
        if not voice:
            return
        self._set("tts.voice", voice)
        self.log(f"TTS 音色改为 {voice}（点「试听」听效果）")

    def _on_style_change(self) -> None:
        name = self.ui.get_select("style")
        preset = STYLE_PRESETS.get(name)
        if preset is None:
            self._set("tts.pitch", "+0Hz")
            self.log("风格预设：原声（音高已复位，音色保持不变）")
            return
        voice, pitch, rate = preset
        self._set("tts.voice", voice)
        self._set("tts.pitch", pitch)
        self._set("tts.rate", rate)
        label = LABEL_BY_VOICE.get(voice, voice)
        self.ui.set_select("voice", label)
        self.log(f"风格预设：{name} → {voice} 音高 {pitch} 语速 {rate}")

    def _preview_voice(self) -> None:
        """试听：播到你的耳机（不是 Cable），这样能直接听到。"""
        vlab = self.ui.get_select("voice")
        voice = VOICE_BY_LABEL.get(vlab, "")
        if not voice:
            voice = str(self._get("tts.voice", "") or "")
        if not voice:
            lang = str(self._get("asr.lang_teammates", "en") or "en")
            voice = DEFAULT_VOICE.get(lang, DEFAULT_VOICE["en"])
        if not voice:
            self.log("[试听] 无可选音色")
            return
        self._set("tts.voice", voice)
        out_dev = self._get("audio.game_output_device", "") or self._get(
            "audio.tts_output_device", "")
        if not out_dev:
            self.log("[试听] 没设置输出设备")
            return
        pitch = self._get("tts.pitch", "+0Hz")
        rate = self._get("tts.rate", "+10%")
        self.log(f"[试听] {voice}  音高 {pitch}  语速 {rate}  → {out_dev}")

        def run():
            t0 = time.time()
            pcm = self.tts._via_edge(PREVIEW_TEXT)
            if pcm is None:
                self.log(f"[试听] 合成失败：{self.tts.last_error}")
                return
            sink = capture.SpeakerSink(out_dev)
            okp = sink.play(pcm, 24000)
            self.log(f"[试听] {'完成' if okp else '播放失败：' + sink.last_error}"
                     f"  用时 {time.time()-t0:.1f}s")

        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------ 穿透 / OCR
    def _on_through_toggle(self) -> None:
        on = bool(self.ui.get_var("v_through"))
        self.ui.set_click_through(on)
        if self.overlay is not None and not on:
            self.overlay.bind_drag()

    def _on_ocr_speed_change(self) -> None:
        """切换 OCR 线程档位。要重建引擎，下次识别会慢一下。"""
        label = self.ui.get_select("ocr_speed")
        threads = ChatOCR.DEFAULT_THREADS
        for n, text in ChatOCR.SPEED_CHOICES.items():
            if text == label:
                threads = n
                break
        old = int(self._get("ocr.onnx_threads", ChatOCR.DEFAULT_THREADS)
                  or ChatOCR.DEFAULT_THREADS)
        if threads == old:
            return
        self._set("ocr.onnx_threads", threads)
        self.ocr.set_threads(threads)

        import os
        cores = os.cpu_count() or 4
        note = {1: "省 CPU，但每次识别慢一些",
                2: "CPU 和速度折中",
                4: "识别最快，但 CPU 总量涨到 1 线程的 4.8 倍"}.get(threads, "")
        self.log(f"[OCR] 线程 {old} → {threads}（{label}）：{note}")

        # 核心数不够时提醒 —— 实测 6 核开 4 线程会明显掉帧
        safe = ChatOCR.threads_safe_limit()
        if threads > safe:
            self.log(f"[OCR] ⚠ 你的 CPU 是 {cores} 核，{threads} 线程可能让游戏掉帧"
                     f"（实测 6 核会丢 7 帧）；建议用「{ChatOCR.SPEED_CHOICES[safe]}」")
        self.log("[OCR] 引擎重建中，下一句聊天识别会稍慢")
