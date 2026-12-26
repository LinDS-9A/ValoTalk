"""App 的「模型配置库 / 识别·翻译·TTS 自测」子系统（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件；由 ``app.App`` 多继承混入。
"""
from __future__ import annotations

import threading
import tkinter as tk

from . import ui_theme as ui


class ProfilesMixin:
    # 由 App 注入的状态/控件（仅声明，便于阅读）：
    #   self._get / self._set / self.log / self._uiq
    #   self.profiles / self.asr_cloud / self.translator / self.tts
    #   self.root / self.pick_ui / self.prof_list / self.prof_hint
    #   self.e_prof_name / self.e_prof_url / self.e_prof_key
    #   self.e_base / self.e_model / self.e_key / self.asr_ep_lbl

    def _save_llm(self) -> None:
        self._set("translate.llm.base_url", self.e_base.get().strip())
        self._set("translate.llm.model", self.e_model.get().strip())
        self._set("translate.llm.api_key", self.e_key.get().strip())
        self.log("LLM 配置已保存，正在自测 …")
        # 识别默认跟着翻译那栏走，保存完把「识别服务」那行也刷一遍
        self._refresh_asr_endpoint_label()
        threading.Thread(target=self._test_translate, daemon=True).start()

    def _test_translate(self) -> None:
        # 先直接测 LLM 接口（绕过缓存/直出表）
        ok, msg = self.translator.test_llm()
        if ok:
            self.log(f"[LLM 自测] ✓ 连通成功: {msg}")
        else:
            self.log(f"[LLM 自测] ✗ 失败: {msg}")
            self.log("   检查 base_url 是否以 /v1 结尾、model 名、api_key")

        # 再跑一遍正常翻译链路，看实际用哪个通道
        try:
            out = self.translator.translate(
                "Rush B, plant the spike behind the box.", "en", "zh-CN")
        except Exception as exc:
            self.log(f"[翻译自测] 异常: {exc}")
            return
        which = self.translator.backend_used
        if out:
            self.log(f"[翻译自测] 通道={which}")
            self.log(f"   英→中: {out}")

    def _refresh_asr_endpoint_label(self) -> None:
        """小字：实际会打哪个地址、用哪个模型。"""
        def apply():
            try:
                c = self.asr_cloud
                pick = self.profiles.asr_pick()
                if not pick.get("enabled", True):
                    txt, fg = "已停用 → 用本地 faster-whisper 识别", ui.TEXT3
                elif not c.available():
                    txt, fg = "没配密钥：先去上面「模型配置」加一条", ui.ORANGE
                elif c.provider == "openai" and not c.model:
                    txt = f"{c.base_url} → 没填模型名（要写 whisper-1 之类）"
                    fg = ui.ORANGE
                else:
                    txt = f"{c.describe()} → {c.base_url}"
                    fg = ui.TEXT3
                self.asr_ep_lbl.configure(text=txt, fg=fg)
            except Exception:
                pass
        self._uiq.put(apply)

    def _test_cloud_asr(self) -> None:
        if not self.asr_cloud.available():
            self.log("[识别] 没配密钥，先在「翻译」那栏填密钥")
            return
        self.log(f"[识别] 测一下 {self.asr_cloud.describe()} …")

        def work():
            ok, msg = self.asr_cloud.probe()
            self.log(("[识别] ✓ " if ok else "[识别] ✗ ") + msg)
            if ok:
                self.asr_cloud.warmed = True
            self._refresh_asr_endpoint_label()
        threading.Thread(target=work, daemon=True).start()

    # ============================================================ 模型配置库（配置页）
    def _refresh_profile_list(self) -> None:
        """重画「模型配置」里的列表：每条一行，名字 + 域名 + 删。"""
        try:
            for w in self.prof_list.winfo_children():
                w.destroy()
        except Exception:
            return

        items = self.profiles.all()
        if not items:
            ui.GlassLabel(self.prof_list, text="还没有配置，在下面填一条",
                          fg=ui.TEXT3, font=(ui.FONT, 8),
                          anchor="w").pack(fill="x", pady=(0, 2))
            self.prof_hint.configure(text="")
            return

        asr_name = str(self.profiles.asr_pick().get("profile", "") or "")
        llm_name = str(self.profiles.llm_pick().get("profile", "") or "")

        for it in items:
            row = tk.Frame(self.prof_list, bg=ui.CARD2,
                           highlightthickness=0, bd=0)
            row.pack(fill="x", pady=(0, 4))

            name = it["name"]
            mark = ""
            if name == asr_name and name == llm_name:
                mark = "识别+LLM"
            elif name == asr_name:
                mark = "识别"
            elif name == llm_name:
                mark = "LLM"

            tk.Label(row, text=name, bg=ui.CARD2, fg=ui.TEXT,
                     font=(ui.FONT, 8, "bold"), width=11,
                     anchor="w").pack(side="left", padx=(6, 0))

            host = it["base_url"].replace("https://", "").replace("http://", "")
            host = host.split("/")[0]
            tk.Label(row, text=host or "（未填地址）", bg=ui.CARD2, fg=ui.TEXT3,
                     font=(ui.FONT, 8), anchor="w").pack(side="left")

            key_ok = "有 key" if it["api_key"] else "无 key"
            tk.Label(row, text=key_ok, bg=ui.CARD2,
                     fg=ui.GREEN if it["api_key"] else ui.ORANGE,
                     font=(ui.FONT, 8)).pack(side="left", padx=(6, 0))

            if mark:
                tk.Label(row, text=mark, bg=ui.CARD2, fg=ui.BLUE,
                         font=(ui.FONT, 8)).pack(side="left", padx=(6, 0))

            ui.RoundButton(row, "删", width=32, height=20, font_size=8,
                           command=lambda n=name: self._del_profile(n)
                           ).pack(side="right", padx=(4, 4))

        self.prof_hint.configure(
            text=f"共 {len(items)} 条。删除正在用的那条会自动改指第一条。")
        # 列表行是新加的，要按位置重新着色，否则卡片内部那一段还是死色
        self.root.after_idle(self._tint_all_cards)

    def _add_profile(self) -> None:
        name = self.e_prof_name.get().strip()
        url = self.e_prof_url.get().strip()
        key = self.e_prof_key.get().strip()
        if not url:
            self.log("[模型] 地址不能为空（例 https://api.deepseek.com/v1）")
            return
        if not key:
            self.log("[模型] 密钥不能为空")
            return
        if not url.startswith("http"):
            url = "https://" + url

        final = self.profiles.add(name, url, key)
        self.e_prof_name.set("")
        self.e_prof_url.set("")
        self.e_prof_key.set("")

        # 第一条自动两路都选上
        if len(self.profiles.names()) == 1:
            self._set("models.asr", {"profile": final,
                                     "model": self._default_model_for(url, "asr"),
                                     "enabled": True})
            self._set("models.llm", {"profile": final,
                                     "model": self._default_model_for(url, "llm"),
                                     "enabled": True})
            self.profiles.apply_all(save=False)
            self.asr_cloud.close()

        self._refresh_profile_list()
        self._refresh_model_rows()
        self.log(f"[模型] 已添加「{final}」：{url}")

    def _del_profile(self, name: str) -> None:
        if not self.profiles.remove(name):
            return
        self.profiles.apply_all(save=False)
        self.asr_cloud.close()
        self._refresh_profile_list()
        self._refresh_model_rows()
        self._refresh_asr_mode_label()
        self.log(f"[模型] 已删除「{name}」")

    # ============================================================ 模型选择
    def _model_picker_row(self, parent, kind: str, label: str) -> dict:
        """主页功能区的一行：配置下拉 + 模型输入框 + 启用按钮。

        配置（base_url + api_key）在「配置」页的「模型配置」里添加，
        这里只选哪一条、填模型名、开关它。
        """
        row = ui.GlassFrame(parent)
        row.pack(fill="x", pady=(0, 2))

        ui.GlassLabel(row, text=label, fg=ui.TEXT,
                      font=(ui.FONT, ui.FS_SMALL), width=6,
                      anchor="w").pack(side="left")

        names = self.profiles.names()
        pick = (self.profiles.asr_pick() if kind == "asr"
                else self.profiles.llm_pick())
        cur = str(pick.get("profile", "") or "")

        combo = ui.RoundCombo(row, names or ["未配置"], width=84, height=24)
        combo.set(cur if cur in names else (names[0] if names else "未配置"))
        combo.pack(side="left")

        # 模型名给足宽度：qwen3-asr-flash 这种长名字别被截断
        entry = ui.RoundEntry(row, width=126, height=24, placeholder="模型名")
        entry.set(str(pick.get("model", "") or ""))
        entry.pack(side="left", padx=(4, 0))
        entry.entry.bind("<Return>", lambda _e: self._on_model_entered(kind))
        entry.entry.bind("<FocusOut>", lambda _e: self._on_model_entered(kind))

        btn = ui.RoundButton(row, "启用", width=46, height=24, font_size=8,
                             command=lambda: self._toggle_model(kind))
        btn.pack(side="left", padx=(4, 0))

        ref = {"combo": combo, "entry": entry, "btn": btn,
               "label": label, "kind": kind}
        combo.bind_select(lambda: self._on_pick_profile(kind))
        self._refresh_model_btn(kind, ref)
        return ref

    def _refresh_model_btn(self, kind: str, ref: dict | None = None) -> None:
        """按钮文字/颜色跟当前启用状态走。"""
        ref = ref or self.pick_ui.get(kind)
        if not ref:
            return
        pick = (self.profiles.asr_pick() if kind == "asr"
                else self.profiles.llm_pick())
        on = bool(pick.get("enabled", True)) and bool(pick.get("profile"))
        try:
            ref["btn"].set_text("已启用" if on else "启用")
            ref["btn"].set_fill(ui.GREEN if on else ui.BLUE)
        except Exception:
            pass

    def _refresh_model_rows(self) -> None:
        """配置库变了（增删改名）之后，把两行的下拉选项同步一次。"""
        names = self.profiles.names()
        for kind in ("asr", "llm"):
            ref = self.pick_ui.get(kind)
            if not ref:
                continue
            pick = (self.profiles.asr_pick() if kind == "asr"
                    else self.profiles.llm_pick())
            cur = str(pick.get("profile", "") or "")
            try:
                ref["combo"].set_values(names or ["未配置"])
                ref["combo"].set(cur if cur in names
                                 else (names[0] if names else "未配置"))
                ref["entry"].set(str(pick.get("model", "") or ""))
            except Exception:
                pass
            self._refresh_model_btn(kind, ref)

    def _on_pick_profile(self, kind: str) -> None:
        """换了一条配置：存下来，并把 model 换成该配置的默认模型名。"""
        ref = self.pick_ui.get(kind)
        if not ref:
            return
        name = ref["combo"].get()
        if name == "未配置":
            return
        prof = self.profiles.get(name)
        if not prof:
            return
        pick = dict(self.profiles.asr_pick() if kind == "asr"
                    else self.profiles.llm_pick())
        if pick.get("profile") != name:
            pick["profile"] = name
            default = self._default_model_for(prof["base_url"], kind)
            pick["model"] = default
            ref["entry"].set(default)
        self._set(f"models.{kind}", pick)
        self._apply_pick(kind)
        self.log(f"[模型] {ref['label']} 换成「{name}」"
                 f"（{prof['base_url'] or '未填地址'}）")

    @staticmethod
    def _default_model_for(base_url: str, kind: str) -> str:
        """按服务商给个默认模型名。"""
        low = (base_url or "").lower()
        if kind == "asr":
            if "deepseek" in low:
                return ""              # DeepSeek 的 ASR 不需要模型名
            if "dashscope" in low or "qianwen" in low or "aliyun" in low:
                return "qwen3-asr-flash"
            return "whisper-1"
        if "deepseek" in low:
            return "deepseek-flash"
        if "dashscope" in low or "qianwen" in low or "aliyun" in low:
            return "qwen-plus"
        return "gpt-4o-mini"

    def _on_model_entered(self, kind: str) -> None:
        """模型名输入框失焦/回车时存下来。"""
        ref = self.pick_ui.get(kind)
        if not ref:
            return
        model = ref["entry"].get().strip()
        pick = dict(self.profiles.asr_pick() if kind == "asr"
                    else self.profiles.llm_pick())
        if str(pick.get("model", "") or "") == model:
            return
        pick["model"] = model
        self._set(f"models.{kind}", pick)
        if pick.get("enabled", True) and pick.get("profile"):
            self._apply_pick(kind)
        self.log(f"[模型] {ref['label']} 模型名 → {model or '（空，用默认）'}")

    def _toggle_model(self, kind: str) -> None:
        """启用 / 停用这一路模型。"""
        ref = self.pick_ui.get(kind)
        if not ref:
            return
        pick = dict(self.profiles.asr_pick() if kind == "asr"
                    else self.profiles.llm_pick())
        name = str(pick.get("profile", "") or "")
        if not name or not self.profiles.get(name):
            self.log(f"[模型] {ref['label']} 还没选配置")
            self.log("       先去「配置」页 →「模型配置」添加一条（地址 + 密钥）")
            return

        want = not bool(pick.get("enabled", True))
        pick["enabled"] = want
        model = ref["entry"].get().strip()
        if model:
            pick["model"] = model
        self._set(f"models.{kind}", pick)
        self._apply_pick(kind)
        self._refresh_model_btn(kind, ref)

        if want:
            self.log(f"[模型] {ref['label']} 已启用：{name} / "
                     f"{pick.get('model') or '默认模型'}")
            if kind == "asr":
                threading.Thread(target=self._warm_cloud_asr,
                                 daemon=True).start()
        else:
            self.log(f"[模型] {ref['label']} 已停用"
                     f"（{'改用本地识别' if kind == 'asr' else '改用机翻兜底'}）")

    def _apply_pick(self, kind: str) -> None:
        """把选中的配置同步到实际生效的配置项，并刷新界面标签。"""
        if kind == "asr":
            if self.profiles.apply_asr():
                self.asr_cloud.close()      # 地址/密钥可能变了，连接要重建
            self._refresh_asr_mode_label()
        else:
            self.profiles.apply_llm()
            self._refresh_asr_mode_label()

    def _test_tts(self) -> None:
        self.log("TTS 测试：I am rotating to B site, watch the flank.")

        def run():
            ok = self.tts.speak("I am rotating to B site, watch the flank.")
            self.log("TTS 测试" + ("成功（游戏应能听到）" if ok else
                                   "失败：" + (self.tts.last_error or "未知")))

        threading.Thread(target=run, daemon=True).start()
