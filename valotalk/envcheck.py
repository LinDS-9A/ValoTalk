"""运行环境检查：Python 版本 + 关键依赖。

为什么要有这个：装依赖失败时报的是
`No matching distribution found for onnxruntime` 这种话，
用户根本看不出问题出在「Python 版本太新」。与其让人对着一堆 pip 输出猜，
不如启动时直接告诉他现在是什么版本、该装什么。

两个用途：
  · 启动前拦一次（`app.main()` 里），版本不对就弹窗说清楚，别让半截异常糊一脸
  · 「关于」页显示当前 Python 版本和状态

依赖真的起不来时还能用环境变量强开：
  set VALOTALK_ALLOW_UNSUPPORTED_PY=1
"""
from __future__ import annotations

import ctypes
import os
import sys
import winreg

__all__ = [
    "MIN_MINOR", "MAX_MINOR", "python_state", "python_problem",
    "missing_deps", "optional_deps", "describe_python",
    "show_blocking_dialog", "DOWNLOAD_URL",
    "DOTNET_MIN_RELEASE", "runtime_problem", "native_error_dialog",
]

# 3.10 ~ 3.14。
# 上界不是拍脑袋：onnxruntime 目前只发到 cp314 轮子，3.15 上 pip 装到最后一步
# 必失败；ctranslate2 反而有 cp315，所以「看起来能装」，坑更深。
MIN_MINOR = 10
MAX_MINOR = 14

DOWNLOAD_URL = "https://www.python.org/downloads/release/python-3139/"

# 缺了这些就没法跑；名字是 import 名，不是 pip 名
REQUIRED_IMPORTS = (    "numpy",
    ("requests", "requests"),
    ("soundcard", "soundcard"),
    ("faster_whisper", "faster-whisper"),
    ("edge_tts", "edge-tts"),
    ("mss", "mss"),
    ("cv2", "opencv-python-headless"),
    ("onnxruntime", "onnxruntime"),
    ("miniaudio", "miniaudio"),
    ("PIL", "Pillow"),
)

# 可选依赖：缺了对应功能降级，不拦启动。(import 名, 功能说明)
OPTIONAL_IMPORTS = (
    ("qrcode", "qrcode（手机遥控二维码）"),
    ("pystray", "pystray（系统托盘）"),
    ("pycaw", "pycaw（进程声音过滤）"),
    ("sounddevice", "sounddevice（TTS 备用播放）"),
    ("soundfile", "soundfile（TTS 备用解码）"),
    ("winrt", "winrt（Windows 原生 OCR）"),
)


def python_state(vi: tuple[int, int] | None = None) -> str:
    """'ok' / 'too_old' / 'too_new' —— 纯函数，方便测。"""
    if vi is None:
        vi = sys.version_info[:2]
    major, minor = int(vi[0]), int(vi[1])
    if major != 3:
        return "too_old" if major < 3 else "too_new"
    if minor < MIN_MINOR:
        return "too_old"
    if minor > MAX_MINOR:
        return "too_new"
    return "ok"


def describe_python() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def python_problem(vi: tuple[int, int] | None = None) -> str:
    """没问题返回空串；有问题返回一段能直接给用户看的话。"""
    if vi is None:
        vi = sys.version_info[:2]
    state = python_state(vi)
    if state == "ok":
        return ""
    cur = f"{int(vi[0])}.{int(vi[1])}"
    if state == "too_old":
        return (
            f"当前 Python {cur}，太旧了（需要 3.{MIN_MINOR} ~ 3.{MAX_MINOR}）。\n\n"
            f"装个 Python 3.13，然后删掉项目里的 .venv 目录，\n"
            f"双击 setup.ps1 重装一遍即可。"
        )
    return (
        f"当前 Python {cur} 太新了，装不了依赖（需要 3.{MIN_MINOR} ~ 3.{MAX_MINOR}）。\n\n"
        f"原因：onnxruntime 目前只提供到 cp314 的安装包，\n"
        f"3.{MAX_MINOR + 1} 上 pip 装到最后一步会报\n"
        f"「No matching distribution found for onnxruntime」。\n\n"
        f"换成 Python 3.13 即可：删掉项目里的 .venv 目录 →\n"
        f"装 Python 3.13 → 双击 setup.ps1 重装一遍。"
    )


def _imports_missing(imports) -> list[str]:
    missing: list[str] = []
    for item in imports:
        if isinstance(item, tuple):
            mod, label = item
        else:
            mod, label = item, item
        try:
            __import__(mod)
        except Exception:
            missing.append(label)
    return missing


def missing_deps() -> list[str]:
    """返回缺失的必需依赖 pip 包名（不是 import 名）。缺了这些没法跑。"""
    return _imports_missing(REQUIRED_IMPORTS)


def optional_deps() -> list[str]:
    """返回缺失的可选依赖说明。缺了对应功能降级，不拦启动。"""
    return _imports_missing(OPTIONAL_IMPORTS)


def show_blocking_dialog(message: str, title: str = "Python 版本不支持") -> None:
    """弹一个模态窗说清楚，顺便给个「打开下载页」的按钮。

    用 tkinter，因为这时候还没窗口；canvas 什么的都不该指望。
    """
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        text = (
            message
            + "\n\n当前解释器：\n  " + sys.executable
            + "\n\n要我现在打开 Python 下载页吗？"
        )
        try:
            want = messagebox.askyesno(title, text, parent=root)
        except Exception:
            want = False
        if want:
            import webbrowser
            webbrowser.open(DOWNLOAD_URL)
        root.destroy()
    except Exception:
        # 没有图形环境（比如在 ssh 里跑）就退回控制台
        print("[环境检查] " + message, file=sys.stderr)
        print(f"  当前解释器：{sys.executable}", file=sys.stderr)
        print(f"  Python 下载：{DOWNLOAD_URL}", file=sys.stderr)


def check_or_exit(*, allow_env: str = "VALOTALK_ALLOW_UNSUPPORTED_PY") -> bool:
    """启动前调用：版本不对就弹窗并返回 False（调用方负责退出）。"""
    problem = python_problem()
    if not problem:
        return True
    if os.environ.get(allow_env) == "1":
        print("[环境检查] 版本不受支持，但你设了 " + allow_env + "=1，继续启动", file=sys.stderr)
        return True
    show_blocking_dialog(problem)
    return False


# ---------------- pythonnet / .NET Framework 运行时探测 ----------------
#
# 打包版用 PyWebView(edgechromium) → pythonnet 3.x(netfx) 加载系统 .NET Framework。
# 干净机器上常见三类启动即崩：
#   · 下载的 zip 带 MOTW 隔离标记（Zone.Identifier ADS），托管 DLL 被拦；
#   · 安装包被杀毒软件隔离，Python.Runtime.dll 缺失或被删；
#   · 系统 .NET Framework 低于 4.7.2，程序集类型解析不出来。
# 这些问题在 import webview 阶段直接抛 traceback，普通用户看不懂，这里提前拦下来
# 给一段中文说明，而不是扔一个 Unhandled exception 窗口。

# .NET Framework 4.7.2 的 Release 号；4.8 = 528040。
DOTNET_MIN_RELEASE = 461808


def _dotnet_release() -> int | None:
    """读系统 .NET Framework Release 号；查不到返回 None。"""
    try:
        # 64 位视图，避免 32 位进程被重定向到 Wow6432Node
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full",
            0,
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        )
        try:
            val, _ = winreg.QueryValueEx(key, "Release")
            return int(val)
        finally:
            winreg.CloseKey(key)
    except Exception:
        return None


def _runtime_dll_path() -> str:
    """打包后 Python.Runtime.dll 的路径；源码环境返回空串。"""
    if not getattr(sys, "frozen", False):
        return ""
    meipass = getattr(sys, "_MEIPASS", None)
    if not meipass:
        return ""
    return os.path.join(meipass, "pythonnet", "runtime", "Python.Runtime.dll")


def runtime_problem() -> str:
    """返回空串表示运行时就绪；否则返回一段能直接给用户看的中文说明。

    只在打包版强制校验程序集存在性与 .NET 版本；源码环境由 pip 环境保证，
    缺了依赖会走 missing_deps 的那套提示。
    """
    if not getattr(sys, "frozen", False):
        return ""

    dll = _runtime_dll_path()
    if dll:
        if not os.path.exists(dll) or os.path.getsize(dll) < 100_000:
            return (
                "程序集文件缺失或不完整（Python.Runtime.dll）。\n\n"
                "通常是安装包被杀毒软件拦截/隔离，或解压不完整。\n"
                "请先在杀毒软件隔离区恢复被删的文件，然后重新完整下载并解压到本地文件夹再运行；\n"
                "不要在压缩包内直接双击 exe。"
            )

    rel = _dotnet_release()
    if rel is not None and rel < DOTNET_MIN_RELEASE:
        return (
            "系统 .NET Framework 版本过低（需要 4.7.2 以上，建议安装 4.8）。\n\n"
            "请到微软官网下载并安装 .NET Framework 4.8 离线包，重启电脑后再启动本程序。"
        )
    return ""


def native_error_dialog(title: str, message: str) -> None:
    """用 Win32 MessageBoxW 弹一个错误框；零依赖，启动早期就能用。

    不启 Tk、不碰 webview/clr，避免在运行时还没就绪时又踩一次导入崩溃。
    """
    try:
        user32 = ctypes.windll.user32
        MB_OK = 0x00000000
        MB_ICONERROR = 0x00000010
        MB_TOPMOST = 0x00040000
        user32.MessageBoxW.argtypes = [
            ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        user32.MessageBoxW.restype = ctypes.c_int
        user32.MessageBoxW(None, message, title,
                           MB_OK | MB_ICONERROR | MB_TOPMOST)
    except Exception:
        print(f"[环境检查] {title}: {message}", file=sys.stderr)