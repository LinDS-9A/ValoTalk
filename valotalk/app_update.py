"""App 的「管理员权限自检 / 自动更新」子系统（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件，不持有独立初始化逻辑；
由 ``app.App`` 多继承混入，行为与原来内联在 App 中保持一致。
"""
from __future__ import annotations

import subprocess
import threading
from pathlib import Path

from . import __version__, updater, winapi


class UpdateMixin:
    # 由 App 注入的状态/控件（这里只声明类型，便于阅读）：
    #   self.log / self.shutdown / self.root / self.updater
    #   self.btn_update / self._get / self._set / self._ui_call / self._uiq
    #   self.perm_lbl / self.perm_row / self.perm_card / self._update_dialog
    #   self._upd_checking

    # ============================================================ 权限自检
    def _check_permission(self) -> None:
        """游戏是 High 完整性级别，我们是 Medium 时模拟按键会被 UIPI 丢掉。

        SendInput 照样返回成功，所以不说出来的话完全看不出问题。
        只能在主线程调用（要动控件）。
        """
        if not winapi.keyinject_blocked():
            self.perm_lbl.pack_forget()
            self.perm_row.pack_forget()
            self.perm_card.refresh()
            return
        self.perm_lbl.configure(
            text="⚠ 未以管理员运行：模拟的 V 会被系统丢弃，队友听不到英文")
        self.perm_lbl.pack(fill="x", pady=(8, 0))
        self.perm_row.pack(fill="x", pady=(6, 0))
        self.perm_card.refresh()
        self.log("⚠ 权限不足：游戏跑在 High 完整性级别，本程序是 Medium。")
        self.log("   Windows 会静默丢弃跨级别的模拟按键 —— 英文送不进游戏。")
        self.log("   点「以管理员重启」，或右键 run.bat → 以管理员身份运行。")

    def _relaunch_admin(self) -> None:
        self.log("正在以管理员身份重启 …")
        if winapi.relaunch_as_admin():
            self.shutdown()
        else:
            self.log("提权被取消。可以手动：右键 run.bat → 以管理员身份运行")

    # ============================================================ 自动更新
    def _check_update_async(self) -> None:
        if not self._get("update.check_on_start", True):
            return
        threading.Thread(target=self._check_update, name="update-check",
                         daemon=True).start()

    def _check_update(self) -> None:
        """启动时的自动检查：只在有新版本时弹窗，其它情况静默。"""
        try:
            info = self.updater.check()
        except Exception as exc:
            self.log(f"[更新] 检查失败：{exc}")
            return
        if info is None:
            if self.updater.last_error:
                self.log(f"[更新] {self.updater.last_error}")
            return
        # 「下次再说」记住过的版本不再打扰，直到出现更新的版本
        skipped = str(self._get("update.skipped_version", "") or "")
        if skipped and updater.parse_version(skipped) >= updater.parse_version(info.version):
            return
        self.log(f"[更新] 发现新版本 v{info.version}（当前 v{__version__}）")
        self.root.after(0, lambda: self._show_update_dialog(info))

    def _show_update_dialog(self, info) -> None:
        from .update_ui import UpdateDialog
        if self._update_dialog is not None:
            try:
                if self._update_dialog.top.winfo_exists():
                    return
            except Exception:
                pass
        self._update_dialog = UpdateDialog(
            self.root, info, self.updater,
            on_applied=self._restart_for_update,
            log=self.log,
            on_later=lambda: self._set("update.skipped_version", info.version),
        )

    def _restart_for_update(self) -> None:
        """更新完成后重启：优先用 run.bat（它会自己处理提权）。"""
        run_bat = Path(__file__).resolve().parent.parent / "run.bat"
        self.log("[更新] 正在重启 …")
        try:
            if run_bat.exists():
                subprocess.Popen(["cmd", "/c", str(run_bat)],
                                 cwd=str(run_bat.parent),
                                 creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
            else:
                winapi.relaunch_as_admin()
        except Exception as exc:
            self.log(f"[更新] 重启失败：{exc}，请手动重开")
            return
        self.shutdown()

    def _manual_check_update(self) -> None:
        """手动检查更新：忽略 skipped_version，结果一定告诉用户。

        和启动时的自动检查不冲突 —— 自动检查只在有新版本时弹窗，
        静默失败；手动检查一定会给反馈（已是最新 / 发现新版 / 失败）。
        """
        if getattr(self, "_upd_checking", False):
            return
        self._upd_checking = True
        self._uiq.put(lambda: self.ui.set_update_busy(True))
        self.log("[更新] 手动检查 …")
        # 手动检查视为「我主动想知道」，清掉之前压下的忽略项
        self._set("update.skipped_version", "")

        def run():
            try:
                info = self.updater.check()
                err = self.updater.last_error
            except Exception as exc:
                info, err = None, f"{type(exc).__name__}: {exc}"
            self._uiq.put(lambda: self._manual_check_done(info, err))

        threading.Thread(target=run, name="update-manual", daemon=True).start()

    def _manual_check_done(self, info, err: str) -> None:
        self._upd_checking = False
        self._uiq.put(lambda: self.ui.set_update_busy(False))

        if info is not None:
            self.log(f"[更新] 发现新版本 v{info.version}")
            self._show_update_dialog(info)
            return
        if err:
            self.log(f"[更新] 检查失败：{err}")
            from .update_ui import NoticeDialog
            NoticeDialog(
                self.root, "检查更新失败",
                f"{err}\n\n可能是网络问题，稍后再试。也可以到 GitHub Releases "
                f"页面手动下载最新版。", kind="fail")
            return
        self.log(f"[更新] 当前 v{__version__} 已是最新版本")
        from .update_ui import NoticeDialog
        NoticeDialog(
            self.root, "已是最新版本",
            f"当前版本 v{__version__}，没有可用的更新。", kind="ok")
