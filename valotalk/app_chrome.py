"""App 的「窗口装饰 / 可滚动容器 / 底部 Dock / 页面切换 / 整树重绘」UI 框架（混入类）。

方法只通过 ``self`` 访问 App 上的状态与控件；由 ``app.App`` 多继承混入。
"""
from __future__ import annotations

import tkinter as tk

from PIL import Image, ImageDraw, ImageTk, ImageColor

from . import ui_theme as ui, winapi


def _render_dock_icon(key: str, color: str) -> ImageTk.PhotoImage:
    """用 PIL 超采样平滑绘制一枚 dock 图标，返回 24×24 透明底 PhotoImage。

    Tk Canvas 原生线条/椭圆不抗锯齿，小尺寸下会发毛、像像素块；
    先在 4 倍画布上画好再 LANCZOS 缩回，边缘就是平滑的。
    """
    S = 4
    U = 24
    img = Image.new("RGBA", (U * S, U * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink = ImageColor.getrgb(color) + (255,)
    sw = 3 * S

    def P(x: float, y: float) -> tuple[int, int]:
        return (x * S, y * S)

    if key == "home":
        d.line([P(4.5, 12.5), P(12, 5), P(19.5, 12.5)],
               fill=ink, width=sw, joint="curve")
        d.line([P(7, 12), P(7, 18.5), P(17, 18.5), P(17, 12)],
               fill=ink, width=sw, joint="curve")
    elif key == "cfg":
        for dy, kx in ((7.0, -3.6), (12.0, 3.6), (17.0, -1.6)):
            d.line([P(4, dy), P(20, dy)], fill=ink, width=sw)
            r = 2.9 * S
            d.ellipse([P(kx, dy)[0] - r, P(kx, dy)[1] - r,
                       P(kx, dy)[0] + r, P(kx, dy)[1] + r], fill=ink)
    else:
        d.ellipse([P(5, 5), P(19, 19)], outline=ink, width=sw)
        d.ellipse([P(10.8, 8.6), P(13.2, 11.4)], fill=ink)
        d.line([P(12, 12.6), P(12, 18)], fill=ink, width=sw)

    img = img.resize((U, U), Image.LANCZOS)
    return ImageTk.PhotoImage(img)


class ChromeMixin:
    # 由 App 注入的状态/控件（仅声明，便于阅读）：
    #   self._get / self.root / self.dock / self._dock_w
    #   self._hover_key / self._current_page / self._page_canvas
    #   self.page_home / self.page_cfg / self.page_about
    #   self._win_btns / self._is_maximized / self._restore_geo
    #   self._round_hwnd / self._bg_photo

    # 三个页签：主页 / 配置 / 关于。图标全用 Canvas 画（不依赖字体图标，
    # 换台没有 emoji 字体的机器也不会变成方块）。
    DOCK_ITEMS = (("home", "主页"), ("cfg", "配置"), ("about", "关于"))

    def _apply_win_radius(self) -> None:
        """按当前尺寸重裁窗口圆角（SetWindowRgn 不会跟着 resize）。

        ⚠️ 必须按尺寸去重：SetWindowRgn 本身会触发 <Configure>，
        不去重就是「裁 → Configure → 再裁 → …」死循环，窗口会被搞成
        最小化坐标 (-32000,-32000)。
        """
        if not self._get("ui.win_radius", True):
            return
        try:
            hwnd = getattr(self, "_round_hwnd", 0)
            if not hwnd:
                return
            if getattr(self, "_is_maximized", False):
                return
            size = (self.root.winfo_width(), self.root.winfo_height())
            if size[0] < 100 or size[1] < 100:
                return
            if size == getattr(self, "_last_region_size", None):
                return                      # 尺寸没变，别重复裁
            self._last_region_size = size
            if not hasattr(self, "_dpi_scale"):
                self._dpi_scale = self.root.winfo_fpixels("1i") / 96.0
            winapi.round_window_region(hwnd, ui.WIN_RADIUS, self._dpi_scale)
        except Exception:
            pass

    # ============================================================ 窗口控制
    def _bind_resize_edges(self) -> None:
        """自绘窗口的边缘拖拽调整大小。

        为什么需要：去标题栏时连 WS_THICKFRAME 一起摘了（它会画那圈
        7px 深色边框），系统的边缘 resize 就没了。这里在 root 上监听
        鼠标，靠近边缘 6px 时换光标、按住拖动时改 geometry。

        只处理四条边和四个角，中间区域交给各自的控件。
        """
        edge = 6
        state = {"mode": None, "x": 0, "y": 0, "w": 0, "h": 0,
                 "px": 0, "py": 0}

        CURSORS = {
            "l": "size_we", "r": "size_we", "t": "size_ns", "b": "size_ns",
            "tl": "size_nw_se", "br": "size_nw_se",
            "tr": "size_ne_sw", "bl": "size_ne_sw",
            "": "arrow",
        }

        def _hit(e):
            """判断鼠标在哪个边缘/角落上。"""
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            x, y = e.x, e.y
            if x < 0 or y < 0 or x > w or y > h:
                return ""
            on_l = x <= edge
            on_r = x >= w - edge
            on_t = y <= edge
            on_b = y >= h - edge
            if on_t and on_l:
                return "tl"
            if on_t and on_r:
                return "tr"
            if on_b and on_l:
                return "bl"
            if on_b and on_r:
                return "br"
            if on_l:
                return "l"
            if on_r:
                return "r"
            if on_t:
                return "t"
            if on_b:
                return "b"
            return ""

        def _motion(e):
            mode = _hit(e)
            # ★ 只在 cursor 变了才 configure：每次都改 cursor 会触发 Tk
            #   重新计算布局，拖动时就是 60 次/秒的白做
            cur = CURSORS.get(mode, "arrow")
            if cur != getattr(state, "_cursor", None):
                state["_cursor"] = cur
                try:
                    self.root.configure(cursor=cur)
                except Exception:
                    pass
            if state["mode"]:
                # 正在拖边缘
                dx = e.x_root - state["px"]
                dy = e.y_root - state["py"]
                x, y, w, h = state["x"], state["y"], state["w"], state["h"]
                m = state["mode"]
                min_w, min_h = 880, 660
                if "l" in m:
                    nw = max(min_w, w - dx)
                    x = x + (w - nw)
                    w = nw
                if "r" in m:
                    w = max(min_w, w + dx)
                if "t" in m:
                    nh = max(min_h, h - dy)
                    y = y + (h - nh)
                    h = nh
                if "b" in m:
                    h = max(min_h, h + dy)
                # ★ resize 时设 _aspect_busy：防止 _lock_aspect 收到
                #   <Configure> 后又强行改 geometry，造成两边互相拉扯
                self._aspect_busy = True
                try:
                    self.root.geometry(f"{w}x{h}+{x}+{y}")
                finally:
                    self.root.after(10, self._clear_aspect_busy)
                state.update(w=w, h=h, x=x, y=y,
                             px=e.x_root, py=e.y_root)

        def _press(e):
            # ★ 只处理 root 本身的边缘事件。子控件（滚动条、按钮等）的
            #   ButtonPress 会冒泡到 root，以前拖滚动条就会被当成缩放。
            if getattr(e, "widget", None) is not self.root:
                state["mode"] = None
                return
            mode = _hit(e)
            if not mode:
                return
            state.update(mode=mode,
                         x=self.root.winfo_x(), y=self.root.winfo_y(),
                         w=self.root.winfo_width(),
                         h=self.root.winfo_height(),
                         px=e.x_root, py=e.y_root)

        def _release(_e=None):
            state["mode"] = None
            state["_cursor"] = "arrow"
            try:
                self.root.configure(cursor="arrow")
            except Exception:
                pass

        self.root.bind("<Motion>", _motion, add="+")
        self.root.bind("<ButtonPress-1>", _press, add="+")
        self.root.bind("<ButtonRelease-1>", _release, add="+")

    def _clear_aspect_busy(self) -> None:
        """4:3 锁定的防递归标记，隔一轮再放开。"""
        self._aspect_busy = False

    def _safe_native_drag(self, hwnd: int) -> None:
        """安全启动 Windows 原生窗口拖拽。

        ReleaseCapture + WM_NCLBUTTONDOWN(HTCAPTION) 是拖无边框窗口的
        标准做法：系统整体移动窗口，内容自动跟手，不触发 <Configure>。
        但 SendMessageW 是阻塞调用（进入 OS 模态循环直到松开鼠标），
        所以必须在 after() 回调里调，不能在 <Button-1> 处理器里直接调
        （ReleaseCapture 会释放 Tk 的鼠标捕获，导致鼠标卡死、程序崩溃）。
        """
        try:
            winapi.native_move(hwnd)
        except Exception:
            # 原生拖拽失败 → 回退到 geometry 方式
            # （_drag_start 的 except 分支只处理 hwnd 获取失败，
            #   native_move 失败在这里兜住）
            pass

    def _minimize(self) -> None:
        """最小化。去标题栏后系统按钮没了，走 Win32 而不是 tk 的 iconify，
        因为 tk 的 iconify 在无标题栏窗口上偶尔会把窗口藏到桌面之外。"""
        try:
            hwnd = winapi.top_level_hwnd(self.root)
            winapi.user32.ShowWindow(winapi.wintypes.HWND(hwnd), 6)  # SW_MINIMIZE
        except Exception:
            try:
                self.root.iconify()
            except Exception:
                pass

    def _toggle_maximize(self) -> None:
        """最大化 / 还原。最大化时按「可用区域」算，别盖住任务栏。"""
        try:
            if self._is_maximized:
                self.root.geometry(self._restore_geo or "960x720+120+80")
                self._is_maximized = False
                btns = getattr(self, "_win_btns", [])
                if btns:
                    btns[1]._kind = "max"
                    btns[1]._draw()
                # 还原后尺寸变了，清掉去重标记才会重新裁圆角
                self._last_region_size = None
                self.root.after(80, self._apply_win_radius)
            else:
                self._restore_geo = self.root.geometry()
                # 最大化时撤掉圆角：贴满屏幕还带圆角会露背景，很难看
                try:
                    winapi.round_window_region(
                        getattr(self, "_round_hwnd", 0), 0, 1.0)
                except Exception:
                    pass
                hwnd = winapi.top_level_hwnd(self.root)
                winapi.maximize_to_work_area(hwnd)
                self._is_maximized = True
                btns = getattr(self, "_win_btns", [])
                if btns:
                    btns[1]._kind = "restore"
                    btns[1]._draw()
        except Exception:
            pass

    def _on_close_click(self) -> None:
        self.shutdown()

    # ============================================================ 可滚动容器
    def _scroll_host(self, parent):
        """返回 (容器, 内容框)：内容比可视区高时竖着滚，不需要时滚动条自己藏起来。

        为什么要滚：日志常驻占掉右半边之后，左半只剩 ~470px 宽，
        配置页的卡片叠起来会超出窗口高度（实测 603px vs 可用 571px），
        硬塞就是被裁掉一截。
        """
        # 内部填充容器用直角：圆角由外层 left_pane 承担。若自带圆角，
        # 当 inner 内容没填满视口时，视口圆角外 keep_outside 的浅色背景
        # 会在左下角露出一个三角破绽。
        host = ui.GradientPane(parent, glass=True, radius=0,
                                layers=ui.INNER_LAYERS)
        host.pack(fill="both", expand=True)

        canvas = ui.GradientPane(host, glass=True, radius=0,
                                 layers=ui.INNER_LAYERS)
        inner = ui.GradientPane(canvas, glass=True, layers=ui.INNER_LAYERS)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")

        # 细滚动条：内容比视口高时才出现。之前被整条去掉了，结果内容溢出
        # 时既看不到「还有东西」也没法滚 —— 用户只看到底部被裁掉一截。
        bar = ui.ThinScrollbar(host, command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)

        repaint_token = {"pending": False, "after": None}

        def schedule_repaint():
            # 简约档没有背景图要对齐，这套「滚动后全树重绘」纯属白烧 CPU，
            # 直接跳过。
            if ui.is_lite():
                return
            # 滚动时每个卡片纵向位置都在变，背景裁剪缓存逐帧失效，整棵树
            # 重算玻璃图是卡顿主因（单次冷重绘可达两百毫秒级）。这里把重绘
            # 推迟到滚轮/视口停止 ~120ms 后只做一次：滚动过程中只走 Tk
            # 原生滚动，不碰 PIL；停顿后再按新位置对齐背景。连续事件期间
            # 已有待执行的重绘就不重复排队。
            if repaint_token["pending"]:
                return
            repaint_token["pending"] = True

            def fire():
                repaint_token["pending"] = False
                repaint_token["after"] = None
                if ui.is_lite():
                    return
                try:
                    self._repaint_tree(inner)
                except Exception:
                    pass
            try:
                repaint_token["after"] = self.root.after(120, fire)
            except Exception:
                pass

        def on_yview(first, last):
            # 驱动滚动条滑块，同时让背景在视口固定（内容滚，背景不滚）
            try:
                bar.set(first, last)
            except Exception:
                pass
            schedule_repaint()

        canvas.configure(yscrollcommand=on_yview)
        canvas.pack(side="left", fill="both", expand=True)

        def sync(_e=None):
            canvas.configure(scrollregion=canvas.bbox("all"))
            # 内容溢出才显形；不需要时藏起来，别白占一条
            try:
                need = inner.winfo_reqheight() > canvas.winfo_height() + 2
                if need and not bar.winfo_ismapped():
                    bar.pack(side="right", fill="y", padx=(2, 0))
                elif not need and bar.winfo_ismapped():
                    bar.pack_forget()
            except Exception:
                pass

        def on_canvas(_e):
            canvas.itemconfig(win, width=max(1, canvas.winfo_width()))
            sync()

        def wheel(e):
            if inner.winfo_reqheight() > canvas.winfo_height() + 2:
                canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")
                schedule_repaint()

        inner.bind("<Configure>", sync, add=True)
        canvas.bind("<Configure>", on_canvas, add=True)
        # 指针在左半里时接管滚轮；离开就还回去（别抢日志框的滚动）
        canvas.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
        self._page_canvas = canvas
        return host, inner

    def _repaint_tree(self, w) -> None:
        """递归让容器按当前实际位置重新渲染含背景的玻璃图。

        滚动 / 移动后控件位置变化，GradientPane 与 RoundCard 各自重新从
        原始背景图裁剪，背景在屏幕上保持固定，避免露底色或背景错位。

        简约档里没有背景图要"对齐"，整棵树重绘纯属白花 CPU —— 尤其滚动时
        每滚一下就要走一遍，低配机上就是卡顿的来源。直接跳过。
        """
        if ui.is_lite():
            return
        if isinstance(w, ui.GradientPane):
            try:
                w._paint()
            except Exception:
                pass
        if isinstance(w, ui.RoundCard):
            try:
                w._redraw()
                w.tint()
            except Exception:
                pass
        if isinstance(w, ui.GlassLabel):
            try:
                w._paint_glass()
            except Exception:
                pass
        for c in w.winfo_children():
            self._repaint_tree(c)

    # ============================================================ 底部 dock
    def _build_dock(self, parent) -> None:
        # wrap 只负责占住底部一行并居中 dock：用 image 模式显示原始背景、
        # 不叠玻璃，避免它和圆角 dock 形成两层玻璃。
        # 用 grid 占底部一行；左右两列在 body 上等宽平分（uniform），
        # 不随页面内容的请求宽度重排，切页时左半宽度才不会抖动。
        parent.grid_rowconfigure(0, weight=1)
        parent.grid_rowconfigure(1, weight=0)
        parent.grid_columnconfigure(0, weight=1, uniform="body-pane")
        parent.grid_columnconfigure(1, weight=1, uniform="body-pane")
        wrap = ui.GradientPane(parent, glass=True, radius=0,
                               layers=ui.INNER_LAYERS)
        wrap.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(12, 4))

        # 悬浮胶囊：左右留出明显边距 + 磨砂白玻璃 + 细亮边，像卡片一样
        # 浮在页面内容之上；高度 56、宽度按三枚图标间距算。
        self._dock_w = 224
        self._dock_h = 56
        self.dock = ui.GradientPane(wrap, glass=True, radius=26,
                                    layers=((ui.CARD, 0.62),), edge=0.10,
                                    highlight=0.55, blur=6.0,
                                    edge_color="#B9C0CF", keep_outside=True,
                                    outside_layers=ui.INNER_LAYERS,
                                    height=self._dock_h, width=self._dock_w)
        self.dock.pack(anchor="center")
        self.dock.bind("<Button-1>", self._dock_click)
        self.dock.bind("<Motion>", self._dock_motion)
        self.dock.bind("<Leave>", lambda _e: self._dock_leave())
        self._hover_key = ""
        self._current_page = "home"
        self._draw_dock()

    @staticmethod
    def _round_rect(cv: tk.Canvas, x1, y1, x2, y2, r, **kw):
        """圆角矩形（用平滑多边形近似，Tk 没有原生圆角）。"""
        pts = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return cv.create_polygon(pts, smooth=True, **kw)

    def _dock_geom(self):
        """返回每个图标的中心 x（dock 宽度变了也能自适应）。"""
        total = len(self.DOCK_ITEMS)
        slot = self._dock_w / total
        return [slot * (i + 0.5) for i in range(total)]

    def _draw_dock(self, hover_key: str = "") -> None:
        cv = self.dock
        # 只清前景，保留 GradientPane 自身渲染的透明玻璃底（背景可见）
        cv.delete("dockfg")
        cy = self._dock_h / 2

        for (key, _label), cx in zip(self.DOCK_ITEMS, self._dock_geom()):
            active = key == self._current_page
            hover = key == hover_key
            if active:
                # 选中：淡蓝圆角垫片。用矢量多边形而不是图片 ——
                # 图片版 glass_image 的圆角外只能填一个固定色，和 dock
                # 自己的渐变底永远对不上，四角就会露出灰块
                self._round_rect(cv, cx - 25, 8, cx + 25, 48, 15,
                                 fill="#E3EEFF", outline="", tags="dockfg")
            elif hover:
                self._round_rect(cv, cx - 25, 8, cx + 25, 48, 15,
                                 fill="#ECEDF2", outline="", tags="dockfg")

            fg = ui.BLUE if active else (ui.TEXT if hover else ui.TEXT3)
            self._draw_icon(cv, key, cx, cy, fg, active, tag="dockfg")

    def _icon_photo(self, key: str, color: str) -> ImageTk.PhotoImage:
        """按 (图标, 颜色) 缓存 PIL 平滑图标，避免重复渲染。"""
        cache = getattr(self, "_icon_ph_cache", None)
        if cache is None:
            cache = self._icon_ph_cache = {}
        ph = cache.get((key, color))
        if ph is None:
            ph = _render_dock_icon(key, color)
            cache[(key, color)] = ph
        return ph

    def _draw_icon(self, cv: tk.Canvas, key: str, cx: float, cy: float,
                   color: str, active: bool = False, tag: str = "") -> None:
        """放置平滑图标（PIL 超采样绘制，非 Tk 原生线条）。"""
        ph = self._icon_photo(key, color)
        cv.create_image(cx, cy, image=ph, anchor="center", tags=tag)

    def _dock_hit(self, x: float) -> str:
        for (key, _lbl), cx in zip(self.DOCK_ITEMS, self._dock_geom()):
            if abs(x - cx) <= 26:
                return key
        return ""

    def _dock_leave(self) -> None:
        if getattr(self, "_hover_key", ""):
            self._hover_key = ""
            self._draw_dock("")

    def _dock_motion(self, e) -> None:
        key = self._dock_hit(e.x)
        if key != getattr(self, "_hover_key", ""):
            self._hover_key = key
            self._draw_dock(key)
        self.dock.configure(cursor="hand2" if key else "")

    def _dock_click(self, e) -> None:
        key = self._dock_hit(e.x)
        if key:
            self._show_page(key)

    def _show_page(self, key: str) -> None:
        """切页：藏掉其它两页，只 pack 当前页。"""
        pages = {"home": self.page_home, "cfg": self.page_cfg, "about": self.page_about}
        page = pages.get(key)
        if page is None:
            return
        for k, p in pages.items():
            if k != key:
                p.pack_forget()
        if not page.winfo_manager():
            page.pack(fill="both", expand=True)
        self._current_page = key
        # 切页回到顶部，避免沿用上一页的滚动位置；再重绘让背景在视口固定
        try:
            self._page_canvas.yview_moveto(0)
            self.root.after(2, lambda: self._repaint_tree(self._page_canvas))
        except Exception:
            pass
        self._draw_dock(getattr(self, "_hover_key", ""))

    def _repaint_all(self) -> None:
        """按当前档位把整棵界面重画一遍（切档位后调）。"""
        def walk(w):
            if isinstance(w, ui.GradientPane):
                try:
                    w._paint()
                except Exception:
                    pass
            if isinstance(w, ui.RoundCard):
                try:
                    w._redraw()
                    w.tint()
                except Exception:
                    pass
            try:
                if isinstance(w, ui.RoundButton):
                    # RoundButton._draw 必须带颜色（normal / hover 两态）
                    w._draw(w._fill)
                elif isinstance(w, (ui.RoundCombo, ui.RoundEntry, ui.ToggleRow,
                                    ui.WinButton)):
                    w._draw()
            except Exception:
                pass
            for c in w.winfo_children():
                walk(c)

        try:
            walk(self.root)
            # 窗口底色也按档位重来
            self._bg_photo = None
            self.root.event_generate("<Configure>")
        except Exception:
            pass
