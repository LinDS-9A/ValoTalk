"""Web 模式下原生 Tk 置顶字幕窗的专用线程宿主。

背景：Web 壳是 PyWebView + WebView2(WinForms)，其 STA 线程在主界面线程上跑
Win32 消息循环。若在主界面线程再建 Tk root / 跑 Tk 事件循环，两套消息队列
会抢 Win32 消息，触发 COM 线程亲和性异常（InvalidCastException / E_NOINTERFACE）
把 Python 卡死。

做法：把原生 :class:`valotalk.overlay.Overlay` 放进一条独立 daemon 线程，
在该线程里自建隐藏 Tk root、构造 Toplevel 字幕窗并跑自己的 ``mainloop``。

线程安全要点：Tcl 解释器不属于线程间共享，**不能从别的线程直接调 ``root.after``
/ ``tk.call``**（会在 ``createcommand`` 上抢 Tcl 内部锁死等）。外部线程只把
请求丢进 Python 队列，由字幕线程在自己的 ``after`` 回调里取出、在所有者线程上
执行；需要回值的读取走队列 + 事件等待，超时回退到配置默认值。
"""
from __future__ import annotations

import queue
import threading

from .overlay import Overlay


class OverlayHost:
    """代理 :class:`Overlay`，把全部 Tk 操作封到专用线程上。

    对外暴露的方法/属性与旧 Tk 模式下的 ``self.overlay`` 对齐，
    App 各 Mixin 与 Web 桥接无需区分运行模式。
    """

    def __init__(self, cfg_get, cfg_set, on_moved=None) -> None:
        self._get = cfg_get
        self._set = cfg_set
        self.on_moved = on_moved
        self._root: object | None = None
        self._ov: Overlay | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._q: queue.Queue = queue.Queue()
        self._closing = False

    # ------------------------------------------------------------ 生命周期
    def start(self) -> bool:
        """拉起字幕线程。返回字幕窗是否就绪。"""
        self._thread = threading.Thread(
            target=self._run, name="overlay-tk", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        return self.is_alive()

    def _run(self) -> None:
        try:
            import tkinter as tk
            root = tk.Tk()
            root.withdraw()
            ov = Overlay(root, self._get, self._set)
            if not self._get("overlay.click_through", True):
                ov.bind_drag()
            ov.on_moved = self.on_moved
            self._root, self._ov = root, ov
            self._ready.set()
            self._drain()
            root.mainloop()
        except Exception:
            self._root, self._ov = None, None
            self._ready.set()
        # 注意：这里不能在所有者线程退出后再 root.destroy() —— Tcl 的异步句柄
        # 会在 MainThread GC 期被跨线程删除，触发 Tcl_AsyncDelete 崩溃。
        # 只 quit 退出 mainloop，root 对象留到进程退出时由解释器统一清理。

    def is_alive(self) -> bool:
        return self._ov is not None and self._root is not None and not self._closing

    def stop(self) -> None:
        """退出字幕线程。只 quit 退出 mainloop，不 destroy root（见 _run 注释）。"""
        if self._closing:
            return
        self._closing = True
        self._ov = None
        self._q.put(("_shutdown", (), None, None))
        t = self._thread
        if t is not None:
            t.join(timeout=1.5)

    # ------------------------------------------------------------ 请求队列
    def _drain(self) -> None:
        if self._closing:
            root = self._root
            if root is not None:
                try:
                    root.quit()
                except Exception:
                    pass
            return
        while True:
            try:
                method, args, box, ev = self._q.get_nowait()
            except queue.Empty:
                break
            if box is not None:
                res = self._exec(method, args)
                box["v"] = res
                ev.set()
            else:
                self._exec(method, args)
        self._root.after(120, self._drain)

    def _exec(self, method: str, args: tuple):
        # 主机级一次性命令：不走 self._ov（Overlay），在所有者线程直接执行。
        if method == "_pick_region":
            self._run_picker(args[0] if args else None)
            return None
        try:
            return getattr(self._ov, method)(*args)
        except Exception:
            return None

    def _post(self, method: str, *args) -> None:
        if self._closing or self._ov is None:
            return
        self._q.put((method, args, None, None))

    def _call(self, method: str, *args, timeout: float = 1.0):
        if self._closing or self._ov is None:
            return None
        box: dict = {}
        ev = threading.Event()
        self._q.put((method, args, box, ev))
        ev.wait(timeout)
        return box.get("v")

    # ------------------------------------------------------------ 内容
    def add(self, tag: str, text: str, original: str = "") -> None:
        self._post("add", tag, text, original)

    def clear(self) -> None:
        self._post("clear")

    def recent(self, n: int = 5) -> list:
        v = self._call("recent", n)
        return list(v) if v else []

    def preview(self, text: str = "") -> None:
        self._post("preview", text)

    # ------------------------------------------------------------ 字号 / 位置
    def set_font_size(self, size: int, save: bool = True) -> int:
        v = self._call("set_font_size", size, save)
        if v is not None:
            return int(v)
        return int(self._get("overlay.font_size", 19) or 19)

    def font_size(self) -> int:
        v = self._call("font_size")
        if v is not None:
            return int(v)
        return int(self._get("overlay.font_size", 19) or 19)

    def move_by(self, dx: int = 0, dy: int = 0, save: bool = True) -> tuple[int, int]:
        v = self._call("move_by", dx, dy, save)
        if v:
            return int(v[0]), int(v[1])
        return (int(self._get("overlay.x", -1) or -1),
                int(self._get("overlay.y", -1) or -1))

    def nudge_up(self, step: int = 20) -> None:
        self._post("nudge_up", step)

    def nudge_down(self, step: int = 20) -> None:
        self._post("nudge_down", step)

    def nudge_left(self, step: int = 20) -> None:
        self._post("nudge_left", step)

    def nudge_right(self, step: int = 20) -> None:
        self._post("nudge_right", step)

    def reset_position(self) -> None:
        self._post("reset_position")

    def bind_drag(self) -> None:
        self._post("bind_drag")

    def set_click_through(self, enabled: bool) -> None:
        self._post("set_click_through", enabled)

    def toggle_click_through(self) -> None:
        self._post("toggle_click_through")

    # ------------------------------------------------------------ 区域框选
    def pick_region(self, on_done=None) -> None:
        """起一次性全屏选区弹窗（所有者线程内创建/销毁 Toplevel）。

        ``on_done(region)`` 在所有者线程回调：region 为 ``[x1,y1,x2,y2]``，
        取消或选区过小则回传 ``None``。
        """
        if self._closing or self._root is None:
            return
        self._q.put(("_pick_region", (on_done,), None, None))

    def _run_picker(self, on_done) -> None:
        root = self._root
        if root is None:
            return
        import tkinter as tk

        top = tk.Toplevel(root)
        top.attributes("-fullscreen", True)
        top.attributes("-alpha", 0.30)
        top.attributes("-topmost", True)
        top.configure(bg="black")
        top.config(cursor="crosshair")
        cv = tk.Canvas(top, bg="black", highlightthickness=0)
        cv.pack(fill="both", expand=True)
        sw = top.winfo_screenwidth()
        cv.create_text(
            sw // 2, 60,
            text="拖一个框住左下角聊天框的矩形（Esc 取消）",
            fill="#7DD3FC", font=("Microsoft YaHei UI", 26, "bold"))

        state = {"sx": 0, "sy": 0, "cx": 0, "cy": 0, "rect": None}

        def finish(region) -> None:
            try:
                top.destroy()
            except Exception:
                pass
            if on_done is not None:
                try:
                    on_done(region)
                except Exception:
                    pass

        def press(e):
            state["sx"], state["sy"] = e.x_root, e.y_root
            state["cx"], state["cy"] = e.x, e.y
            state["rect"] = cv.create_rectangle(
                e.x, e.y, e.x, e.y, outline="#34d399", width=3)

        def drag(e):
            if state["rect"]:
                cv.coords(state["rect"], state["cx"], state["cy"], e.x, e.y)

        def release(e):
            x1, y1 = min(state["sx"], e.x_root), min(state["sy"], e.y_root)
            x2, y2 = max(state["sx"], e.x_root), max(state["sy"], e.y_root)
            if x2 - x1 > 40 and y2 - y1 > 30:
                finish([int(x1), int(y1), int(x2), int(y2)])
            else:
                finish(None)

        def cancel(_e=None):
            finish(None)

        cv.bind("<ButtonPress-1>", press)
        cv.bind("<B1-Motion>", drag)
        cv.bind("<ButtonRelease-1>", release)
        top.bind("<Escape>", cancel)

    @property
    def x(self) -> int:
        if self._ov is not None:
            return self._ov.x
        return int(self._get("overlay.x", -1) or -1)

    @property
    def y(self) -> int:
        if self._ov is not None:
            return self._ov.y
        return int(self._get("overlay.y", -1) or -1)
