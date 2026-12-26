# ValoTalk 界面层迁移方案（Tkinter → 本地 Web UI / PyWebView）

## 1. 背景与目标
现状：桌面界面是 Python + Tkinter，毛玻璃档下面板/卡片各自按窗口位置裁剪壁纸，
滚动时位置变化导致背景裁剪缓存逐帧失效，整树重算 PIL 玻璃图（单次冷重绘两百毫秒级），
表现为滚轮滑动卡顿；且卡片烘焙的壁纸裁剪会随内容一起滚动，出现背景跟随移动。

目标：后端翻译 / 识别 / OCR / TTS / 遥控 / 热键 / 托盘 / 字幕悬浮窗全部保留，
只把**界面层**重写为本地 Web 应用（PyWebView 内嵌浏览器壳）：
- CSS `backdrop-filter` 做真毛玻璃，不再用 PIL 逐帧重绘；
- 浏览器原生滚动，页面内容作为整组卡片悬浮在固定背景之上，滚动零后端重绘；
- 窗口无边框、可拖动、圆角，沿用现有 4:3 布局与配色。

## 2. 结论
- 技术栈：**PyWebView 6.x（EdgeChromium / WebView2 壳）** + 本地静态服务（内置 bottle）。
- 后端 Python 服务不拆进程，与前端同进程；JS ↔ Python 走 PyWebView JS API。
- 旧 Tkinter 入口 `python -m valotalk` 暂时保留，与新 Web 入口并行，待新界面验收后再下线。

## 3. 总体架构
```
┌──────────────────────────── 浏览器壳 (PyWebView) ────────────────────────────┐
│ 前端 index.html / style.css / app.js                                          │
│  - 固定背景层（壁纸，只渲染一次）                                             │
│  - 整组悬浮卡片（静态磨砂块，滚动不重绘）                                     │
│  - 事件：点击/选择/开关/下拉 → 调 window.pywebview.api.*                       │
└───────────────────────────────▲─────────────────────────────────────────────┘
                                 │  JS API（仅基本类型：dict/list/str/bool/int）
┌───────────────────────────────┴─────────────────────────────────────────────┐
│ Python 后端服务（复用现有模块）                                                │
│  Bridge（app_web.py）：暴露状态读取、动作调用、状态推送                        │
│  解耦层 UiPort：后端只面向接口，不直接碰 Tk 控件                              │
│  asr / asr_cloud / translate / tts / ocr / capture / audio_filter / workers  │
│  remote / hotkeys / tray / overlay / config / profiles / updater …          │
└─────────────────────────────────────────────────────────────────────────────┘
```

## 4. 后端可复用模块（原则上不改业务逻辑）
| 模块 | 职责 | 迁移处理 |
|---|---|---|
| asr.py / asr_cloud.py | 语音识别 | 原样复用 |
| translate.py | 翻译链路 | 原样复用 |
| tts.py / voice_catalog.py | TTS 与音色 | 原样复用 |
| ocr.py / capture.py / audio_filter.py | OCR、音频采集、过滤 | 原样复用 |
| app_workers.py | 识别/翻译/OCR 流水线线程 | 原样复用，仅改界面回调 |
| remote.py | 手机遥控（WiFi） | 原样复用，二维码改前端展示 |
| app_hotkeys.py | 全局热键 / PTT | 原样复用 |
| app_tray.py | 系统托盘 | 复用，壳层托盘需另接 |
| overlay.py | 字幕悬浮窗（置顶、可拖动） | 二期评估：保留原生 Tk 悬浮窗，或第二个 WebView 窗口 |
| config.py / profiles.py | 配置与模型配置 | 原样复用 |
| updater.py / envcheck.py | 自动更新 / 环境自检 | 原样复用 |
| terms.py / callouts.py / team_filter.py | 术语 / 喊话 / 队伍过滤 | 原样复用 |

## 5. 需要抽象的耦合点（二期前必须先做）
现在后端直接读写 Tk 控件，例如：
`cb_game["values"]`、`chk_me.set_text(...)`、`model_var.get()`、`v_cpu.get()`、
`self.txt.append(line)`、`self.state_lbl.configure(...)`。

引入一个 `UiPort` 接口，后端只面向它调用：
- `state(text: str, color: str)`：顶栏状态文案/颜色
- `append_log(line: str)`：运行日志追加
- `add_overlay(tag, text, original)`：字幕悬浮窗推送
- `set_flag(name, value)`：功能开关
- `devices(game_out, mic_in, tts_out)`：设备下拉选项回填
- `set_model_select(options, value)`、`set_asr_mode_label(text)` …
- `set_state_meter(game_peak, mic_peak)`：采集电平

两个实现：`TkUiPort`（现有行为，逐步替换调用）、`WebUiPort`（桥接前端）。
后端所有界面改动都经由 `UiPort`，不再持有具体控件引用。

## 6. 桥接 API 草案（JS 调 Python）
> 只传/返基本类型；对象用 dict/list。返回 `{ok: bool, data?: ..., error?: str}`。

### 启动 / 停止
- `app.start()` / `app.stop()`：开始 / 停止采集翻译
- `app.toggle_mute()`：静音出向（PTT）

### 设备与模型
- `app.get_devices()` → `{game_out:[...], mic_in:[...], tts_out:[...], game_out_val, mic_in_val, tts_out_val}`
- `app.set_device(kind, name)`：`kind ∈ game_out/mic_in/tts_out`
- `app.detect_devices()`：设备检测并自动回填
- `app.get_models()` / `app.set_model(size)`：识别模型下拉
- `app.get_profile(kind)` / `app.pick_profile(kind)` / `app.save_profile(kind, data)`

### 功能开关
- `app.get_flags()` → `{team, me, chat, show_original, through, cpu, remote, clip}`
- `app.set_flag(name, value)`

### 状态 / 日志（Python 推前端）
- 前端轮询 `app.get_state()` → `{running, muted, state_text, state_color, meter, log_tail, asr_mode}`
- 二期改 WebView 双向通道 / 推送，减少轮询。

### 页面与导航
- `app.show_page(key)`：`home / cfg / about`
- `app.check_update()` / `app.open_github()` / `app.show_qr()` / `app.show_sponsor()`

## 7. 界面组件映射（Tk → Web）
| 现有 Tk 控件 | Web 组件 | 备注 |
|---|---|---|
| RoundCard 卡片 | `<section class="card">` 磨砂块 | 静态，不裁壁纸 |
| RoundCombo 下拉 | `<select>` | 原生样式 + 圆角 |
| RoundButton 主/次按钮 | `<button>` | 蓝/绿/灰状态 |
| 功能开关开关 | `<button class="toggle">` | 绿/白滑动块 |
| 日志框 tk.Text | `<div class="log">` 滚动区 | 浏览器原生滚动 |
| Dock 三图标导航 | 底部悬浮胶囊 `<nav>` | 选中态淡蓝垫片 |
| 设备/模型下拉 | `<select>` | 选项由后端回填 |
| 二维码图片 | `<img>` 后端返回 base64 | 替代 Tk 弹窗 |

## 8. 分阶段实施计划
1. **骨架（本阶段）**：PyWebView 壳 + 本地静态页 + 空桥接 API，窗口可打开、可拖动、圆角；确认 WebView2 渲染正常。
2. **后端解耦**：抽 `UiPort`，把 `app_uibus / app_settings / app_profiles / app_remote / app_about` 里的控件直调换成接口调用；Tk 与 Web 两套实现并行。
3. **顶栏 + 状态 + 日志 + 启停**：接通开始/停止、状态文案、电平、日志尾流。
4. **主页 / 配置页卡片**：设备下拉、功能开关、模型选择、音色与外观项。
5. **关于页 + 遥控二维码 + 托盘 + 更新**：赞助/感谢、公告、二维码、托盘入口、更新检查。
6. **视觉与打包**：固定背景层、磨砂卡片配色、滚动体验对齐；PyInstaller 打包 + WebView2 依赖说明。

### 步骤 2 进度（后端解耦）
- 已抽 `valotalk/ui_port.py`：`UiPort` 抽象 + `TkUiPort`（懒解析现有控件，行为不变）+ `WebUiPort`（内存字典 + `snapshot()`，供桥接读取）。`App.__init__` 实例化 `self.ui`。
- 已改走端口：`app_uibus`（状态文案/颜色、电平、日志尾流）、`app_settings`（设备/服务器/音色/风格/OCR 档位下拉、`model_var/v_cpu/v_through`、我的译文标签、设备提示、识别线路标签、穿透开关）、`app_lifecycle`（开始按钮启用态）、`app_update`（更新按钮忙碌态）、`app_hotkeys`（状态读回、穿透开关）。
- 仍直调 Tk 控件（下一批迁移）：`app_profiles`（端点提示/启用按钮文案）、`app_remote`（遥控状态标签/二维码按钮显隐）、`app_about`（外观/频道下拉、感谢名单）、`app_view`（字号/位置标签）。
- 字幕悬浮窗 `overlay`：web 模式经 `OverlayHost` 放进专用 Tk 线程托管（见下文「原生 Tk 置顶窗专用线程挂起」）。

### 步骤 3 进度（Web 桥接接通状态 / 日志 / 启停）
- `App` 新增 `mode`（`tk` / `web`）：web 模式用 `WebUiPort`，不建 Tk 主窗，隐藏宿主 root 仅给 overlay / `after` 定时器用，后台线程代跑 Tk 事件队列；`run()` 不进 Tk mainloop。
- `web_app.Bridge` 持有 `App`：`get_state` 返回 `running / status / status_color / meter / log_tail`，`start` / `stop` 转发到后端；前端 `app.js` 每 500ms 轮询回填状态、电平、日志尾流，并按 `running` 切换开始/停止按钮。
- 已加保护：web 模式下 `_update_region_label` 等缺失 Tk 控件的读写走 try/except 空转。
- 仍占位：设备/模型下拉、功能开关、音色/外观项（步骤 4）；二维码、赞助、托盘、关于页（步骤 5）。

### 步骤 3 排障记录（桥接点不动 / 日志不回填）
- **桥接引用必须下划线前缀**：PyWebView 的 `get_functions()` 递归枚举 API 对象的非下划线属性；`Bridge.self.app`（整个 App 对象图）、`self.window`（WinForms 窗体）被一路挖到 WebView2 控制器，在非 UI 线程触发 COM 线程亲和性异常并打断输入。现改为 `self._app` / `self._window`，枚举自动跳过。
- **前端 api 必须惰性取值**：`window.pywebview` 是页面加载完成后才注入的；页面脚本在加载时把 `api` 缓存成常量会永久得到 `undefined`，导致轮询拿不到函数、日志不回填、开始按钮无反应。现改为每次 `call()` 时动态取 `window.pywebview.api`，并监听 `pywebviewready` 后再 `refresh()`，保留 500ms 轮询。
- 实测：启动后状态/电平/日志回填；点「开始」后端进入采集、按钮切到「停止」、状态进「运行中」。合成鼠标事件注入 WebView2 不稳，停止按钮的物理点击留待人工验收。

### 步骤 4 进度（主页设备 / 开关 / 模型 / 音色接通）
- `Bridge.get_settings()` 一次性返回：设备下拉（游戏输出/麦克风/TTS 输出，选项来自 capture 枚举、取值来自配置）、服务器、模型档位、音色/风格、功能开关状态；`voice_enabled=False` 时前端隐藏 TTS 输出/音色/风格三行。
- 桥接 setter：`set_device / set_server / set_voice_label / set_style / set_model / set_flag / refresh_devices`；服务器/音色/风格/模型复用现有 `_on_*` 回调（先写 `ui` 端口再触发后端处理），开关里 team/me/chat 走 `_set_flag`，原文/剪贴板直接写配置，穿透/CPU 走对应切换回调。
- `WebUiPort` 增加 `options` 字典保存下拉选项；`set_options` 校验当前值仍在选项内。
- 前端主页：三张设备/模型下拉 + 刷新设备按钮、七个功能开关（队友/我/聊天/原文/穿透/CPU/剪贴板）；下拉选项只在加载时填充，轮询只刷新状态/日志，避免盖住正在操作的控件。
- 仍占位（步骤 5）：遥控开关与二维码、设备检测/自动识别/试听按钮、模型配置库（地址/密钥）、关于页赞助感谢、托盘、OCR 速度档位、热键配置。
- 已用配置保护器无头验证 setter 回写（设备/服务器/模型/原文/剪贴板），退出自动还原用户配置；编译、导入冒烟通过。
- 风格预设回显：`voice_catalog.preset_for(voice, pitch, rate)` 按当前音色/音高/语速精确匹配 `STYLE_PRESETS`，`get_settings` 据此反推下拉值，不再恒显「原声（不调）」；不匹配仍回落原声。
- 模型配置库（`get_profiles/add_profile/del_profile/set_pick`）与关于页（版本/外观/线路/语音开关/公告/赞助图/感谢名单）数据结构与前端渲染已逐项核对一致。

### 步骤 5 进度（遥控 / 设备动作 / OCR 档位）
- 遥控：`set_remote(on)` 后台线程起/停 `RemoteControl`，写 `remote.enabled`；`get_remote_qr()` 用 qrcode+Pillow 出 base64 PNG；前端开关 + 地址行 + 二维码图，关闭时收起。`_start_remote` 里对 `v_remote` 的访问加了空值守卫，web 模式不再碰 Tk 变量。
- 设备动作：`detect_devices()` 复用 `_device_selfcheck`；`preview_voice()` 复用 `_preview_voice`；`set_ocr_speed(label)` 先写端口再走 `_on_ocr_speed_change`。`get_settings` 增返 `ocr_speed` 选项/当前值、`remote` 状态。
- 前端：音频卡片加 OCR 档位下拉、设备检测/试听按钮（试听随语音开关显隐）；功能开关加「手机遥控」。
- 无头保护器验证：遥控起停 + 二维码 base64 生成 + 端口释放均通过；编译、导入冒烟通过。

### 步骤 5 切片：模型配置库接通
- 前端按主页/配置/关于三页拆分（`.page` 显隐 + Dock 高亮）；配置页放模型库卡片。
- 桥接：`get_profiles()` 返回列表（名/地址/是否有 key，**不下发 api_key**）+ 识别/LLM 选中项；`add_profile(name,url,key)` 复用 `profiles.add`，首条自动选作识别/LLM 并给默认模型名；`del_profile(name)` 走 `profiles.remove` + `apply_all` 重建连接；`set_pick(kind,profile,model,enabled)` 写 `models.{kind}` 后复用 `_apply_pick`。
- 前端：配置列表（标记「识别 / LLM」）、名称/地址/密钥输入与添加按钮、识别与 LLM 两行（下拉 + 模型名输入 + 启用开关）；增删/改动后重新拉取，密钥只在后端不落前端。
- 无头保护器验证：增/读/改选/删整条链路通过，退出还原用户配置；编译、JS 语法检查通过。

### 步骤 5 切片：关于页接通
- 桥接：`get_about()` 返回版本/测试版徽章、界面外观档位、更新线路、语音开关、公告文字、感谢名单（本地 thanks.csv/json，不联网）、赞助二维码是否存在；`set_render_mode / set_channel / set_voice` 直接写配置并复用后端 `ui_theme.set_mode`、`_apply_voice_ui`、`_bind_hotkeys`（绕开 Tk 控件读取）；`check_update` 起 worker 线程跑 `updater.check()`，状态机由 `update_status()` 轮询回灌 Web 弹窗（见「更新检查弹窗」切片）；`open_github` 走 webbrowser 打开仓库。
- 前端：关于页含公告条、版本徽章与说明、检查更新/项目主页/打开官网/加入交流群/去配置页按钮、外观与更新线路下拉、语音开关、赞助二维码（后端读 `assets/sponsor.png` 转 base64 data URL 下发，前端点击放大 lightbox）、交流群二维码（`assets/qq_group.png` 转 base64，点击 lightbox 放大）、感谢名单、快捷键速查；语音关闭时隐藏速查里的语音相关行。
- 无头保护器验证：读关于页 + 外观/线路/语音回写通过，退出还原；编译、JS 语法检查通过。

### 步骤 5 切片：热键配置接通
- 桥接：`get_hotkeys()` 返回可选按键（`winapi.HOTKEY_CHOICES`）与六行当前值（说中文发语音/复制/穿透/清屏/静音/回看，标记哪些是语音相关）；`set_hotkey(key,value)` 后端校验空值、重复占用、V 键冲突，通过后写配置、`cfg.save()`、重绑热键，失败返回原因并由前端回滚到旧值。
- 前端：配置页加热键卡片，下拉动态生成；语音关闭时隐藏语音相关热键行。
- 无头保护器验证：读取、合法回写、重复与 V 占用拦截均通过；编译、JS 语法检查通过。

### 步骤 5 切片：字幕字号 / 位置（配置接通，原生置顶窗保留）
- 决策：字幕悬浮窗**保留原生 Tk 置顶窗**，不开第二个 WebView。
- 桥接：`get_subtitle()` 返回字号/坐标/最小最大/是否已挂起；`adj_font(delta)` 字号钳到 12–48；`nudge(direction)` 四向微调；`reset_subtitle_pos()` 贴回下方居中。`overlay` 存在时直接复用旧 `_adj_font/_nudge/_reset_subtitle_pos`；web 模式 `overlay=None` 时只写配置并记日志，位置/预览等原生置顶窗挂起后生效。
- 前端：配置页加「字幕显示」卡片，字号 A−/A+、方向 ↑↓←→、贴回居中按钮与坐标显示。
- 无头保护器验证：读取、加减字号、最小钳制、四向微调、复位均通过；编译、JS 语法检查通过。

### 步骤 5 切片：系统托盘接通（pystray 独立线程，常驻）
- web 模式不再走旧 Tk 托盘：`start()` 在 web 模式跳过 `_show_tray`；Bridge 自管 `pystray` 图标（`assets/icon.png`），在 daemon 线程跑 `icon.run()`，菜单：显示主窗口 / 停止 / 退出。
- **常驻语义**：图标在启动入口（`main()` 建窗后）即 `_ensure_tray()` 创建；停止采集、还原主窗都不移除图标；仅「退出」/顶栏 ✕/进程退出 finally 才 `_hide_tray()` 移除。`start()` 不再自动隐藏 Web 主窗；另留 `hide_to_tray()` 隐藏主窗、保留托盘。「显示主窗口」经 `root.after(0,...)` 交回调度后 `window.restore()+show()`，保留托盘；「停止」走 `app.stop()`；「退出」先移除托盘再 `app.shutdown()`。
- 无头保护器验证：启动后图标存在、`stop()` 后仍在、`_tray_show()` 后仍在、退出清理后移除，均通过；编译通过。窗口显隐与菜单交互需 GUI 人工验收。
- 顶栏全局关闭按钮（✕）：前端 `btn-close` → 桥接 `close_app()`。行为由配置 `ui.close_action` 决定：`quit`（默认）= 停托盘 → `app.shutdown()` → `window.destroy()`；`hide` = 只 `hide_to_tray()` 隐藏主窗、保留常驻托盘，真正退出走托盘「退出」。下拉在关于页「外观与更新」卡片，`set_close_action(label)` 落盘；`events.closed` 与 finally 可能各触发一次 `shutdown`，各 stop 路径均幂等。

### 步骤 5 切片：更新检查弹窗（Web 状态机）
- 决策：更新检查/下载/覆盖/重启沿用后端 `updater`，前端改成 Web 模态框，不再弹旧 Tk `UpdateDialog`。
- 桥接：`check_update()` 起 worker 线程跑 `updater.check()`，状态机写在 Bridge 内（idle/checking/new/downloading/applying/done/failed/latest/fail）；`update_status()` 由前端每 400ms 轮询快照（含当前版本、frozen 标志、info 版本/更新说明/是否测试版）；`update_now()` 下载→覆盖，进度回调 `progress(done,total)` 回填 pct；`update_cancel()` 调 `updater.cancel()`；`update_later()` 写 `update.skipped_version`；`update_restart()` 复用 `App._restart_for_update()`；`update_open_page()` 打开 Releases。
- 前端：`#dlg-update` 遮罩模态框，按状态渲染标题/版本/测试版警告/更新说明/进度条/提示/按钮；new=立即更新/下次再说，downloading=取消，applying 禁用操作，done=立即重启（frozen 版改为「去下载」），failed=重试/下次再说，latest/fail=单按钮确定。
- 验证：无头保护器下 check 落到「已是最新」、无新版时 `update_now()` 守卫返回 `ok:false`、cancel/later 正常、关停 rc=0；config 未污染（字号/坐标/穿透保留原值）。真实有新版的下载/覆盖/重启链路仍需 GUI 人工复验。

### 步骤 5 切片：聊天区域框选（OCR 选区）
- 决策：全屏选区弹窗仍走原生 Tk，但复用字幕专用线程的隐藏 root，不在主界面线程建 Toplevel；`OverlayHost` 新增主机级命令 `_pick_region`（`_exec` 分流，不经过 Overlay 代理），弹窗在所有者线程内创建/销毁。
- 桥接：`pick_region()` 把选区任务丢给宿主线程，`done(region)` 回调在所有者线程写 `ocr.region`、`differ.reset()`、写日志；`get_region()/_region_state()` 回读当前选区文本；`get_settings` 一并回灌。
- 前端：聊天翻译开关下加「框选聊天区」按钮 + 区域标签，仅在聊天翻译开启时显示；选区画完后由后端 `evaluate_js` 主动调用页面 `onRegionPicked` 刷新标签，前端不再轮询。
- 验证：无头保护器下回读既有选区正常、关停 rc=0、配置未污染；真实拖拽框选与 OCR 裁切仍需 GUI 人工复验。
- 已淘汰清理：旧 Tk 迷你悬浮条（点击穿透导致经常点不到，旧版已改系统托盘）。`app_tray.py` 里 `_mini_bar/_on_mini_hover/_on_mini_leave/_check_mini_leave/_mini_bar_check/_hide_mini_bar` 及 `_mini_bar/_mini_bar_hwnd/_mini_hover/_mini_clickthrough` 状态字段为遗留死代码，已一并删除；Web 版顶栏（开始/停止/关闭）+ 托盘（显示主窗/停止/退出）覆盖等价功能，无需重做悬浮条。

### 步骤 5 切片：按键检测弹窗（`_key_probe`）
- 决策：探测逻辑留在后端探针线程，结果经 `evaluate_js` 主动推 Web 弹窗；不再弹旧 Tk `_key_probe` 窗口。
- 桥接：`start_key_probe()` 起轮询线程（25ms 轮询 `GetAsyncKeyState`）+ `MouseHook` 捕获 XBUTTON1/2；`stop_key_probe()` 置停止事件、线程收尾停钩子；`_probe_hint` 复刻旧版 F2/数字 2/F 区/侧键提示；`_push_probe` 推 `{kind, vk, name, hint}`。
- 前端：快捷键卡片加「检测按键」入口，`#dlg-probe` 模态框显示 VK 号 / 键名 / 提示 / 侧键钩子状态；关闭按钮停探针；30s 超时自动结束。
- 验证：无头保护器下探针起停、钩子安装、提示映射正常，关停 rc=0、配置未污染；真实按键 / 鼠标侧键识别仍需 GUI 人工复验。

### 步骤 5 切片：原生 Tk 置顶窗专用线程挂起
- 决策：字幕悬浮窗**保留原生 Tk 置顶窗**（不开第二个 WebView）。web 模式不再 `overlay=None`，而是由新模块 `overlay_host.py` 的 `OverlayHost` 把原生 `Overlay` 放进一条独立 daemon 线程：线程内自建隐藏 Tk root、构造 Toplevel 字幕窗并跑自己的 `mainloop`。
- **线程安全（踩坑记录）**：Tcl 解释器不属于线程间共享，**不能从别的线程直接 `root.after` / `tk.call`**——`after` 内部 `createcommand` 会抢 Tcl 内部锁死等（`InvalidCastException` 类卡死）。外部线程只把 `(method, args, box, event)` 丢进 Python 队列；字幕线程在自己的 `after(120, drain)` 回调里取出、在所有者线程上执行；需回值的读取走队列 + `threading.Event` 等待，超时回退配置默认值。
- **销毁顺序（踩坑记录）**：不能在所有者线程退出后再 `root.destroy()`——Tcl 异步句柄会在 MainThread GC 期被跨线程删除，触发 `Tcl_AsyncDelete: async handler deleted by the wrong thread` 崩溃。`stop()` 只置关闭标志、入队唤醒，所有者线程 `root.quit()` 退出 mainloop；root 对象留到进程退出由解释器统一清理。`stop()` 幂等（闭窗事件与 finally 可能各调一次）。
- 接线：`App._init_web` 起 host 并把 `self.overlay` 指向宿主代理；代理方法面与旧 Tk 模式对齐（`add/clear/recent/preview/set_font_size/font_size/move_by/nudge_*/reset_position/bind_drag/set_click_through/toggle_click_through/x/y`）；`shutdown` 存坐标后调 `host.stop()`。桥接 `_overlay_alive()` 按宿主真实就绪态返回 `live`，未就绪时字号/位置只写配置。
- 验证：无头保护器下就绪、加字、预览、回看、字号、四向微调、复位、关停退出均通过（rc=0，无 AsyncDelete）；真实 `web_app` 进程启动日志见「[字幕] 原生置顶窗已就绪」，运行期未见 STA/COM 报错。窗口内实际字幕渲染与关窗退出仍需 GUI 人工复验。

### 步骤 5 排障：音色试听 `edge-tts: Invalid voice`（桥接方法同名覆盖）
- 现象：Web 音色下拉选了音色、点「试听」报 `合成失败: edge-tts: Invalid voice`，配置 `tts.voice` 始终为空。
- 根因：`web_app.py` 里桥接类有两个同名 `set_voice`——音色选择器版本（参数 label，先 `ui.set_select` 再 `_on_voice_change`）与语音总开关版本（参数 on，写 `tts.enabled`）。Python 后定义覆盖先定义，下拉 onchange 实际落到开关方法，label 被当布尔值，音色 id 从未落配置。
- 修复：音色选择桥接改名为 `set_voice_label`；前端 `sel-voice` onchange 调 `set_voice_label`，语音开关 `flag-voice` 仍调 `set_voice(on)`。`get_settings` 启动时把 server/voice/style/ocr_speed 回填进 `WebUiPort._selects`，并给空 `voice` 兜底到首个可选音色，避免后端回调读到空选择。
- 验证：无头保护器下 `set_voice_label` 后 `tts.voice=en-US-EricNeural`、`ui.get_select` 为对应 label；`set_voice` 独立切换 `tts.enabled`；编译 / `node --check` 通过；overlay 字号 19、坐标 720,1100、穿透 False 未被写脏。真实 edge 联网合成与试听播放仍需 GUI 人工复验。
- 兜底加固：`_preview_voice` 在下拉 label 为空或未映射时，依次回落到配置 `tts.voice`、再按服务器语言取 `DEFAULT_VOICE`，不再把空/原始 label 当 voice id 传给 edge-tts；无可用音色时写日志并返回，不起合成线程。

### 关键修正：前端事件绑定空值保护
- 现象：主页下拉/开关全空，但右侧日志正常、`get_settings()` 无头返回选项齐全。根因是 `bindEvents()` 里直接 `$("x").onclick=...`，某控件取不到元素时抛 `Cannot set properties of null`，整段绑定中断，排在后面的 `refreshSettings()`（拉取并回填下拉/开关）根本没执行。
- 改为 `bindClick/bindChange(id, fn)` 助手：先取元素，缺失只 `console.warn` 并跳过，不再中断整页接线；二维码框等附属元素同样加空值守卫。
- GUI 验收：游戏输出/麦克风/TTS/服务器/模型/音色/风格/OCR 下拉与功能开关均按后端配置回填。

### 关键修正：web 模式不初始化 Tk
- 初版 web 模式仍建隐藏 Tk root 并在后台线程跑 `root.update()`，与 PyWebView 自身的 WebView2(WinForms) STA 线程抢 Win32 消息队列，触发 `CoreWebView2Controller` 非 UI 线程访问（InvalidCastException / E_NOINTERFACE）并把 Python 卡死。
- 现改为：web 模式用 `_DummyRoot`（纯 Python 定时调度 + 无界面空操作）顶替 `self.root`，**主界面线程完全不实例化 `tk.Tk()`**；原生置顶字幕窗由 `OverlayHost` 在独立线程内自建隐藏 Tk root（见「原生 Tk 置顶窗专用线程挂起」），穿透/清屏等回调对未就绪的 overlay 做空值守卫。
- `root.after / after_idle / withdraw / deiconify / lift / destroy / clipboard_* / winfo_*` 等桩方法覆盖 web 模式实际会走到的调用；tk 主窗路径保持不变。

## 9. 风险与待确认
- **WebView2 运行时**：Win10/11 一般自带；打包需确认目标机器可降级到普通浏览器。
- **线程模型**：JS 回调落在桥接线程，后端工作线程必须经队列/锁回主线程再操作状态，避免竞态。
- **桥接序列化**：PyWebView JS API 只认基本类型，numpy/音频对象不进桥。
- **字幕悬浮窗**：已定**保留原生 Tk 置顶窗**（不开第二个 WebView）；web 模式由 `OverlayHost` 在专用线程托管，跨线程调用走 Python 队列编组，不在主界面线程碰 Tk；实际字幕渲染与关窗退出仍需 GUI 复验。
- **托盘**：已定 pystray + Pillow 图标、独立线程；web 模式托盘已接通并常驻（停止/还原不移除，退出才移除），窗口显隐交互待 GUI 验收。
- **静态资源注意**：pywebview 内置 bottle 静态根目录是 `valotalk/web/`，`../assets` 会被挡在根外导致 404；Web 页面引用的图片（`bg.png`、兜底 `sponsor.png`）需放在 `valotalk/web/assets/` 下，CSS/HTML 用 `assets/xxx.png` 相对路径；赞助主图仍走后端 base64 data URL。
- 外观模式：前端按 `get_about().render_mode` 给 `<body>` 加 `mode-glass` / `mode-lite` 类；毛玻璃显壁纸背景 + 半透明磨砂卡片，简约隐藏壁纸、压平卡片/下拉/顶栏为不透明纯色；切换下拉即时生效并落盘。
- **自动更新**：Web 弹窗状态机已接通检查/下载/覆盖/重启分支；真实有新版的下载、备份覆盖与重启链路待 GUI 复验。
- 旧 Tk 界面在新 Web 界面验收通过前保持可用。

## 10. 依赖
新增（requirements.txt）：
- `pywebview>=6.2`（内置 bottle 静态服务）

打包：
- 入口：`launcher_web.py`（PyInstaller 脚本），sys.path 注入 `_MEIPASS` 后调用 `valotalk.web_app.main`；旧 Tk 入口 `launcher.py` 保留不混用。
- `ValoTalk.spec`：Analysis 指向 `launcher_web.py`；datas 含 `valotalk/assets`、`valotalk/web`、整个 `valotalk` 包；hiddenimports 在旧 Tk 清单上补 `webview`、`webview.platforms.edgechromium`、`bottle`、`proxy_tools`、`pythonnet`、`typing_extensions`、`pystray`/`pystray._win32`，以及 `valotalk.web_app`、`valotalk.overlay_host`、`valotalk.ui_port`。
- 产物：onedir `dist/ValoTalk/`（`ValoTalk.exe` + `_internal/`），再压成 README 口径的 `dist/ValoTalk-v{ver}-exe.zip`（顶层单文件夹 `ValoTalk/`，不含 config/models/cache/logs，这些首启在 exe 同层生成）。
- 冒烟：另建控制台/asInvoker 临时 spec 验证进程存活、枚举到音频设备、`msedgewebview2.exe` 子进程拉起、无致命导入错误；验证后丢弃临时 spec 与产物。生产 exe 仍 `console=False`、`uac_admin=True`。
- 待人工复验：在干净机器（或解压目录）双击 exe，确认 WebView 首屏、托盘、字幕置顶窗、试听/框选/更新链路；目标机需有 WebView2 Evergreen 运行时。
- **exe 整包更新**：`updater.py` 区分 frozen/源码两条通道。源码版照旧备份 `valotalk/` 就地覆盖；打包版 exe 与 `_internal` 被运行进程锁住，先把 exe zip 下载暂存到 `cache/update/staging` 并写 `pending.json`，点「立即重启」后由临时批处理（`%TEMP%\valotalk_update_swap.bat`）等主进程退出，把旧 `_internal`/exe 挪成 `.old`、新包就位再启动新 exe；`config.json / models / cache / logs` 不参与交换，新版本启动成功后 `Updater` 构造时清掉 `.old`。打包版没有逐文件兜底（拼不出可执行产物）。
- **发布前提**：exe 更新走 jsdelivr `dist/ValoTalk-v{ver}-exe.zip` 路径（与源码包 `dist/ValoTalk-v{ver}.zip` 区分）；`dist/` 被 gitignore，发版时需把该 zip 强制加入对应 tag，否则程序内下不到 exe 包。
