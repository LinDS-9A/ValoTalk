"""App 的「识别 / 翻译 / 聊天 OCR」流水线子系统（混入类）。

包含：采集回调、ASR 工作线程、云端/本地转写、翻译派发、聊天框 OCR 轮询
与聊天区域选区。方法只通过 ``self`` 访问 App 上的状态与控件。
"""
from __future__ import annotations

import queue
import threading
import time
import tkinter as tk

import numpy as np

from . import ui_theme as ui, winapi
from .asr_cloud import fix_ja_terms
from .ocr import is_player_chat
from .team_filter import is_teammate_voice
from .job import Job


class WorkersMixin:
    # 由 App 注入的状态/控件（仅声明，便于阅读）：
    #   self._get / self._set / self.log
    #   self.flags / self._seg_team / self._seg_me / self._me_armed
    #   self._muted_outgoing / self.asr_q / self.post_q
    #   self.asr / self.asr_cloud / self.translator / self.tts
    #   self.audio_filter / self.ocr / self.differ
    #   self._chat_thread / self._chat_stop / self.root / self.region_lbl

    def _on_team_audio(self, pcm: np.ndarray) -> None:
        if not self.flags["team"] or self._seg_team is None:
            return
        for seg in self._seg_team.feed(pcm):
            self._submit_asr("teammates", seg)

    def _on_mic_audio(self, pcm: np.ndarray) -> None:
        if self._seg_me is None:
            return
        # ★ F2/F7 按住时：直接录原始音频（不过 VAD）
        if self._me_armed and self.flags["me"] and not self._muted_outgoing:
            self._me_pcm_buf = np.concatenate([
                getattr(self, "_me_pcm_buf", np.array([], dtype=np.float32)),
                pcm.astype(np.float32)
            ])
            return
        for seg in self._seg_me.feed(pcm):
            if not self._me_armed or not self.flags["me"]:
                continue
            if self._muted_outgoing:
                continue
            self._submit_asr("me", seg)

    def _submit_asr(self, kind: str, pcm: np.ndarray) -> None:
        job = Job(kind=kind, pcm=pcm)
        try:
            self.asr_q.put_nowait(job)
        except queue.Full:
            try:
                self.asr_q.get_nowait()
                self.asr_q.put_nowait(job)
            except Exception:
                pass

    # ============================================================ 工作线程
    def _asr_worker(self) -> None:
        while True:
            try:
                job = self.asr_q.get()
            except Exception:
                continue
            if job is None:
                continue
            try:
                # 队友语音：按界面选定的服区固定语种，不做自动检测
                if job.kind == "teammates":
                    lang = str(self._get("asr.lang_teammates", "en") or "en")
                    if lang in ("auto", "detect", ""):
                        lang = "en"
                else:
                    lang = self._get("asr.lang_me", "zh")

                text = self._transcribe(job, lang)
                if not text:
                    continue
                job.text = text
                try:
                    self.post_q.put_nowait(job)
                except queue.Full:
                    try:
                        self.post_q.get_nowait()
                        self.post_q.put_nowait(job)
                    except Exception:
                        pass
            except Exception as exc:
                # 单条语音出问题不能杀掉整个识别线程，否则后续都不再翻译
                self.log(f"[识别线程异常] {type(exc).__name__}: {exc}")

    def _use_cloud_asr(self, lang: str = "") -> bool:
        """该不该用大模型（云端）识别。

        主页「语音识别」那一行的启用按钮直接控制，两个服务器都生效：
          cloud → 用云端（前提是配了 key）
          local → 用本地
        兼容老配置：auto 视为 cloud（原来日服自动走云端）。
        """
        want = str(self._get("asr.backend", "cloud") or "cloud").lower()
        if want in ("local", "off", "false"):
            return False
        return self.asr_cloud.available()

    def _transcribe(self, job: Job, lang: str) -> str:
        """按配置选后端。云端失败且允许回退时用本地。"""
        text = ""
        if self._use_cloud_asr(lang):
            # ★ 云端 ASR 节流：最多每 2 秒上传一次，防止占满上传带宽
            #   导致游戏掉线（VAN 5001）。队友说话密集时自动丢弃多余请求。
            now = time.time()
            if now - getattr(self, "_last_cloud_asr", 0) < 2.0:
                return ""
            self._last_cloud_asr = now
            text = self.asr_cloud.transcribe(job.pcm, lang)
            if text:
                job.asr_backend = "cloud"
            else:
                err = self.asr_cloud.last_error or "返回空"
                # 是否回退本地 whisper，按 asr.cloud_fallback 配置走。
                # 关闭时（默认）：云端失败就跳过这句，避免 CPU 跑满卡死；
                # 开启时：落本地 whisper 兜底识别。
                fallback = bool(self._get("asr.cloud_fallback", False))
                if not fallback:
                    if now - getattr(self, "_cloud_warn_at", 0) > 60:
                        self._cloud_warn_at = now
                        self.log(f"[云端ASR] 失败（{err}），跳过这句（未开启本地回退）")
                    return ""
                if now - getattr(self, "_cloud_warn_at", 0) > 60:
                    self._cloud_warn_at = now
                    self.log(f"[云端ASR] 失败（{err}），回退本地识别")

        if not text:
            # 本地
            if not self.asr.loaded and not self._reload_asr():
                return ""
            try:
                text = self.asr.transcribe(job.pcm, lang)
            except Exception as exc:
                self.log(f"[识别异常] {exc}")
                return ""
            if text:
                job.asr_backend = "local"

        if not text:
            return ""

        # 日语同音字纠正（ウルト→売ると 这类），云端和本地都适用
        if lang.startswith("ja"):
            fixed = fix_ja_terms(text)
            if fixed != text:
                self.log(f"[纠错] {text} → {fixed}")
                text = fixed

        # 英文报点术语纠正（To A long 听成 To a law 这类）。
        # 改是在后端 transcribe() 里做的（云端/本地各一处），这里只负责记录，
        # 让用户在日志里看得见「我纠了什么」，不然会以为听错了。
        src = self.asr_cloud if job.asr_backend == "cloud" else self.asr
        corr = getattr(src, "last_corrections", None) or []
        if corr:
            self.log("[术语] " + "，".join(f"{a} → {b}" for a, b in corr))

        job.detected_lang = lang if job.asr_backend == "cloud" else \
            (getattr(self.asr, "last_language", None) or lang)
        return text

    def _reload_asr(self) -> bool:
        """失效后重建，最多每 10 秒试一次。"""
        now = time.time()
        if now - getattr(self, "_asr_retry_at", 0) < 10:
            return False
        self._asr_retry_at = now
        self.log("[模型] 重新加载 …")
        ok = self.asr.ensure_loaded(on_status=lambda s: self.log(f"[模型] {s}"))
        if ok:
            self.log("[模型] 已恢复")
        else:
            self.log("[模型] 仍失败：" + (self.asr.load_error or "") + self.asr._load_error_hint())
        return ok

    def _post_worker(self) -> None:
        while True:
            try:
                job = self.post_q.get()
            except Exception:
                continue
            try:
                self._dispatch(job)
            except Exception as exc:
                self.log(f"[处理异常] {exc}")

    @staticmethod
    def _detect_lang(text: str) -> str:
        """粗略检测文本语言：日文/中文/英文。

        不用装库，靠字符范围判断：
        - 日文假名（ひらがな/カタカナ）→ ja
        - 中文汉字 → zh
        - 拉丁字母 → en
        - 混合时优先日文（因为假名只在日文里出现）
        """
        if not text:
            return ""
        has_jp_kana = any(
            "\u3040" <= c <= "\u309f" or "\u30a0" <= c <= "\u30ff"
            for c in text)
        has_cjk = any("\u4e00" <= c <= "\u9fff" for c in text)
        has_latin = any("a" <= c.lower() <= "z" for c in text)
        if has_jp_kana:
            return "ja"
        if has_cjk:
            return "zh"
        if has_latin:
            return "en"
        return ""

    def _dispatch(self, job: Job) -> None:
        if job.kind == "teammates":
            if not self.flags["team"]:
                return
            # ★ 按进程过滤：游戏没在播音频时跳过（排除 Discord/音乐）
            if not self.audio_filter.is_game_active():
                return
            # ★★ 核心过滤：只翻译队友语音（包含式）。
            #   不判断「这是不是特工台词」，而是判断「这是不是队友说话」。
            #   队友报点有位置/数字/战术动词等特征，特工台词没有。
            #   判断不了 = 不翻。目标：只翻队友语音。
            if not is_teammate_voice(job.text):
                return
            # ★ 翻译前自动检测语言：配置里写的语种不一定对
            #   （用户配了英语但实际听到日文/中文），拿配置的语种去翻
            #   会失败返回空。先用文本特征自动判断。
            src = job.detected_lang or ""
            if not src or src == "auto":
                src = self._detect_lang(job.text) or \
                    self._get("asr.lang_teammates", "en") or "en"
            tag = ""
            if job.asr_backend == "cloud":
                tag = "〔云〕"
            zh = self.translator.translate(job.text, src, "zh-CN")
            # ★ LLM 判定这是游戏配音（特工台词/系统播报）→ 翻译层返回 [SKIP]
            #   规则表只能枚举高频条目，上千条特工语音靠它兜底。
            #   误杀队友的话可以在配置里关掉 ocr.skip_game_audio。
            if zh and bool(self._get("ocr.skip_game_audio", True)):
                tok = zh.strip().upper().strip("[]【】（）() ")
                # LLM 可能回 "[SKIP] B大道两个"（判断 + 翻译混在一起），
                # 用 startswith 兜住这种情况
                if tok in ("SKIP", "跳过") or tok.startswith("SKIP"):
                    self.log(f"[跳过] 疑似游戏配音：{job.text}")
                    return
            shown = zh or "（翻译失败）" + job.text
            self.log(f"队友：{job.text} → {zh} {tag}".rstrip())
            self._overlay("队友", shown, job.text if zh else "")
        elif job.kind == "me":
            if not self.flags["me"] or self._muted_outgoing:
                return
            # 我说中文 → 翻成队友听得懂的语言（英服英语 / 日服日语）
            server_lang = str(self._get("asr.lang_teammates", "en") or "en")
            target = "ja" if server_lang.startswith("ja") else "en"
            out = self.translator.translate(job.text, "zh", target)
            if not out:
                self.log(f"[翻译失败] {job.text}")
                return
            # ★ 剪贴板模式：只复制到剪贴板，不发语音（不调 TTS）
            if getattr(self, "_me_clip_only", False):
                self._me_clip_only = False
                self._ui_call(self, "_put_clipboard", out)
                self.log(f"我：{job.text} → {out}（已复制，Ctrl+V 发聊天）")
                return
            self.log(f"我：{job.text} → {out}")
            self._overlay("我", out, job.text)
            if bool(self._get("translate.copy_to_clipboard", True)):
                self._ui_call(self, "_put_clipboard", out)
            # 中译英语音关闭：只保留译文与剪贴板，不送 TTS
            if not self._voice_enabled():
                return
            self.tts.speak(out)
        elif job.kind == "chat":
            if not self.flags["chat"] or not job.text:
                return
            zh = self.translator.translate(job.text, "en", "zh-CN")
            self.log(f"聊天：{job.text} → {zh or '（失败）'}")
            self._overlay("聊天", zh or job.text, job.text if zh else "")

    # ============================================================ 聊天 OCR
    def _start_chat_loop(self) -> None:
        if self._chat_thread and self._chat_thread.is_alive():
            return
        self._chat_stop.clear()
        self._chat_thread = threading.Thread(target=self._chat_loop, name="chat-ocr",
                                             daemon=True)
        self._chat_thread.start()

    def _chat_loop(self) -> None:
        """聊天框 OCR 轮询。

        空闲退避：聊天框长时间没新内容时把间隔按倍数拉长（最多 4 倍），
        一旦出现新行立刻回到正常节奏。OCR 一次要 930ms CPU（1 线程），
        按 2s 间隔算就是 46% 单核 —— 静止时没必要这么勤。
        """
        miss = 0
        idle = 0                      # 连续几次没有新内容
        while not self._chat_stop.is_set():
            base = max(400, int(self._get("ocr.interval_ms", 2500) or 2500))
            backoff_max = float(self._get("ocr.idle_backoff_max", 4.0) or 4.0)
            # 连续 3 次无新行就开始退避：×2、×3、×4（封顶）
            step = 0 if idle < 3 else min(int(backoff_max), 1 + (idle - 2))
            interval = base * max(1, step)

            try:
                region = self._get("ocr.region", [0, 0, 0, 0])
                if not self.flags["chat"] or not region or region[2] <= region[0]:
                    time.sleep(0.4)
                    continue
                # ★ 游戏不在前台（用户切去网页/聊天/桌面）时暂停截屏 + OCR。
                #   ValoTalk 自己的窗口不算游戏前台 —— 用户在看 ValoTalk 时
                #   不需要聊天翻译，切回游戏再恢复。
                # 检测失败时不暂停（宁可多跑也不要漏翻译）。
                try:
                    hwnd_app = winapi.top_level_hwnd(self.root)
                    fg = winapi.is_foreground(hwnd_app)
                    if fg is True:
                        idle += 1
                        time.sleep(1.0)
                        continue
                except Exception:
                    pass
                # ★ 游戏在前台时自动切「简约」渲染（省 CPU）
                self._maybe_lite_on_game()
                img = self.ocr.grab(region)
                if img is None:
                    miss += 1
                    if miss in (10, 60):
                        self.log(f"[聊天OCR] {self.ocr.last_error}")
                    time.sleep(interval / 1000.0)
                    continue
                miss = 0
                # ★ 先比对截屏：99% 的帧画面没变化，直接跳过 OCR（930ms CPU）。
                #   用小图 hash 比对，快到可以忽略（~0.1ms）。
                try:
                    # numpy 的 resize 是原地操作返回 None，不能当 PIL 用。
                    # 用切片降采样 + 均值做快速指纹。
                    small = img[::max(1, img.shape[0] // 32),
                                ::max(1, img.shape[1] // 32)]
                    cur_hash = hash(small.tobytes())
                    if cur_hash == getattr(self, "_chat_last_hash", None):
                        idle += 1
                        time.sleep(interval / 1000.0)
                        continue
                    self._chat_last_hash = cur_hash
                except Exception:
                    pass
                lines = self.ocr.read_lines(img)
                fresh = self.differ.push(lines)
                # 只翻玩家说的话；系统广播（下包/回合/上线提示）整行无视
                fresh = [ln for ln in fresh if is_player_chat(ln)]
                if fresh:
                    idle = 0                      # 有新消息，回到正常节奏
                else:
                    idle += 1
                for ln in fresh[:4]:
                    try:
                        self.post_q.put_nowait(Job(kind="chat", text=ln))
                    except queue.Full:
                        break
                time.sleep(interval / 1000.0)
            except Exception as exc:
                # 单帧出问题不能杀掉聊天 OCR 线程，否则后续聊天都不再翻译
                self.log(f"[聊天OCR线程异常] {type(exc).__name__}: {exc}")
                time.sleep(min(interval / 1000.0, 1.0))

    def _pick_region(self) -> None:
        top = tk.Toplevel(self.root)
        top.attributes("-fullscreen", True)
        top.attributes("-alpha", 0.30)
        top.attributes("-topmost", True)
        top.configure(bg="black")
        top.config(cursor="crosshair")
        cv = tk.Canvas(top, bg="black", highlightthickness=0)
        cv.pack(fill="both", expand=True)
        cv.create_text(
            top.winfo_screenwidth() // 2, 60,
            text="拖一个框住左下角聊天框的矩形（Esc 取消）",
            fill="#7DD3FC", font=(ui.FONT, 26, "bold"),
        )
        state = {"sx": 0, "sy": 0, "cx": 0, "cy": 0, "rect": None}

        def press(e):
            state["sx"], state["sy"] = e.x_root, e.y_root
            state["cx"], state["cy"] = e.x, e.y
            state["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y,
                                                outline="#34d399", width=3)

        def drag(e):
            if state["rect"]:
                cv.coords(state["rect"], state["cx"], state["cy"], e.x, e.y)

        def release(e):
            x1, y1 = min(state["sx"], e.x_root), min(state["sy"], e.y_root)
            x2, y2 = max(state["sx"], e.x_root), max(state["sy"], e.y_root)
            if x2 - x1 > 40 and y2 - y1 > 30:
                self._set("ocr.region", [int(x1), int(y1), int(x2), int(y2)])
                self._update_region_label()
                self.differ.reset()
                self.log(f"聊天区域已设置：({x1},{y1}) - ({x2},{y2})")
            top.destroy()

        cv.bind("<ButtonPress-1>", press)
        cv.bind("<B1-Motion>", drag)
        cv.bind("<ButtonRelease-1>", release)
        top.bind("<Escape>", lambda _e: top.destroy())

    def _update_region_label(self) -> None:
        try:
            r = self._get("ocr.region", [0, 0, 0, 0]) or [0, 0, 0, 0]
            if r[2] > r[0]:
                self.region_lbl.configure(
                    text=f"{r[0]},{r[1]} → {r[2]},{r[3]}（{r[2]-r[0]}×{r[3]-r[1]}）")
            else:
                self.region_lbl.configure(text="未设置")
        except Exception:
            pass
