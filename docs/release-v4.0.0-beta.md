# v4.0.0-beta 发版清单

> 状态：本地双目录交换模拟已通过，产物按最新源码重打。**尚未推送远端、未建 tag/Release**，发布需当次明确授权后再执行。

## 1. 版本号

- 版本：`4.0.0-beta`（`valotalk/__init__.py`，`PRERELEASE = True`，**测试版 / Pre-release**）
- 远端仓库：`LinDS-9A/ValoTalk`
- 目标 tag：`v4.0.0-beta`
- 发布时 GitHub Release 须勾选 **Pre-release**；beta 线路用户在「更新线路」选 beta，stable 线路默认看不到 -beta tag。

## 2. 本地产物（已核对）

| 产物 | 路径 | 说明 |
| --- | --- | --- |
| onedir | `dist/ValoTalk/`（`ValoTalk.exe` + `_internal/`） | 最新源码构建，含 ping 延时与启动清理残留 |
| exe 分发包 | `dist/ValoTalk-v4.0.0-beta-exe.zip` | 顶层单文件夹 `ValoTalk/`，`testzip` 无损坏；不含 config/models/cache/logs |
| 源码更新包 | `dist/ValoTalk-v4.0.0-beta.zip` | 顶层 `ValoTalk-v4.0.0-beta/`，含 `valotalk/`（含 web_app/web）、`run.bat`、README、CHANGELOG、requirements、config.example；不含 models/cache/logs |

打包版程序内更新拉取的固定地址：

```
https://cdn.jsdelivr.net/gh/LinDS-9A/ValoTalk@v4.0.0-beta/dist/ValoTalk-v4.0.0-beta-exe.zip
```

> 注意：`dist/` 在 `.gitignore` 里，jsdelivr 只能镜像 tag 内已提交的文件。**两个 zip 都必须强制加入 `v4.0.0-beta` tag**，否则程序内查得到版本但下不到包。

## 3. 本地模拟结果（已通过）

临时双目录跑通 updater 真实生成的交换批处理：

- 新 exe 就位且与暂存包一致；暂存 exe 已移走
- 新 `_internal/` 就位；旧 `_internal/` 标记移走
- 旧 `_internal` → `_internal.old`、旧 exe → `ValoTalk.exe.old` 备份在位
- `config.json` / `models/` 保留不动
- 新包启动标记写入；交换链路逻辑正确
- 新版启动时清理上一轮残留：交接标记 `pending.json` 与暂存目录 `staging/`（已单测验证删除）

遗留：GUI 真实重启（UAC 提权、WebView 首屏、托盘、字幕置顶窗）仍需在干净机器上人工复验。

## 4. 发布步骤（授权后执行）

### 4.1 提交源码并强制入库分发包

```powershell
cd E:\rea-work\valotalk
git status --short

# 强制把被忽略的两个分发包加入暂存（exe 包 + 源码包，都走 CDN @tag）
git add -f dist/ValoTalk-v4.0.0-beta-exe.zip dist/ValoTalk-v4.0.0-beta.zip
git commit -m "chore(release): v4.0.0-beta exe 与源码分发包"
```

### 4.2 打 tag 并推送

```powershell
git tag -a v4.0.0-beta -m "ValoTalk v4.0.0-beta Web 版 + exe 整包自更新"
git push origin main
git push origin v4.0.0-beta
```

### 4.3 创建 GitHub Release

- 地址：https://github.com/LinDS-9A/ValoTalk/releases
- Tag：`v4.0.0-beta`，Release 标题：`ValoTalk v4.0.0-beta`，勾选 **Pre-release**
- 可把 `ValoTalk-v4.0.0-beta-exe.zip` 同时作为 Release 附件上传（程序内更新走 CDN @tag，附件供手动下载）
- Release 备注见第 5 节

## 5. Release 备注文案（取自 CHANGELOG v4.0.0-beta）

```
### 界面与交互（Web 版）

- 主界面由 Tkinter 迁移到 PyWebView 本地 Web 壳，磨砂玻璃卡片 + 原生滚动
- 系统托盘常驻；关闭 ✕ 可选择「退出程序」或「隐藏到托盘」
- 关于页新增「打开官网」（valotalk.me）与「加入交流群」二维码弹窗
- 赞助二维码、背景图与浅色/简约外观模式接通；全界面字号统一调大 2px
- 框选聊天区按钮改为横向自适应，坐标标签不换行
- 公告条移到顶栏下方全局常驻：远端公告 JSON 实时下发，本地缓存 + 内置文案三级兜底；短文居中、长文纵向滚动

### 打包与更新

- Web 入口 PyInstaller onedir 打包（ValoTalk.exe + _internal/）
- exe 版支持整包自更新：下载暂存 → 退出后后台批处理交换并重启，config.json / models / cache / logs 保留
- 交换批处理延时改用 ping，避免无控制台环境下 timeout 报错
- 启动时清理上一轮更新残留的交接标记与暂存目录

### 核心修复：语音输入录不到声音

1. 先启动采集再下载模型，避免模型下载期间按快捷键录不到声音
2. 主动按键说话不再过 VAD，直接录原始音频

### 其他

- 进程优先级提到最高（Realtime + TimeCritical）
- 国内更新加速（gh-proxy 代理）
- 清除所有诊断日志
```

## 6. 发布后验证

1. 浏览器直连 CDN zip 地址，确认能下载：
   `https://cdn.jsdelivr.net/gh/LinDS-9A/ValoTalk@v4.0.0-beta/dist/ValoTalk-v4.0.0-beta-exe.zip`
2. 版本列表 API 能看到 `v4.0.0-beta`：`https://data.jsdelivr.com/v1/packages/gh/LinDS-9A/ValoTalk`
3. 解压新包到干净目录，双击 `ValoTalk.exe`，人工复验：WebView 首屏、托盘菜单、字幕置顶窗、试听音色、框选聊天区、检查更新链路、测试版徽章。

## 7. 待办与注意事项

- **图片资源被忽略**：`*.png` 在 `.gitignore` 中，群二维码/赞助码等只打进了 exe zip；源码 tag 与逐文件兜底通道不含这些 png，源码版对应按钮会置灰。
- **干净机器复验**：目标机需装有 WebView2 Evergreen 运行时；真实新旧版本差的交换重启链路尚未在干净机器实机验证。
- 发布动作（push、建 tag、建 Release、勾选 Pre-release）当前未执行，需明确授权。
