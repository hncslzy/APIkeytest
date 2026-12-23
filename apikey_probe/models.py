# -*- coding: utf-8 -*-
"""模型列表解析与能力分类。

不同网关的 ``/models`` 返回结构差异极大，这里做了统一归一化：

======================  ==========================================
返回结构                 来源
======================  ==========================================
``{"data":[{"id":...}]}``  OpenAI 及绝大多数兼容网关
``{"data":["str", ...]}``  部分简化实现
``["str", ...]``          裸数组
``{"models":[{"name":...}]}`` Gemini 原生 / Ollama
``{"data":[{"model_name":...}]}`` LiteLLM ``/model/info``
======================  ==========================================

归一化后的 :class:`ModelInfo` 附带能力分类（对话/推理/视觉/嵌入/图像/音频/
重排…），这是同类工具里 ``llm-key-validator`` 做得比较好的一点：拿到一长串
模型 ID 后，真正需要的是"哪些能聊天、哪些是向量库"。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Set

# ---- 能力分类常量 -------------------------------------------------------
CAT_CHAT = "对话"
CAT_REASONING = "推理"
CAT_VISION = "视觉"
CAT_EMBEDDING = "嵌入"
CAT_IMAGE = "图像"
CAT_AUDIO = "音频"
CAT_RERANK = "重排"
CAT_MODERATION = "审核"
CAT_CODE = "代码"
CAT_UNKNOWN = "未分类"


class ModelInfo(object):
    __slots__ = ("id", "owned_by", "categories", "context", "created", "raw", "source")

    def __init__(
        self,
        model_id: str,
        owned_by: str = "",
        categories: Optional[List[str]] = None,
        context: Optional[int] = None,
        created: Optional[int] = None,
        raw: Any = None,
        source: str = "",
    ) -> None:
        self.id = model_id
        self.owned_by = owned_by
        self.categories = categories or [CAT_UNKNOWN]
        self.context = context
        self.created = created
        self.raw = raw
        self.source = source

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "owned_by": self.owned_by,
            "categories": list(self.categories),
            "context": self.context,
            "created": self.created,
            "source": self.source,
        }

    def __repr__(self) -> str:  # pragma: no cover
        return "<ModelInfo %s %s>" % (self.id, "/".join(self.categories))


# --------------------------------------------------------------------------
# 分类规则：按模型 ID 关键字匹配
# --------------------------------------------------------------------------
_RULES: List[tuple] = [
    (
        CAT_EMBEDDING,
        (
            "embedding",
            "embed-",
            "-embed",
            "bge-",
            "gte-",
            "e5-",
            "text-embedding",
            "nomic-embed",
            "m3-",
            "jina-embed",
            "mxbai-embed",
            "qwen3-embedding",
        ),
    ),
    (CAT_RERANK, ("rerank", "re-rank", "rank-", "bge-reranker", "gte-rerank")),
    (CAT_MODERATION, ("moderation", "omni-moderation", "shield", "guard")),
    (
        CAT_IMAGE,
        (
            "dall-e",
            "dalle",
            "stable-diffusion",
            "sd3",
            "flux",
            "midjourney",
            "imagen",
            "qwen-image",
            "wanx",
            "kolors",
            "cogview",
            "ernie-irag",
        ),
    ),
    (
        CAT_AUDIO,
        (
            "whisper",
            "tts",
            "speech",
            "audio",
            "bark",
            "elevenlabs",
            "suno",
            "sensevoice",
            "paraformer",
            "qwen-audio",
            "qwen-omni",
            "asr",
            "tts-",
        ),
    ),
    (
        CAT_REASONING,
        (
            "o1",
            "o3",
            "o4",
            "deepseek-r1",
            "deepseek-reasoner",
            "qwq",
            "thinking",
            "reasoner",
            "reasoning",
            "r1-",
            "r1_",
            "step-3",
            "magistral-medium",
        ),
    ),
    (
        CAT_VISION,
        (
            "vision",
            "-vl",
            "vl-",
            "llava",
            "bakllava",
            "qwen-vl",
            "internvl",
            "minicpm-v",
            "pixtral",
            "gemma-3",
            "gpt-4o",
            "gpt-4.1",
            "gpt-4-turbo",
            "gemini",
            "claude-3",
            "claude-4",
            "claude-sonnet",
            "claude-opus",
            "kimi-vl",
            "glm-4v",
            "step-1v",
        ),
    ),
    (
        CAT_CODE,
        ("code-", "-coder", "coder-", "codestral", "deepseek-coder", "starcoder"),
    ),
    (
        CAT_CHAT,
        (
            "gpt-",
            "chatgpt",
            "claude",
            "gemini",
            "llama",
            "mistral",
            "mixtral",
            "qwen",
            "deepseek",
            "glm-",
            "kimi",
            "moonshot",
            "gemma",
            "command",
            "yi-",
            "baichuan",
            "hunyuan",
            "ernie",
            "abab",
            "minimax",
            "grok",
            "nova",
            "davinci",
            "chat/",
            "hermes",
            "phi-",
            "olmo",
            "dbrx",
            "step-",
            "seed-",
            "doubao",
            "nemotron",
            "granite",
            "aya",
            "open-mistral",
        ),
    ),
]

# 命中后即使命中通用词也保留的细分标记
_SUBTYPES = {
    CAT_REASONING: (CAT_VISION, CAT_AUDIO),  # 推理模型通常也支持多模态
}


def classify(model_id: str) -> List[str]:
    """按模型 ID 返回能力分类列表。"""
    low = model_id.lower()
    cats: List[str] = []
    for cat, needles in _RULES:
        for needle in needles:
            if needle in low:
                cats.append(cat)
                break
    if not cats:
        return [CAT_UNKNOWN]

    # 推理模型往往同时是多模态的，补一个交叉标签
    if CAT_REASONING in cats:
        for other in _SUBTYPES[CAT_REASONING]:
            if other not in cats and any(
                n in low for n in _RULES[[c for c, _ in _RULES].index(other)][1]
            ):
                cats.append(other)

    # 主分类排最前：对话/推理 优先于其它
    order = [
        CAT_CHAT,
        CAT_REASONING,
        CAT_VISION,
        CAT_CODE,
        CAT_EMBEDDING,
        CAT_IMAGE,
        CAT_AUDIO,
        CAT_RERANK,
        CAT_MODERATION,
        CAT_UNKNOWN,
    ]
    cats.sort(key=lambda c: order.index(c) if c in order else 99)
    return cats


def _strip_prefix(model_id: str) -> str:
    """Gemini 用 ``models/gemini-x``，统一去掉前缀。"""
    for p in ("models/", "publisher_models/", "openai/", "anthropic/"):
        if model_id.startswith(p) and p in ("models/", "publisher_models/"):
            return model_id[len(p) :]
    return model_id


def _ctx_from(obj: Dict[str, Any]) -> Optional[int]:
    for key in (
        "context_window",
        "inputTokenLimit",
        "max_input_tokens",
        "context_length",
        "max_model_len",
        "max_sequence_length",
    ):
        val = obj.get(key)
        if isinstance(val, int) and 0 < val < 100_000_000:
            return val
    info = obj.get("model_info")
    if isinstance(info, dict):
        val = info.get("max_input_tokens")
        if isinstance(val, int):
            return val
    return None


def _extract_ids(payload: Any) -> List[Dict[str, Any]]:
    """从任意结构里挖出模型条目列表（每项是 dict 或 str）。"""
    out: List[Dict[str, Any]] = []
    if payload is None:
        return out

    if isinstance(payload, list):
        for item in payload:
            if isinstance(item, str):
                out.append({"id": item})
            elif isinstance(item, dict):
                out.append(item)
        return out

    if not isinstance(payload, dict):
        return out

    # 优先 data，其次 models，再次 result / result.data
    for key in ("data", "models", "result", "items", "object_list"):
        node = payload.get(key)
        if isinstance(node, list):
            for item in node:
                if isinstance(item, str):
                    out.append({"id": item})
                elif isinstance(item, dict):
                    out.append(item)
            if out:
                return out
        elif isinstance(node, dict):
            return _extract_ids(node)

    # LiteLLM /model/info 顶层就是 data，已覆盖。
    # 有些网关把列表放在 {"object":"list","data":{...}}，上面已处理。
    return out


_ID_KEYS = ("id", "name", "model", "model_name", "modelName", "slug")


def parse_models(payload: Any, source: str = "") -> List[ModelInfo]:
    """把 ``/models`` 的响应解析成统一的 :class:`ModelInfo` 列表。"""
    entries = _extract_ids(payload)
    seen = set()
    models: List[ModelInfo] = []
    for entry in entries:
        mid = ""
        for key in _ID_KEYS:
            val = entry.get(key)
            if isinstance(val, str) and val.strip():
                mid = val.strip()
                break
        if not mid:
            continue
        mid = _strip_prefix(mid)
        if not mid or mid in seen:
            continue
        seen.add(mid)

        owned = (
            entry.get("owned_by")
            or entry.get("ownedBy")
            or entry.get("publisher")
            or ""
        )
        if not isinstance(owned, str):
            owned = str(owned)
        models.append(
            ModelInfo(
                model_id=mid,
                owned_by=owned,
                categories=classify(mid),
                context=_ctx_from(entry),
                created=entry.get("created")
                if isinstance(entry.get("created"), int)
                else None,
                raw=entry,
                source=source,
            )
        )
    models.sort(key=lambda m: m.id.lower())
    return models


def group_by_category(models: Sequence[ModelInfo]) -> Dict[str, List[str]]:
    """按能力分组，值按字母序。"""
    grouped: Dict[str, List[str]] = {}
    for m in models:
        for cat in m.categories:
            grouped.setdefault(cat, []).append(m.id)
    for key in grouped:
        grouped[key].sort(key=lambda s: s.lower())
    return grouped


def guess_chat_models(models: Sequence[ModelInfo], limit: int = 8) -> List[str]:
    """挑出最可能适合拿来做「最小可用性验证」的对话模型。"""
    picked: List[str] = []
    # 优先精确命中的常见廉价模型
    preferred = (
        "gpt-4o-mini",
        "gpt-4o",
        "gpt-4.1-mini",
        "gpt-3.5-turbo",
        "claude-3-5-haiku",
        "claude-3-haiku",
        "claude-sonnet-4",
        "claude-3-5-sonnet",
        "gemini-1.5-flash",
        "gemini-2.0-flash",
        "gemini-2.5-flash",
        "deepseek-chat",
        "qwen-turbo",
        "qwen-plus",
        "glm-4-flash",
        "glm-4-air",
        "moonshot-v1-8k",
        "kimi-k2",
        "llama-3.1-8b-instant",
        "llama-3.3-70b-versatile",
        "gemma-3-4b-it",
        "mistral-small",
        "grok-mini",
        "ernie-speed",
    )
    by_id = {m.id.lower(): m.id for m in models}
    seen: Set[str] = set()

    def take(mid: str) -> None:
        if mid.lower() not in seen:
            seen.add(mid.lower())
            picked.append(mid)

    # 1. 精确命中常见廉价模型（这些调用成本最低、最不容易被限流）
    for pref in preferred:
        real = by_id.get(pref.lower())
        if real:
            take(real)
        if len(picked) >= limit:
            return picked

    # 2. 兜底：任何被判定为对话类且不是嵌入/重排的模型
    for m in models:
        if CAT_CHAT in m.categories and CAT_EMBEDDING not in m.categories:
            take(m.id)
        if len(picked) >= limit:
            break
    return picked


_NOISE_MODEL = re.compile(r"(embedding|embed|rerank|whisper|tts|moderation|dall-e)")


def looks_like_chat_model(model_id: str) -> bool:
    return not _NOISE_MODEL.search(model_id.lower())
