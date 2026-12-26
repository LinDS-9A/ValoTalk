"""国内加速：exe 下载走 GitHub 代理，解决国内连不上 GitHub 的问题。"""
from __future__ import annotations
import io
from pathlib import Path

UPD = Path(__file__).resolve().parent.parent / "valotalk" / "updater.py"
u = io.open(UPD, encoding="utf-8").read()
n = 0

# ============ 1) 加代理列表 ============
old = '''CDN = f"https://cdn.jsdelivr.net/gh/{REMOTE_REPO}"'''
new = '''CDN = f"https://cdn.jsdelivr.net/gh/{REMOTE_REPO}"

# ★ 国内加速代理：GitHub release 下载走这些代理，按顺序尝试
_CN_PROXIES = (
    "https://gh-proxy.com/",
    "https://mirror.ghproxy.com/",
    "https://ghfast.top/",
    "",  # 直连兜底
)'''
if old in u:
    u = u.replace(old, new, 1); n += 1

# ============ 2) 下载方法加代理 fallback ============
old2 = '''    def _download_zip(self, info: UpdateInfo, progress=None) -> bool:
        # 必须用 @tag 固定版本号：@main 有 CDN 缓存延迟
        url = _tag_url(info.version, f"dist/ValoTalk-v{info.version}.zip")
        if progress:
            try:
                progress(0, 100)
            except Exception:
                pass'''
new2 = '''    def _download_zip(self, info: UpdateInfo, progress=None) -> bool:
        # ★ 国内加速：多代理按顺序尝试，总有一个能通
        base_url = _tag_url(info.version, f"dist/ValoTalk-v{info.version}.zip")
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
            # 解压验证
            import zipfile
            zipfile.ZipFile(dest).testzip()
            return True
        except Exception:
            return False

    def _old_download_zip(self, info: UpdateInfo, progress=None) -> bool:
        # 必须用 @tag 固定版本号：@main 有 CDN 缓存延迟
        url = _tag_url(info.version, f"dist/ValoTalk-v{info.version}.zip")
        if progress:
            try:
                progress(0, 100)
            except Exception:
                pass'''
if old2 in u:
    u = u.replace(old2, new2, 1); n += 1

io.open(UPD, "w", encoding="utf-8", newline="\n").write(u)
print("改了", n, "处")
