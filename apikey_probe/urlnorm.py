# -*- coding: utf-8 -*-
"""URL 归一化与候选地址推导。

这一模块解决实际使用中最常见的三个问题：

1. 用户直接粘贴了完整端点 ``https://x.com/v1/chat/completions``，
   需要回退出真正的 base URL。
2. 用户填的 base URL 少写或多写了 ``/v1``。OpenRouter 要 ``/api/v1``、
   智谱要 ``/api/paas/v4``、DeepSeek 的 ``/models`` 在根路径而非 ``/v1/models``，
   所以不能简单拼一个后缀，而要**生成候选地址逐个实测**。
3. 沙箱/中转环境下 ``http://`` 与 ``https://`` 需要互通尝试。

参考 ``model-probe`` 的做法：探测失败时自动换另一个变体，并返回**真正应答的**
那个 base URL。
"""

from __future__ import annotations

import urllib.parse
from typing import List, Optional, Tuple

# 出现这些结尾说明用户给的是「完整端点」，需要截断回 base
_ENDPOINT_SUFFIXES = [
    "/chat/completions",
    "/completions",
    "/messages",
    "/responses",
    "/embeddings",
    "/models",
    "/generatecontent",
    "/api/tags",
    "/model/info",
    "/model_group/info",
    "/dashboard/billing/subscription",
    "/dashboard/billing/credits",
]

# 结尾是纯版本号的路径段，例如 /v1 /v1beta /v2 /v3 /v4 /api/v3
_VERSION_RE_SEGMENTS = ("v1", "v1beta", "v2", "v3", "v4", "v5", "9")


def _strip_slash(url: str) -> str:
    return url.rstrip("/")


def normalize_input(raw: str) -> Optional[str]:
    """把用户输入整理成一个可用的基础 URL。失败返回 None。"""
    if not raw:
        return None
    url = raw.strip().strip('"').strip("'")
    if not url:
        return None

    # 补协议
    if not re_has_scheme(url):
        url = "https://" + url

    parts = urllib.parse.urlsplit(url)
    if not parts.netloc:
        return None
    if parts.scheme not in ("http", "https"):
        return None

    # 保留 scheme://netloc/path，去掉 query / fragment
    path = parts.path or ""
    path = re_sub_params(path)
    url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    return _strip_slash(url)


def re_has_scheme(url: str) -> bool:
    return url.lower().startswith("http://") or url.lower().startswith("https://")


def re_sub_params(path: str) -> str:
    """去掉路径尾部的 '?key=xxx' 之类内容。"""
    idx = path.find("?")
    if idx >= 0:
        path = path[:idx]
    return path


def extract_base(url: str) -> str:
    """从「可能是完整端点」的 URL 中回退出 base URL。"""
    low = url.lower()
    for suffix in _ENDPOINT_SUFFIXES:
        if low.endswith(suffix):
            return _strip_slash(url[: -len(suffix)])
    return _strip_slash(url)


def split_host(url: str) -> str:
    """取出 host[:port]。"""
    try:
        netloc = urllib.parse.urlsplit(url).netloc
    except ValueError:
        return ""
    return netloc.split("@")[-1]


def _ends_with_version(url: str) -> bool:
    seg = url.rsplit("/", 1)[-1].lower()
    return seg in _VERSION_RE_SEGMENTS


def _append_v1(url: str) -> Optional[str]:
    """已以版本号结尾时不再追加 /v1，避免产生 ``/v1/v1`` 这种废候选。"""
    if _ends_with_version(url):
        return None
    return _strip_slash(url) + "/v1"


def _strip_v1(url: str) -> Optional[str]:
    """去掉末尾版本段；根路径则返回 None。"""
    if not _ends_with_version(url):
        return None
    parent = url.rsplit("/", 1)[0]
    if parent.count("/") < 2:  # 只剩 scheme://host，没有可去的前缀
        return None
    return _strip_slash(parent)


def _switch_scheme(url: str) -> Optional[str]:
    if url.lower().startswith("https://"):
        return "http://" + url[8:]
    if url.lower().startswith("http://"):
        return "https://" + url[7:]
    return None


def build_candidates(raw: str, max_candidates: int = 6) -> List[str]:
    """生成待实测的 base URL 候选列表（保序、去重）。

    顺序经过刻意安排：用户原始写法优先级最高，其次是补 ``/v1`` 与去 ``/v1``
    （DeepSeek 官方就把 ``/models`` 挂在根路径），最后才尝试切换 http/https。
    """
    norm = normalize_input(raw)
    if not norm:
        return []

    base = extract_base(norm)
    out: List[str] = []

    def push(u: Optional[str]) -> None:
        if not u:
            return
        u = _strip_slash(u)
        if u and u not in out:
            out.append(u)

    # 1. 用户给的是什么就优先试什么（完整端点已由 extract_base 回退成 base）
    push(base)
    # 2. 版本段的增删
    push(_strip_v1(base))
    push(_append_v1(base))
    # 3. http/https 互通（沙箱、本地服务、CDN 回落）
    for u in list(out):
        push(_switch_scheme(u))

    return out[:max_candidates]
