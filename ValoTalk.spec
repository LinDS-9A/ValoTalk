# -*- mode: python ; coding: utf-8 -*-
# ValoTalk 打包配置（Web 界面 / PyWebView 入口）
# 产出单文件夹（onedir 模式，启动快），含全部依赖。

import os

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = os.path.abspath(".")

# pythonnet / clr_loader 的运行时程序集与纯 Python 模块整包收集：
# 避免某些 PyInstaller 版本只收了 hiddenimports、漏掉 runtime 目录里的 DLL。
_pnet_bin, _pnet_data, _pnet_hid = collect_all("pythonnet")
_clr_bin, _clr_data, _clr_hid = collect_all("clr_loader")

# faster_whisper / rapidocr 不仅是纯 Python 模块，包内还带数据文件
# （silero_vad_v6.onnx 语音分段模型、OCR 三个 onnx + yaml 配置）。
# 只写 hiddenimports 不会把这些 .onnx 收进包，运行时 VAD 加载模型失败、
# 被分段器静默吞掉，表现为「开始后零日志、不出字幕」。必须 collect_all 整包收。
_fw_bin, _fw_data0, _fw_hid = collect_all("faster_whisper")
_ro_bin, _ro_data0, _ro_hid = collect_all("rapidocr")
# 双保险：显式把包内数据文件（.onnx / .yaml）列入 datas，避免个别 PyInstaller
# 版本把资源只归到 binaries、漏收配置文件。
_fw_data = collect_data_files("faster_whisper")
_ro_data = collect_data_files("rapidocr")

a = Analysis(
    ["launcher_web.py"],
    pathex=[ROOT],
    binaries=_pnet_bin + _clr_bin + _fw_bin + _ro_bin,
    datas=[
        # 资源文件（背景图、赞助码、群二维码、感谢名单、图标）
        ("valotalk/assets", "valotalk/assets"),
        # Web 界面静态资源（index.html / app.js / style.css / web/assets）
        ("valotalk/web", "valotalk/web"),
        # 整个 valotalk 包（保证 __main__.py 的相对导入能找到包）
        ("valotalk", "valotalk"),
        # 兜底解锁脚本：MOTW 被拦时手动双击运行
        ("unblock.bat", "."),
    ] + _pnet_data + _clr_data + _fw_data + _ro_data,
    hiddenimports=[
        # tkinter 系列（字幕置顶原生窗仍跑在 Tk 线程里，不能去掉）
        "tkinter", "tkinter.font", "tkinter.ttk",
        # PIL
        "PIL", "PIL.Image", "PIL.ImageTk", "PIL.ImageFilter",
        "PIL.ImageDraw", "PIL.ImageColor",
        # 音频
        "soundcard", "sounddevice", "miniaudio",
        "numpy",
        # 网络
        "requests", "urllib3", "certifi", "charset_normalizer",
        # ASR
        "faster_whisper",
        # OCR
        "rapidocr", "onnxruntime",
        # TTS
        "edge_tts",
        # 截屏
        "mss",
        # 图像
        "cv2",
        # 二维码
        "qrcode",
        # PyWebView / WebView2（edgechromium 后端）
        "webview", "webview.platforms.edgechromium",
        "bottle", "proxy_tools", "pythonnet", "clr_loader", "typing_extensions",
        # 系统托盘（懒加载，必须显式声明）
        "pystray", "pystray._win32",
        # 项目内部模块
        "valotalk", "valotalk.boot", "valotalk.neterr", "valotalk.app", "valotalk.app_about",
        "valotalk.app_chrome", "valotalk.app_hotkeys", "valotalk.app_lifecycle",
        "valotalk.app_update",
        "valotalk.app_profiles", "valotalk.app_remote", "valotalk.app_settings",
        "valotalk.app_tray", "valotalk.app_uibus", "valotalk.app_view",
        "valotalk.app_workers", "valotalk.job",
        "valotalk.asr", "valotalk.asr_cloud",
        "valotalk.audio_filter", "valotalk.callouts", "valotalk.capture",
        "valotalk.config", "valotalk.envcheck", "valotalk.ocr",
        "valotalk.overlay", "valotalk.overlay_host", "valotalk.profiles",
        "valotalk.remote", "valotalk.team_filter", "valotalk.terms",
        "valotalk.translate", "valotalk.ui_port", "valotalk.voice_catalog",
        "valotalk.tts", "valotalk.ui_theme", "valotalk.updater",
        "valotalk.update_ui", "valotalk.web_app", "valotalk.winapi",
    ] + _pnet_hid + _clr_hid + _fw_hid + _ro_hid,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 排除不需要的大模块
        "matplotlib", "scipy", "pandas", "torch", "transformers",
        "IPython", "jupyter", "notebook", "pytest", "setuptools",
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ValoTalk",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # 无控制台窗口（纯 GUI）
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=True,         # 自动请求管理员权限（模拟按键需要）
    icon="valotalk/assets/icon.ico",  # 程序图标
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ValoTalk",
)
