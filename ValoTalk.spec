# -*- mode: python ; coding: utf-8 -*-
# ValoTalk 打包配置（Web 界面 / PyWebView 入口）
# 产出单文件夹（onedir 模式，启动快），含全部依赖。

import os

ROOT = os.path.abspath(".")

a = Analysis(
    ["launcher_web.py"],
    pathex=[ROOT],
    binaries=[],
    datas=[
        # 资源文件（背景图、赞助码、群二维码、感谢名单、图标）
        ("valotalk/assets", "valotalk/assets"),
        # Web 界面静态资源（index.html / app.js / style.css / web/assets）
        ("valotalk/web", "valotalk/web"),
        # 整个 valotalk 包（保证 __main__.py 的相对导入能找到包）
        ("valotalk", "valotalk"),
    ],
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
        "bottle", "proxy_tools", "pythonnet", "typing_extensions",
        # 系统托盘（懒加载，必须显式声明）
        "pystray", "pystray._win32",
        # 项目内部模块
        "valotalk", "valotalk.app", "valotalk.app_about",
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
    ],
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
