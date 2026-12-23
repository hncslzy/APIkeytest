# -*- coding: utf-8 -*-
"""供应商目录与指纹规则。

本模块只包含**静态数据与规则**，不发起任何网络请求。

设计取舍（参考 GitHub 同类项目的对比结论）：

* 多数同类项目把 base URL 硬编码在散落各处的代码里。这里集中成一张表，
  新增供应商只需追加一条 ``ProviderSpec``。
* Key 前缀匹配**不能**作为高置信度依据：``sk-`` 同时被 OpenAI、DeepSeek、
  Moonshot、SiliconFlow、通义等十余家使用。只有具备排他性的前缀
  （``sk-ant-`` / ``AIza`` / ``gsk_`` / ``xai-`` / ``sk-or-v1-`` ...）
  才会被标记为 ``distinctive``。
* 识别以 **hostname 匹配**为主线索，Key 前缀与错误签名为辅线索。
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------
# 认证方式
# --------------------------------------------------------------------------
AUTH_BEARER = "bearer"  # Authorization: Bearer <key>
AUTH_X_API_KEY = "x-api-key"  # Anthropic: x-api-key: <key>
AUTH_QUERY_KEY = "query-key"  # Google: ?key=<key>
AUTH_NONE = "none"  # Ollama 等本地服务无需鉴权

# --------------------------------------------------------------------------
# 协议
# --------------------------------------------------------------------------
PROTO_OPENAI = "openai"  # POST {base}/chat/completions
PROTO_OPENAI_RESPONSES = "openai-responses"  # POST {base}/responses
PROTO_ANTHROPIC = "anthropic"  # POST {base}/messages
PROTO_GEMINI = "gemini"  # POST {base}/models/{m}:generateContent

PROTOCOL_LABELS = {
    PROTO_OPENAI: "OpenAI Chat Completions",
    PROTO_OPENAI_RESPONSES: "OpenAI Responses",
    PROTO_ANTHROPIC: "Anthropic Messages",
    PROTO_GEMINI: "Gemini 原生",
}


class ProviderSpec(object):
    """一家供应商的静态描述。"""

    __slots__ = (
        "name",
        "display",
        "hosts",
        "base_url",
        "auth",
        "key_prefixes",
        "distinctive_prefixes",
        "error_signatures",
        "model_prefixes",
        "home",
        "docs",
        "protocol",
    )

    def __init__(
        self,
        name: str,
        display: str,
        hosts: Sequence[str] = (),
        base_url: Optional[str] = None,
        auth: str = AUTH_BEARER,
        key_prefixes: Sequence[str] = (),
        distinctive_prefixes: Sequence[str] = (),
        error_signatures: Sequence[str] = (),
        model_prefixes: Sequence[str] = (),
        home: str = "",
        docs: str = "",
        protocol: str = PROTO_OPENAI,
    ) -> None:
        self.name = name
        self.display = display
        # hostname -> 权重。大多为 100（域名完全一致）。
        self.hosts: Dict[str, int] = {h.lower(): 100 for h in hosts}
        self.base_url = base_url
        self.auth = auth
        self.key_prefixes = tuple(key_prefixes)
        self.distinctive_prefixes = tuple(distinctive_prefixes)
        self.error_signatures = tuple(error_signatures)
        self.model_prefixes = tuple(model_prefixes)
        self.home = home
        self.docs = docs
        self.protocol = protocol

    def add_host(self, host: str, weight: int) -> None:
        self.hosts[host.lower()] = weight

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return "<ProviderSpec %s>" % self.name


def _p(*args, **kwargs) -> ProviderSpec:
    return ProviderSpec(*args, **kwargs)


# --------------------------------------------------------------------------
# 供应商目录
# --------------------------------------------------------------------------
PROVIDERS: List[ProviderSpec] = [
    # ---------------- 海外一手厂商 ----------------
    _p(
        "openai",
        "OpenAI",
        hosts=["api.openai.com"],
        base_url="https://api.openai.com/v1",
        key_prefixes=["sk-"],
        distinctive_prefixes=["sk-proj-", "sk-svcacct-"],
        error_signatures=["openai", "openai_api_key"],
        model_prefixes=[
            "gpt-",
            "o1",
            "o3",
            "o4",
            "chatgpt-",
            "davinci",
            "text-embedding-",
        ],
        home="https://platform.openai.com",
        docs="https://platform.openai.com/docs",
    ),
    _p(
        "anthropic",
        "Anthropic Claude",
        hosts=["api.anthropic.com"],
        base_url="https://api.anthropic.com/v1",
        auth=AUTH_X_API_KEY,
        distinctive_prefixes=["sk-ant-"],
        error_signatures=["anthropic", "x-api-key", "anthropic-version"],
        model_prefixes=["claude-"],
        home="https://www.anthropic.com",
        docs="https://docs.anthropic.com",
        protocol=PROTO_ANTHROPIC,
    ),
    _p(
        "google",
        "Google Gemini",
        hosts=["generativelanguage.googleapis.com"],
        base_url="https://generativelanguage.googleapis.com/v1beta",
        auth=AUTH_QUERY_KEY,
        distinctive_prefixes=["AIza"],
        error_signatures=["google", "api key not valid", "generativelanguage"],
        model_prefixes=["gemini-", "gemma-"],
        home="https://ai.google.dev",
        docs="https://ai.google.dev/docs",
        protocol=PROTO_GEMINI,
    ),
    _p(
        "xai",
        "xAI Grok",
        hosts=["api.x.ai"],
        base_url="https://api.x.ai/v1",
        distinctive_prefixes=["xai-"],
        model_prefixes=["grok-"],
        home="https://x.ai",
        docs="https://docs.x.ai",
    ),
    _p(
        "mistral",
        "Mistral AI",
        hosts=["api.mistral.ai"],
        base_url="https://api.mistral.ai/v1",
        model_prefixes=[
            "mistral-",
            "codestral-",
            "magistral-",
            "ministral-",
            "pixtral-",
            "open-mistral-",
        ],
        home="https://mistral.ai",
        docs="https://docs.mistral.ai",
    ),
    _p(
        "cohere",
        "Cohere",
        hosts=["api.cohere.com", "api.cohere.ai"],
        base_url="https://api.cohere.com/v2",
        error_signatures=["cohere"],
        model_prefixes=["command", "embed-", "rerank-"],
        home="https://cohere.com",
        docs="https://docs.cohere.com",
    ),
    _p(
        "deepseek",
        "DeepSeek",
        hosts=["api.deepseek.com"],
        base_url="https://api.deepseek.com/v1",
        key_prefixes=["sk-"],
        error_signatures=["deepseek"],
        model_prefixes=["deepseek-"],
        home="https://platform.deepseek.com",
        docs="https://api-docs.deepseek.com",
    ),
    _p(
        "perplexity",
        "Perplexity",
        hosts=["api.perplexity.ai"],
        base_url="https://api.perplexity.ai",
        distinctive_prefixes=["pplx-"],
        model_prefixes=["sonar", "llama-3.1-sonar"],
        home="https://www.perplexity.ai",
        docs="https://docs.perplexity.ai",
    ),
    # ---------------- 海外网关 / 聚合 ----------------
    _p(
        "openrouter",
        "OpenRouter",
        hosts=["openrouter.ai"],
        base_url="https://openrouter.ai/api/v1",
        distinctive_prefixes=["sk-or-v1-"],
        model_prefixes=[
            "openrouter/",
            "anthropic/",
            "openai/",
            "google/",
            "meta-llama/",
        ],
        home="https://openrouter.ai",
        docs="https://openrouter.ai/docs",
    ),
    _p(
        "groq",
        "Groq",
        hosts=["api.groq.com"],
        base_url="https://api.groq.com/openai/v1",
        distinctive_prefixes=["gsk_"],
        model_prefixes=["llama-3", "mixtral", "gemma", "qwen", "deepseek-r1", "kimi"],
        home="https://groq.com",
        docs="https://console.groq.com/docs",
    ),
    _p(
        "together",
        "Together AI",
        hosts=["api.together.xyz"],
        base_url="https://api.together.xyz/v1",
        model_prefixes=["meta-llama/", "mistralai/", "Qwen/", "deepseek-ai/"],
        home="https://www.together.ai",
        docs="https://docs.together.ai",
    ),
    _p(
        "fireworks",
        "Fireworks AI",
        hosts=["api.fireworks.ai"],
        base_url="https://api.fireworks.ai/inference/v1",
        model_prefixes=["accounts/fireworks/models/"],
        home="https://fireworks.ai",
        docs="https://docs.fireworks.ai",
    ),
    _p(
        "deepinfra",
        "DeepInfra",
        hosts=["api.deepinfra.com"],
        base_url="https://api.deepinfra.com/v1/openai",
        home="https://deepinfra.com",
        docs="https://deepinfra.com/docs",
    ),
    _p(
        "cerebras",
        "Cerebras",
        hosts=["api.cerebras.ai"],
        base_url="https://api.cerebras.ai/v1",
        model_prefixes=["llama-3.1-8b", "llama3.1-8b", "qwen-3-32b"],
        home="https://inference.cerebras.ai",
    ),
    _p(
        "nebius",
        "Nebius AI Studio",
        hosts=["api.studio.nebius.ai", "api.nebius.ai"],
        base_url="https://api.studio.nebius.ai/v1",
        home="https://nebius.com",
    ),
    _p(
        "sambanova",
        "SambaNova",
        hosts=["api.sambanova.ai"],
        base_url="https://api.sambanova.ai/v1",
        home="https://sambanova.ai",
    ),
    _p(
        "hyperbolic",
        "Hyperbolic",
        hosts=["api.hyperbolic.xyz"],
        base_url="https://api.hyperbolic.xyz/v1",
        home="https://hyperbolic.xyz",
    ),
    _p(
        "novita",
        "Novita AI",
        hosts=["api.novita.ai", "api.novita.cn"],
        base_url="https://api.novita.ai/v3/openai",
        home="https://novita.ai",
    ),
    _p(
        "replicate",
        "Replicate",
        hosts=["api.replicate.com"],
        base_url="https://api.replicate.com/v1",
        distinctive_prefixes=["r8_"],
        home="https://replicate.com",
    ),
    _p(
        "huggingface",
        "Hugging Face",
        hosts=["api-inference.huggingface.co", "router.huggingface.co"],
        base_url="https://router.huggingface.co/v1",
        distinctive_prefixes=["hf_"],
        model_prefixes=["meta-llama/", "mistralai/", "Qwen/"],
        home="https://huggingface.co",
    ),
    _p(
        "voyage",
        "Voyage AI",
        hosts=["api.voyageai.com"],
        base_url="https://api.voyageai.com/v1",
        model_prefixes=["voyage-"],
        home="https://voyageai.com",
    ),
    _p(
        "ai21",
        "AI21 Labs",
        hosts=["api.ai21.com"],
        base_url="https://api.ai21.com/studio/v1",
        model_prefixes=["jamba"],
        home="https://ai21.com",
    ),
    _p(
        "upstage",
        "Upstage",
        hosts=["api.upstage.ai"],
        base_url="https://api.upstage.ai/v1",
        model_prefixes=["solar-"],
        home="https://upstage.ai",
    ),
    _p(
        "github_models",
        "GitHub Models",
        hosts=["models.inference.ai.azure.com", "models.github.ai"],
        base_url="https://models.inference.ai.azure.com",
        home="https://github.com/marketplace/models",
    ),
    _p(
        "cloudflare",
        "Cloudflare Workers AI",
        hosts=["api.cloudflare.com"],
        base_url="https://api.cloudflare.com/client/v4/accounts/{id}/ai/run",
        home="https://developers.cloudflare.com/workers-ai",
    ),
    # ---------------- 国内一手厂商 ----------------
    _p(
        "moonshot",
        "Moonshot 月之暗面",
        hosts=["api.moonshot.cn", "api.moonshot.ai"],
        base_url="https://api.moonshot.cn/v1",
        key_prefixes=["sk-"],
        model_prefixes=["moonshot-", "kimi-"],
        home="https://platform.moonshot.cn",
        docs="https://platform.moonshot.cn/docs",
    ),
    _p(
        "zhipu",
        "智谱 GLM",
        hosts=["open.bigmodel.cn", "api.z.ai", "open.bigmodel.cn/api/paas"],
        base_url="https://open.bigmodel.cn/api/paas/v4",
        key_prefixes=["sk-"],
        error_signatures=["bigmodel", "zhipu", "智谱"],
        model_prefixes=["glm-", "chatglm-", "charglm-"],
        home="https://open.bigmodel.cn",
        docs="https://open.bigmodel.cn/dev/api",
    ),
    _p(
        "dashscope",
        "阿里云百炼 DashScope",
        hosts=["dashscope.aliyuncs.com"],
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        key_prefixes=["sk-"],
        error_signatures=["dashscope", "aliyun", "通义", "百炼"],
        model_prefixes=["qwen", "qwen-", "qwen3", "qwq"],
        home="https://bailian.console.aliyun.com",
    ),
    _p(
        "volcengine",
        "火山引擎方舟",
        hosts=["ark.cn-beijing.volces.com", "ark.volces.com"],
        base_url="https://ark.cn-beijing.volces.com/api/v3",
        key_prefixes=["sk-"],
        error_signatures=["volces", "volcengine", "ark"],
        model_prefixes=["doubao-", "ep-", "seed-"],
        home="https://www.volcengine.com/product/ark",
    ),
    _p(
        "siliconflow",
        "硅基流动 SiliconFlow",
        hosts=["api.siliconflow.cn", "api.siliconflow.com"],
        base_url="https://api.siliconflow.cn/v1",
        key_prefixes=["sk-"],
        error_signatures=["siliconflow", "silicon"],
        model_prefixes=["Qwen/", "deepseek-ai/", "THUDM/", "BAAI/"],
        home="https://siliconflow.cn",
    ),
    _p(
        "qianfan",
        "百度千帆",
        hosts=["qianfan.baidubce.com"],
        base_url="https://qianfan.baidubce.com/v2",
        error_signatures=["baidu", "qianfan", "aistudio", "wenxin"],
        model_prefixes=["ernie-", "deepseek-", "ernie"],
        home="https://cloud.baidu.com/product/wenxinworkshop",
    ),
    _p(
        "hunyuan",
        "腾讯混元",
        hosts=["api.hunyuan.cloud.tencent.com"],
        base_url="https://api.hunyuan.cloud.tencent.com/v1",
        error_signatures=["hunyuan", "tencent", "腾讯"],
        model_prefixes=["hunyuan-"],
        home="https://cloud.tencent.com/product/hunyuan",
    ),
    _p(
        "minimax",
        "MiniMax",
        hosts=["api.minimax.io", "api.minimaxi.com"],
        base_url="https://api.minimax.io/v1",
        model_prefixes=["abab", "minimax-", "MiniMax-"],
        home="https://www.minimaxi.com",
    ),
    _p(
        "baichuan",
        "百川智能",
        hosts=["api.baichuan-ai.com"],
        base_url="https://api.baichuan-ai.com/v1",
        model_prefixes=["baichuan"],
        home="https://www.baichuan-ai.com",
    ),
    _p(
        "yi",
        "零一万物 Yi",
        hosts=["api.lingyiwanwu.com", "api.lingyiwanwu.com/v1"],
        base_url="https://api.lingyiwanwu.com/v1",
        model_prefixes=["yi-"],
        home="https://platform.lingyiwanwu.com",
    ),
    _p(
        "stepfun",
        "阶跃星辰 StepFun",
        hosts=["api.stepfun.com"],
        base_url="https://api.stepfun.com/v1",
        model_prefixes=["step-"],
        home="https://platform.stepfun.com",
    ),
    _p(
        "infini",
        "无限芯 Infini",
        hosts=["api.infini-ai.com"],
        base_url="https://api.infini-ai.com/v1",
        home="https://www.infini-ai.com",
    ),
    _p(
        "modelscope",
        "魔搭 ModelScope",
        hosts=["api-inference.modelscope.cn", "api.modelscope.cn"],
        base_url="https://api-inference.modelscope.cn/v1",
        home="https://modelscope.cn",
    ),
    # ---------------- 本地 / 自建 ----------------
    _p(
        "ollama",
        "Ollama（本地）",
        hosts=["localhost:11434", "127.0.0.1:11434"],
        base_url="http://localhost:11434/v1",
        auth=AUTH_NONE,
        model_prefixes=["ollama/", "llama3", "qwen2.5", "gemma"],
        home="https://ollama.com",
    ),
    _p(
        "lmstudio",
        "LM Studio（本地）",
        hosts=["localhost:1234", "127.0.0.1:1234"],
        base_url="http://localhost:1234/v1",
        auth=AUTH_NONE,
        home="https://lmstudio.ai",
    ),
    _p(
        "vllm",
        "vLLM（本地）",
        hosts=["localhost:8000", "127.0.0.1:8000"],
        base_url="http://localhost:8000/v1",
        auth=AUTH_NONE,
        error_signatures=["vllm"],
        home="https://docs.vllm.ai",
    ),
    _p(
        "oneapi",
        "OneAPI / NewAPI 中转",
        hosts=[],
        auth=AUTH_BEARER,
        error_signatures=["oneapi", "one-api", "newapi", "new-api", "one api"],
        home="https://github.com/songquanpeng/one-api",
    ),
    _p(
        "litellm",
        "LiteLLM 网关",
        hosts=["localhost:4000", "127.0.0.1:4000"],
        base_url="http://localhost:4000/v1",
        auth=AUTH_NONE,
        error_signatures=["litellm"],
        home="https://docs.litellm.ai",
    ),
    _p(
        "openai_compat",
        "OpenAI 兼容网关（自建 / 中转）",
        hosts=[],
        error_signatures=["openai-compatible", "unknown provider"],
        home="",
    ),
]

PROVIDERS_BY_NAME: Dict[str, ProviderSpec] = {p.name: p for p in PROVIDERS}

# hostname 精确匹配索引（后缀形式，便于忽略 www.）
_HOST_INDEX: List[Tuple[str, ProviderSpec]] = []
for _spec in PROVIDERS:
    for _h in _spec.hosts:
        _HOST_INDEX.append((_h, _spec))


# --------------------------------------------------------------------------
# 网关家族（NewAPI / LiteLLM ...）——用于在通用中转站上进一步细分
# --------------------------------------------------------------------------
GATEWAY_FAMILIES = [
    ("newapi", "NewAPI", ["newapi", "new-api", "new api"]),
    ("oneapi", "OneAPI", ["oneapi", "one-api", "one api"]),
    ("litellm", "LiteLLM", ["litellm", "litellm_proxy"]),
    ("vllm", "vLLM", ["vllm"]),
    ("ollama", "Ollama", ["ollama"]),
    ("fastchat", "FastChat / LMDeploy", ["fastchat", "lmdeploy"]),
    ("llamacpp", "llama.cpp", ["llama.cpp", "llamacpp", "koboldcpp"]),
]


# --------------------------------------------------------------------------
# 匹配函数
# --------------------------------------------------------------------------
def match_host(host: str) -> List[Tuple[ProviderSpec, int]]:
    """按 hostname 匹配供应商。host 需含端口（若非默认端口）。"""
    if not host:
        return []
    h = host.lower().strip()
    if h.startswith("www."):
        h = h[4:]
    out: List[Tuple[ProviderSpec, int]] = []
    seen = set()
    for known, spec in _HOST_INDEX:
        if spec.name in seen:
            continue
        if h == known or h.endswith("." + known):
            out.append((spec, spec.hosts[known]))
            seen.add(spec.name)
    # api.openai.com 命中 openai；再补一层后缀（如 xxx.siliconflow.cn）
    for known, spec in _HOST_INDEX:
        if spec.name in seen:
            continue
        if h.endswith("." + known):
            out.append((spec, 60))  # 子域名权重降低
            seen.add(spec.name)
    return out


def match_key_prefix(key: str) -> Tuple[List[ProviderSpec], bool]:
    """按 Key 前缀匹配。

    返回 ``(候选列表, 是否排他)``。``sk-`` 这类被十余家共用的前缀
    不会计入排他候选。
    """
    if not key:
        return [], True
    k = key.strip()
    candidates: List[ProviderSpec] = []
    distinctive = False
    for spec in PROVIDERS:
        for pref in spec.distinctive_prefixes:
            if k.lower().startswith(pref.lower()):
                candidates.append(spec)
                distinctive = True
                break
    if not candidates:
        # 智谱：{id}.{secret} 形式，含 '.' 分隔
        if "." in k and len(k.split(".")[0]) >= 16 and len(k.split(".")[-1]) >= 16:
            spec = PROVIDERS_BY_NAME.get("zhipu")
            if spec is not None:
                return [spec], True
        # 通用 sk- 前缀：给出全部候选，但标记为不排他
        for spec in PROVIDERS:
            if any(k.lower().startswith(p.lower()) for p in spec.key_prefixes):
                candidates.append(spec)
        if candidates:
            distinctive = False
    return candidates, distinctive


def match_model_prefixes(
    model_ids: Sequence[str],
) -> List[Tuple[ProviderSpec, int, str]]:
    """按模型 ID 命名空间推断供应商，返回 (供应商, 权重, 命中样例)。"""
    hits: List[Tuple[ProviderSpec, int, str]] = []
    for spec in PROVIDERS:
        if not spec.model_prefixes:
            continue
        matched = []
        for mid in model_ids:
            low = mid.lower()
            for pref in spec.model_prefixes:
                if low.startswith(pref.lower()):
                    matched.append(mid)
                    break
        if matched:
            hits.append((spec, min(len(matched) * 15, 45), matched[0]))
    hits.sort(key=lambda x: -x[1])
    return hits


def match_error_signature(text: str) -> List[Tuple[ProviderSpec, int, str]]:
    """按错误响应体签名推断供应商。"""
    if not text:
        return []
    low = text.lower()
    hits: List[Tuple[ProviderSpec, int, str]] = []
    for spec in PROVIDERS:
        for sig in spec.error_signatures:
            if sig.lower() in low:
                hits.append((spec, 20, sig))
                break
    hits.sort(key=lambda x: -x[1])
    return hits


def match_gateway_family(text: str) -> Optional[str]:
    """从响应体/头部中识别网关家族。"""
    if not text:
        return None
    low = text.lower()
    for key, _label, sigs in GATEWAY_FAMILIES:
        for sig in sigs:
            if sig in low:
                return key
    return None


def provider_display(name: str) -> str:
    spec = PROVIDERS_BY_NAME.get(name)
    return spec.display if spec else name
