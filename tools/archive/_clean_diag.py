"""清理所有诊断日志，恢复正式版代码。"""
from __future__ import annotations
import io
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "valotalk" / "app.py"
a = io.open(APP, encoding="utf-8").read()
n = 0

# 1) _boot_bg 诊断
old = '''    def _boot_bg(self) -> None:
        # ★ 诊断：写文件确认启动链
        try:
            with open("diag_boot.txt", "w", encoding="utf-8") as f:
                f.write(f"_boot_bg started at {time.strftime('%H:%M:%S')}\\n")
        except Exception:
            pass
        # ★ 先启动音频采集（秒级），再下载模型（分钟级）。
        self._start_capture()'''
new = '''    def _boot_bg(self) -> None:
        # ★ 先启动音频采集（秒级），再下载模型（分钟级）。
        self._start_capture()'''
if old in a: a = a.replace(old, new, 1); n += 1

# 2) _start_capture 诊断
old = '''    def _start_capture(self) -> None:
        try:
            with open("diag_boot.txt", "a", encoding="utf-8") as f:
                f.write(f"_start_capture called at {time.strftime('%H:%M:%S')}\\n")
        except Exception:
            pass
        try:
            game_dev = self._get("audio.game_output_device", "")
            mic_dev = self._get("audio.mic_device", "")
            try:
                with open("diag_boot.txt", "a", encoding="utf-8") as f:
                    f.write(f"  game={game_dev!r} mic={mic_dev!r}\\n")
            except Exception:
                pass
            self.log(f"[诊断] _start_capture: game={game_dev!r} mic={mic_dev!r}")
        except Exception as e:
            self.log(f"[诊断] _start_capture 错误: {e}")
            return'''
new = '''    def _start_capture(self) -> None:
        game_dev = self._get("audio.game_output_device", "")
        mic_dev = self._get("audio.mic_device", "")'''
if old in a: a = a.replace(old, new, 1); n += 1

# 3) mic source 启动诊断
old = '''            self.log(f"采集麦克风：{mic_dev}" + (f"（{src.error}）" if src.error else ""))
            self.log(f"[诊断] mic source 已启动, running={src.running}, error={src.error}")
            # ★ 诊断：用线程检查（after 在后台线程不工作）
            threading.Thread(target=self._check_mic_alive, daemon=True).start()'''
new = '''            self.log(f"采集麦克风：{mic_dev}" + (f"（{src.error}）" if src.error else ""))'''
if old in a: a = a.replace(old, new, 1); n += 1

# 4) _check_mic_alive 整个方法
old = '''    def _check_mic_alive(self) -> None:
        """3 秒后检查麦克风采集状态（用线程，不依赖 after）。"""
        time.sleep(3)
        src = self._sources.get("mic")
        if src is None:
            self.log("[诊断] ⚠ 没有麦克风采集源！")
            return
        frame_count = getattr(src, "_frame_count", 0)
        peak = getattr(src, "peak", 0.0)
        running = getattr(src, "running", False)
        err = getattr(src, "error", None)
        self.log(f"[诊断] 麦克风: running={running} frames={frame_count} "
                 f"peak={peak:.4f} err={err}")
        if frame_count == 0:
            self.log("[诊断] ⚠ 3 秒内没采集到音频帧！")
        elif peak < 0.001:
            self.log("[诊断] ⚠ 采集到音频但完全静音！检查麦克风音量。")

    def _on_mic_audio'''
new = '''    def _on_mic_audio'''
if old in a: a = a.replace(old, new, 1); n += 1

# 5) _on_mic_audio 诊断帧计数
old = '''        # ★ 诊断：统计音频帧（每隔 30 帧报一次）
        self._mic_frame_count = getattr(self, "_mic_frame_count", 0) + 1
        if self._mic_frame_count <= 3 or self._mic_frame_count % 30 == 0:
            self.log(f"[诊断] 麦克风帧 #{self._mic_frame_count} "
                     f"({len(pcm)} 采样, armed={self._me_armed}, "
                     f"buf={len(getattr(self, '_me_pcm_buf', []))})")
        # ★ F2/F7 按住时：直接录原始音频（不过 VAD）'''
new = '''        # ★ F2/F7 按住时：直接录原始音频（不过 VAD）'''
if old in a: a = a.replace(old, new, 1); n += 1

# 6) _ptt_down 诊断
old = '''        self._ui_state("● 正在听你说…", "#fbbf24")
        self.log("[诊断] F2 按下，开始录音（buf 已清零）")'''
new = '''        self._ui_state("● 正在听你说…", "#fbbf24")'''
if old in a: a = a.replace(old, new, 1); n += 1

# 7) _ptt_up 诊断
old = '''        if seg is not None and len(seg) > 0:
            dur = len(seg) / 16000
            self.log(f"[诊断] F2 录到 {dur:.1f}s 音频，开始识别…")
            if self.flags["me"] and not self._muted_outgoing:
                self._submit_asr("me", seg)
        else:
            self.log("[诊断] F2 松开但没录到声音")'''
new = '''        if seg is not None and len(seg) > 0:
            if self.flags["me"] and not self._muted_outgoing:
                self._submit_asr("me", seg)'''
if old in a: a = a.replace(old, new, 1); n += 1

# 8) _ptt_clip_down 诊断
old = '''        self._ui_state("● 正在听你说…（复制模式）", "#60a5fa")
        self.log("[诊断] F7 按下，剪贴板模式激活")'''
new = '''        self._ui_state("● 正在听你说…（复制模式）", "#60a5fa")'''
if old in a: a = a.replace(old, new, 1); n += 1

# 9) _ptt_clip_up 诊断
old = '''        if seg is not None and len(seg) > 0:
            self.log(f"[诊断] F7 录到 {len(seg)/16000:.1f}s，clip_only={self._me_clip_only}")
            if self.flags["me"]:
                self._submit_asr("me", seg)
        else:
            self.log("[诊断] F7 松开但没录到声音")'''
new = '''        if seg is not None and len(seg) > 0:
            if self.flags["me"]:
                self._submit_asr("me", seg)'''
if old in a: a = a.replace(old, new, 1); n += 1

# 10) dispatch 剪贴板诊断
old = '''                self._me_clip_only = False
                self.log(f"[诊断] 剪贴板模式 → 复制译文: {out}")
                self._ui_call(self, "_put_clipboard", out)'''
new = '''                self._me_clip_only = False
                self._ui_call(self, "_put_clipboard", out)'''
if old in a: a = a.replace(old, new, 1); n += 1

# 11) dispatch TTS 诊断
old = '''            self.log(f"我：{job.text} → {out}")
            self._overlay("我", out, job.text)
            # ★ 诊断：确认 TTS 输出和 V 键注入
            ptt_key = self._get("tts.game_ptt_key", "v")
            ptt_on = bool(self._get("tts.game_ptt_enabled", True))
            self.log(f"[诊断] TTS 输出 → 按 {ptt_key.upper()} 键广播"
                     f"（PTT={'开' if ptt_on else '关'}）")'''
new = '''            self.log(f"我：{job.text} → {out}")
            self._overlay("我", out, job.text)'''
if old in a: a = a.replace(old, new, 1); n += 1

io.open(APP, "w", encoding="utf-8", newline="\n").write(a)
print(f"清理了 {n} 处诊断日志")
