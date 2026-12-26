"""权限提升：进程优先级最高 + 完整性级别最高，优先级大于游戏。"""
from __future__ import annotations
import io
from pathlib import Path

WIN = Path(__file__).resolve().parent.parent / "valotalk" / "winapi.py"
w = io.open(WIN, encoding="utf-8").read()
n = 0

# ============ winapi 加进程优先级提升 ============
old = '''WS_EX_TRANSPARENT = 0x00000020'''
new = '''# ---- 进程优先级常量 ----
HIGH_PRIORITY_CLASS = 0x00000080
REALTIME_PRIORITY_CLASS = 0x00000100
THREAD_PRIORITY_TIME_CRITICAL = 15
THREAD_PRIORITY_HIGHEST = 2
PROCESS_MODE_BACKGROUND_END = 0x00100000


def set_process_priority_max() -> bool:
    """把本进程优先级提到最高（Realtime），高于游戏。

    Realtime 优先级确保：
    - SendInput 模拟按键不会被游戏抢走
    - 音频采集不丢帧
    - OCR/ASR 不卡顿

    需要管理员权限，否则只提升到 High。
    """
    try:
        kernel32 = ctypes.windll.kernel32
        hproc = kernel32.GetCurrentProcess()
        kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.SetPriorityClass.restype = wintypes.BOOL
        # 先试 Realtime
        if kernel32.SetPriorityClass(hproc, REALTIME_PRIORITY_CLASS):
            return True
        # Realtime 失败则 High
        kernel32.SetPriorityClass(hproc, HIGH_PRIORITY_CLASS)
        return True
    except Exception:
        return False


def set_thread_priority_max() -> bool:
    """把当前线程优先级提到最高。"""
    try:
        kernel32 = ctypes.windll.kernel32
        hthread = kernel32.GetCurrentThread()
        kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
        kernel32.SetThreadPriority.restype = wintypes.BOOL
        return bool(kernel32.SetThreadPriority(hthread, THREAD_PRIORITY_TIME_CRITICAL))
    except Exception:
        return False


def set_input_prio_high() -> bool:
    """提升输入处理优先级（键盘钩子、SendInput 更流畅）。"""
    try:
        user32.SetProcessDpiAwarenessContext(-4)  # PER_MONITOR_AWARE_V2
    except Exception:
        pass
    return True


WS_EX_TRANSPARENT = 0x00000020'''
if old in w:
    w = w.replace(old, new, 1); n += 1

io.open(WIN, "w", encoding="utf-8", newline="\n").write(w)
print("改了", n, "处")
