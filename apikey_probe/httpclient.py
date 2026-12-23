# -*- coding: utf-8 -*-
"""极简 HTTP 客户端（仅标准库）。

为什么不用 httpx / aiohttp / requests：

* 本工具要同时跑在 Windows / Linux、x86_64 / aarch64 上。纯标准库意味着
  **同一份源码零依赖直接运行**，不需要交叉编译，满足 ARM + AMD 打包要求。
* 实际探测只发出十几次请求，异步带来的收益远小于其依赖成本。
  需要并发时用 ``concurrent.futures.ThreadPoolExecutor`` 即可。

注意：模块内**绝不记录**完整的 API Key，所有出口都经过 :func:`mask_key`。
"""

from __future__ import annotations

import gzip
import json
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from typing import Any, Dict, Optional

USER_AGENT = "apikey-probe/1.0 (+stdlib-urllib)"

DEFAULT_TIMEOUT = 12.0


class HttpResponse(object):
    """一次 HTTP 请求的结果。失败时 ``status`` 为 0，``error`` 描述原因。"""

    __slots__ = ("status", "headers", "body", "json", "elapsed_ms", "error", "url")

    def __init__(
        self,
        status: int = 0,
        headers: Optional[Dict[str, str]] = None,
        body: str = "",
        json_obj: Any = None,
        elapsed_ms: int = 0,
        error: str = "",
        url: str = "",
    ) -> None:
        self.status = status
        self.headers = headers or {}
        self.body = body
        self.json = json_obj
        self.elapsed_ms = elapsed_ms
        self.error = error
        self.url = url

    # -- 便捷判断 ---------------------------------------------------------
    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def is_auth_error(self) -> bool:
        return self.status in (401, 403)

    def header(self, name: str, default: str = "") -> str:
        lowered = name.lower()
        for k, v in self.headers.items():
            if k.lower() == lowered:
                return v
        return default

    def summary(self, limit: int = 240) -> str:
        """用于错误提示的短摘要，不含敏感信息。"""
        if self.error:
            return self.error
        txt = (self.body or "").strip().replace("\n", " ")
        if len(txt) > limit:
            txt = txt[:limit] + "..."
        return txt or ("HTTP %d" % self.status)

    def __repr__(self) -> str:  # pragma: no cover
        return "<HttpResponse %d %dms>" % (self.status, self.elapsed_ms)


def mask_key(key: str, keep: int = 4) -> str:
    """脱敏：``sk-abcdef...wxyz`` -> ``sk-a...wxyz``。"""
    if not key:
        return "(空)"
    k = key.strip()
    if len(k) <= keep * 2:
        return k[0] + "*" * (len(k) - 1) if k else "(空)"
    return "%s...%s" % (k[:keep], k[-keep:])


def _decode_body(raw: bytes, headers: Dict[str, str]) -> str:
    enc = (
        headers.get("Content-Encoding") or headers.get("content-encoding") or ""
    ).lower()
    try:
        if enc == "gzip":
            raw = gzip.decompress(raw)
        elif enc == "deflate":
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    except Exception:
        pass
    charset = "utf-8"
    ctype = headers.get("Content-Type") or headers.get("content-type") or ""
    if "charset=" in ctype:
        charset = ctype.split("charset=")[-1].split(";")[0].strip() or "utf-8"
    return raw.decode(charset, errors="replace")


def build_opener(
    timeout: float, insecure: bool = False, proxy: Optional[str] = None
) -> urllib.request.OpenerDirector:
    ctx = ssl.create_default_context()
    if insecure:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    handlers = [urllib.request.HTTPSHandler(context=ctx)]
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    else:
        handlers.append(urllib.request.ProxyHandler({}))  # 避免读取系统代理
    opener = urllib.request.build_opener(*handlers)
    opener.addheaders = []
    return opener


def request(
    method: str,
    url: str,
    headers: Optional[Dict[str, str]] = None,
    body: Optional[Any] = None,
    timeout: float = DEFAULT_TIMEOUT,
    insecure: bool = False,
    proxy: Optional[str] = None,
    max_body: int = 512 * 1024,
) -> HttpResponse:
    """发起一次请求。``body`` 为 dict/list 时自动序列化为 JSON。"""
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)

    data = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(body, bytes):
            data = body
        else:
            data = str(body).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
    opener = build_opener(timeout, insecure, proxy)
    started = time.time()
    try:
        resp = opener.open(req, timeout=timeout)
        raw = resp.read(max_body)
        elapsed = int((time.time() - started) * 1000)
        rh = {k: v for k, v in resp.headers.items()}
        text = _decode_body(raw, rh)
        parsed = None
        if text:
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
        return HttpResponse(resp.getcode(), rh, text, parsed, elapsed, "", url)
    except urllib.error.HTTPError as exc:
        elapsed = int((time.time() - started) * 1000)
        try:
            raw = exc.read(max_body)
        except Exception:
            raw = b""
        rh = {k: v for k, v in (exc.headers or {}).items()}
        text = _decode_body(raw, rh)
        parsed = None
        if text:
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
        return HttpResponse(exc.code, rh, text, parsed, elapsed, "", url)
    except urllib.error.URLError as exc:
        elapsed = int((time.time() - started) * 1000)
        reason = getattr(exc, "reason", exc)
        return HttpResponse(0, {}, "", None, elapsed, _friendly_error(reason), url)
    except (socket.timeout, TimeoutError):
        elapsed = int((time.time() - started) * 1000)
        return HttpResponse(0, {}, "", None, elapsed, "请求超时 (%.0fs)" % timeout, url)
    except ssl.SSLError as exc:
        elapsed = int((time.time() - started) * 1000)
        return HttpResponse(0, {}, "", None, elapsed, "SSL 错误: %s" % exc, url)
    except Exception as exc:  # 兜底，保证 GUI 不会因异常崩溃
        elapsed = int((time.time() - started) * 1000)
        return HttpResponse(0, {}, "", None, elapsed, "请求失败: %s" % exc, url)


def _friendly_error(reason: Any) -> str:
    text = str(reason)
    mapping = [
        ("Name or service not known", "域名无法解析 (DNS 失败)"),
        ("nodename nor servname", "域名无法解析 (DNS 失败)"),
        ("Connection refused", "连接被拒绝 (端口未开放或服务未启动)"),
        ("timed out", "连接超时"),
        ("SSL", "SSL 错误"),
        ("certificate", "证书校验失败，可尝试勾选『忽略证书错误』"),
    ]
    for needle, friendly in mapping:
        if needle.lower() in text.lower():
            return friendly
    return text
