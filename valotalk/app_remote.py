"""App 的「手机遥控 / 二维码 / 防火墙」子系统（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件，不持有独立初始化逻辑；
由 ``app.App`` 多继承混入，行为与原来内联在 App 中保持一致。
"""
from __future__ import annotations

import threading
import tkinter as tk

from . import remote, ui_theme as ui, winapi


class RemoteMixin:
    # 由 App 注入的状态/控件（这里只声明类型，便于阅读）：
    #   self._get / self._set / self.log / self._uiq / self._ui_call
    #   self.root / self.remote / self.overlay
    #   self.v_remote / self.remote_lbl / self.btn_remote_qr

    # ============================================================ 手机遥控
    def _remote_clear(self) -> None:
        self._ui_call(self.overlay, "clear")

    def _on_remote_toggle(self) -> None:
        """功能开关区的「手机遥控当说话键」被切换。"""
        on = bool(self.v_remote.get())
        self._set("remote.enabled", on)
        if on:
            self._set_remote_ui(None)          # 启动中
            threading.Thread(target=self._start_remote, daemon=True).start()
            self.log("[手机] 正在开启遥控 …")
        else:
            self.remote.stop()
            self._set_remote_ui(False)
            self.log("[手机] 遥控已关闭（端口已释放）")

    def _set_remote_ui(self, on: bool | None) -> None:
        """地址行：True=已开 / False=已关 / None=启动中。

        关着时把二维码按钮藏起来，省出位置给地址文字。
        """
        def apply():
            try:
                if on is True:
                    self.remote_lbl.configure(fg=ui.BLUE)
                    if not self.btn_remote_qr.winfo_manager():
                        self.btn_remote_qr.pack(side="left", padx=(6, 0))
                else:
                    self.remote_lbl.configure(
                        text="启动中…" if on is None else "未开启",
                        fg=ui.TEXT3)
                    if self.btn_remote_qr.winfo_manager():
                        self.btn_remote_qr.pack_forget()
            except Exception:
                pass
        self._uiq.put(apply)

    def _ensure_remote_token(self) -> str:
        """没设口令就自动生成一个并写回 config。

        为什么默认要口令：宿舍 / 校园 / 咖啡厅的 WiFi 在 Windows 眼里是
        「公用网络」，同一个网段里任何人都能扫到这个端口。口令藏在二维码
        和地址里，本人扫一下就行，不影响使用。
        """
        tok = str(self._get("remote.token", "") or "").strip()
        if tok:
            return tok
        if not self._get("remote.auto_token", True):
            self.log("[手机] 未设口令且关掉了 auto_token —— 同一网段的人都能控制")
            return ""
        import secrets
        tok = secrets.token_urlsafe(9)          # 12 个字符，够用又不长
        self._set("remote.token", tok)
        return tok

    def _start_remote(self) -> None:
        def label(text: str, color: str) -> None:
            def apply():
                try:
                    self.remote_lbl.configure(text=text, foreground=color)
                    if color == ui.BLUE and not self.btn_remote_qr.winfo_manager():
                        self.btn_remote_qr.pack(side="left", padx=(6, 0))
                    elif color != ui.BLUE and self.btn_remote_qr.winfo_manager():
                        self.btn_remote_qr.pack_forget()
                except Exception:
                    pass
            self._uiq.put(apply)

        def _set_var(FalseVal: bool) -> None:
            v = getattr(self, "v_remote", None)
            if v is not None:
                v.set(FalseVal)

        if not self._get("remote.enabled", False):
            _set_var(False)
            self._set_remote_ui(False)
            return
        self.remote.token = self._ensure_remote_token()
        url = self.remote.start()
        if url:
            self._set_remote_ui(True)
            # 只显示 ip:port，口令藏在二维码/复制里 —— 全写出来会挤掉按钮
            label(f"{self.remote.ip}:{self.remote.port}", ui.BLUE)
            self.log(f"[手机] 遥控已开启：{self.remote.ip}:{self.remote.port}"
                     f"（点「二维码」扫码，或「复制」拿带口令的完整地址）")
            others = [ip for ip in remote.local_ips() if ip != self.remote.ip]
            if others:
                self.log("[手机] 连不上就换这些地址试：" +
                         "  ".join(f"{ip}:{self.remote.port}" for ip in others))
            self.log("       手机连同一个 WiFi，扫码打开，按住或点一下大圆按钮说话")
            threading.Thread(target=self._check_firewall, daemon=True).start()
        else:
            _set_var(False)
            self._set("remote.enabled", False)
            label("启动失败", ui.RED)
            self.log(f"[手机] 遥控启动失败：{self.remote.error}")
            self.log("       Windows 防火墙可能挡住了，点「二维码」→「放行防火墙」")

    def _put_clipboard(self, text: str) -> None:
        """把译文放进剪贴板（必须在 UI 线程调）。"""
        try:
            if winapi.set_clipboard_text(text):
                self.log(f"[剪贴板] 已复制，按 Ctrl+V 发到聊天框：{text}")
                return
        except Exception as e:
            self.log(f"[剪贴板] 系统剪贴板写入异常：{e}")
        # 兜底：非 Web 模式的 Tk 主窗
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.log(f"[剪贴板] 已复制，按 Ctrl+V 发到聊天框：{text}")
        except Exception as e:
            self.log(f"[剪贴板] 复制失败：{e}")

    def _copy_remote(self) -> None:
        url = self.remote.url
        if not url:
            self.log("[手机] 还没启动，稍等一下")
            return
        try:
            if winapi.set_clipboard_text(url):
                self.log(f"[手机] 已复制：{url}")
                return
        except Exception as e:
            self.log(f"[手机] 系统剪贴板写入异常：{e}")
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(url)
            self.log(f"[手机] 已复制：{url}")
        except Exception as e:
            self.log(f"[手机] 复制失败：{e}")

    def _show_remote_qr(self) -> None:
        """弹二维码 —— 总比让用户在手机上敲 IP 强。

        ⚠️ 踩过坑：qrcode 不是标准库，早期没写进 requirements.txt，
        有些环境（例如项目自带的 .venv）里根本没装。那时候这里只是
        `log()` 一句 + 复制网址，用户看到的就是「点二维码没反应」。
        现在改成：缺库就当场装，装不上再明确告诉用户，绝不静默吞掉。
        """
        url = self.remote.url
        if not url:
            self.log("[手机] 还没启动，稍等一下")
            return
        try:
            import qrcode  # noqa: F401
        except Exception:
            self._install_qrcode_then_show(url)
            return
        self._draw_remote_qr(url)

    # ---------------------------------------------------------------- 二维码
    def _install_qrcode_then_show(self, url: str) -> None:
        """缺 qrcode 时后台装一下，装好直接弹二维码。"""
        tip = tk.Toplevel(self.root)
        tip.title("手机遥控")
        tip.configure(bg=ui.BG)
        tip.resizable(False, False)
        try:
            tip.attributes("-topmost", True)
        except Exception:
            pass
        box = tk.Frame(tip, bg=ui.BG)
        box.pack(padx=26, pady=22)
        msg = tk.Label(box, text="正在准备二维码组件…", bg=ui.BG, fg=ui.TEXT,
                       font=(ui.FONT, 11))
        msg.pack()
        sub = tk.Label(box, text="第一次用需要装一个很小的包（qrcode）",
                       bg=ui.BG, fg=ui.TEXT3, font=(ui.FONT, 8))
        sub.pack(pady=(6, 0))
        tip.update_idletasks()
        try:
            x = self.root.winfo_rootx() + (self.root.winfo_width()
                                           - tip.winfo_width()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height()
                                           - tip.winfo_height()) // 3
            tip.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        except Exception:
            pass
        self.log("[手机] 缺 qrcode，正在自动安装…")

        def work():
            ok = False
            err = ""
            try:
                import subprocess
                import sys as _sys
                flags = 0
                if hasattr(subprocess, "CREATE_NO_WINDOW"):
                    flags = subprocess.CREATE_NO_WINDOW
                r = subprocess.run(
                    [_sys.executable, "-m", "pip", "install", "-q",
                     "qrcode[pil]"],
                    capture_output=True, text=True, timeout=180,
                    creationflags=flags)
                ok = (r.returncode == 0)
                if not ok:
                    err = (r.stderr or r.stdout or "").strip()[-160:]
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
            if ok:
                # pip 装完要让 import 系统重新扫一遍目录，否则还是找不到
                try:
                    import importlib
                    importlib.invalidate_caches()
                    import qrcode  # noqa: F401
                except Exception as e:
                    ok = False
                    err = f"装完仍无法导入：{e}"

            def done():
                try:
                    tip.destroy()
                except Exception:
                    pass
                if ok:
                    self.log("[手机] qrcode 已装好")
                    self._draw_remote_qr(url)
                else:
                    self.log(f"[手机] 自动安装失败：{err}")
                    self._qr_failed(err)

            self._uiq.put(done)

        threading.Thread(target=work, daemon=True).start()

    def _qr_failed(self, err: str) -> None:
        """装不上就明说，并把网址复制好。"""
        self._copy_remote()
        try:
            from .update_ui import NoticeDialog
            NoticeDialog(
                self.root, "二维码组件没装上",
                "生成二维码需要 qrcode 这个包，自动安装没成功。\n\n"
                "手动装一次就行（在项目目录执行）：\n"
                "    .venv\\Scripts\\python.exe -m pip install \"qrcode[pil]\"\n\n"
                f"访问网址已经帮你复制好了，粘到手机浏览器也能用。\n\n"
                f"错误信息：{err or '（无）'}",
                kind="warn")
        except Exception:
            pass

    def _draw_remote_qr(self, url: str) -> None:
        try:
            import qrcode
            from PIL import Image, ImageTk
        except Exception as e:
            self.log(f"[手机] 生成二维码需要 qrcode + Pillow：{e}")
            self._copy_remote()
            return

        top = tk.Toplevel(self.root)
        top.title("手机遥控")
        top.configure(bg=ui.BG)
        top.resizable(False, False)

        qr = qrcode.QRCode(box_size=8, border=1,
                           error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#000000", back_color="#FFFFFF").convert("RGB")
        img = img.resize((250, 250), Image.LANCZOS)
        photo = ImageTk.PhotoImage(img)

        white = tk.Frame(top, bg="#FFFFFF", padx=12, pady=12)
        white.pack(padx=20, pady=(20, 12))
        lbl = tk.Label(white, image=photo, bg="#FFFFFF", bd=0)
        lbl.image = photo          # 不存引用会被回收，图就白了
        lbl.pack()

        tk.Label(top, text="手机连同一个 WiFi，扫码打开",
                 bg=ui.BG, fg=ui.TEXT2, font=(ui.FONT, 10)).pack()
        tk.Label(top, text=url.replace("http://", ""), bg=ui.BG, fg=ui.BLUE,
                 font=(ui.FONT, 9), wraplength=300, justify="center").pack(pady=(4, 12))

        row = tk.Frame(top, bg=ui.BG)
        row.pack(pady=(0, 8))
        ui.RoundButton(row, "复制网址", command=self._copy_remote,
                       width=104, height=32, bg=ui.BG).pack(side="left")
        ui.RoundButton(row, "放行防火墙", command=self._open_firewall,
                       width=104, height=32, bg=ui.BG).pack(side="left", padx=(8, 0))

        others = [ip for ip in remote.local_ips() if ip != self.remote.ip]
        if others:
            tk.Label(top, text="连不上就换：" +
                     "  ".join(f"{ip}:{self.remote.port}" for ip in others),
                     bg=ui.BG, fg=ui.TEXT3, font=(ui.FONT, 8)).pack(pady=(0, 14))
        else:
            tk.Frame(top, bg=ui.BG, height=14).pack()

        top.update_idletasks()
        w, h = top.winfo_width(), top.winfo_height()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - h) // 3
        top.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        # 主窗口是 topmost，这里的 topmost 要放在内容加完、定位之后再设，
        # 否则偶尔会被主窗口压到后面（用户看到的就是「点了没反应」）
        try:
            top.attributes("-topmost", True)
            top.lift()
            top.focus_force()
        except Exception:
            pass

    def _check_firewall(self) -> None:
        """没放行就提醒一句 —— 这是手机连不上最常见的原因。"""
        try:
            if winapi.firewall_rule_exists():
                return
        except Exception:
            return
        self.log("[手机] 防火墙还没放行，手机连不上就点“二维码”→“放行防火墙”")

    def _open_firewall(self) -> None:
        port = self.remote.port or 8765
        if winapi.firewall_rule_exists():
            self.log("[手机] 防火墙规则已存在，不用重复添加")
            return
        if winapi.add_firewall_rule(port):
            self.log(f"[手机] 已弹出 UAC，点“是”即可放行 {port} 端口")
        else:
            self.log("[手机] 放行失败，可以手动用管理员 PowerShell 跑：")
            self.log(f'       netsh advfirewall firewall add rule name="ValoTalk Remote" '
                     f'dir=in action=allow protocol=TCP localport={port}')
