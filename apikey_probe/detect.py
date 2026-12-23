# -*- coding: utf-8 -*-
"""检测引擎：输入 base URL + API Key，输出供应商、可用模型与协议支持情况。

## 证据优先原则

本模块最重要的设计约束来自对同类项目的研究结论：

> ``GET /v1/models`` 返回 200 **不能**证明 Key 有效。
> OpenRouter 等网关的模型列表是公开的，任何人拿空 Key 都能拉到。
> 真正能证明 Key 有效的是 ``POST /chat/completions`` 返回 200。

因此本模块把结论拆成三个**独立**字段，绝不混为一谈：

===========================  ==========================================
字段                          含义
===========================  ==========================================
``models_accessible``         能否读到模型列表（免费探测）
``key_status``                Key 是否真的可用
``protocols``                 支持哪些协议，以及各自的实测结果
===========================  ==========================================

``key_status`` 的判定链路::

    401/403                          -> invalid
    /models 200 且 去掉 Key 反而失败   -> likely_valid   (确实校验了 Key)
    /models 200 且 去掉 Key 一样成功   -> unverified     (公开列表，Key 未被验证)
    深度验证 chat/completions 200     -> verified        (已实际调用确认)

当证据不足时宁可返回 ``unknown`` 也不猜测 —— 这是 ``aiprobe`` 项目里
「宁可 unknown 也不乱猜」原则的直接沿用。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import httpclient, models as models_mod, providers as prov, urlnorm

# 置信度分级阈值
LEVEL_HIGH = 80
LEVEL_MEDIUM = 55
LEVEL_LOW = 30


# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------
class Step(object):
    """一次探测步骤的记录，用于 GUI 展示「证据链」。"""

    __slots__ = ("name", "status", "detail", "ms", "url")

    def __init__(
        self, name: str, status: str, detail: str = "", ms: int = 0, url: str = ""
    ):
        self.name = name
        self.status = status  # ok / warn / fail / skip / info
        self.detail = detail
        self.ms = ms
        self.url = url

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "ms": self.ms,
            "url": self.url,
        }


class ProtocolResult(object):
    __slots__ = (
        "name",
        "supported",
        "endpoint",
        "status",
        "latency_ms",
        "note",
        "verified",
    )

    def __init__(
        self,
        name: str,
        supported: Optional[bool] = None,
        endpoint: str = "",
        status: int = 0,
        latency_ms: int = 0,
        note: str = "",
        verified: bool = False,
    ):
        self.name = name
        self.supported = supported  # True / False / None(未知)
        self.endpoint = endpoint
        self.status = status
        self.latency_ms = latency_ms
        self.note = note
        self.verified = verified  # 是否通过真实调用验证

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "label": prov.PROTOCOL_LABELS.get(self.name, self.name),
            "supported": self.supported,
            "endpoint": self.endpoint,
            "status": self.status,
            "latency_ms": self.latency_ms,
            "note": self.note,
            "verified": self.verified,
        }


class Report(object):
    """一次完整检测的结论。"""

    def __init__(self) -> None:
        self.input_url: str = ""
        self.normalized_url: str = ""
        self.resolved_base: str = ""  # 真正应答的 base URL
        self.provider_name: str = "unknown"
        self.provider_display: str = "未知"
        self.confidence: int = 0
        self.level: str = "unknown"
        self.evidence: List[str] = []
        self.gateway_family: Optional[str] = None
        self.protocols: List[ProtocolResult] = []
        self.models: List[models_mod.ModelInfo] = []
        self.models_accessible: bool = False
        self.key_status: str = "unknown"
        self.key_note: str = ""
        self.steps: List[Step] = []
        self.warnings: List[str] = []
        self.mask: str = ""

    # -- 便捷视图 ---------------------------------------------------------
    @property
    def model_count(self) -> int:
        return len(self.models)

    @property
    def grouped(self) -> Dict[str, List[str]]:
        return models_mod.group_by_category(self.models)

    def supported_protocols(self) -> List[str]:
        return [p.name for p in self.protocols if p.supported]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "input_url": self.input_url,
            "normalized_url": self.normalized_url,
            "resolved_base": self.resolved_base,
            "provider": self.provider_name,
            "provider_display": self.provider_display,
            "confidence": self.confidence,
            "level": self.level,
            "evidence": list(self.evidence),
            "gateway_family": self.gateway_family,
            "protocols": [p.to_dict() for p in self.protocols],
            "models": [m.to_dict() for m in self.models],
            "model_count": self.model_count,
            "grouped": self.grouped,
            "models_accessible": self.models_accessible,
            "key_status": self.key_status,
            "key_note": self.key_note,
            "key_masked": self.mask,
            "steps": [s.to_dict() for s in self.steps],
            "warnings": list(self.warnings),
        }


# --------------------------------------------------------------------------
# 内部工具
# --------------------------------------------------------------------------
def _build_headers(
    key: str, extra: Optional[Dict[str, str]] = None, host: str = ""
) -> Dict[str, str]:
    """构造一组「超集」认证头。

    同时带 ``Authorization`` / ``x-api-key`` / ``x-goog-api-key`` / ``api-key``，
    因为各家取值方式不同且互不冲突，多发几个头能一次覆盖全部情况，
    代价只是一点带宽。Azure OpenAI 额外需要 ``api-version``。
    """
    hdrs: Dict[str, str] = {"Accept": "application/json"}
    if key:
        hdrs["Authorization"] = "Bearer " + key
        hdrs["x-api-key"] = key
        hdrs["x-goog-api-key"] = key
        hdrs["api-key"] = key
        hdrs["anthropic-version"] = "2023-06-01"
    if extra:
        hdrs.update(extra)
    if host.lower().endswith("openai.azure.com") and "api-version" not in hdrs:
        hdrs["api-version"] = "2024-10-21"
    return hdrs


def _json_shape(payload: Any) -> str:
    """识别 /models 响应的结构类型。"""
    if isinstance(payload, list):
        return "bare-array"
    if not isinstance(payload, dict):
        return "unknown"
    if isinstance(payload.get("data"), list):
        first = payload["data"][0] if payload["data"] else None
        if isinstance(first, dict) and "model_name" in first:
            return "litellm-model-info"
        return "openai"
    if isinstance(payload.get("models"), list):
        first = payload["models"][0] if payload["models"] else None
        name = first.get("name", "") if isinstance(first, dict) else ""
        if name.startswith("models/") and "inputTokenLimit" in (first or {}):
            return "gemini"
        return "ollama"
    if "error" in payload or "errors" in payload:
        return "error"
    return "unknown"


def _score_to_level(score: int) -> str:
    if score >= LEVEL_HIGH:
        return "high"
    if score >= LEVEL_MEDIUM:
        return "medium"
    if score >= LEVEL_LOW:
        return "low"
    return "unknown"


LEVEL_TEXT = {
    "high": "高",
    "medium": "中",
    "low": "低",
    "unknown": "无法确定",
}

KEY_STATUS_TEXT = {
    "verified": "已验证可用",
    "likely_valid": "很可能有效",
    "unverified": "未能验证",
    "invalid": "无效 / 无权限",
    "unknown": "未知",
}


# --------------------------------------------------------------------------
# 主入口
# --------------------------------------------------------------------------
def probe(
    base_url: str,
    api_key: str,
    timeout: float = 12.0,
    insecure: bool = False,
    proxy: Optional[str] = None,
    deep: bool = False,
    max_probe_models: int = 4,
) -> Report:
    """执行一次完整检测。

    :param base_url: 用户填写的地址，可以是 base 也可以是完整端点
    :param api_key:  API Key，可为空（本地 Ollama / LiteLLM 等）
    :param deep:     是否发起**会产生计费**的最小请求以验证 Key 与协议
    :param max_probe_models: 深度验证时最多试几个模型
    """
    rep = Report()
    rep.input_url = base_url or ""
    rep.mask = httpclient.mask_key(api_key or "")

    norm = urlnorm.normalize_input(base_url)
    if not norm:
        rep.warnings.append("无法解析输入的 URL，请检查是否包含协议与主机名。")
        rep.steps.append(Step("解析输入", "fail", "URL 无效"))
        return rep
    rep.normalized_url = norm

    candidates = urlnorm.build_candidates(base_url)
    if not candidates:
        rep.warnings.append("未能生成任何候选地址。")
        return rep

    rep.steps.append(
        Step(
            "解析输入",
            "info",
            "识别到 %d 个候选地址：%s" % (len(candidates), "、".join(candidates)),
        )
    )

    # ---- 阶段 1：找出真正应答的 base URL 并拉取模型列表 ------------------
    best = None  # (candidate, response, shape)
    first_error = ""
    saw_auth_error = False

    for cand in candidates:
        host = urlnorm.split_host(cand)
        url = cand + "/models"
        resp = httpclient.request(
            "GET",
            url,
            headers=_build_headers(api_key, host=host),
            timeout=timeout,
            insecure=insecure,
            proxy=proxy,
        )
        shape = _json_shape(resp.json)

        if resp.ok and resp.json is not None:
            rep.steps.append(
                Step(
                    "拉取模型列表",
                    "ok",
                    "%s 应答 HTTP %d（%d ms，结构：%s）"
                    % (url, resp.status, resp.elapsed_ms, shape),
                    resp.elapsed_ms,
                    url,
                )
            )
            best = (cand, resp, shape)
            break

        note = resp.summary(120)
        if resp.is_auth_error:
            saw_auth_error = True
        if not first_error:
            first_error = note
        rep.steps.append(
            Step(
                "试探 %s" + url,
                "info",
                "HTTP %d %s" % (resp.status, note),
                resp.elapsed_ms,
                url,
            )
        )

    # ---- 阶段 1b：全部候选都失败时，试试根路径 / 其它常见端点 ------------
    if best is None:
        best = _try_alternate_endpoints(
            rep, candidates, api_key, timeout, insecure, proxy
        )

    if best is None:
        # 关键：所有候选都返回 401/403 说明 Key 本身有问题，
        # 这与「网络不通 / 地址写错」是完全不同的结论，必须区分开。
        if saw_auth_error:
            rep.key_status = "invalid"
            rep.key_note = (
                "所有候选地址均返回 HTTP 401/403，Key 无效、已过期，或无权访问该资源。"
            )
            rep.steps.append(Step("Key 校验", "fail", rep.key_note))
        else:
            rep.key_status = "unknown"
            rep.key_note = first_error or "所有候选地址均无响应"
            rep.warnings.append(
                "未能与该地址建立有效通信。请确认域名、端口、网络可达性；"
                "本地服务可尝试关闭『仅 HTTPS』相关限制。"
            )
        rep.provider_name = "unknown"
        rep.provider_display = "未知（未能读取模型列表）"
        rep.confidence = 0
        rep.level = "unknown"
        rep.evidence = ["未能成功读取模型列表，无供应商可用证据"]
        return rep

    cand, resp, shape = best
    rep.resolved_base = cand
    host = urlnorm.split_host(cand)
    rep.models_accessible = True
    rep.models = models_mod.parse_models(resp.json, source=shape)

    if rep.models:
        rep.steps.append(
            Step(
                "解析模型列表",
                "ok",
                "共解析出 %d 个模型" % rep.model_count,
                resp.elapsed_ms,
            )
        )
    else:
        rep.steps.append(
            Step(
                "解析模型列表",
                "warn",
                "接口返回 200，但未能解析出模型条目",
                resp.elapsed_ms,
            )
        )

    # ---- 阶段 2：判断 Key 是否真的有效 ----------------------------------
    _assess_key(rep, cand, api_key, timeout, insecure, proxy)

    # ---- 阶段 3：协议推断（结构层面，不产生计费） -------------------------
    _infer_protocols(rep, cand, host, shape)

    # ---- 阶段 4：可选的深度验证（会产生极少量计费） ----------------------
    if deep:
        _deep_verify(rep, cand, api_key, timeout, insecure, proxy, max_probe_models)

    # ---- 阶段 5：供应商识别与置信度 --------------------------------------
    _finalize_provider(rep, host, resp.body, shape, api_key, resp.status)

    return rep


# --------------------------------------------------------------------------
def _try_alternate_endpoints(
    rep: Report,
    candidates: Sequence[str],
    api_key: str,
    timeout: float,
    insecure: bool,
    proxy: Optional[str],
) -> Optional[Tuple[str, httpclient.HttpResponse, str]]:
    """候选地址的 /models 全失败时，退而尝试其它只读端点。"""
    probes = [
        ("/api/tags", "ollama"),  # Ollama 原生
        ("/model/info", "litellm"),
        ("/model_group/info", "litellm"),
        ("/api/models/public", "openai"),  # 部分中转站的公开目录
    ]
    for cand in candidates:
        host = urlnorm.split_host(cand)
        for suffix, shape_hint in probes:
            url = cand + suffix
            resp = httpclient.request(
                "GET",
                url,
                headers=_build_headers(api_key, host=host),
                timeout=timeout,
                insecure=insecure,
                proxy=proxy,
            )
            if resp.ok and resp.json is not None:
                rep.steps.append(
                    Step(
                        "备用端点",
                        "ok",
                        "%s 应答 HTTP %d（结构：%s）" % (url, resp.status, shape_hint),
                        resp.elapsed_ms,
                        url,
                    )
                )
                return cand, resp, _json_shape(resp.json)
    return None


# --------------------------------------------------------------------------
def _assess_key(
    rep: Report,
    base: str,
    api_key: str,
    timeout: float,
    insecure: bool,
    proxy: Optional[str],
) -> None:
    """判断 Key 状态。核心是**对照实验**：去掉 Key 再请求一次。"""
    host = urlnorm.split_host(base)
    url = base + "/models"

    if not api_key:
        rep.key_status = "likely_valid"
        rep.key_note = "未填写 Key，按无需鉴权的本地/内网服务处理"
        rep.steps.append(Step("Key 校验", "info", rep.key_note))
        return

    with_key = httpclient.request(
        "GET",
        url,
        headers=_build_headers(api_key, host=host),
        timeout=timeout,
        insecure=insecure,
        proxy=proxy,
    )
    if with_key.is_auth_error:
        rep.key_status = "invalid"
        rep.key_note = "服务端返回 HTTP %d（%s）" % (
            with_key.status,
            with_key.summary(120),
        )
        rep.steps.append(
            Step("Key 校验", "fail", rep.key_note, with_key.elapsed_ms, url)
        )
        return

    if not with_key.ok:
        rep.key_status = "unknown"
        rep.key_note = "带 Key 请求返回 HTTP %d" % with_key.status
        rep.steps.append(
            Step("Key 校验", "warn", rep.key_note, with_key.elapsed_ms, url)
        )
        return

    # 对照实验：不带 Key 再试一次
    without_key = httpclient.request(
        "GET",
        url,
        headers={"Accept": "application/json", "User-Agent": httpclient.USER_AGENT},
        timeout=timeout,
        insecure=insecure,
        proxy=proxy,
    )
    if without_key.ok:
        rep.key_status = "unverified"
        rep.key_note = (
            "模型列表无需鉴权即可读取，/models 不能证明 Key 有效。"
            "如需确认，请勾选『深度验证』。"
        )
        rep.steps.append(
            Step("Key 校验", "warn", rep.key_note, without_key.elapsed_ms, url)
        )
    else:
        rep.key_status = "likely_valid"
        rep.key_note = (
            "去掉 Key 后请求失败（HTTP %d），说明服务端确实校验了该 Key"
            % without_key.status
        )
        rep.steps.append(
            Step("Key 校验", "ok", rep.key_note, without_key.elapsed_ms, url)
        )


# --------------------------------------------------------------------------
def _infer_protocols(rep: Report, base: str, host: str, shape: str) -> None:
    """基于结构与已知特征推断协议支持情况（不产生计费）。"""
    proto = ProtocolResult(prov.PROTO_OPENAI, endpoint=base + "/chat/completions")

    if shape in ("openai", "litellm-model-info", "bare-array"):
        proto.supported = True
        proto.note = "模型列表为 OpenAI 结构，兼容 Chat Completions"
    elif shape == "gemini":
        proto.supported = True
        proto.note = "Gemini 原生结构，同时兼容 OpenAI 风格路径"
    elif shape == "ollama":
        proto.supported = True
        proto.note = "Ollama 原生结构，兼容 OpenAI 接口"
    else:
        host_matches = prov.match_host(host)
        names = {s.name for s, _ in host_matches}
        if "anthropic" in names:
            proto.supported = None
            proto.note = "Anthropic 官方端点，通常不使用 OpenAI 协议"
        else:
            proto.supported = None
            proto.note = "结构未知，未做推断"
    rep.protocols.append(proto)

    if shape == "gemini":
        rep.protocols.append(
            ProtocolResult(
                prov.PROTO_GEMINI,
                True,
                base + "/models/{model}:generateContent",
                note="响应为 Gemini 原生结构",
            )
        )

    # Anthropic：官方域名、或模型列表里出现 Claude 系列时提示
    names = {s.name for s, _ in prov.match_host(host)}
    # 注意用命名空间匹配：OpenRouter 这类网关的模型 ID 形如
    # "anthropic/claude-sonnet-4"，简单的 startswith("claude") 会漏掉。
    has_claude = any("claude" in m.id.lower() for m in rep.models)
    anth = ProtocolResult(prov.PROTO_ANTHROPIC, endpoint=base + "/messages")
    if "anthropic" in names:
        anth.supported = True
        anth.note = "Anthropic 官方端点"
    elif has_claude and len(rep.models) <= 40:
        anth.supported = None
        anth.note = "模型列表中包含 Claude 系列，中转站可能同时透传 /messages"
    else:
        anth.supported = False
        anth.note = "未发现 Anthropic 特征"
    rep.protocols.append(anth)

    resp_api = ProtocolResult(prov.PROTO_OPENAI_RESPONSES, endpoint=base + "/responses")
    if names & {"openai"}:
        resp_api.supported = None
        resp_api.note = "OpenAI 官方端点可能支持 Responses API，建议深度验证"
    else:
        resp_api.supported = None
        resp_api.note = "未验证"
    rep.protocols.append(resp_api)


# --------------------------------------------------------------------------
def _deep_verify(
    rep: Report,
    base: str,
    api_key: str,
    timeout: float,
    insecure: bool,
    proxy: Optional[str],
    max_models: int,
) -> None:
    """发起**会产生计费**的最小请求，真正验证 Key 与协议。

    这是唯一能把 ``key_status`` 从 ``likely_valid``/``unverified`` 提升到
    ``verified`` 的手段，因此默认关闭。
    """
    if not api_key:
        rep.warnings.append("深度验证需要 API Key，当前跳过。")
        return

    candidates = models_mod.guess_chat_models(rep.models, limit=max_models)
    if not candidates:
        rep.warnings.append("模型列表中没有可用于验证的对话模型，跳过深度验证。")
        return

    host = urlnorm.split_host(base)
    headers = _build_headers(api_key, host=host)
    rep.steps.append(
        Step(
            "深度验证",
            "info",
            "将对 %d 个候选模型发起最小请求（会产生极少量计费）：%s"
            % (len(candidates), "、".join(candidates)),
        )
    )

    ok_model = None
    statuses: List[str] = []
    for mid in candidates:
        url = base + "/chat/completions"
        body = {
            "model": mid,
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 1,
            "stream": False,
        }
        resp = httpclient.request(
            "POST",
            url,
            headers=headers,
            body=body,
            timeout=timeout,
            insecure=insecure,
            proxy=proxy,
        )
        if resp.ok:
            ok_model = mid
            for p in rep.protocols:
                if p.name == prov.PROTO_OPENAI:
                    p.supported = True
                    p.status = resp.status
                    p.latency_ms = resp.elapsed_ms
                    p.verified = True
                    p.note = "以模型 %s 实际调用成功" % mid
            rep.key_status = "verified"
            rep.key_note = "以模型 %s 调用成功，Key 确实可用" % mid
            rep.steps.append(
                Step(
                    "深度验证",
                    "ok",
                    "%s 调用成功（HTTP %d，%d ms）"
                    % (mid, resp.status, resp.elapsed_ms),
                    resp.elapsed_ms,
                    url,
                )
            )
            break
        statuses.append("%s→HTTP %d" % (mid, resp.status))
        rep.steps.append(
            Step(
                "深度验证",
                "warn",
                "%s 返回 HTTP %d %s" % (mid, resp.status, resp.summary(120)),
                resp.elapsed_ms,
                url,
            )
        )

    if ok_model is None:
        rep.key_status = (
            "invalid" if any("401" in s or "403" in s for s in statuses) else "unknown"
        )
        rep.key_note = "所有候选模型调用均失败：%s" % "，".join(statuses)
        rep.warnings.append(
            "深度验证全部失败。可能原因：模型名不对、余额不足、"
            "该 Key 无对应模型权限，或网关只透传了部分协议。"
        )


# --------------------------------------------------------------------------
def _finalize_provider(
    rep: Report,
    host: str,
    body: str,
    shape: str,
    api_key: str,
    http_status: int = 0,
) -> None:
    """汇总所有线索，给出供应商与置信度。"""
    scores: Dict[str, int] = {}
    evidence: List[str] = []
    labels: Dict[str, str] = {}

    def bump(spec: prov.ProviderSpec, score: int, why: str) -> None:
        scores[spec.name] = scores.get(spec.name, 0) + score
        labels.setdefault(spec.name, spec.display)
        evidence.append("[+%d] %s —— %s" % (score, spec.display, why))

    # 线索 1：hostname（最强）
    host_hits = prov.match_host(host)
    for spec, weight in host_hits:
        bump(spec, weight, "hostname %s 与已知服务地址匹配" % host)
    if not host_hits and host:
        evidence.append("hostname %s 不在已知供应商目录中" % host)

    # 线索 2：Key 前缀
    if api_key:
        cands, distinctive = prov.match_key_prefix(api_key)
        for spec in cands[:5]:
            bump(spec, 70 if distinctive else 8, "Key 前缀匹配 %s" % spec.display)
        if cands and not distinctive:
            evidence.append("[提示] Key 前缀被多家共用（最常见是 sk-），仅作弱参考")

    # 线索 3：模型命名空间
    mids = [m.id for m in rep.models]
    for spec, weight, sample in prov.match_model_prefixes(mids)[:3]:
        bump(spec, weight, "模型 %s 的命名空间属于 %s" % (sample, spec.display))

    # 线索 4：响应体签名。
    # 只在**错误响应**上做这项匹配 —— 200 响应体里塞满了模型命名空间
    # （openrouter 的列表里就有 "anthropic/xxx"、"openai/yyy"），
    # 拿它做全文匹配会稳定地给出一堆假阳性。
    if http_status >= 400:
        for spec, weight, sig in prov.match_error_signature(body)[:3]:
            bump(spec, weight, "错误响应包含特征串 %r" % sig)
    elif body:
        evidence.append("HTTP 200，跳过响应体特征串匹配（避免与模型命名空间混淆）")

    # 线索 5：响应结构
    if shape == "gemini":
        spec = prov.PROVIDERS_BY_NAME.get("google")
        if spec:
            bump(spec, 60, "响应为 Gemini 原生结构")

    if not scores:
        # 拿不到模型也要给出合理猜测
        fallback = prov.PROVIDERS_BY_NAME.get("openai_compat")
        if rep.models:
            bump(
                fallback, 35, "可读到模型列表但无任何供应商特征，按 OpenAI 兼容网关处理"
            )
        rep.provider_name = fallback.name
        rep.provider_display = fallback.display
        rep.confidence = min(scores.get(fallback.name, 0), 100)
        rep.level = _score_to_level(rep.confidence)
        rep.evidence = evidence
        return

    best_name = max(scores.items(), key=lambda kv: (kv[1], kv[0]))[0]
    raw_score = scores[best_name]

    # 关键防误判：模型命名空间**不能**用来认定端点就是该厂商。
    # 一个本地中转站只挂 gpt-4o / dall-e-3 是极常见的，而 OpenRouter 也在
    # 返回 openai/gpt-4o。只有在 hostname 明确命中官方域名时，才允许把它
    # 判成第一方厂商；否则 hostname 对不上且证据偏弱，一律归为兼容网关。
    if not host_hits and raw_score < LEVEL_MEDIUM:
        compat = prov.PROVIDERS_BY_NAME.get("openai_compat")
        evidence.append("hostname 未知且证据强度不足，改判为「%s」" % compat.display)
        rep.provider_name = compat.name
        rep.provider_display = compat.display
        # 保留原判定的强度作为参考分，但要扣掉「张冠李戴」的风险
        rep.confidence = min(45, raw_score)
        rep.level = "low"
        rep.evidence = evidence
        rep.warnings.append(
            "未能确认具体厂商：该地址很可能是自建或中转网关，"
            "仅从它提供的模型推断。若需精确识别，请确认域名是否正确。"
        )
        return

    # 有模型列表但没有任何强线索时，抑制置信度
    if raw_score < LEVEL_MEDIUM and rep.models:
        rep.warnings.append("未匹配到已知供应商特征，结论仅供参考。")

    rep.provider_name = best_name
    rep.provider_display = labels.get(best_name, best_name)
    rep.confidence = min(100, raw_score)
    rep.level = _score_to_level(rep.confidence)
    rep.evidence = evidence

    fam = prov.match_gateway_family(body)
    if fam:
        rep.gateway_family = fam
        rep.evidence.append("网关家族识别为 %s" % fam)
