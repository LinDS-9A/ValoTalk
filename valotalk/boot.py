"""启动早期守卫：解锁下载隔离标记 + 运行时前置探测。

必须在 ``import webview / valotalk.web_app`` 之前调用（见 ``launcher_web.py``）。
这里只碰标准库和 Win32 ctypes，不导入任何第三方运行时，避免在还没就绪时
先踩一次 pythonnet / WebView2 导入崩溃。
"""
from __future__ import annotations

import ctypes
import os
import sys

from . import envcheck

# 隔离标记备用数据流（Zone.Identifier），浏览器下载的 zip 解压后文件会带上。
_ZONE_ADS = ":Zone.Identifier:$DATA"


def _unblock_path(path: str) -> None:
    """删掉单个文件的 Zone.Identifier 备用数据流；没有就静默忽略。"""
    try:
        ctypes.windll.kernel32.DeleteFileW.argtypes = [ctypes.c_wchar_p]
        ctypes.windll.kernel32.DeleteFileW.restype = ctypes.c_int
        ctypes.windll.kernel32.DeleteFileW(path + _ZONE_ADS)
    except Exception:
        pass


def unblock_motw(*roots: str) -> None:
    """遍历目录树，解除所有文件的下载隔离标记（MOTW）。

    打包后根目录是 exe 所在目录，运行时程序集在 ``_internal``（sys._MEIPASS）下。
    托管 DLL 带隔离标记时，.NET CLR 加载会被拦，报
    ``Failed to resolve Python.Runtime.Loader.Initialize``。
    """
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                _unblock_path(os.path.join(dirpath, name))


def early_guard() -> bool:
    """启动早期守卫：先解锁隔离标记，再探测运行时。

    返回 True 表示可以继续启动；False 表示已弹错误框、调用方应直接退出。
    """
    # 收集要解锁的目录：exe 所在目录 + PyInstaller 运行时目录。
    roots: list[str] = []
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    roots.append(exe_dir)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(meipass)

    try:
        unblock_motw(*roots)
    except Exception:
        # 解锁失败不致命，后面探测/导入仍会兜底；别在这里崩。
        pass

    problem = envcheck.runtime_problem()
    if problem:
        envcheck.native_error_dialog("ValoTalk 无法启动", problem)
        return False
    return True
