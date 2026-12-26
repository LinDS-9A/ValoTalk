"""软件内自动更新。

为什么不用 GitHub API：未认证的 api.github.com 每小时只有 60 次配额，
被限流就完全查不到版本；而 github.com 直连在部分网络下根本不通。

所以统一走 cdn.jsdelivr.net —— 它镜像 GitHub 仓库、走 CDN、不限流，
国内也能访问（实测 2.5s）。版本号从仓库里的 valotalk/__init__.py 解析，
文件按 jsdelivr 的单文件 URL 逐个下载。

更新流程：
  1. check()      后台读远端 __version__，和本地比
  2. download()   把 valotalk/*.py + run.bat 拉到 cache/update/staging/
  3. apply()      备份当前版本 → 覆盖 → 下次启动生效

不碰 config.json / models / cache / logs。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import requests
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["Updater", "UpdateInfo", "parse_version", "REMOTE_REPO"]

REMOTE_REPO = "LinDS-9A/ValoTalk"

# ⚠ 不要用 @main —— jsdelivr 的 @main 有 CDN 缓存延迟（实测发布新版后
# 仍返回旧版本，几小时才刷新），会导致「发布了新版但用户查不到」。
# 改用 data.jsdelivr.com 的版本列表 API（立即更新），下载用 @tag 固定版本号。
CDN = f"https://cdn.jsdelivr.net/gh/{REMOTE_REPO}"

# ★ 国内加速代理：GitHub release 下载走这些代理，按顺序尝试
_CN_PROXIES = (
    "https://gh-proxy.com/",
    "https://mirror.ghproxy.com/",
    "https://ghfast.top/",
    "",  # 直连兜底
)
VERSIONS_API = f"https://data.jsdelivr.com/v1/packages/gh/{REMOTE_REPO}"
# GitHub API：新 tag 比 jsdelivr 版本列表更新得及时，还直接给 prerelease 标记。
# 不传 token（未认证 60 次/小时），限流了就当拿不到，不影响主流程。
GH_API = "https://api.github.com"


def _tag_url(version: str, path: str) -> str:
    """@tag 固定版本号 URL：新 tag 第一次请求实时拉，之后命中 CDN 缓存。"""
    return f"{CDN}@v{version}/{path}"

ROOT = Path(__file__).resolve().parent.parent


def is_frozen() -> bool:
    """是否跑在 PyInstaller 打包产物里（而非源码文件夹）。"""
    return bool(getattr(sys, "frozen", False)) or hasattr(sys, "_MEIPASS")


def install_dir() -> Path:
    """程序所在目录。

    打包后：exe 所在文件夹（`ValoTalk/`，与 config.json/models/cache 同层）；
    源码运行：仓库根目录。
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return ROOT

# 要更新哪些文件（相对仓库根）。故意不含 config.json / models / cache。
UPDATE_FILES = [
    "valotalk/__init__.py",
    "valotalk/__main__.py",
    "valotalk/app.py",
    "valotalk/app_about.py",
    "valotalk/app_chrome.py",
    "valotalk/app_hotkeys.py",
    "valotalk/app_lifecycle.py",
    "valotalk/app_update.py",
    "valotalk/app_profiles.py",
    "valotalk/app_remote.py",
    "valotalk/app_settings.py",
    "valotalk/app_tray.py",
    "valotalk/app_uibus.py",
    "valotalk/app_view.py",
    "valotalk/app_workers.py",
    "valotalk/job.py",
    "valotalk/asr.py",
    "valotalk/asr_cloud.py",
    "valotalk/audio_filter.py",
    "valotalk/callouts.py",
    "valotalk/capture.py",
    "valotalk/config.py",
    "valotalk/envcheck.py",
    "valotalk/ocr.py",
    "valotalk/overlay.py",
    "valotalk/profiles.py",
    "valotalk/remote.py",
    "valotalk/team_filter.py",
    "valotalk/terms.py",
    "valotalk/translate.py",
    "valotalk/voice_catalog.py",
    "valotalk/tts.py",
    "valotalk/ui_theme.py",
    "valotalk/winapi.py",
    "valotalk/updater.py",
    "valotalk/update_ui.py",
    # 资源：背景图是界面必需（缺了 GradientPane 直接白屏），
    # 赞助码缺了只是关于页少一块，不致命但一起更新
    "valotalk/assets/announce.txt",
    "valotalk/assets/bg.png",
    "valotalk/assets/icon.ico",
    "valotalk/assets/icon.png",
    "valotalk/assets/sponsor.png",
    "valotalk/assets/thanks.csv",
    "valotalk/assets/thanks.json",
    "run.bat",
    "README.md",
    "CHANGELOG.md",
]

_UA = {"User-Agent": "ValoTalk-Updater/1.0", "Accept": "*/*"}
_VER_RE = re.compile(r'__version__\s*=\s*["\']([\d.]+)["\']')


# ---------------------------------------------------------------- 版本号
def parse_version(text: str) -> tuple[int, ...]:
    """版本号 → 可比较的元组。

    '2.1.2'        → (2, 1, 2, 1)     正式版后缀 1
    '2.1.2-beta'   → (2, 1, 2, 0, 0)  测试版后缀 0，序号 0
    '2.1.2-beta2'  → (2, 1, 2, 0, 2)  测试版序号 2

    为什么要带后缀：以前 '3.0.0-beta' 和 '3.0.0-beta2' 都解析成 (3,0,0)，
    比较时相等 → 装 beta 的人永远检测不到 beta2。现在 beta 序号也参与比较，
    并且正式版（后缀 1）排在所有测试版（后缀 0）之后。
    """
    if not text:
        return ()
    m = re.search(r"(\d+(?:\.\d+)*)", str(text))
    if not m:
        return ()
    try:
        base = tuple(int(x) for x in m.group(1).split("."))
    except ValueError:
        return ()
    low = str(text).lower()
    if any(k in low for k in ("beta", "alpha", "rc", "pre")):
        # 取 beta / rc / alpha 后面的序号（没有就是 0）
        n = 0
        mm = re.search(r"(?:beta|alpha|rc|pre)[.\-_]?(\d+)", low)
        if mm:
            try:
                n = int(mm.group(1))
            except ValueError:
                n = 0
        return base + (0, n)
    return base + (1,)


@dataclass
class UpdateInfo:
    version: str                       # '2.1.3'
    notes: str = ""                    # 更新说明（可能为空）
    files: list[str] = field(default_factory=list)
    # 远端那一版是不是测试版。版本号可能是纯数字（3.0.1），
    # 光看字符串判断不出来，所以 check() 会去读远端 __init__.py 的 PRERELEASE 标记。
    prerelease: bool = False

    @property
    def tag(self) -> str:
        return f"v{self.version}"


# ---------------------------------------------------------------- 下载工具
def _get(url: str, timeout: float = 15.0) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers=_UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception:
        return None


def _get_retry(url: str, tries: int = 3, timeout: float = 15.0) -> bytes | None:
    """CDN 偶尔会抖，重试几次。"""
    for i in range(tries):
        data = _get(url, timeout)
        if data is not None:
            return data
        if i < tries - 1:
            time.sleep(0.6 * (i + 1))
    return None


# ---------------------------------------------------------------- 主体
class Updater:
    def __init__(self, cfg_get, log=None):
        self._get = cfg_get
        self.log = log or (lambda *_a, **_k: None)
        self.last_error = ""
        self._frozen = is_frozen()
        self._root = install_dir()
        self._cache_dir = self._root / "cache" / "update"
        self._staging = self._cache_dir / "staging"
        self._cancel = threading.Event()
        # 新版本启动成功后，清掉上一版交换留下的 .old
        self.cleanup_old_backup()
        # 启动时清掉上一轮更新残留：交接标记 + 暂存目录（下次下载前会重建）
        if self.has_pending_exe_update():
            self.discard_pending()
        self.cleanup()

    @property
    def frozen(self) -> bool:
        return self._frozen

    # ---------- 检查 ----------
    def channel(self) -> str:
        """当前更新线路：stable / beta / lite。

        线路只是「看哪一串 release」，不改代码：
        - stable：只更新到正式版（无 -beta/-lite 后缀的 tag）
        - beta：更新到正式版或 Beta 版（无 -lite 后缀的 tag）
        - lite：更新到轻量版（带 -lite 后缀的 tag）
        """
        try:
            v = str(self._get("update.channel", "stable") or "stable").lower()
        except Exception:
            v = "stable"
        if v.startswith("lite"):
            return "lite"
        if v.startswith("beta"):
            return "beta"
        return "stable"

    def check(self, timeout: float = 12.0) -> UpdateInfo | None:
        """有新版返回 UpdateInfo，已最新/失败返回 None。

        版本号来源有两个，取较新的那个：
        1) data.jsdelivr.com 版本列表 —— 快、没有频率限制，
           但**新 tag 有索引延迟**（实测发完 3.0.1-beta 十几分钟后还查不到）
        2) GitHub Releases API —— 实时，还直接给出 prerelease 标记，
           但未认证时每小时只有 60 次（每次启动查 1 次，够用）

        只看 jsdelivr 会漏掉刚发的版本，所以两个都比一遍。
        """
        self.last_error = ""
        found = self._latest_version(timeout)
        if not found:
            if not self.last_error:
                self.last_error = "连不上更新服务器"
            return None
        remote, pre = found
        local = self.local_version()
        if parse_version(remote) <= parse_version(local):
            return None
        # GitHub 给了准确标记就用它；只从 jsdelivr 拿到时才去读远端 __init__.py
        return UpdateInfo(version=remote,
                          notes=self._fetch_notes(remote),
                          files=list(UPDATE_FILES),
                          prerelease=bool(pre) or self._fetch_prerelease(remote))

    def _fetch_prerelease(self, version: str) -> bool:
        """远端那一版是不是测试版。

        版本号可能是纯数字（3.0.1 但 GitHub 上标的是 Pre-release），
        光看字符串判断不出来，所以去读那个 tag 的 __init__.py，
        看里面有没有 `PRERELEASE = True`。文件很小、走 CDN，代价可接受。
        """
        if any(k in version.lower() for k in ("beta", "alpha", "rc", "pre")):
            return True
        raw = _get(_tag_url(version, "valotalk/__init__.py"), timeout=8)
        if not raw:
            return False
        try:
            text = raw.decode("utf-8", "ignore")
        except Exception:
            return False
        return re.search(r"^\s*PRERELEASE\s*=\s*True", text, re.M) is not None

    def _latest_version(self, timeout: float) -> tuple[str, bool] | None:
        """远端最新版本号 → (版本, 是否测试版)；查不到返回 None。

        两个来源各自给出候选，按 parse_version 比大小取较新的。
        """
        best = ""
        best_pre = False

        # ---- 来源一：jsdelivr 版本列表 ----
        raw = _get_retry(VERSIONS_API, tries=2, timeout=timeout)
        if raw:
            try:
                data = json.loads(raw.decode("utf-8", "ignore"))
                vs = [v.get("version", "") for v in data.get("versions", [])]
                vs = [v for v in vs if v]
                vs = self._in_channel(vs)
                for v in vs:
                    if parse_version(v) > parse_version(best):
                        best = v
            except Exception as exc:
                self.last_error = f"版本列表解析失败：{exc}"

        # ---- 来源二：GitHub Releases（更新更及时，且带 prerelease 标记）----
        gh = self._latest_from_github(timeout)
        if gh:
            gv, gpre = gh
            if parse_version(gv) > parse_version(best):
                best, best_pre = gv, gpre
            elif gv and parse_version(gv) == parse_version(best) and gv == best:
                # 同版本时以 GitHub 的标记为准
                best_pre = gpre

        if not best:
            return None
        return best, best_pre

    def _in_channel(self, versions: list[str]) -> list[str]:
        """按线路过滤版本号。

        轻量版用 -lite 后缀的 tag。版本号比较那套（parse_version）认不出
        -lite，3.1.0 和 3.1.0-lite 会算成同一个数，所以必须先按后缀
        分流再比大小 —— 否则轻量线用户会漏更新、或者被「跨线升级」。

        轻量线一个 tag 都没有时回落到正式线：宁可让他继续更新，
        也别把人卡在一个永远显示「已是最新」的版本上。
        """
        ch = self.channel()
        if ch == "lite":
            picked = [v for v in versions if v.lower().endswith("-lite")]
            return picked or [v for v in versions
                              if not v.lower().endswith("-lite")]
        if ch == "beta":
            # Beta 线：正式版 + Beta 版（排除 lite）
            return [v for v in versions if not v.lower().endswith("-lite")]
        # stable：只看正式版（排除 beta 和 lite）
        return [v for v in versions
                if not v.lower().endswith(("-lite", "-beta"))
                and "-beta" not in v.lower()]

    def _latest_from_github(self, timeout: float) -> tuple[str, bool] | None:
        """从 GitHub Releases API 取最新非草稿版本的 (版本号, 是否预发布)。

        不传 token：未认证每小时 60 次，够用；拿不到就返回 None 让
        jsdelivr 的结果兜着，不影响主流程。
        """
        raw = _get(f"{GH_API}/repos/{REMOTE_REPO}/releases?per_page=10",
                   timeout=timeout)
        if not raw:
            return None
        try:
            items = json.loads(raw.decode("utf-8", "ignore"))
        except Exception:
            return None
        if not isinstance(items, list):
            return None
        best = ""
        best_pre = False
        for it in items:
            if not isinstance(it, dict) or it.get("draft"):
                continue
            tag = str(it.get("tag_name") or "")
            v = tag[1:] if tag.startswith("v") else tag
            if not v or not parse_version(v):
                continue
            if not self._in_channel([v]):
                continue
            if parse_version(v) > parse_version(best):
                best = v
                best_pre = bool(it.get("prerelease"))
        if not best:
            return None
        return best, best_pre

    def local_version(self) -> str:
        from . import __version__
        return __version__

    def _fetch_notes(self, version: str) -> str:
        """更新说明。CDN 拿不到 release body，退而读仓库里的 CHANGELOG 段落。"""
        raw = _get(_tag_url(version, "CHANGELOG.md"), timeout=8)
        if not raw:
            raw = _get(f"{CDN}@main/CHANGELOG.md", timeout=8)   # 兜底
        if not raw:
            return ""
        try:
            text = raw.decode("utf-8", "ignore")
        except Exception:
            return ""
        # 取 `## vX.Y.Z` 到下一个 `## ` 之间的内容
        pat = re.compile(
            rf"^##\s*v?{re.escape(version)}\b.*?$(.*?)(?=^##\s|\Z)",
            re.M | re.S)
        m = pat.search(text)
        return m.group(1).strip() if m else ""

    # ---------- 下载 ----------
    def download(self, info: UpdateInfo,
                 progress=None) -> Path | None:
        """下载更新包到 staging。

        源码版：优先整包 zip，逐文件兜底。
        打包版：只能下载 exe 整包 zip，没有逐文件兜底（拼不出可执行产物）。
        """
        self._cancel.clear()
        if self._staging.exists():
            shutil.rmtree(self._staging, ignore_errors=True)
        self._staging.mkdir(parents=True, exist_ok=True)

        if self._download_zip(info, progress):
            return self._staging
        if self._cancel.is_set():
            self.last_error = "已取消"
            return None
        if self._frozen:
            self.last_error = "未获取到 exe 安装包，请到 GitHub Releases 手动下载"
            return None
        self.log("[更新] zip 没下到，改用逐文件（会慢一些）…")
        return self._download_files(info, progress)

    # ---------- 方式一：整包 zip ----------
    def _download_zip(self, info: UpdateInfo, progress=None) -> bool:
        # ★ 国内加速：多代理按顺序尝试，总有一个能通
        if self._frozen:
            rel = f"dist/ValoTalk-v{info.version}-exe.zip"
        else:
            rel = f"dist/ValoTalk-v{info.version}.zip"
        base_url = _tag_url(info.version, rel)
        urls = [p + base_url for p in _CN_PROXIES if p]
        urls.append(base_url)  # 直连兜底
        if progress:
            try:
                progress(0, 100)
            except Exception:
                pass
        for url in urls:
            if self._try_download(url, progress):
                return True
        return False

    def _try_download(self, url: str, progress=None) -> bool:
        try:
            resp = requests.get(url, timeout=60, stream=True)
            resp.raise_for_status()
            dest = self._staging / "update.zip"
            total = int(resp.headers.get("content-length", 0))
            done = 0
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(65536):
                    if self._cancel.is_set():
                        return False
                    f.write(chunk)
                    done += len(chunk)
                    if progress and total:
                        progress(done, total)
            # 校验 + 解压到 staging
            with zipfile.ZipFile(dest) as z:
                if z.testzip() is not None:
                    raise ValueError("zip 完整性校验失败")
                self._extract_zip(z)
            dest.unlink(missing_ok=True)
            if self._frozen:
                if not (self._staging / "ValoTalk.exe").exists():
                    self.last_error = "exe 包解压后缺少 ValoTalk.exe"
                    return False
            elif not (self._staging / "valotalk" / "app.py").exists():
                self.last_error = "zip 里没有 valotalk/app.py"
                return False
            return True
        except Exception as exc:
            self.last_error = f"zip 下载/解压失败：{exc}"
            return False

    def _extract_zip(self, z: zipfile.ZipFile) -> None:
        """把 release zip 解到 staging。

        - 打包版（frozen）：整包 onedir，全部解出（exe + _internal），不做白名单。
        - 源码版：剥掉顶层目录，只取需要的文件，不带 models/cache/config。
        """
        names = z.namelist()
        tops = {n.split("/")[0] for n in names if "/" in n}
        top = tops.pop() if len(tops) == 1 else ""
        for n in names:
            if n.endswith("/"):
                continue
            rel = n[len(top) + 1:] if top and n.startswith(top + "/") else n
            if not rel or rel.startswith(".."):
                continue
            if not self._frozen:
                # 只取需要的，别把 models / cache / config.json 带进来
                if not (rel.startswith("valotalk/") or rel == "run.bat"
                        or rel in ("README.md", "CHANGELOG.md")):
                    continue
            dst = self._staging / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out)

    # ---------- 方式二：逐文件（兜底） ----------
    def _download_files(self, info: UpdateInfo, progress=None) -> Path | None:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        files = info.files or UPDATE_FILES
        total = len(files)
        ok = 0
        failed: list[str] = []
        lock = threading.Lock()

        def fetch(rel: str) -> tuple[str, bool]:
            if self._cancel.is_set():
                return rel, False
            data = _get_retry(_tag_url(info.version, rel), tries=2, timeout=20)
            if not data:
                return rel, False
            try:
                dst = self._staging / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(data)
                return rel, True
            except Exception:
                return rel, False

        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(fetch, rel): rel for rel in files}
            for fut in as_completed(futures):
                rel, good = fut.result()
                with lock:
                    if good:
                        ok += 1
                    else:
                        failed.append(rel)
                    done = ok + len(failed)
                if progress:
                    try:
                        progress(done, total)
                    except Exception:
                        pass
                if self._cancel.is_set():
                    break

        if self._cancel.is_set():
            self.last_error = "已取消"
            return None

        for rel in ("valotalk/__init__.py", "valotalk/app.py"):
            if not (self._staging / rel).exists():
                self.last_error = f"下载不完整：缺 {rel}"
                return None
        if failed:
            self.log(f"[更新] {len(failed)} 个文件没下到（可忽略）："
                     + "、".join(failed[:4]))
        if ok < max(3, total // 3):
            self.last_error = f"只下到 {ok}/{total} 个文件，放弃"
            return None
        return self._staging

    def cancel(self) -> None:
        self._cancel.set()

    # ---------- 应用 ----------
    def apply(self, staging: Path | None = None) -> bool:
        """应用更新。返回是否成功。

        - 源码版：备份当前 valotalk/ 后就地覆盖。
        - 打包版：exe 和 _internal 被运行中的进程锁住，不能就地替换；
          这里只校验暂存包并写「待更新」标记，真正的交换在退出后由
          `restart_for_update()` 拉起的临时批处理完成。
        """
        staging = staging or self._staging
        if not staging.exists():
            self.last_error = "没有已下载的更新"
            return False

        if self._frozen:
            return self._stage_exe_update(staging)
        return self._apply_source(staging)

    def _apply_source(self, staging: Path) -> bool:
        old = self.local_version()
        backup = self._cache_dir / "backup" / old
        try:
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(ROOT / "valotalk", backup / "valotalk")
            if (ROOT / "run.bat").exists():
                shutil.copy2(ROOT / "run.bat", backup / "run.bat")
        except Exception as exc:
            self.last_error = f"备份失败，已中止：{exc}"
            return False

        done: list[str] = []
        try:
            for rel in staging.rglob("*"):
                if not rel.is_file():
                    continue
                target = ROOT / rel.relative_to(staging)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(rel, target)
                done.append(str(rel.relative_to(staging)))
        except Exception as exc:
            self.last_error = f"覆盖到一半失败：{exc}（备份在 {backup}）"
            self.log(f"[更新] 可用备份回滚：{backup}")
            return False

        self.log(f"[更新] 已覆盖 {len(done)} 个文件，备份在 {backup}")
        return True

    # ---------- 打包版：暂存 + 退出后交换 ----------
    def _stage_exe_update(self, staging: Path) -> bool:
        """校验暂存的新 onedir，写待更新标记。"""
        new_exe = staging / "ValoTalk.exe"
        new_internal = staging / "_internal"
        if not new_exe.exists() or not new_internal.exists():
            self.last_error = "暂存包缺少 ValoTalk.exe 或 _internal"
            return False
        marker = {
            "version": self.local_version(),
            "new_exe": str(new_exe),
            "new_internal": str(new_internal),
            "install": str(self._root),
            "pid": os.getpid(),
        }
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            (self._cache_dir / "pending.json").write_text(
                json.dumps(marker, ensure_ascii=False, indent=2),
                encoding="utf-8")
        except Exception as exc:
            self.last_error = f"写待更新标记失败：{exc}"
            return False
        self.log("[更新] 新版本已暂存，重启后完成替换")
        return True

    def has_pending_exe_update(self) -> bool:
        """是否存在待应用的打包版更新。"""
        return (self._cache_dir / "pending.json").exists()

    def restart_for_update(self) -> bool:
        """退出后由临时批处理完成打包版交换并重启新 exe。

        返回 True 表示已拉起交换过程；False 表示不是打包版，调用方应
        走源码版的重启方式。
        """
        if not self._frozen:
            return False
        marker_path = self._cache_dir / "pending.json"
        if not marker_path.exists():
            self.last_error = "没有待应用的打包更新"
            return False
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
            install = Path(marker["install"])
            new_exe = Path(marker["new_exe"])
            new_internal = Path(marker["new_internal"])
            old_pid = int(marker.get("pid", 0) or 0)
            exe_name = Path(sys.executable).name
            batch = self._write_swap_batch(install, new_exe, new_internal,
                                           old_pid, exe_name)
            subprocess.Popen(
                ["cmd", "/c", str(batch)],
                cwd=str(install),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "NEW_PROCESS_GROUP", 0),
                close_fds=True,
            )
            self.log("[更新] 已触发后台交换，稍后自动重启新版本")
            return True
        except Exception as exc:
            self.last_error = f"拉起后台更新失败：{exc}"
            return False

    def _write_swap_batch(self, install: Path, new_exe: Path,
                          new_internal: Path, old_pid: int,
                          exe_name: str) -> Path:
        """生成退出后执行交换的临时批处理。

        顺序：等主进程退出 → 旧 exe/_internal 挪成 .old 备份 → 新包就位
        → 启动新 exe。config.json / models / cache / logs 不参与交换。
        """
        install = str(install)
        new_exe = str(new_exe)
        new_internal = str(new_internal)
        target_exe = Path(install) / exe_name
        old_internal = Path(install) / "_internal"
        old_exe = Path(install) / f"{exe_name}.old"
        old_internal_old = Path(install) / "_internal.old"

        lines = [
            "@echo off",
            "chcp 65001 >nul",
            "setlocal",
            f"set \"INSTALL={install}\"",
        ]
        if old_pid:
            lines += [
                f":waitpid",
                f'tasklist /FI "PID eq {old_pid}" 2>nul | find /I "{exe_name}" >nul',
                "if not errorlevel 1 ( ping -n 2 127.0.0.1 >nul & goto waitpid )",
                "ping -n 2 127.0.0.1 >nul",
            ]
        else:
            lines.append("ping -n 3 127.0.0.1 >nul")

        # 清掉上一轮残留的 .old
        lines += [
            f'if exist "{old_internal_old}" rmdir /S /Q "{old_internal_old}"',
            f'if exist "{old_exe}" del /Q "{old_exe}"',
            # 旧包挪成备份
            f'ren "{old_internal}" "_internal.old"',
            f'ren "{target_exe}" "{exe_name}.old"',
            # 新包就位
            f'move /Y "{new_internal}" "{old_internal}"',
            f'move /Y "{new_exe}" "{target_exe}"',
            # 启动新版本
            f'start "" "{target_exe}"',
            f'del /Q "%~f0"',
        ]
        path = Path(tempfile.gettempdir()) / "valotalk_update_swap.bat"
        path.write_text("\r\n".join(lines), encoding="utf-8")
        return path

    def discard_pending(self) -> None:
        """清除待更新标记（用户取消 / 更新失败时）。"""
        marker = self._cache_dir / "pending.json"
        if marker.exists():
            marker.unlink(missing_ok=True)

    def cleanup_old_backup(self) -> None:
        """新版本启动成功后，清掉上一版的 .old 备份。"""
        try:
            old_internal = self._root / "_internal.old"
            if old_internal.exists():
                shutil.rmtree(old_internal, ignore_errors=True)
            for f in self._root.glob("*.exe.old"):
                f.unlink(missing_ok=True)
        except Exception:
            pass

    def cleanup(self) -> None:
        shutil.rmtree(self._staging, ignore_errors=True)