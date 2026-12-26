"""ValoTalk —— 无畏契约国际服实时语音 / 聊天翻译。

链路：
  1) 队友语音：系统声音 loopback → VAD → whisper(en) → 翻译 → 屏幕下方中文字幕
  2) 我说中文：按住 F2 → 麦克风 → whisper(zh) → 翻译成英文 → TTS 送进 VB-Cable → 队友听到
  3) 左下角聊天：截图 → OCR → 逐行翻译 → 同一处字幕
"""
from __future__ import annotations

import os

# 国内下模型走镜像（用户已设置则以用户为准）
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

from . import PRERELEASE, __version__
from . import capture, envcheck, remote, ui_theme as ui, updater, winapi
from .audio_filter import ProcessAudioFilter
from .asr import WhisperASR
from .asr_cloud import CloudASR
from .profiles import Profiles
from .config import CONFIG
from .ocr import ChatOCR, LineDiffer
from .overlay import Overlay
from .overlay_host import OverlayHost
from .translate import Translator
from .tts import TTS
from .app_remote import RemoteMixin
from .app_profiles import ProfilesMixin
from .app_workers import WorkersMixin
from .app_about import AboutMixin
from .app_chrome import ChromeMixin
from .app_hotkeys import HotkeysMixin
from .app_update import UpdateMixin
from .app_settings import SettingsMixin
from .app_tray import TrayMixin
from .app_view import ViewMixin
from .app_lifecycle import LifecycleMixin
from .app_uibus import UiBusMixin
from .job import Job

FONT = "Microsoft YaHei UI"

# ---------------- TTS 音色 ----------------
from .voice_catalog import (
    DEFAULT_VOICE, LABEL_BY_SERVER, LABEL_BY_VOICE,
    SERVER_CHOICES, STYLE_PRESETS, VOICE_BY_LABEL,
    VOICE_CATALOG, VOICE_CATALOG_BY_LANG,
)


class _DummyRoot:
    """web 模式下顶替 Tk root：只做定时调度与无界面空操作，不初始化 Tk。

    避免进程里同时存在 Tk 与 WebView2(WinForms) 两套 Win32 消息循环，
    后者的 STA 线程与我们的后台线程抢消息队列会触发 COM 线程亲和性报错。
    """

    def __init__(self) -> None:
        self._stop = threading.Event()

    def after(self, ms, fn=None, *args):
        if self._stop.is_set() or fn is None:
            return None
        t = threading.Timer(ms / 1000, self._run, args=(fn, args))
        t.daemon = True
        t.start()
        return t

    def _run(self, fn, args) -> None:
        if self._stop.is_set():
            return
        try:
            fn(*args)
        except Exception:
            pass

    def after_idle(self, fn=None, *args) -> None:
        if fn is not None:
            threading.Thread(target=fn, args=args, daemon=True).start()

    def withdraw(self) -> None: pass
    def deiconify(self) -> None: pass
    def lift(self) -> None: pass
    def update(self) -> None: pass
    def update_idletasks(self) -> None: pass
    def protocol(self, *a, **k) -> None: pass
    def clipboard_clear(self) -> None: pass
    def clipboard_append(self, *_ ) -> None: pass
    def destroy(self) -> None: self._stop.set()

    # 几何 / 位置查询：返回安全默认值（web 模式不读真实窗口尺寸）
    def geometry(self, *a): return ""
    def minsize(self, *a): pass
    def configure(self, **k): pass
    def attributes(self, *a): pass
    def bind(self, *a, **k): pass
    def event_generate(self, *a): pass
    def iconify(self) -> None: pass
    def winfo_width(self): return 1024
    def winfo_height(self): return 768
    def winfo_x(self): return 0
    def winfo_y(self): return 0
    def winfo_rootx(self): return 0
    def winfo_rooty(self): return 0
    def winfo_fpixels(self, *a): return 96.0


class App(RemoteMixin, ProfilesMixin, WorkersMixin, AboutMixin, ChromeMixin, HotkeysMixin, UpdateMixin, SettingsMixin, TrayMixin, ViewMixin, LifecycleMixin, UiBusMixin):
    def __init__(self, mode: str = "tk"):
        winapi.enable_dpi_awareness()
        winapi.set_low_priority()          # 后台活，别跟游戏抢 CPU
        self.mode = mode
        self.cfg = CONFIG
        self._get = self.cfg.get
        self._set = self.cfg.set
        self.log_lines: list[str] = []
        from .ui_port import TkUiPort, WebUiPort
        self.ui = WebUiPort() if mode == "web" else TkUiPort(self)

        self.asr = WhisperASR(self._get)
        # 云端大模型 ASR（日服默认用，更准）
        self.asr_cloud = CloudASR(self._get, log=self.log)
        self.translator = Translator(self._get)
        self.tts = TTS(self._get, log=self.log)
        self.audio_filter = ProcessAudioFilter(self._get)
        self.ocr = ChatOCR(self._get)
        self.differ = LineDiffer()

        self.asr_q: queue.Queue[Job] = queue.Queue(maxsize=8)
        self.post_q: queue.Queue[Job] = queue.Queue(maxsize=32)
        self._uiq: queue.Queue = queue.Queue()

        # 模型配置库：先把老配置（translate.llm.* / asr.cloud_*）迁进来，
        # 再让识别和翻译按选中的条目生效。
        # ⚠ 必须放在 _uiq 之后 —— log() 要用它
        self.profiles = Profiles(self._get, self._set)
        if self.profiles.migrate():
            self.log("[模型] 已把原有配置存成第一条模型配置")
        # 老版本迁移可能留下重复项（地址 + 密钥都一样），顺手清掉
        dropped = self.profiles.dedupe()
        if dropped:
            self.log(f"[模型] 清理了 {dropped} 条重复的模型配置")
        self.profiles.apply_all(save=False)

        self._sources: dict[str, capture.AudioSource] = {}
        # 开关状态镜像：tkinter 变量只能在主线程读，工作线程一律读这里
        self.flags = {"team": True, "me": True, "chat": True}
        self._seg_team: capture.Segmenter | None = None
        self._seg_me: capture.Segmenter | None = None
        self._me_armed = False
        self._running = False
        self._muted_outgoing = False
        self._chat_stop = threading.Event()
        self._chat_thread: threading.Thread | None = None

        self.hotkeys = winapi.HotkeyWatcher()
        # 手机遥控：游戏 Raw Input 独占键鼠时，热键在游戏里根本收不到。
        # 手机走 WiFi，绕开整条输入通道 —— 按住手机按钮 == 按下 PTT。
        self.remote = remote.RemoteControl(
            on_down=self._ptt_down,
            on_up=self._ptt_up,
            on_clear=self._remote_clear,
            on_mute=self._toggle_mute_outgoing,
            get_state=lambda: {"running": self._running,
                               "muted": self._muted_outgoing},
            log=self.log,
            port=int(self._get("remote.port", 8765) or 8765),
            token=str(self._get("remote.token", "") or ""),
        )
        # 渲染档位必须在建控件之前定好：控件构造时就会按档位画图
        # ★ 默认「简约」（纯色渲染，省 CPU）。
        #   用户手动切到「毛玻璃」后配置里记住了，下次打开还是毛玻璃。
        ui.set_mode(str(self._get("ui.render_mode", "lite") or "lite"))

        # ★ 提升进程优先级到最高（Realtime），优先级大于游戏
        try:
            winapi.set_process_priority_max()
            winapi.set_thread_priority_max()
        except Exception:
            pass

        if self.mode == "web":
            # Web 模式：不把 Tk 主界面建在主界面线程（避免和 WebView2 的 STA
            # 线程抢 Win32 消息队列），用无界面定时桩顶替 self.root；原生置顶
            # 字幕窗由 _init_web 放进独立 Tk 线程托管。
            self.root = _DummyRoot()
            self.overlay = None
            self.root.after_idle(self._init_web)
        else:
            self.root = tk.Tk()
            self._show_loading()
            self.root.after_idle(self._build_ui_and_finish)

            self.overlay = Overlay(self.root, self._get, self._set)
            if not self._get("overlay.click_through", True):
                self.overlay.bind_drag()
            # 拖动结束后刷新面板上的坐标
            self.overlay.on_moved = lambda _x, _y: self._refresh_pos_label()
            # overlay 建好之后才能读到实际坐标
            self._refresh_pos_label()
        # 显示当前识别/翻译通道（日服默认大写大模型链路）
        self._refresh_asr_mode_label()

        # 自动更新：启动后隔 4s 查（别和模型加载抢带宽）
        self.updater = updater.Updater(self._get, log=self.log)
        self._update_dialog = None

        # （after 调用已挪到 _build_ui_and_finish）
        # 无标题栏状态由 _build_ui 末尾设置（strip_caption 成功才置 True），
        # 这里不能写死 False，否则会把那边的结果覆盖掉。

    # ============================================================ UI
    def _build_ui(self) -> None:
        self.root.title(f"ValoTalk v{__version__} · 无畏契约实时翻译")
        # 无标题栏相关状态：必须在方法开头就建好，后面各处会读
        self._frameless = False        # 末尾 strip_caption 成功才置 True
        self._is_maximized = False
        self._restore_geo = ""
        self._aspect_busy = False
        self._last_region_size = None  # 上次裁圆角时的窗口尺寸
        # 固定 4:3：初始 1024×768，最小 880×660；缩放时由 _lock_aspect 强制比例
        # 高度取 768 是因为配置页卡片叠起来实测需要 ~660px 内容区，
        # 720 高会溢出 30 多像素、底部 dock 被裁。
        self.root.geometry("1024x768")
        self.root.minsize(880, 660)
        self.root.configure(bg=ui.BG)
        ui.make_styles()
        if self._get("ui.panel_on_top", True):
            self.root.attributes("-topmost", True)

        # 4:3 宽高比锁定：判断用户主要在拉宽还是拉高，按变化更大的维度
        # 修正另一个维度，保证 width:height 恒为 4:3
        # 初始化为窗口实际尺寸（不是硬编码值，否则第一次 <Configure>
        # 就会因为"尺寸变了"触发 _lock_aspect 调 geometry → 窗口变大）
        try:
            self.root.update_idletasks()
            self._last_w, self._last_h = self.root.winfo_width(), self.root.winfo_height()
        except Exception:
            self._last_w, self._last_h = 1024, 768

        def _lock_aspect(_e=None) -> None:
            # ⚠️ 2026-11-26：这里原来会强制 4:3（调 geometry），导致一个
            # 修了多次的 bug —— 窗口自己不断变大。根因是任何 <Configure>
            # （点 combo、布局微调、拖动）都会触发它改 geometry，改动又
            # 触发 <Configure>，形成正反馈。4:3 约束不值得这个代价，删掉。
            pass

        self.root.bind("<Configure>", _lock_aspect, add=True)

        # 背景渐变：纯平底色显得死板，竖向渐变有纵深
        self._bg_canvas = tk.Canvas(self.root, highlightthickness=0, bd=0,
                                    bg=ui.BG)
        self._bg_canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self._bg_photo = None

        def _paint_bg(_e=None):
            if getattr(self, "_is_dragging", False):
                return          # 拖动时跳过背景重绘
            if ui.is_lite():
                # 简约档没有壁纸，整窗一块底色就够，省掉每次改尺寸的缩放
                self._bg_canvas.delete("bg")
                return
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            if w < 4 or h < 4:
                return
            # 拖动窗口时尺寸没变，背景不用重画
            if (w, h) == getattr(self, "_bg_wh", None):
                return
            self._bg_wh = (w, h)
            ph = ui.bg_gradient(w, h)
            self._bg_photo = ph
            self._bg_canvas.delete("bg")
            self._bg_canvas.create_image(0, 0, anchor="nw", image=ph, tags="bg")
            self._bg_canvas.tag_lower("bg")

        # add=True：不能替换掉前面 _lock_aspect 的绑定，否则 4:3 锁定会失效
        self.root.bind("<Configure>", _paint_bg, add=True)
        self.root.after(60, _paint_bg)
        # 稍微延后：等界面画完再弹，不然会卡在启动瞬间
        self.root.after(2500, self._maybe_prompt_cloud_asr)

        # 最底层就是壁纸本身：不叠任何玻璃色，让所有内容都「浮」在它上面。
        # 之前用 glass=True 会给整窗盖一层灰，背景就全被压住了。
        outer = ui.GradientPane(self.root, image=True, radius=ui.WIN_RADIUS)
        outer.pack(fill="both", expand=True, padx=0, pady=0)

        # ---------------- 顶部一栏 ----------------
        # 顶栏是悬浮玻璃。这里权重给到 0.72 —— 里面的 Label 不能透明、
        # 只能用固定底色，玻璃太透的话每块 Label 都会浮出一个白方块。
        head = ui.GradientPane(outer, glass=True, radius=14,
                               layers=((ui.CARD, 0.55),),
                               edge=0.06, highlight=0.16,
                               blur=6.0, edge_color="#B4B4BE")
        head.pack(fill="x", pady=(10, 8), padx=14)

        tk.Label(head, text="ValoTalk", bg=ui.HEAD_BG, fg=ui.TEXT,
                 font=(ui.FONT, 18, "bold")).pack(side="left")
        self.ver_lbl = tk.Label(head, text=f"v{__version__}", bg=ui.HEAD_BG, fg=ui.TEXT3,
                                font=(ui.FONT, 9), cursor="hand2")
        self.ver_lbl.pack(side="left", padx=(6, 0), pady=(7, 0))
        # 测试版标记：标题旁边挂个小橙标，一眼能看出不是正式版
        self._beta_lbl = None
        # PRERELEASE 标记优先：3.0.1 这种纯数字版本号靠字符串判断不出来
        if PRERELEASE or "beta" in __version__.lower() or "rc" in __version__.lower():
            self._beta_lbl = tk.Label(
                head, text=" 测试版 ", bg=ui.ORANGE, fg="#FFFFFF",
                font=(ui.FONT, 8, "bold"), cursor="hand2")
            self._beta_lbl.pack(side="left", padx=(2, 0), pady=(7, 0))
            self._beta_lbl.bind(
                "<Button-1>", lambda _e: self._show_beta_notice())
        self.ver_lbl.bind("<Button-1>", lambda _e: self._manual_check_update())
        self.ver_lbl.bind("<Enter>", lambda _e: self.ver_lbl.configure(fg=ui.BLUE))
        self.ver_lbl.bind("<Leave>", lambda _e: self.ver_lbl.configure(fg=ui.TEXT3))

        # 手动检查更新（和启动时自动检查互不干扰）
        self.btn_update = ui.RoundButton(
            head, "检查更新", command=self._manual_check_update,
            width=76, height=24, fill=ui.CARD2, bg=ui.HEAD_BG, font_size=ui.FS_SMALL)
        self.btn_update.pack(side="left", padx=(8, 0), pady=(3, 0))

        self.state_lbl = tk.Label(head, text="● 未启动", bg=ui.HEAD_BG, fg=ui.RED,
                                  font=(ui.FONT, 10, "bold"))
        self.state_lbl.pack(side="left", padx=(12, 0))
        self.meter_lbl = tk.Label(head, text="", bg=ui.HEAD_BG, fg=ui.TEXT2,
                                  font=(ui.FONT, 9))
        self.meter_lbl.pack(side="left", padx=(8, 0))

        # ---- 窗口按钮（去标题栏后系统按钮没了，自己画三个）----
        # ⚠️ 必须最先 pack：pack(side="right") 是先创建的靠最右边缘，
        # 放到后面创建会被「模型/停止/开始」推到左边去
        self._win_btns = []
        for name, tip, cmd in (
            ("close", "关闭", self._on_close_click),
            ("min", "最小化", self._minimize),
        ):
            b = ui.WinButton(head, name, command=cmd, bg=ui.HEAD_BG)
            b.pack(side="right", padx=(2, 0), pady=(6, 0))
            self._win_btns.append(b)
        # pack 顺序是反的（先 pack 的在最右），列表顺序调回来方便后面取
        self._win_btns.reverse()

        self.btn_start = ui.RoundButton(head, "▶ 开始", command=self.start, width=86, height=32,
                       fill=ui.BLUE, bold=True, bg=ui.HEAD_BG)
        self.btn_start.pack(
            side="right", padx=(10, 0))
        ui.RoundButton(head, "■ 停止", command=self.stop, width=74, height=32,
                       fill=ui.CARD2, bg=ui.HEAD_BG).pack(side="right", padx=(0, 8))
        mc = ui.RoundCombo(head, ["tiny", "base", "small", "medium"], width=92,
                           height=32, bg=ui.HEAD_BG)
        mc.set(str(self._get("asr.model", "small")))
        mc.pack(side="right", padx=(0, 6))
        mc.bind_select(self._on_model_change)
        self.model_var = mc.var
        self.cb_model_ui = mc
        tk.Label(head, text="模型", bg=ui.HEAD_BG, fg=ui.TEXT2,
                 font=(ui.FONT, 9)).pack(side="right", padx=(12, 5))

        # ---- 拖动 & 双击最大化 ----
        # 只绑在 head 本身和文字 Label 上；RoundButton/RoundCombo 是 Canvas，
        # 事件到不了这里，不会误触发拖动
        self._drag_off = None
        self._drag_moved = False

        def _drag_start(e):
            if not getattr(self, "_frameless", False):
                return
            self._drag_moved = False
            self._drag_off = (e.x_root - self.root.winfo_x(),
                              e.y_root - self.root.winfo_y())
            self._is_dragging = True
            # ★ 不要用 ReleaseCapture + SendMessageW 原生拖拽：
            #   和 Tk 事件循环不兼容，会鼠标卡死、程序闪退。
            #   保留 geometry 拖动，但 _is_dragging 抑制所有 <Configure> 重绘。

        def _drag_move(e):
            if not getattr(self, "_drag_off", None):
                return
            dx = e.x_root - self.root.winfo_x() - self._drag_off[0]
            dy = e.y_root - self.root.winfo_y() - self._drag_off[1]
            if abs(dx) + abs(dy) > 2:
                self._drag_moved = True
            nx = e.x_root - self._drag_off[0]
            ny = e.y_root - self._drag_off[1]
            # ★ SetWindowPos 比 geometry() 快：后者走 Tk 布局 + <Configure>，
            #   前者直接 Win32，拖动时不卡
            try:
                hwnd = winapi.top_level_hwnd(self.root)
                winapi.quick_move(hwnd, nx, ny)
            except Exception:
                self.root.geometry(f"+{nx}+{ny}")

        def _drag_end(_e):
            self._drag_off = None
            self._is_dragging = False

        def _head_dblclick(_e):
            pass  # 程序不需要全屏，双击标题栏不做事

        for w in (head,):
            w.bind("<Button-1>", _drag_start)
            w.bind("<B1-Motion>", _drag_move)
            w.bind("<ButtonRelease-1>", _drag_end)
            w.bind("<Double-Button-1>", _head_dblclick)

        # head 里的纯文字 Label 也要能拖（它们是 Frame 子控件，不绑就点不动）
        _head_children = list(head.winfo_children())

        def _bind_drag(widgets):
            for w in widgets:
                cls = ""
                try:
                    cls = w.winfo_class()
                except Exception:
                    pass
                if cls == "Label":
                    w.bind("<Button-1>", _drag_start, add="+")
                    w.bind("<B1-Motion>", _drag_move, add="+")
                    w.bind("<ButtonRelease-1>", _drag_end, add="+")
                    w.bind("<Double-Button-1>", _head_dblclick, add="+")

        _bind_drag(_head_children)
        self.root.after(200, lambda: _bind_drag(list(head.winfo_children())))

                # ---------------- 主体：左半功能页 + 右半日志 ----------------
        # ---- 公告栏：小喇叭 + 滚动文本 ----
        ann_frame = tk.Frame(outer, bg=ui.HEAD_BG, height=26)
        ann_frame.pack(fill="x", padx=14, pady=(0, 4))
        ann_frame.pack_propagate(False)
        # 小喇叭图标（文字模拟）
        tk.Label(ann_frame, text="📢", bg=ui.HEAD_BG, fg=ui.TEXT,
                 font=(ui.FONT, 10)).pack(side="left", padx=(4, 4),
                                           pady=3)
        # 滚动公告文本
        self._ann_canvas = tk.Canvas(ann_frame, height=22,
                                     highlightthickness=0, bd=0,
                                     bg=ui.HEAD_BG)
        self._ann_canvas.pack(side="left", fill="x", expand=True)
        self._start_announce_background()
        self._ann_text = self._load_announce()
        self._ann_pos = 0
        self._ann_id = None
        if self._ann_text:
            self._start_announce_scroll()
        else:
            self._ann_canvas.destroy()
            ann_frame.destroy()

        body = ui.GradientPane(outer, glass=True, layers=ui.INNER_LAYERS, blur=6.0)
        body.pack(fill="both", expand=True, padx=16, pady=0)

        # dock 放在整层 body 底部并水平居中：它不随左半页面内容的宽度重排，
        # 否则切页时左半宽度被内容撑得忽大忽小，dock 就会跟着左右移位。
        self._build_dock(body)

        # 左半：页面（grid 两列等宽，宽度不随各页内容抖动）
        left_pane = ui.GradientPane(body, glass=True, layers=ui.INNER_LAYERS, blur=6.0)
        left_pane.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        self.left_pane = left_pane

        # 右半：运行日志（一直在这儿，不跟着页签切）
        self.log_pane = ui.GradientPane(body, glass=True, layers=ui.INNER_LAYERS, blur=6.0)
        self.log_pane.grid(row=0, column=1, sticky="nsew", padx=(7, 0))

        # ---------------- 分页容器（左半里，内容超高时可滚）----------------
        self.page_host, self.page_inner = self._scroll_host(left_pane)

        # 主页：单列（日志已经挪到右边常驻了）
        self.page_home = ui.GradientPane(self.page_inner, glass=True, layers=ui.INNER_LAYERS)
        left = ui.GradientPane(self.page_home, glass=True, layers=ui.INNER_LAYERS)
        left.pack(fill="both", expand=True)

        # 配置页：单列（左半只有 ~470px，两列会把输入框挤爆）
        self.page_cfg = ui.GradientPane(self.page_inner, glass=True, layers=ui.INNER_LAYERS)
        cfg_col = ui.GradientPane(self.page_cfg, glass=True, layers=ui.INNER_LAYERS)
        cfg_col.pack(fill="both", expand=True)
        cfg_left = cfg_col
        cfg_right = cfg_col

        # 关于页（与主页/配置页一致，套一层中间 GradientPane 再放卡片）
        self.page_about = ui.GradientPane(self.page_inner, glass=True, layers=ui.INNER_LAYERS)
        about_wrap = ui.GradientPane(self.page_about, glass=True, layers=ui.INNER_LAYERS)
        about_wrap.pack(fill="both", expand=True)
        self._build_about_page(about_wrap)

        self._show_page("home")
        # 布局稳定后给所有卡片内部着色（营造内部渐变），再补一次防抖动
        self.root.after(120, self._tint_all_cards)
        self.root.after(600, self._tint_all_cards)

        # ===== 主页：每个分区一张独立悬浮卡片 =====
        # ===== 分区：音频设备 =====
        body = self._section(left, "音频设备", first=True)
        self.perm_card = body._card

        self.cb_game = self._device_row(body, "游戏输出", "audio.game_output_device")
        self.cb_mic = self._device_row(body, "我的麦克风", "audio.mic_device")
        self.cb_tts = self._device_row(body, "TTS 输出", "audio.tts_output_device")
        self._row_tts = self.cb_tts.row

        # 设备自检：一键检测 + 自动填写（比让用户自己认设备名靠谱）
        self._row_check = ui.GlassFrame(body)
        chk_row = self._row_check
        self._row_check.pack(fill="x", pady=(4, 0))
        ui.RoundButton(chk_row, "设备检测", command=self._device_selfcheck,
                       width=96, height=28, bg=ui.CARD).pack(side="left")
        self._dev_hint = ui.GlassLabel(
            chk_row, text="自动识别并填写上面三项", fg=ui.TEXT3,
            font=(ui.FONT, 8), anchor="w")
        self._dev_hint.pack(side="left", padx=(8, 0))

        # 服务器（就放在这里，打开就能看到）
        row = ui.GlassFrame(body)
        row.pack(fill="x", pady=(6, 0))
        ui.GlassLabel(row, text="游戏服务器", fg=ui.TEXT,
                      font=(ui.FONT, ui.FS_SMALL), width=11,
                      anchor="w").pack(side="left")
        cur_lang = str(self._get("asr.lang_teammates", "en") or "en")
        sc = ui.RoundCombo(row, list(SERVER_CHOICES), width=168, height=30)
        sc.set(LABEL_BY_SERVER.get(cur_lang, "港/美服（英语）"))
        sc.pack(side="left")
        sc.bind_select(self._on_server_change)
        self.cb_server = sc

        # 识别/翻译通道提示：单独一行，塞在服务器下拉右边会被截断
        self.asr_mode_lbl = ui.GlassLabel(body, text="", fg=ui.TEXT3,
                                          font=(ui.FONT, 8), anchor="w")
        self.asr_mode_lbl.pack(fill="x", pady=(4, 0))

        # 音色
        self._row_voice = ui.GlassFrame(body)
        row2 = self._row_voice
        self._row_voice.pack(fill="x", pady=(6, 0))
        ui.GlassLabel(row2, text="TTS 音色", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=11,
                      anchor="w").pack(side="left")
        voice_group = VOICE_CATALOG_BY_LANG.get(
            "ja" if cur_lang.startswith("ja") else "en", VOICE_CATALOG)
        labels = [lab for _s, lab in voice_group]
        cur_voice = str(self._get("tts.voice", ""))
        if not cur_voice.startswith(("en-", "ja-")):
            cur_voice = DEFAULT_VOICE["ja" if cur_lang.startswith("ja") else "en"]
            self._set("tts.voice", cur_voice)
        cur_label = LABEL_BY_VOICE.get(cur_voice)
        if cur_label is None:
            cur_label = f"{cur_voice}（自定义）"
            labels = [cur_label] + labels
            VOICE_BY_LABEL[cur_label] = cur_voice
        vc = ui.RoundCombo(row2, labels, width=248, height=30)
        vc.set(cur_label)
        vc.pack(side="left")
        vc.bind_select(self._on_voice_change)
        self.cb_voice = vc
        ui.RoundButton(row2, "试听", command=self._preview_voice, width=56,
                       height=30).pack(side="left", padx=(6, 0))

        # 风格
        self._row_style = ui.GlassFrame(body)
        row3 = self._row_style
        self._row_style.pack(fill="x", pady=(6, 0))
        ui.GlassLabel(row3, text="风格预设", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=11,
                      anchor="w").pack(side="left")
        stc = ui.RoundCombo(row3, list(STYLE_PRESETS.keys()), width=168, height=30)
        stc.set("原声（不调）")
        stc.pack(side="left")
        stc.bind_select(self._on_style_change)
        self.cb_style = stc

        self._row_actions = ui.GlassFrame(body)
        row4 = self._row_actions
        self._row_actions.pack(fill="x", pady=(10, 0))
        ui.RoundButton(row4, "刷新", command=self._refresh_devices,
                       width=64, height=28).pack(side="left")
        ui.RoundButton(row4, "自动识别", command=self._autofill_devices,
                       width=84, height=28).pack(side="left", padx=(6, 0))
        self._btn_test_tts = ui.RoundButton(
            row4, "测试 TTS", command=self._test_tts,
            width=84, height=28)
        self._btn_test_tts.pack(side="left", padx=(6, 0))

        # 权限告警：游戏 High / 我们 Medium 时，模拟的 V 会被系统丢掉
        # （所在卡片引用已在音频设备分区建立时存到 self.perm_card）
        self.perm_lbl = ui.GlassLabel(body, text="", fg=ui.RED,
                                       font=(ui.FONT, ui.FS_SMALL), anchor="w",
                                       justify="left", wraplength=330)
        self.perm_lbl.pack(fill="x", pady=(8, 0))
        self.perm_row = ui.GlassFrame(body)
        ui.RoundButton(self.perm_row, "以管理员重启", command=self._relaunch_admin,
                       width=118, height=28, fill=ui.BLUE, bold=True,
                       bg=ui.CARD).pack(side="left")
        self.perm_row.pack(fill="x", pady=(6, 0))
        # 默认收起：没权限问题时不该占地方
        self.perm_lbl.pack_forget()
        self.perm_row.pack_forget()

        # ===== 分区：功能开关 =====
        b2 = self._section(left, "功能开关")

        self.v_team = tk.BooleanVar(value=True)
        self.v_me = tk.BooleanVar(value=True)
        self.v_chat = tk.BooleanVar(value=True)
        self.v_orig = tk.BooleanVar(value=bool(self._get("overlay.show_original", True)))
        self.v_through = tk.BooleanVar(value=bool(self._get("overlay.click_through", True)))
        self.v_cpu = tk.BooleanVar(value=str(self._get("asr.device", "auto")) == "cpu")
        self.v_remote = tk.BooleanVar(value=bool(self._get("remote.enabled", False)))
        self.v_clip = tk.BooleanVar(value=bool(self._get("translate.copy_to_clipboard", True)))

        for text, var, cb in [
            ("队友语音 → 中文字幕", self.v_team,
             lambda: self._set_flag("team", self.v_team.get())),
            (self._me_label(), self.v_me,
             lambda: self._set_flag("me", self.v_me.get())),
            ("左下角聊天翻译", self.v_chat,
             lambda: self._set_flag("chat", self.v_chat.get())),
            ("字幕显示原文", self.v_orig,
             lambda: self._set("overlay.show_original", self.v_orig.get())),
            ("字幕穿透鼠标", self.v_through, self._on_through_toggle),
            ("识别用 CPU（不抢显卡）", self.v_cpu, self._on_cpu_toggle),
            ("手机遥控", self.v_remote, self._on_remote_toggle),
            ("复制译文到剪贴板", self.v_clip, self._on_clip_toggle),
        ]:
            tr = ui.ToggleRow(b2, text, var, command=cb)
            tr.pack(fill="x", pady=1)
            if var is self.v_me:
                self.chk_me = tr
            elif var is self.v_remote:
                self.chk_remote = tr

        # 手机遥控的地址 + 二维码，塞在同一行的文字和开关之间
        self.remote_lbl = ui.GlassLabel(self.chk_remote.extra, text="未开启",
                                        fg=ui.TEXT3,
                                        font=(ui.FONT, 8), anchor="w")
        self.remote_lbl.pack(side="left")
        self.btn_remote_qr = ui.RoundButton(
            self.chk_remote.extra, "二维码", command=self._show_remote_qr,
            width=58, height=22, font_size=8)
        # 关着的时候先不显示，开了才出现（见 _set_remote_ui）
        if self._get("remote.enabled", False):
            self.btn_remote_qr.pack(side="left", padx=(6, 0))
        self.chk_remote.pack_extra()

        # ---- 模型选择：语音识别 / LLM（配置在「配置」页的「模型配置」里加）----
        tk.Frame(b2, bg=ui.CARD3, height=1).pack(fill="x", pady=(8, 5))
        self.pick_ui: dict[str, dict] = {}
        for kind, label in (("asr", "语音识别"), ("llm", "LLM")):
            self.pick_ui[kind] = self._model_picker_row(b2, kind, label)

        # 识别服务挪到「配置」页了（见下方 card_asr）

        # ===== 配置页：每个分区一张独立悬浮卡片 =====
        # ===== 分区：快捷键 =====
        b3 = self._section(cfg_left, "快捷键（改完立刻生效）", first=True)

        self.hk_vars: dict[str, tk.StringVar] = {}
        self.hk_combos: dict = {}
        self._hk_cells: dict[str, tk.Widget] = {}
        # 语音相关热键（关闭中译英语音后隐藏）：发语音 PTT、静音英文输出
        self._voice_hk_keys = ("ptt", "toggle_mute_outgoing")
        specs = [("ptt", "说中文（发语音）"), ("ptt_clip", "说中文（复制）"),
                 ("toggle_click_through", "穿透"),
                 ("clear_overlay", "清屏"), ("toggle_mute_outgoing", "静音"),
                 ("review_subtitles", "回看")]
        cur = self._get("hotkeys", {}) or {}
        # 每行最多 3 个，多了换行
        per_row = 3
        for row_idx in range(0, len(specs), per_row):
            hk_row = ui.GlassFrame(b3)
            hk_row.pack(fill="x", pady=(0, 4))
            for key, label in specs[row_idx:row_idx + per_row]:
                cell = ui.GlassFrame(hk_row)
                cell.pack(side="left", padx=(0, 10))
                self._hk_cells[key] = cell
                ui.GlassLabel(cell, text=label, fg=ui.TEXT2,
                              font=(ui.FONT, ui.FS_SMALL),
                              anchor="w").pack(anchor="w")
                rc = ui.RoundCombo(cell, winapi.HOTKEY_CHOICES,
                                   width=108, height=28)
                rc.set(str(cur.get(key, "")).upper())
                rc.pack()
                rc.bind_select(self._apply_hotkeys)
                self.hk_vars[key] = rc.var
                self.hk_combos[key] = rc

        sub = ui.GlassFrame(b3)
        sub.pack(fill="x", pady=(8, 0))
        ui.RoundButton(sub, "检测按键", command=self._key_probe,
                       width=84, height=28).pack(side="left")
        ui.RoundButton(sub, "字幕贴回下方",
                       command=self._reset_subtitle_pos,
                       width=112, height=28).pack(side="left", padx=(6, 0))

        # ===== 字幕大小 & 位置 =====
        cfg_row = ui.GlassFrame(b3)
        cfg_row.pack(fill="x", pady=(8, 0))
        ui.GlassLabel(cfg_row, text="字幕", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=5,
                      anchor="w").pack(side="left")

        # 字号：A- 19 A+
        ui.RoundButton(cfg_row, "A−", command=lambda: self._adj_font(-1),
                       width=32, height=26).pack(side="left")
        self.font_lbl = ui.GlassLabel(
            cfg_row, text=str(self._get("overlay.font_size", 19)),
            fg=ui.TEXT,
            font=(ui.FONT, ui.FS_SMALL, "bold"), width=3)
        self.font_lbl.pack(side="left", padx=(2, 2))
        ui.RoundButton(cfg_row, "A+", command=lambda: self._adj_font(1),
                       width=32, height=26).pack(side="left")

        # 位置：上下左右微调
        tk.Frame(cfg_row, bg=ui.CARD, width=10).pack(side="left")
        for txt, fn, w in (("↑", lambda: self._nudge("up"), 28),
                           ("↓", lambda: self._nudge("down"), 28),
                           ("←", lambda: self._nudge("left"), 28),
                           ("→", lambda: self._nudge("right"), 28)):
            ui.RoundButton(cfg_row, txt, command=fn,
                           width=w, height=26).pack(side="left", padx=(0, 2))

        self.pos_lbl = ui.GlassLabel(cfg_row, text="", fg=ui.TEXT3,
                                     font=(ui.FONT, 8))
        self.pos_lbl.pack(side="left", padx=(4, 0))

        # ===== 分区：模型配置（base_url + 密钥，识别和 LLM 共用）=====
        ba = self._section(cfg_left, "模型配置")
        ui.GlassLabel(ba, text="存一套地址 + 密钥，主页「语音识别」「LLM」里挑着用",
                      fg=ui.TEXT3, font=(ui.FONT, 8),
                      anchor="w", justify="left").pack(fill="x", pady=(0, 6))

        # 已有配置列表（每条一行：名字 + 域名 + 删）
        self.prof_list = ui.GlassFrame(ba)
        self.prof_list.pack(fill="x")

        # 新增一行：名字 / 地址 / 密钥 / 添加
        add1 = ui.GlassFrame(ba)
        add1.pack(fill="x", pady=(6, 0))
        ui.GlassLabel(add1, text="名称", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=4,
                      anchor="w").pack(side="left")
        self.e_prof_name = ui.RoundEntry(add1, width=86, height=28,
                                         placeholder="自动起名")
        self.e_prof_name.pack(side="left")
        ui.GlassLabel(add1, text="地址", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL)).pack(side="left", padx=(6, 0))
        # 地址给足宽度：https://maas.qianwenaiapi.com/compatible-mode/v1 很长
        self.e_prof_url = ui.RoundEntry(
            add1, width=234, height=28,
            placeholder="https://api.deepseek.com/v1")
        self.e_prof_url.pack(side="left", padx=(4, 0))

        add2 = ui.GlassFrame(ba)
        add2.pack(fill="x", pady=(6, 0))
        ui.GlassLabel(add2, text="密钥", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=5,
                      anchor="w").pack(side="left")
        self.e_prof_key = ui.RoundEntry(add2, width=250, height=28, show="*",
                                        placeholder="sk-xxxxxx")
        self.e_prof_key.pack(side="left")
        ui.RoundButton(add2, "添加", command=self._add_profile,
                       width=56, height=28).pack(side="left", padx=(6, 0))

        self.prof_hint = ui.GlassLabel(ba, text="", fg=ui.TEXT3,
                                       font=(ui.FONT, 8), anchor="w",
                                       justify="left", wraplength=400)
        self.prof_hint.pack(fill="x", pady=(4, 0))

        self._refresh_profile_list()

        # 识别端点自检（保留「测一下」）
        test_row = ui.GlassFrame(ba)
        test_row.pack(fill="x", pady=(6, 0))
        self.asr_ep_lbl = ui.GlassLabel(test_row, text="", fg=ui.TEXT3,
                                        font=(ui.FONT, 8), anchor="w",
                                        justify="left", wraplength=316)
        self.asr_ep_lbl.pack(side="left")
        ui.RoundButton(test_row, "测一下", command=self._test_cloud_asr,
                       width=56, height=26).pack(side="right")
        self._refresh_asr_endpoint_label()

        # ===== 分区：聊天区域 & 翻译后端 =====
        b4 = self._section(cfg_left, "聊天区域 & 翻译后端")

        reg = ui.GlassFrame(b4)
        reg.pack(fill="x")
        ui.GlassLabel(reg, text="聊天区域", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=9,
                      anchor="w").pack(side="left")
        self.region_lbl = ui.GlassLabel(reg, text="未设置", fg=ui.TEXT3,
                                         font=(ui.FONT, ui.FS_SMALL), anchor="w")
        self.region_lbl.pack(side="left", padx=(0, 8))
        ui.RoundButton(reg, "框选", command=self._pick_region,
                       width=56, height=28).pack(side="left")

        # OCR 速度档位：墙钟越短翻译越快，但 CPU 成倍涨
        spd_row = ui.GlassFrame(b4)
        spd_row.pack(fill="x", pady=(8, 0))
        ui.GlassLabel(spd_row, text="OCR 速度", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=9,
                      anchor="w").pack(side="left")
        self.ocr_speed = ChatOCR.SPEED_CHOICES          # {1: "...", 2: "...", 4: "..."}
        labels = [self.ocr_speed[k] for k in sorted(self.ocr_speed)]
        sc = ui.RoundCombo(spd_row, labels, width=132, height=28)
        cur_threads = int(self._get("ocr.onnx_threads",
                                    ChatOCR.DEFAULT_THREADS)
                          or ChatOCR.DEFAULT_THREADS)
        sc.set(self.ocr_speed.get(cur_threads,
                                  self.ocr_speed[ChatOCR.DEFAULT_THREADS]))
        sc.pack(side="left")
        sc.bind_select(self._on_ocr_speed_change)
        self.cb_ocr_speed = sc

        import os as _os
        cores = _os.cpu_count() or 4
        safe = ChatOCR.threads_safe_limit()
        hint = "墙钟越短越快，CPU 占用越高"
        if cores < 8:
            hint += f"（{cores} 核，建议≤「{self.ocr_speed[safe]}」）"
        self.spd_hint = ui.GlassLabel(
            b4, text=hint,
            fg=ui.TEXT3, font=(ui.FONT, 8),
            anchor="w", justify="left")
        self.spd_hint.pack(fill="x", pady=(3, 0))

        tr_row = ui.GlassFrame(b4)
        tr_row.pack(fill="x", pady=(8, 0))
        ui.GlassLabel(tr_row, text="翻译", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=9,
                      anchor="w").pack(side="left")
        self.backend = tk.StringVar(value=self._get("translate.backend", "auto"))
        bc = ui.RoundCombo(tr_row, ["auto", "llm", "bing", "google"], width=88, height=28)
        bc.set(self.backend.get())
        bc.pack(side="left")
        bc.var.trace_add("write", lambda *_: self._set(
            "translate.backend", bc.var.get()))
        self.cb_backend_ui = bc

        # base_url 占一行，model / key / 保存 另起一行（右列窄，挤一行会裁掉按钮）
        llm_row = ui.GlassFrame(b4)
        llm_row.pack(fill="x", pady=(8, 0))
        ui.GlassLabel(llm_row, text="LLM URL", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=9,
                      anchor="w").pack(side="left")
        self.e_base = ui.RoundEntry(llm_row, width=290, height=28,
                                    placeholder="https://api.deepseek.com/v1")
        self.e_base.set(self._get("translate.llm.base_url", ""))
        self.e_base.pack(side="left")

        llm_row2 = ui.GlassFrame(b4)
        llm_row2.pack(fill="x", pady=(6, 0))
        ui.GlassLabel(llm_row2, text="模型", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=9,
                      anchor="w").pack(side="left")
        self.e_model = ui.RoundEntry(llm_row2, width=110, height=28,
                                     placeholder="deepseek-chat")
        self.e_model.set(self._get("translate.llm.model", ""))
        self.e_model.pack(side="left")
        ui.GlassLabel(llm_row2, text="密钥", fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL)).pack(side="left", padx=(6, 0))
        self.e_key = ui.RoundEntry(llm_row2, width=128, height=28, show="*",
                                   placeholder="sk-xxxxxx")
        self.e_key.set(self._get("translate.llm.api_key", ""))
        self.e_key.pack(side="left", padx=(4, 0))
        ui.RoundButton(llm_row2, "保存", command=self._save_llm,
                       width=56, height=28).pack(side="left", padx=(6, 0))

        # ===== 右半：日志（常驻，不随页签切换）=====
        card5 = ui.RoundCard(self.log_pane, pad=12)
        card5.pack(fill="both", expand=True, padx=10, pady=10)
        b5 = card5.body
        ui.GlassLabel(b5, text="运行日志", fg=ui.TEXT2,
                      font=(ui.FONT, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 6))

        log_wrap = ui.GlassFrame(b5)
        log_wrap.pack(fill="both", expand=True)
        # 用 Canvas 自绘而不是 tk.Text：Text 的 bg 只能纯色，
        # 会把卡片背后的壁纸挡成一块色板。GlassTextLog 把玻璃图和文字
        # 画在同一个 Canvas 上，日志区域就是真透明的。
        # 日志要长期阅读，比普通卡片多叠一点白（0.32 → 0.52）：
        # 仍然能看到背后图案的轮廓和色调，但文字不会被深色区域吃掉。
        self.txt = ui.GlassTextLog(
            log_wrap, radius=0, layers=((ui.CARD, 0.40),),
            font=(ui.FONT, ui.FS_SMALL), fg=ui.TEXT2, padding=8)
        self.txt.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(log_wrap, command=self.txt.yview,
                           style="Vertical.TScrollbar")
        sb.pack(side="right", fill="y")
        self.txt.configure(yscrollcommand=sb.set)

        self._refresh_devices(initial=True)
        # 按语音开关显隐 TTS 设备/音色/语音热键等控件
        self._apply_voice_ui()

        # Windows 11 窗口圆角 + 深色标题栏（Win10 上这两个调用会静默失败）
        try:
            self.root.update_idletasks()
            hwnd = winapi.top_level_hwnd(self.root)
            # 圆角统一交给下面的 GDI 大圆角区域；DWM 自身圆角若同时生效，
            # 两套圆角半径不一致会在四角叠出一圈浅色双线。
            winapi.set_rounded_window(hwnd, winapi.DWMWCP_DONOTROUND)
            winapi.set_dark_titlebar(hwnd, True)
            # 去掉系统标题栏，让界面顶到窗口最上沿（head 那条栏接管标题栏职责）
            if self._get("ui.frameless", True):
                # remove_resize=True：连 WS_THICKFRAME 一起去掉。
                # 那个样式会在窗口四周画一圈 7px 的深色系统边框
                # （实测 RGB≈#2B2B2B），浅色界面上就是顶上那根黑线。
                # 代价是失去系统级边缘拖拽，用 _bind_resize_edges() 补回来。
                if winapi.strip_caption(hwnd, remove_resize=True):
                    self._frameless = True
                winapi.keep_shadow(hwnd)      # 补回阴影和圆角
                # 去掉 DWM 残余边框描边（否则四角会留一圈浅色细线）
                winapi.set_border_none(hwnd)
            # 大 R 角：DWM 的圆角改不了半径，只能自己裁窗口。
            # 窗口尺寸变了必须重裁，否则圆角会被拉伸成椭圆。
            self._round_hwnd = hwnd
            self._apply_win_radius()
            # 摘掉 WS_THICKFRAME 后系统不再管边缘拖拽，自己补上
            if self._frameless:
                self._bind_resize_edges()

            def _resize_region(_e=None):
                if _e is not None and getattr(_e, "widget", None) is not self.root:
                    return
                if getattr(self, "_is_dragging", False):
                    return      # 拖动时跳过 SetWindowRgn
                # 拖动窗口时尺寸没变，SetWindowRgn 不用重做
                w, h = self.root.winfo_width(), self.root.winfo_height()
                if (w, h) == getattr(self, "_region_wh", None):
                    return
                self._region_wh = (w, h)
                self.root.after_idle(self._apply_win_radius)

            self.root.bind("<Configure>", _resize_region, add=True)
        except Exception:
            pass


    def _check_env_deps(self) -> None:
        """关于页的「查依赖」：缺哪个包、怎么补，直接说清楚。"""
        def work():
            missing = envcheck.missing_deps()
            optional = envcheck.optional_deps()
            if not missing:
                self.log("[环境] 必需依赖齐全，Python "
                         f"{envcheck.describe_python()} 受支持")
            else:
                self.log(f"[环境] 缺 {len(missing)} 个依赖：{'、'.join(missing)}")
                self.log("       删掉 .venv 目录 → 双击 setup.ps1 重装（会自动挑 3.10~3.14 的 Python）")
            if optional:
                self.log(f"[环境] 可选依赖缺失（对应功能降级）：{'、'.join(optional)}")
            st = envcheck.python_state()
            if st != "ok":
                self.log(f"       注意：当前 Python {envcheck.describe_python()} 不受支持，先换 3.13")
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ 中译英语音开关
    def _voice_enabled(self) -> bool:
        """是否启用「中文 → 英文语音（TTS 送进游戏麦克风）」。"""
        return bool(self._get("tts.enabled", True))

    def _disable_voice(self) -> None:
        """弹窗里选「我不需要使用中译英语音」：写配置并隐藏语音相关配置。"""
        self._set("tts.enabled", False)
        self._apply_voice_ui()
        self.log("[语音] 已关闭中译英语音；中文→英文译文与复制仍然可用")

    def _apply_voice_ui(self) -> None:
        """按 tts.enabled 显隐 TTS 设备 / 音色 / 风格 / 语音热键等控件。

        只隐藏语音输出相关配置；中文→英文译文、剪贴板复制保留不动。
        """
        on = self._voice_enabled()

        row = getattr(self, "_row_tts", None)
        if row:
            if on:
                if not row.winfo_manager():
                    row.pack(fill="x", pady=3,
                             before=getattr(self, "_row_check", None))
            else:
                row.pack_forget()

        for row in (getattr(self, "_row_voice", None),
                    getattr(self, "_row_style", None)):
            if not row:
                continue
            if on:
                if not row.winfo_manager():
                    row.pack(fill="x", pady=(6, 0),
                             before=getattr(self, "_row_actions", None))
            else:
                row.pack_forget()

        btn = getattr(self, "_btn_test_tts", None)
        if btn:
            if on:
                if not btn.winfo_manager():
                    btn.pack(side="left", padx=(6, 0))
            else:
                btn.pack_forget()

        for key in getattr(self, "_voice_hk_keys", ()):
            cell = getattr(self, "_hk_cells", {}).get(key)
            if not cell:
                continue
            if on:
                if not cell.winfo_manager():
                    cell.pack(side="left", padx=(0, 10))
            else:
                cell.pack_forget()

        try:
            self._refresh_me_label()
        except Exception:
            pass
        # 关于页速查里的语音行跟随显隐（钩子由 AboutMixin 提供）
        hook = getattr(self, "_apply_about_voice_ui", None)
        if hook:
            try:
                hook()
            except Exception:
                pass

    def _device_row(self, parent, label: str, key: str):
        """一行设备选择：标签 + 圆角下拉。行容器挂在 rc.row 上便于显隐。"""
        row = ui.GlassFrame(parent)
        row.pack(fill="x", pady=3)
        ui.GlassLabel(row, text=label, fg=ui.TEXT2,
                      font=(ui.FONT, ui.FS_SMALL), width=11,
                      anchor="w").pack(side="left")
        rc = ui.RoundCombo(row, [], width=248, height=30)
        rc.set(self._get(key, "") or "")
        rc.pack(side="left")
        rc.bind_select(lambda: self._set(key, rc.get()))
        rc.row = row
        return rc


    def _key_probe(self) -> None:
        """按住任意键，看键盘/鼠标到底发出什么。

        键盘走 GetAsyncKeyState 轮询，鼠标侧键额外挂 WH_MOUSE_LL 钩子
        （GetAsyncKeyState 对 XBUTTON 不可靠），两条路都显示出来。
        """
        top = tk.Toplevel(self.root)
        top.title("按键检测")
        top.geometry("460x210")
        top.attributes("-topmost", True)
        ttk.Label(top, text="按住你想用的那个键（含 Fn 组合 / 鼠标侧键）",
                  font=(FONT, 10)).pack(pady=(12, 4))
        big = ttk.Label(top, text="等待按键…", font=(FONT, 16, "bold"),
                        foreground="#7DD3FC")
        big.pack(pady=4)
        hint = ttk.Label(top, text="", style="Hint.TLabel")
        hint.pack(pady=2)
        mouse_lbl = ttk.Label(top, text="鼠标钩子：启动中…", style="Hint.TLabel")
        mouse_lbl.pack(pady=2)

        names = {v: k.upper() for k, v in winapi.VK.items()}
        deadline = time.time() + 30
        last_vk = [0]

        # 侧键钩子：能捕获游戏里的 XBUTTON
        hook = winapi.MouseHook()
        hook_state = {"hits": 0}

        def on_mouse(vk: int, down: bool):
            if not down:
                return
            hook_state["hits"] += 1
            name = "MOUSE4" if vk == 0x05 else "MOUSE5"
            self.root.after(0, lambda: (
                big.configure(text=f"VK 0x{vk:02X}   ({name})"),
                mouse_lbl.configure(text=f"鼠标钩子：捕获到 {name} ✓"),
                hint.configure(text="鼠标侧键可用，去面板把它设成触发键")))

        for vk in (0x05, 0x06):
            hook.bind(vk, on_press=lambda v=vk: on_mouse(v, True))
        hook_ok = hook.start()
        mouse_lbl.configure(
            text=f"鼠标钩子：{'已安装 ✓ 按侧键试试' if hook_ok else '安装失败，见日志'}")

        def poll():
            if not top.winfo_exists():
                hook.stop()
                return
            if time.time() > deadline:
                big.configure(text="超时，已停止")
                hook.stop()
                return
            for vk in range(0x01, 0xFF):
                if winapi.user32.GetAsyncKeyState(vk) & 0x8000:
                    if vk != last_vk[0]:
                        last_vk[0] = vk
                        name = names.get(vk, "?")
                        big.configure(text=f"VK 0x{vk:02X}   ({name})")
                        if vk == 0x71:
                            hint.configure(text="这就是 F2，程序能识别 ✓")
                        elif vk == 0x32:
                            hint.configure(text="这是数字 2！键盘没发出 F2 —— "
                                                "游戏会切枪，程序也认不到")
                        elif 0x70 <= vk <= 0x7B:
                            hint.configure(text="F 区键，可以选")
                        elif vk in (0x05, 0x06):
                            hint.configure(text="鼠标侧键，推荐用在 FPS 里")
                        else:
                            hint.configure(text="")
                    break
                if last_vk[0] == vk:
                    last_vk[0] = 0
            top.after(25, poll)

        def close():
            hook.stop()
            top.destroy()

        ttk.Button(top, text="关闭", command=close).pack(pady=6)
        poll()


    # ============================================================ 识别服务
    _ASR_PROV_MAP = {
        "跟随翻译": "",
        "阿里云百炼": "dashscope",
        "OpenAI 兼容": "openai",
        "DeepSeek": "deepseek",
    }
    _ASR_PROV_BACK = {v: k for k, v in _ASR_PROV_MAP.items()}


    def _show_loading(self) -> None:
        """快速显示一个空窗口 + 加载提示（用户立即看到窗口）。"""
        self.root.title(f"ValoTalk v{__version__}")
        self.root.geometry("1024x768")
        self.root.minsize(880, 660)
        try:
            self.root.configure(bg="#F0F0F5")
        except Exception:
            pass
        self._loading_lbl = tk.Label(
            self.root, text="ValoTalk 加载中…", bg="#F0F0F5",
            fg="#8E8E99", font=("Microsoft YaHei UI", 16))
        self._loading_lbl.place(relx=0.5, rely=0.45, anchor="center")
        self.root.update_idletasks()

    def _init_web(self) -> None:
        """Web 模式：不建 Tk 主界面，只起字幕线程、后台队列泵、遥控、热键与自动检查。"""
        try:
            # 常驻公告条：后台拉取远端公告并落缓存，失败静默沿用兜底
            self._start_announce_background()
            # 原生置顶字幕窗放进独立 Tk 线程，避免与 WebView2 STA 抢消息队列。
            self._overlay_host = OverlayHost(
                self._get, self._set,
                on_moved=lambda _x, _y: self._refresh_pos_label())
            if self._overlay_host.start():
                self.overlay = self._overlay_host
                self.log("[字幕] 原生置顶窗已就绪")
            else:
                self.overlay = None
                self.log("[字幕] 置顶窗线程未就绪，字幕仅写配置")
            self._bind_hotkeys()
            self.root.after(40, self._pump_ui)
            self.root.after(150, self._start_remote)
            self.root.after(300, self._autostart)
            self.root.after(4000, self._check_update_async)
        except Exception as e:
            self.log(f"[web] 后台初始化: {type(e).__name__}: {e}")

    def _build_ui_and_finish(self) -> None:
        """加载完 UI 后移除加载提示，显示正式界面。"""
        try:
            self._loading_lbl.destroy()
        except Exception:
            pass
        self._build_ui()
        self._bind_hotkeys()

        self.overlay = Overlay(self.root, self._get, self._set)
        if not self._get("overlay.click_through", True):
            self.overlay.bind_drag()
        self.overlay.on_moved = lambda _x, _y: self._refresh_pos_label()
        self._refresh_pos_label()
        self._refresh_asr_mode_label()

        self.updater = updater.Updater(self._get, log=self.log)
        self._update_dialog = None

        self.root.after(40, self._pump_ui)
        self.root.after(150, self._start_remote)
        self.root.after(1800, self._check_permission)
        self.root.after(300, self._autostart)
        self.root.after(4000, self._check_update_async)
        self.root.protocol("WM_DELETE_WINDOW", self.shutdown)


def main() -> None:
    # 先查 Python 版本：版本不对的话，后面 import 里那堆原生扩展会报
    # "No matching distribution found" 一类的错，用户根本看不出是版本问题。
    if not envcheck.check_or_exit():
        raise SystemExit(2)
    App().run()


if __name__ == "__main__":
    main()