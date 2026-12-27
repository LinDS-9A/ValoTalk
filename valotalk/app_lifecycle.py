"""App 的「启停 / 采集后台 / 首跑检测 / 模型下载 / 退出」生命周期子系统（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件，不持有独立初始化逻辑；
由 ``app.App`` 多继承混入，行为与原来内联在 App 中保持一致。
"""
from __future__ import annotations

import threading
from pathlib import Path

from . import capture
from .translate import VOICE_LINES


class LifecycleMixin:
    # 由 App 注入的状态/控件（这里只声明类型，便于阅读）：
    #   self.root / self.log / self._get / self._set / self._ui_state
    #   self._running / self.differ / self._sources / self._chat_stop
    #   self._seg_team / self._seg_me / self.asr / self.asr_cloud / self.tts
    #   self.overlay / self.hotkeys / self.remote / self.btn_start

    # ------------------------------------------------------------ 启停
    def _autostart(self) -> None:
        """程序启动后不再自动运行 —— 保持停止状态，让用户自己点「开始」。

        之前是启动就自动开采集（_running=True），用户反馈打开就跑
        浪费资源。现在默认停止，界面上点「开始」才跑。
        """
        self._ui_state("● 已停止（点「开始」运行）", "#f87171")
        # ★ 首次启动自动检测：VB-CABLE + 设备配置
        self.root.after(1500, self._first_run_check)

    def start(self) -> None:
        if self._running:
            return
        # ★ 本地识别模型必须下载完成才允许开始（即便用云端识别，本地也作兜底）。
        from pathlib import Path as _P
        model_size = str(self._get("asr.model", "small") or "small")
        model_dir = _P(self._get("asr.download_root", "models") or "models")
        model_path = model_dir / ("models--Systran--faster-whisper-" + model_size)
        if not model_path.exists():
            self.log("⚠ 语音识别模型未下载完成，请等待下载完成后再开始。")
            return
        self._running = True
        self.differ.reset()
        self._ui_state("● 启动中…", "#fbbf24")
        # ★ 点开始后隐藏主窗口，程序挂到系统托盘（web 模式由 Bridge 托盘处理）
        if self.mode != "web":
            self._show_tray()

        threading.Thread(target=self._boot_bg, daemon=True).start()
        threading.Thread(target=self._asr_worker, name="asr-worker", daemon=True).start()
        threading.Thread(target=self._post_worker, name="post-worker", daemon=True).start()
        self._start_chat_loop()

    def _boot_bg(self) -> None:
        try:
            # ★ 先启动音频采集（秒级），再下载模型（分钟级）。
            self._start_capture()

            # 1) 模型
            ok = self.asr.ensure_loaded(on_status=lambda s: self.log(f"[模型] {s}"))
            if not ok:
                self.log("[模型] 加载失败：" + (self.asr.load_error or ""))
                self.log("       先跑 setup.ps1 装依赖，或把 asr.model 改小（base/tiny）。")
            # 1.5) 云端 ASR 预热
            lang = str(self._get("asr.lang_teammates", "en") or "en")
            if self._use_cloud_asr(lang):
                if self.asr_cloud.warmup():
                    self.log(f"[云端ASR] {self.asr_cloud.describe()} 就绪"
                             f"（音频会发送到该服务识别）")
                else:
                    self.log(f"[云端ASR] 预热失败：{self.asr_cloud.last_error}，降级用本地识别")
            # 3) 常用喊话的英文语音先合成好，游戏里命中时零延迟
            #    语音功能关闭时跳过 TTS 预热
            if self._voice_enabled():
                self.tts.warmup(sorted(set(VOICE_LINES.values())))
            self._ui_state("● 运行中", "#34d399")
        except Exception as exc:
            self.log(f"[启动后台线程异常] {type(exc).__name__}: {exc}")
            self._ui_state("● 启动异常", "#f87171")

    def _make_segmenter(self, vad: dict):
        """优先 Silero（能区分人声和音效），不可用才退回能量 VAD。"""
        seg = capture.SileroSegmenter(vad)
        if getattr(seg, "ok", False):
            self.log("断句: Silero VAD（只把人声送去做识别）")
            return seg
        reason = getattr(seg, "error", None) or "初始化失败"
        self.log(f"断句: Silero 不可用，退回能量 VAD —— {reason}；背景音大时会失准")
        return capture.Segmenter(vad)

    def _start_capture(self) -> None:
        game_dev = self._get("audio.game_output_device", "")
        mic_dev = self._get("audio.mic_device", "")
        sr = int(self._get("audio.capture_samplerate", 48000) or 48000)
        block = int(self._get("audio.block_ms", 30) or 30)
        vad = self._get("audio.vad", {}) or {}

        if game_dev:
            self._seg_team = self._make_segmenter(vad)
            src = capture.AudioSource(game_dev, True, sr, block, self._on_team_audio,
                                      label="game")
            src.start()
            self._sources["game"] = src
            self.log(f"采集队友语音：{game_dev}" + (f"（{src.error}）" if src.error else ""))
        else:
            self.log("未设置游戏输出设备，队友语音字幕不会工作。")

        if mic_dev:
            self._seg_me = self._make_segmenter(vad)
            src = capture.AudioSource(mic_dev, False, sr, block, self._on_mic_audio,
                                      label="mic")
            src.start()
            self._sources["mic"] = src
            self.log(f"采集麦克风：{mic_dev}" + (f"（{src.error}）" if src.error else ""))

        if self._voice_enabled():
            self.log(f"英文语音输出设备：{self._get('audio.tts_output_device', '(未设置)')}")

    def stop(self) -> None:
        self._running = False
        for src in self._sources.values():
            src.stop()
        self._sources.clear()
        self._chat_stop.set()
        self._ui_state("● 已停止", "#f87171")
        self.log("已停止采集。")
        self._hide_tray()

    # ------------------------------------------------------------ 首跑检测 / 模型下载
    def _first_run_check(self) -> None:
        """首次启动：VB-CABLE 检测 + 模型强制下载。"""
        # ---- 1) VB-CABLE 检测 ----
        try:
            outs = capture.list_outputs()
            has_cable = any("cable" in (o.get("name") or "").lower()
                            for o in outs)
        except Exception:
            has_cable = False
        # 用户已在关于页/弹窗里关掉中译英语音时，不再提示装 VB-CABLE
        if not has_cable and bool(self._get("tts.enabled", True)):
            self._warn_no_vbcable()
        elif has_cable:
            self.log("[启动] VB-CABLE 已安装 ✅")
            # 自动配置设备（如果没配过）
            if not self._get("audio.game_output_device", ""):
                self.log("[启动] 自动配置设备…")
                self._device_selfcheck()

        # ---- 2) 模型检测：没下载就强制下载 ----
        from .asr import WhisperASR  # noqa: F401  保留原有导入引用
        model_size = str(self._get("asr.model", "small") or "small")
        model_dir = Path(self._get("asr.download_root", "models") or "models")
        model_path = model_dir / ("models--Systran--faster-whisper-" + model_size)

        if model_path.exists():
            self.log(f"[启动] 语音识别模型 {model_size} 已就绪 ✅")
            return

        # 模型没下载 → 强制下载
        self._force_model_download(model_size, model_dir)

    def _force_model_download(self, model_size: str, model_dir) -> None:
        """强制下载模型，显示进度。下载完成前禁止点「开始」。"""
        self.log(f"[启动] 语音识别模型 {model_size} 未下载，正在下载（约 200MB）…")
        self.log("[启动] 首次下载需要 1~3 分钟，下载完成前无法开始运行。")
        self._ui_state("● 下载模型中…", "#f59e0b")

        # 禁用开始按钮
        try:
            self.ui.set_start_enabled(False)
        except Exception:
            pass

        # 后台下载
        import threading
        threading.Thread(target=self._model_download_worker,
                         args=(model_size, model_dir), daemon=True).start()

    def _model_download_worker(self, model_size: str, model_dir) -> None:
        """后台下载模型。"""
        try:
            model_dir.mkdir(parents=True, exist_ok=True)
            self.log(f"[下载] 开始下载 {model_size} 模型…")

            # 用 faster-whisper 自带的下载（huggingface_hub）
            from huggingface_hub import snapshot_download
            repo = f"Systran/faster-whisper-{model_size}"

            def _progress(p):
                if p == 0 or p % 20 == 0:
                    self.log(f"[下载] 进度 {p}%")

            # 下载到 models 目录
            snapshot_download(
                repo_id=repo,
                local_dir=str(model_dir / f"models--Systran--faster-whisper-{model_size}"),
                local_dir_use_symlinks=False,
            )

            self.log(f"[下载] ✅ {model_size} 模型下载完成！")
            self._ui_state("● 已停止（点「开始」运行）", "#f87171")

            # 启用开始按钮
            try:
                self.ui.set_start_enabled(True)
            except Exception:
                pass

        except Exception as e:
            self.log(f"[下载] ❌ 模型下载失败: {e}")
            self.log("[下载] 请检查网络后重新启动程序。")
            self._ui_state("● 模型下载失败", "#f87171")

    def _warn_no_vbcable(self) -> None:
        """没装 VB-CABLE → 弹窗引导安装；可选择关闭中译英语音。"""
        self.log("[首次启动] ⚠ 未检测到 VB-CABLE，TTS 语音无法送进游戏麦克风")
        try:
            from .update_ui import NoticeDialog
            NoticeDialog(
                self.root, "需要安装 VB-CABLE（免费）",
                "ValoTalk 需要 VB-CABLE 虚拟声卡，\n"
                "把翻译好的语音送进游戏麦克风（队友才能听到）。\n\n"
                "下载地址：https://vb-audio.com/Cable/\n"
                "点 Download → 解压 → 右键 VBCABLE_Setup_x64.exe → 以管理员身份运行\n\n"
                "装完重启 ValoTalk，点「设备检测」即可。\n\n"
                "如果你只需要中文翻成英文文字、自己复制粘贴，\n"
                "可以不点安装，直接关掉下面的语音功能。",
                kind="warn",
                secondary=("我不需要使用中译英语音", self._disable_voice))
        except Exception:
            self.log("[提示] 请到 https://vb-audio.com/Cable/ 下载安装 VB-CABLE")

    # ------------------------------------------------------------ 退出 / 主循环
    def shutdown(self) -> None:
        try:
            self.stop()
            self.hotkeys.stop()
            self.remote.stop()
            if getattr(self, "overlay", None) is not None:
                self._set("overlay.x", self.overlay.x, save=False)
                self._set("overlay.y", self.overlay.y, save=True)
                if hasattr(self.overlay, "stop"):
                    self.overlay.stop()
        except Exception:
            pass
        self.root.destroy()

    def run(self) -> None:
        self._update_region_label()
        if self._voice_enabled():
            self.log("ValoTalk 启动。F2=按住说中文  F3=字幕穿透  F4=清屏  "
                     "F5=静音英文输出")
        else:
            self.log("ValoTalk 启动。F7=按住说中文（复制译文）  "
                     "F3=字幕穿透  F4=清屏")
        if self.mode != "web":
            self.root.mainloop()
