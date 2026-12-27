"""网络错误归类：把 requests / HTTP 异常翻译成直白的中文提示。

目的：让用户（和日志）一眼区分三类问题——
  · 密钥/权限问题（401/403）
  · 地址/接口问题（404、base_url 拼写）
  · 服务商侧掉线（连接被拒、DNS 解析失败、超时、TLS 失败）

云端识别（asr_cloud）和 LLM 翻译（translate）共用这一套，避免两边各写一份
口径不一致。异常文本里真实失败的主机名优先从 requests 的连接池信息提取，
提不到再退回配置里填的地址。
"""
from __future__ import annotations

import re

__all__ = ["normalize_host", "extract_host", "friendly_error"]

_HTTP_RE = re.compile(r"HTTP\s*(\d{3})")
_HOST_QUOTED_RE = re.compile(r"host=['\"]([^'\"]+)['\"]")
_URL_HOST_RE = re.compile(r"https?://([^/\s\"'?#]+)")


def normalize_host(host: str) -> str:
    """归一化主机名，方便比较「异常里的 host」和「配置里的 host」。"""
    h = (host or "").strip().lower()
    if "://" in h:
        h = h.split("://", 1)[1]
    h = h.split("/", 1)[0]
    h = h.split(":", 1)[0]          # 去端口
    h = h.strip(".").removeprefix("www.")
    return h


def extract_host(msg: str, fallback: str = "") -> str:
    """从异常文本里提取实际尝试连接的主机名。

    requests 的连接异常形如 ``HTTPSConnectionPool(host='x.com', port=443)``；
    提不到就用调用方传入的配置地址兜底（兜底也按 URL 取主机名，不整段带出）。
    """
    if msg:
        m = _HOST_QUOTED_RE.search(msg)
        if m:
            return m.group(1)
        m = _URL_HOST_RE.search(msg)
        if m:
            return m.group(1)
    if fallback:
        m = _URL_HOST_RE.search(fallback)
        if m:
            return m.group(1)
        return fallback.split("//")[-1].split("/")[0]
    return ""


def _is_dns(msg: str) -> bool:
    low = msg.lower()
    return any(k in low for k in (
        "nameresolution", "getaddrinfo", "failed to resolve",
        "nodename nor servname", "no address associated", "temp failure in name resolution",
    ))


def _is_timeout(msg: str) -> bool:
    low = msg.lower()
    return "timeout" in low or "timed out" in low or "read timed out" in low


def _is_ssl(msg: str) -> bool:
    low = msg.lower()
    return "ssl" in low or "certificate" in low or "handshake" in low


def _is_refused(msg: str) -> bool:
    low = msg.lower()
    return "refused" in low or "newconnectionerror" in low


def _is_reset(msg: str) -> bool:
    low = msg.lower()
    return "connection reset" in low or "connection aborted" in low


def friendly_error(exc: Exception | str, configured_host: str = "",
                   provider: str = "") -> str:
    """把异常翻译成给用户看的一句话。

    :param exc:        异常对象或其字符串
    :param configured_host: 配置里填的服务地址（用于兜底和比对是否为后端回源）
    :param provider:  服务商标识（如 deepseek），用于个别特殊提示
    """
    msg = str(exc) if not isinstance(exc, str) else exc
    host = extract_host(msg, configured_host)
    host_disp = host or "该服务"
    cfg_norm = normalize_host(configured_host)
    host_norm = normalize_host(host)

    m = _HTTP_RE.search(msg)
    code = m.group(1) if m else ""

    if code in ("401", "403"):
        if provider == "deepseek":
            return ("这家（DeepSeek）官方没有语音识别接口，密钥再对也没用 —— "
                    "识别请换阿里云百炼 / OpenAI 兼容的服务")
        return f"{host_disp} 拒绝了这把密钥（HTTP {code}）：key 填错，或这个 key 没开通该服务"
    if code == "404":
        return (f"{host_disp} 没有这个接口（HTTP 404）：base_url 不是兼容接口，"
                "或者这家根本不提供该服务")
    if code in ("400", "422"):
        detail = msg.split(":", 1)[-1].strip()[:120] if ":" in msg else ""
        tail = f"：{detail}" if detail else ""
        return f"{host_disp} 说请求不对（HTTP {code}）{tail}"
    if code == "429":
        return f"{host_disp} 限流了（HTTP 429），等一会儿再试或换一家"
    if code:
        return f"{host_disp} 返回 HTTP {code}：{msg[:120]}"

    # 非 HTTP 状态码：按连接层原因归类
    if _is_dns(msg):
        if cfg_norm and host_norm and host_norm != cfg_norm:
            return (f"服务端中转到后端域名 {host_disp} 解析失败，属于服务商侧掉线 "
                    "（不是你的 key 或地址问题）；可稍后重试，或换一家服务商")
        return (f"你填的地址 {host_disp} 解析不出来：检查 base_url 拼写、网络或 DNS")
    if _is_timeout(msg):
        return f"连接 {host_disp} 超时：网络慢或服务商繁忙"
    if _is_ssl(msg):
        return f"连接 {host_disp} 时 TLS/证书失败：网络被拦截，或服务商证书异常"
    if _is_refused(msg):
        return f"连接 {host_disp} 被拒绝：服务未启动、端口不对，或被防火墙拦截"
    if _is_reset(msg):
        return f"连接 {host_disp} 被中断：服务商侧不稳定，稍后重试"
    return msg[:160]
