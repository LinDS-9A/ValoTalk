"""App 的「关于页 / 赞助 / 感谢名单 / 公告 / 字幕回顾」内容子系统（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件；由 ``app.App`` 多继承混入。
"""
from __future__ import annotations

import json
import os
import threading
import tkinter as tk
import urllib.request

from . import PRERELEASE, __version__, ui_theme as ui
from .config import CACHE_DIR

# 远端公告 JSON：免更新实时下发公告，结构见 site/README.md
ANNOUNCE_URL = "https://valotalk.me/announce.json"
_ANNOUNCE_TIMEOUT = 8.0


class AboutMixin:
    # 由 App 注入的状态/控件（仅声明，便于阅读）：
    #   self._get / self._set / self.log / self._uiq / self._ui_call / self.root
    #   self.cb_render / self._render_hint / self.cb_channel / self._channel_hint
    #   self._about_card / self._about_note / self._thanks_frame / self._thanks_title
    #   self._thanks_body / self._sponsor_img_small / self._sponsor_img_big
    #   self._ann_canvas / self._ann_text / self._ann_id / self._ann_pos
    #   self.overlay

    def _build_about_page(self, parent) -> None:
        # 关于页：一个大玻璃卡片，底部「快捷键速查」作内部分区
        about_card = ui.RoundCard(parent, pad=16)
        about_card.pack(fill="both", expand=True, padx=10, pady=10)
        self._about_card = about_card
        b = about_card.body
        title_row = ui.GlassFrame(b)
        title_row.pack(fill="x")
        ui.GlassLabel(title_row, text="ValoTalk", fg=ui.TEXT,
                      font=(ui.FONT, 16, "bold"), anchor="w").pack(side="left")
        # 测试版徽章：让人一眼知道装的不是正式版
        # PRERELEASE 标记优先：3.0.1 这种纯数字版本号靠字符串判断不出来
        if PRERELEASE or "beta" in __version__.lower() or "rc" in __version__.lower():
            tk.Label(title_row, text=" 测试版 ", bg=ui.ORANGE, fg="#FFFFFF",
                     font=(ui.FONT, 8, "bold")).pack(side="left", padx=(8, 0))
        ui.GlassLabel(b, text=f"v{__version__} · 无畏契约实时语音/聊天翻译",
                      fg=ui.TEXT2, font=(ui.FONT, ui.FS_SMALL),
                      anchor="w").pack(fill="x", pady=(2, 10))

        btn_row = ui.GlassFrame(b)
        btn_row.pack(fill="x", pady=(0, 8))
        ui.RoundButton(btn_row, "检查更新", command=self._manual_check_update,
                       width=88, height=30).pack(side="left")
        ui.RoundButton(btn_row, "项目主页", command=self._open_github,
                       width=88, height=30).pack(side="left", padx=(6, 0))
        ui.RoundButton(btn_row, "打开配置页", command=lambda: self._show_page("cfg"),
                       width=96, height=30).pack(side="left", padx=(6, 0))

        note = (
            "链路：队友语音 → 语音识别（本地/云端）→ 翻译 → 屏幕字幕；"
            "我说中文 → 翻成目标语言（可复制粘贴，或开语音后 TTS 进游戏麦克风）。\n"
            "本地识别（faster-whisper）不上传任何音频；"
            "在主页把「语音识别」那一路启用后，音频才会发到你配置的服务。\n"
            "热键在游戏有焦点时收不到（游戏输入独占），要用手机遥控那一路。"
        )
        # wraplength 跟着卡片宽度走，固定值会溢出（左列只有 ~410px）
        self._about_note = ui.GlassLabel(
            b, text=note, fg=ui.TEXT3, font=(ui.FONT, 8),
            justify="left", anchor="w", wraplength=400)
        self._about_note.pack(fill="x")

        def _fit_note(_e=None):
            try:
                w = max(180, b.winfo_width() - 8)
                self._about_note.configure(wraplength=w)
            except Exception:
                pass

        # add=True：保留 RoundCard 的 _sync_height 与 GradientPane 的 _paint，
        # 不能替换，否则卡片高度无法跟随内容、末尾分区会被裁切。
        b.bind("<Configure>", _fit_note, add=True)

        # 分区：快捷键速查（独立悬浮卡片）
        b2 = self._section(parent, "快捷键速查")
        # voice=True 的行只在中译英语音开启时显示
        rows = [
            ("按住（默认 F2）", "说中文 → 队友听到目标语言", True),
            ("F3", "字幕窗在「穿透鼠标 / 可拖动」之间切换", False),
            ("F4", "清空字幕", False),
            ("F5", "临时静音英文输出", True),
            ("手机遥控", "局域网网页，绕开游戏的输入独占", False),
        ]
        self._about_voice_rows: list[tk.Widget] = []
        for k, v, is_voice in rows:
            row = ui.GlassFrame(b2)
            row.pack(fill="x", pady=1)
            ui.GlassLabel(row, text=k, fg=ui.TEXT2,
                          font=(ui.FONT, ui.FS_SMALL), width=16,
                          anchor="w").pack(side="left")
            ui.GlassLabel(row, text=v, fg=ui.TEXT3,
                          font=(ui.FONT, ui.FS_SMALL), anchor="w").pack(side="left")
            if is_voice:
                self._about_voice_rows.append(row)

        # 分区：外观 / 更新线路
        # 低配机上毛玻璃很吃 CPU（每块面板要裁剪背景 + 模糊 + 超采样），
        # 这里给个一键降档；线路决定「检查更新」看哪一串 release
        b4 = self._section(parent, "外观与更新")
        look_row = ui.GlassFrame(b4)
        look_row.pack(fill="x", pady=(2, 4))
        ui.GlassLabel(look_row, text="界面外观", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=8,
                      anchor="w").pack(side="left")
        self.cb_render = ui.RoundCombo(
            look_row, ["毛玻璃（好看）", "简约（省资源）"],
            width=150, height=28)
        self.cb_render.pack(side="left", padx=(0, 8))
        self.cb_render.set(
            "简约（省资源）" if ui.is_lite() else "毛玻璃（好看）")
        self.cb_render.bind_select(self._on_render_mode_change)
        self._render_hint = ui.GlassLabel(
            look_row, text="", fg=ui.TEXT3,
            font=(ui.FONT, 8), anchor="w")
        self._render_hint.pack(side="left")

        ch_row = ui.GlassFrame(b4)
        ch_row.pack(fill="x", pady=(0, 4))
        ui.GlassLabel(ch_row, text="更新线路", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=8,
                      anchor="w").pack(side="left")
        self.cb_channel = ui.RoundCombo(
            ch_row, ["正式版", "Beta版", "轻量版"], width=150, height=28)
        self.cb_channel.pack(side="left", padx=(0, 8))
        _ch = str(self._get("update.channel", "stable") or "stable").lower()
        self.cb_channel.set(
            "轻量版" if _ch.startswith("lite")
            else "Beta版" if _ch.startswith("beta")
            else "正式版")
        self.cb_channel.bind_select(self._on_channel_change)
        self._channel_hint = ui.GlassLabel(
            ch_row, text="轻量版还没发布时会自动回落到正式版",
            fg=ui.TEXT3, font=(ui.FONT, 8), anchor="w")
        self._channel_hint.pack(side="left")

        # 中译英语音总开关：关掉后隐藏 TTS 设备/音色/语音热键，只留译文复制
        voice_row = ui.GlassFrame(b4)
        voice_row.pack(fill="x", pady=(2, 4))
        self.v_voice = tk.BooleanVar(value=self._voice_enabled())
        self.chk_voice = ui.ToggleRow(
            voice_row, "中译英语音（TTS 送进游戏麦）",
            self.v_voice, command=self._on_voice_toggle)
        self.chk_voice.pack(fill="x")
        self._voice_hint = ui.GlassLabel(
            b4, text="关掉后只保留中文→英文译文，自己复制粘贴即可",
            fg=ui.TEXT3, font=(ui.FONT, 8), anchor="w")
        self._voice_hint.pack(fill="x", pady=(0, 4))

        # 分区：赞助（二维码 + 点击放大，扫不出来的话点一下就行）
        b3 = self._section(parent, "赞助支持")
        top_row = ui.GlassFrame(b3)
        top_row.pack(fill="x", pady=(2, 4))

        self._sponsor_img_small = None
        self._sponsor_img_big = None
        try:
            from PIL import Image as _PILImage
            from PIL import ImageTk as _PILTk
            sp_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "assets", "sponsor.png")
            if os.path.exists(sp_path):
                src = _PILImage.open(sp_path).convert("RGB")
                # 等比缩到高 148，显示够大能直接扫；点开是原尺寸
                th = 148
                tw = max(1, int(src.width * th / src.height))
                self._sponsor_img_small = _PILTk.PhotoImage(
                    src.resize((tw, th), _PILImage.LANCZOS))
                self._sponsor_img_big = _PILTk.PhotoImage(src)
                qr = tk.Label(top_row, image=self._sponsor_img_small,
                              bg=ui.CARD, bd=0, cursor="hand2")
                qr.pack(side="left", padx=(0, 12))
                qr.bind("<Button-1>", lambda _e: self._show_sponsor_big())
        except Exception:
            pass

        sp_txt = ui.GlassFrame(top_row)
        sp_txt.pack(side="left", fill="both", expand=True)
        ui.GlassLabel(sp_txt, text="如果这个工具有帮到你",
                      fg=ui.TEXT2, font=(ui.FONT, ui.FS_SMALL),
                      anchor="w").pack(fill="x")
        ui.GlassLabel(sp_txt, text="可以请我喝杯奶茶吗 🧋",
                      fg=ui.TEXT3, font=(ui.FONT, ui.FS_SMALL),
                      anchor="w").pack(fill="x", pady=(1, 4))
        ui.GlassLabel(sp_txt, text="微信扫码 · 点图片可放大",
                      fg=ui.TEXT3, font=(ui.FONT, 8), anchor="w").pack(fill="x")

        # ---- 感谢名单：独占一行，宽度跟随卡片，名字不再被右侧截断 ----
        self._thanks_card = b3._card
        self._thanks_frame = ui.GlassFrame(b3)
        self._thanks_frame.pack(fill="x", pady=(8, 0))
        self._thanks_title = ui.GlassLabel(
            self._thanks_frame, text="感谢名单", fg=ui.TEXT2,
            font=(ui.FONT, 9, "bold"), anchor="w")
        self._thanks_title.pack(anchor="w")
        self._thanks_body = ui.GlassLabel(
            self._thanks_frame, text="加载中…", fg=ui.TEXT3,
            font=(ui.FONT, ui.FS_SMALL), anchor="w", justify="left",
            wraplength=300)
        self._thanks_body.pack(anchor="w", pady=(2, 0))

        def _fit_thanks(_e=None):
            try:
                w = max(180, self._thanks_frame.winfo_width() - 4)
                self._thanks_body.configure(wraplength=w)
            except Exception:
                pass

        self._thanks_frame.bind("<Configure>", _fit_thanks, add=True)
        # 后台加载（不卡界面）
        threading.Thread(target=self._load_thanks, daemon=True).start()

    def _on_render_mode_change(self) -> None:
        """切换界面外观。立即重画，不用重启。"""
        want_lite = "简约" in self.cb_render.get()
        mode = "lite" if want_lite else "glass"
        self._set("ui.render_mode", mode)
        try:
            ui.set_mode(mode)
            self._repaint_all()
            self.log(f"[界面] 已切到{'简约' if want_lite else '毛玻璃'}外观")
        except Exception as e:
            self.log(f"[界面] 切换外观失败：{e}")
        try:
            if self._gamma_hint_alive():
                self._render_hint.configure(
                    text="已立即生效" if want_lite else "")
        except Exception:
            pass

    def _gamma_hint_alive(self) -> bool:
        try:
            return bool(self._render_hint.winfo_exists())
        except Exception:
            return False

    def _on_channel_change(self) -> None:
        """切换更新线路：只影响「检查更新」看哪一串 release。"""
        label = self.cb_channel.get()
        if "轻量" in label:
            ch = "lite"
        elif "beta" in label.lower():
            ch = "beta"
        else:
            ch = "stable"
        self._set("update.channel", ch)
        name = {"lite": "轻量版", "beta": "Beta版", "stable": "正式版"}.get(ch, ch)
        self.log(f"[更新] 线路切到{name}")

    def _on_voice_toggle(self) -> None:
        """关于页切换中译英语音：写配置 + 显隐各处语音控件并重绑热键。"""
        on = self.v_voice.get()
        self._set("tts.enabled", on)
        self._apply_voice_ui()
        try:
            self._bind_hotkeys()
        except Exception:
            pass
        self._apply_about_voice_ui()
        self.log(f"[语音] 中译英语音 → {'开' if on else '关'}"
                 + ("（保留译文与复制）" if not on else ""))

    def _apply_about_voice_ui(self) -> None:
        """关于页速查里的语音相关行跟随总开关显隐。"""
        on = self._voice_enabled()
        for row in getattr(self, "_about_voice_rows", []):
            if on:
                if not row.winfo_manager():
                    row.pack(fill="x", pady=1)
            else:
                row.pack_forget()
        # 同步开关外观（配置被弹窗/外部改动后，开关不能和实际状态不一致）
        try:
            self.v_voice.set(on)
            self.chk_voice._draw()
        except Exception:
            pass

    def _show_sponsor_big(self) -> None:
        """点赞助码弹原尺寸大图（小图在某些屏幕上扫不出来）。"""
        if not getattr(self, "_sponsor_img_big", None):
            return
        top = tk.Toplevel(self.root)
        top.title("赞助支持 · 谢谢老板打赏")
        top.configure(bg=ui.BG)
        top.transient(self.root)
        try:
            top.attributes("-topmost", True)
        except Exception:
            pass
        lbl = tk.Label(top, image=self._sponsor_img_big, bg="#FFFFFF", bd=0)
        lbl.pack(padx=0, pady=0)
        tk.Label(top, text="按 Esc 或点击图片关闭", bg=ui.BG, fg=ui.TEXT3,
                 font=(ui.FONT, 8)).pack(pady=(0, 8))
        top.bind("<Escape>", lambda _e: top.destroy())
        lbl.bind("<Button-1>", lambda _e: top.destroy())
        # 居中到主窗口
        top.update_idletasks()
        try:
            x = self.root.winfo_rootx() + (self.root.winfo_width()
                                           - top.winfo_width()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height()
                                           - top.winfo_height()) // 2
            top.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass
        top.focus_force()

    def _show_beta_notice(self) -> None:
        """点「测试版」徽章时说明这是什么版本。"""
        try:
            from .update_ui import NoticeDialog
            NoticeDialog(
                self.root, "这是测试版",
                f"当前版本 v{__version__} 是测试版，不是正式版。\n\n"
                "· 界面和功能还在调整，可能有不稳定的地方\n"
                "· 更新时会自动备份到 cache/update/backup/\n"
                "· 遇到问题可以把「运行日志」里的内容发给我\n\n"
                "想回到正式版：从 GitHub 的 Releases 页下载上一个正式版覆盖即可。",
                kind="warn")
        except Exception:
            pass

    def _open_github(self) -> None:
        import webbrowser
        webbrowser.open("https://github.com/LinDS-9A/ValoTalk")

    @staticmethod
    def _parse_thanks_csv(text: str) -> dict | None:
        """解析感谢名单 CSV：name,note 两列。第一行是标题（可选）。"""
        import csv as _csv
        import io as _io
        reader = _csv.reader(_io.StringIO(text))
        rows = [r for r in reader if r and any(c.strip() for c in r)]
        if not rows:
            return None
        people = []
        for r in rows:
            name = (r[0] if len(r) > 0 else "").strip()
            note = (r[1] if len(r) > 1 else "").strip()
            if not name:
                continue
            # 跳过表头
            if name.lower() in ("name", "名字", "昵称", "姓名"):
                continue
            people.append({"name": name, "note": note})
        return {"title": "感谢名单（按赞助先后顺序）",
                "note": "感谢以下朋友的支持",
                "people": people}

    def _load_thanks(self) -> None:
        """读本地 thanks.csv（exe 旁边的文件），不走网络。

        用户用 WPS/Excel/记事本编辑 thanks.csv 就行，改完立即生效。
        格式：name,note 两列（第一行表头可选）。

        没有 CDN 缓存问题、没有网络超时问题。
        """
        data = self._read_local_thanks()
        if not data:
            self._ui_call(self, "_hide_thanks")
            return

        people = data.get("people") or []
        lines = []
        for p in people:
            name = str(p.get("name", "")).strip()
            note = str(p.get("note", "")).strip()
            if name and note:
                lines.append(f"{name}（{note}）")
            elif name:
                lines.append(name)
        text = "\n".join(lines) if lines else "暂无"
        note = str(data.get("note", "")).strip()

        def apply():
            try:
                self._thanks_title.configure(text=data.get("title", "感谢名单"))
                display = (f"{note}\n\n{text}" if note else text)
                self._thanks_body.configure(text=display)
                # 名单是异步回填的，回填后要让所在卡片重新算高度，否则底部被裁
                self._thanks_card.refresh()
            except Exception:
                pass
        self._uiq.put(apply)

    @staticmethod
    def _read_local_thanks() -> dict | None:
        """读本地 thanks.csv / thanks.json（exe 打包的那份）。"""
        import os
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "assets")
        for fname, fmt in (("thanks.csv", "csv"), ("thanks.json", "json")):
            try:
                with open(os.path.join(base, fname),
                          encoding="utf-8-sig") as f:
                    text = f.read().strip()
                if fmt == "csv" and "," in text:
                    return AboutMixin._parse_thanks_csv(text)
                elif fmt == "json":
                    import json as _json
                    return _json.loads(text)
            except Exception:
                continue
        return None

    def _hide_thanks(self) -> None:
        try:
            self._thanks_frame.pack_forget()
        except Exception:
            pass

    # ------------------------------------------------------------ 公告
    def _init_announce_state(self) -> None:
        if not hasattr(self, "_ann_lock"):
            self._ann_lock = threading.Lock()
            self._ann_remote = ""
            self._ann_started = False

    @staticmethod
    def _announce_cache_path():
        return CACHE_DIR / "announce.json"

    def _bundled_announce(self) -> str:
        """打包内置公告（assets/announce.txt），离线兜底。"""
        try:
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "assets", "announce.txt")
            with open(path, encoding="utf-8-sig") as f:
                return f.read().strip()
        except Exception:
            return ""

    def _read_cached_announce(self) -> str:
        """上一次成功拉取后落到本地的公告缓存。"""
        try:
            data = json.loads(self._announce_cache_path().read_text(encoding="utf-8"))
            return str(data.get("text") or "").strip()
        except Exception:
            return ""

    def _load_announce(self) -> str:
        """展示优先级：本次启动已拉到的远端 > 本地缓存 > 内置 announce.txt。"""
        self._init_announce_state()
        with self._ann_lock:
            remote = self._ann_remote
        if remote:
            return remote
        cached = self._read_cached_announce()
        return cached if cached else self._bundled_announce()

    def _start_announce_background(self) -> None:
        """后台线程拉取远端公告，不阻塞 UI；失败静默沿用缓存/内置。"""
        self._init_announce_state()
        if self._ann_started:
            return
        self._ann_started = True
        threading.Thread(target=self._fetch_announce_remote,
                         daemon=True, name="announce-fetch").start()

    def _fetch_announce_remote(self) -> None:
        self._init_announce_state()
        try:
            req = urllib.request.Request(
                ANNOUNCE_URL, headers={"User-Agent": "ValoTalk/1.0"})
            with urllib.request.urlopen(req, timeout=_ANNOUNCE_TIMEOUT) as r:
                data = json.loads(r.read().decode("utf-8", errors="replace"))
            text = str(data.get("text") or "").strip()
            if not text:
                return
            # 写本地缓存：下次离线或首启也能展示上一次公告
            try:
                cache = self._announce_cache_path()
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(
                    json.dumps({"text": text,
                                "url": str(data.get("url") or ""),
                                "updated_at": str(data.get("updated_at") or "")},
                               ensure_ascii=False, indent=2),
                    encoding="utf-8")
            except Exception:
                pass
            with self._ann_lock:
                self._ann_remote = text
            # Tk 横幅若已建，回主线程刷新一次；Web 关于页打开时会现场重读
            if getattr(self, "_ann_canvas", None) is not None:
                self._ui_call(self, "_apply_announce_text", text)
        except Exception:
            pass

    def _apply_announce_text(self, text: str) -> None:
        self._ann_text = text
        try:
            self._start_announce_scroll()
        except Exception:
            pass

    def _start_announce_scroll(self) -> None:
        """公告文字从右向左滚动。文字能显示完就不滚，居中显示。"""
        cv = self._ann_canvas
        if not cv:
            return
        cv.delete("ann")
        # 取消旧定时器（如果有的话）
        if self._ann_id:
            try:
                cv.after_cancel(self._ann_id)
            except Exception:
                pass
            self._ann_id = None
        text = self._ann_text
        avail = max(60, cv.winfo_width() - 8)
        # 先量文本宽度
        tmp = cv.create_text(-9999, -9999, text=text,
                             font=(ui.FONT, 9))
        bbox = cv.bbox(tmp)
        cv.delete(tmp)
        text_w = (bbox[2] - bbox[0]) if bbox else 0

        if text_w <= avail:
            # 文字能显示完 → 居中静止，不滚动
            cv.create_text(avail // 2, 11, anchor="center", text=text,
                           fill=ui.TEXT2, font=(ui.FONT, 9), tags="ann")
            return

        # 文字太长 → 滚动
        x = self._ann_pos
        cv.create_text(x, 11, anchor="w", text=text, fill=ui.TEXT2,
                       font=(ui.FONT, 9), tags="ann")
        self._ann_pos -= 1
        bbox = cv.bbox("ann")
        if bbox and bbox[2] < 0:
            self._ann_pos = cv.winfo_width()
        self._ann_id = cv.after(50, self._start_announce_scroll)

    def _review_subtitles(self) -> None:
        """热键回看最近几条字幕（队友刚说的没看清时用）。"""
        items = self.overlay.recent(5)
        if not items:
            self.log("[回看] 还没有字幕")
            return
        top = tk.Toplevel(self.root)
        top.title("最近字幕")
        top.configure(bg=ui.BG)
        top.resizable(False, False)
        try:
            top.attributes("-topmost", True)
        except Exception:
            pass
        box = tk.Frame(top, bg=ui.BG)
        box.pack(padx=18, pady=14, fill="both", expand=True)
        tag_color = {"队友": ui.BLUE, "我": ui.GREEN, "聊天": ui.TEXT2}
        for it in items:
            row = tk.Frame(box, bg=ui.BG)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=f"[{it.tag}]", bg=ui.BG,
                     fg=tag_color.get(it.tag, ui.TEXT3),
                     font=(ui.FONT, 9, "bold")).pack(side="left", padx=(0, 6))
            tk.Label(row, text=it.text, bg=ui.BG, fg=ui.TEXT,
                     font=(ui.FONT, ui.FS_SMALL), wraplength=420,
                     justify="left").pack(side="left")
            if it.original:
                tk.Label(row, text=f"  ({it.original})", bg=ui.BG,
                         fg=ui.TEXT3, font=(ui.FONT, 8),
                         wraplength=420, justify="left").pack(side="left")
        tk.Label(box, text="Esc 或点任意处关闭", bg=ui.BG, fg=ui.TEXT3,
                 font=(ui.FONT, 8)).pack(pady=(10, 0))
        top.bind("<Escape>", lambda _e: top.destroy())
        for child in box.winfo_children():
            child.bind("<Button-1>", lambda _e: top.destroy())
        top.update_idletasks()
        try:
            x = self.root.winfo_rootx() + (self.root.winfo_width()
                                           - top.winfo_width()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height()
                                           - top.winfo_height()) // 3
            top.geometry(f"+{max(0, x)}+{max(0, y)}")
            top.focus_force()
        except Exception:
            pass
