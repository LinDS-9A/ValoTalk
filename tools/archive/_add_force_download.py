"""首次启动流程：VB-CABLE 检测 + 模型强制下载（带进度）。

规则：
1. VB-CABLE 没装 → 弹窗引导下载（但不阻塞，用户可以先用别的功能）
2. 模型没下载 → 强制下载，日志显示进度，下载完成前「开始」按钮禁用
"""
from __future__ import annotations
import io
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "valotalk" / "app.py"
a = io.open(APP, encoding="utf-8").read()
n = 0

# ============ 1) 改 _first_run_check：模型没下载就强制下载 ============
old = '''    def _first_run_check(self) -> None:
        """首次启动自动检测：VB-CABLE + 自动配置设备。"""
        try:
            outs = capture.list_outputs()
            virt = capture.list_virtual_outputs()
        except Exception:
            return

        # 1) 检测 VB-CABLE
        has_cable = any("cable" in (o.get("name") or "").lower()
                        for o in outs)
        if not has_cable:
            self._warn_no_vbcable()
            return

        # 2) 有 VB-CABLE → 自动配置设备（如果没配过）
        need_config = not self._get("audio.game_output_device", "")
        if need_config:
            self.log("[首次启动] 检测到 VB-CABLE，自动配置设备…")
            self._device_selfcheck()
        else:
            self.log("[首次启动] VB-CABLE 已安装 ✅")'''
new = '''    def _first_run_check(self) -> None:
        """首次启动：VB-CABLE 检测 + 模型强制下载。"""
        # ---- 1) VB-CABLE 检测 ----
        try:
            outs = capture.list_outputs()
            has_cable = any("cable" in (o.get("name") or "").lower()
                            for o in outs)
        except Exception:
            has_cable = False
        if not has_cable:
            self._warn_no_vbcable()
        else:
            self.log("[启动] VB-CABLE 已安装 ✅")
            # 自动配置设备（如果没配过）
            if not self._get("audio.game_output_device", ""):
                self.log("[启动] 自动配置设备…")
                self._device_selfcheck()

        # ---- 2) 模型检测：没下载就强制下载 ----
        from .asr import WhisperASR
        model_size = str(self._get("asr.model", "small") or "small")
        model_dir = Path(self._get("asr.download_root", "models") or "models")
        model_path = model_dir / ("models--Systran--faster-whisper-" + model_size)

        if model_path.exists():
            self.log(f"[启动] 语音识别模型 {model_size} 已就绪 ✅")
            return

        # 模型没下载 → 强制下载
        self._force_model_download(model_size, model_dir)'''
if old in a:
    a = a.replace(old, new, 1); n += 1

# ============ 2) 加 _force_model_download 方法 ============
old2 = '''    def _warn_no_vbcable(self) -> None:'''
new2 = '''    def _force_model_download(self, model_size: str, model_dir) -> None:
        """强制下载模型，显示进度。下载完成前禁止点「开始」。"""
        self.log(f"[启动] 语音识别模型 {model_size} 未下载，正在下载（约 200MB）…")
        self.log("[启动] 首次下载需要 1~3 分钟，下载完成前无法开始运行。")
        self._ui_state("● 下载模型中…", "#f59e0b")

        # 禁用开始按钮
        if hasattr(self, "btn_start"):
            try:
                self.btn_start.set_enabled(False)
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
            if hasattr(self, "btn_start"):
                try:
                    self.btn_start.set_enabled(True)
                except Exception:
                    pass

        except Exception as e:
            self.log(f"[下载] ❌ 模型下载失败: {e}")
            self.log("[下载] 请检查网络后重新启动程序。")
            self._ui_state("● 模型下载失败", "#f87171")

    def _warn_no_vbcable(self) -> None:'''
if old2 in a:
    a = a.replace(old2, new2, 1); n += 1

io.open(APP, "w", encoding="utf-8", newline="\n").write(a)
print(f"改了 {n} 处")
