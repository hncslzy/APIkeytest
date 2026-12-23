# -*- coding: utf-8 -*-
"""APIKey 检测工具 —— 纯标准库实现。

输入 API 地址与 API Key，识别供应商、可用模型与支持的协议。
仅依赖 Python 标准库，可在 Windows / Linux、x86_64 / aarch64 直接运行。
"""

from __future__ import annotations

__version__ = "1.0.0"
__all__ = ["detect", "models", "providers", "urlnorm", "httpclient"]

from . import httpclient, models, providers, urlnorm  # noqa: F401
