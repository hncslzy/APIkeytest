# APIKey 检测工具

输入 **API 地址 + API Key**，自动识别该地址的**供应商**、**可调用的模型列表**、
**支持的协议**，并给出每一步判断的**证据链**。

* 图形界面（Tkinter），同时提供命令行模式
* **纯 Python 标准库，零第三方依赖**
* Windows / Linux，x86_64(AMD) / aarch64(ARM) 全部支持
* 打包产物在本仓库已实测：ARM64 上构建并运行通过

---

## 一、同类项目调研与对比（设计依据）

按需求先做了 GitHub 检索，把找到的项目分成两类。

### A 类：端点诊断 / 自有凭据内省（本项目属于这一类）

| 项目 | 语言 | 值得借鉴之处 | 不足之处 |
|---|---|---|---|
| [real-wudaoshi/model-probe](https://github.com/real-wudaoshi/model-probe) | TypeScript | **自动 ±`/v1` 适配**并返回"真正应答的那个 base URL"；兼容 Gemini 原生结构；Key 同时以 `Authorization` 与 `x-goog-api-key` 两种方式发送 | 纯 CLI；仅 Node 生态 |
| [xinlizhu/llm-endpoint-doctor](https://github.com/xinlizhu/llm-endpoint-doctor) | TypeScript | 从完整端点反推 base；区分 OpenAI Chat / Responses / Anthropic Messages 三种协议；用退出码表达能力要求 | 纯 CLI；功能偏"Agent 就绪度"，超出"识别供应商/模型"的需求 |
| [mir-xiong/aisite-detection](https://github.com/mir-xiong/aisite-detection) | TypeScript | **置信度评分（High/Medium/Low）**；完整 HTTP 请求追踪便于排查 | 纯前端 + Cloudflare Worker 部署，需联网 |
| [KarimTalbi/llm-key-validator](https://github.com/KarimTalbi/llm-key-validator) | Python | **按能力给模型分组**（Chat / Embedding / Image…），这个视角很实用 | 需装 `httpx`；只覆盖 4 家；无图形界面 |
| [gqcdm/aiprobe](https://github.com/gqcdm/aiprobe) | Go | 明确提出**"宁可 unknown 也不乱猜"**；输出置信度 | Go，不满足 Python 要求 |
| [oratis/llm-provider-registry](https://github.com/oratis/llm-provider-registry) / [all-llm-provider-list](https://github.com/foisalislambd/all-llm-provider-list) | TS / Python | 供应商 base URL 目录（后者覆盖 97 家），是很好的**数据源** | 是"模型名→供应商"反查，方向与本项目相反 |
| [jackZmym/claude-detector](https://github.com/jackZmym/claude-detector) | JavaScript | 双协议自动适配；"中转站掺水"检测思路 | 偏重 Claude 单一模型 |

### B 类：批量 Key 检测 / 泄露密钥扫描（**本项目明确不实现**）

| 项目 | 定位 |
|---|---|
| [ssfun/llm-api-key-checker](https://github.com/ssfun/llm-api-key-checker) | Cloudflare Workers，支持 50,000 把 Key 批量检测，含 UA 随机化 |
| [Coff0xc/Github-API-scan](https://github.com/Coff0xc/Github-API-scan) | 从 GitHub / Gist / Pastebin 扫描泄露密钥并验证可用性 |
| [hzruo/keycheck](https://github.com/hzruo/keycheck) | 大批量 Key 并发校验 + 余额分类 |
| [Townrain/API-Key-Manager](https://github.com/Townrain/API-Key-Manager) | 批量导入 + 45+ 厂商并发验证（架构不错，但目标是管理大量 Key） |

> **取舍说明**：B 类工具的用途是"用找到的 Key 判断哪些还能用"，本项目**不做**
> 批量导入、泄露密钥数据源、UA 随机化与代理轮换。本工具面向的是
> **你自己拥有或已获授权**的凭据，用于排查"这个地址到底是哪家、我的 Key 能调什么"。
> 详见文末[边界说明](#八边界说明)。

### 采纳与改进汇总

| 来源 | 采纳的做法 | 本项目的改进 |
|---|---|---|
| model-probe | ±`/v1` 候选地址探测 | 加入 http/https 互通回退；候选生成去重（不产生 `/v1/v1`） |
| model-probe / logitloom | 多认证头并行发送 | 统一封装为 `_build_headers()`，额外覆盖 Azure `api-version` |
| doctor | 从完整端点反推 base | 端点后缀表更完整（`/messages`、`/responses`、`/generateContent`…） |
| aisite-detection | 置信度分级 | 改为**加权多信号打分**，并在 GUI 里展示完整证据链 |
| llm-key-validator | 模型按能力分组 | 分类规则扩展到推理/视觉/图像/音频/重排/审核/代码 8 类 |
| Townrain 的关键结论 | `/v1/models` 不能证明 Key 有效 | 实现成**对照实验**（见下），并区分 5 档 Key 状态 |
| aiprobe | 宁可 unknown 也不乱猜 | 增加"未知域名 + 弱证据 ⇒ 判为兼容网关"的防误判规则 |
| 各 provider-list | 供应商目录 | 内置 44 家，含国内厂商（智谱/百炼/火山/硅基/千帆/混元…） |

---

## 二、核心设计：`/models` 返回 200 **不能**证明 Key 有效

这是本项目最重要的一条判断，也是多数同类工具会出错的地方。

OpenRouter 等网关的模型列表是**公开**的 —— 拿一把完全无效的 Key、甚至不带 Key，
`GET /v1/models` 照样返回 200 和完整列表。如果据此报告"Key 有效"，结论就是错的。

所以本工具把三个概念**严格拆开**：

| 字段 | 含义 | 怎么来的 |
|---|---|---|
| `models_accessible` | 能否读到模型列表 | `GET /models` 返回 200 |
| `key_status` | **Key 到底能不能用** | 见下方判定链路 |
| `protocols` | 支持哪些协议 | 结构推断 + 可选的实测 |

`key_status` 的判定链路：

```
所有候选地址返回 401/403        -> invalid     （Key 无效/过期/无权限）
/models 200 且 去掉 Key 后失败   -> likely_valid （服务端确实校验了 Key）
/models 200 且 去掉 Key 一样成功 -> unverified   （公开列表，Key 未被验证）
勾选「深度验证」且调用成功      -> verified     （实际发出计费请求确认）
网络不通 / 地址写错             -> unknown      （与 Key 问题严格区分）
```

其中"去掉 Key 再请求一次"的**对照实验**是关键一步，它把
`likely_valid` 和 `unverified` 区分开——两者在界面上看起来一样，但可信度完全不同。

**深度验证默认关闭**，因为它会产生少量计费。勾选后会对最可能的对话模型
（`gpt-4o-mini`、`deepseek-chat`…）发送 `max_tokens: 1` 的最小请求。

---

## 三、快速开始

### 依赖

Python 3.7+，**无需 pip install 任何东西**。图形界面需要 tkinter（随 Python 官方安装包提供）：

```bash
# Debian / Ubuntu
sudo apt install python3-tk
# RHEL / Fedora / CentOS
sudo dnf install python3-tkinter
# Arch
sudo pacman -S tk
```

### 运行

```bash
# Linux / macOS
./run.sh
# Windows
python main.py
# 或任意平台
python3 main.py
```

### 命令行模式

```bash
# 基本用法
python main.py --cli https://api.openai.com/v1 sk-xxxxx

# 深度验证（会产生极少量计费）
python main.py --cli https://api.deepseek.com/v1 sk-xxxxx --deep

# 输出 JSON
python main.py --cli https://openrouter.ai/api/v1 sk-xxxxx --json

# 走代理 / 忽略证书错误
python main.py --cli https://x.com/v1 sk-xxx --proxy http://127.0.0.1:7890 --insecure
```

地址可以直接粘完整端点，工具会自动回退出 base URL：

```
https://x.com/v1/chat/completions  ->  https://x.com/v1
```

---

## 四、使用说明

1. 填入 **API 地址**（base 或完整端点均可）
2. 填入 **API Key**（本地 Ollama / LiteLLM 可留空）
3. 需要确认 Key 是否真的可用时，勾选 **深度验证**
4. 点 **开始检测**

界面分五个页签：

| 页签 | 内容 |
|---|---|
| **概览** | 供应商、置信度、Key 状态、生效地址、模型总数、网关家族、警告 |
| **模型列表** | 模型 ID / 能力分类 / 归属 / 上下文长度，支持关键词筛选、一键复制 |
| **协议支持** | OpenAI Chat、OpenAI Responses、Anthropic Messages、Gemini 原生 各自的判定结果 |
| **证据链** | 每一步探测的 URL、HTTP 状态、耗时、判定依据 —— 结论可追溯 |
| **原始数据** | 完整 JSON，可直接导出 |

结果可 **复制为文本** 或 **导出 JSON**。

---

## 五、项目结构

```
APIkey检测工具/
├── main.py                  # 入口（GUI / CLI 双模式）
├── run.sh                   # Linux 快捷运行
├── build.sh / build.bat     # 打包脚本（Linux / Windows）
├── requirements.txt         # 说明：运行时零依赖
├── apikey_probe/
│   ├── providers.py         # 供应商目录与指纹规则（44 家，纯数据）
│   ├── urlnorm.py           # URL 归一化与候选地址推导
│   ├── httpclient.py        # 标准库 HTTP 封装（含 Key 脱敏）
│   ├── models.py            # 模型解析与能力分类
│   ├── detect.py            # 检测引擎（核心）
│   ├── clipboard.py         # 跨平台剪贴板读取（多级回退）
│   └── gui.py               # Tkinter 界面
└── tests/                   # 42 个单元测试，全部离线运行
    ├── test_detect.py
    └── test_clipboard.py
```

---

## 六、测试

测试用本地 mock HTTP server，**不依赖任何外部服务**，可离线重复运行：

```bash
python -m unittest discover -s tests -v
```

覆盖要点：

* `key_status` 五档判定的每一档（尤其是 `unverified` —— 公开模型列表不能算 Key 有效）
* URL 归一化：完整端点回退、缺协议补全、去重、不产生 `/v1/v1`
* 多种 `/models` 返回结构：OpenAI / Gemini / Ollama / LiteLLM / 裸数组
* 回归测试：200 响应不做响应体特征串匹配（模型命名空间里的 `openai`/`anthropic` 曾造成假阳性）
* 回归测试：未知域名 + 弱证据 ⇒ 判为兼容网关，而非张冠李戴认成 OpenAI
* 回归测试：`guess_chat_models` 去重，避免重复发请求
* 剪贴板：多级回退顺序、来源去重、失败提示可操作、无 X server 时自动跳过
* **完整 Key 不会出现在任何输出里**（有专门用例断言）

---

## 七、打包

```bash
./build.sh          # Linux
build.bat           # Windows（cmd / PowerShell 均可）
./build.sh --no-window   # 跳过 tkinter，打命令行版（体积更小）
```

产物落在 `dist/apikey-probe-<架构>/`。

> **PyInstaller 不支持交叉编译。** 要产出 ARM64 包就必须在 ARM64 机器上构建
> （树莓派 4/5、ARM 云服务器、QEMU 用户态模拟均可）；x86_64 同理。
> 脚本会自动识别 `uname -m` / `%PROCESSOR_ARCHITECTURE%` 并写入目录名。

已实测：在 aarch64 上 `./build.sh` 产出 9.3 MB 单文件 ELF，
CLI 模式与图形界面均正常运行。

---

## 八、常见问题

### 点「粘贴」提示读取剪贴板失败

这是 Linux 下的典型情况，**不一定是程序出错**。

X11/Wayland 的剪贴板是由「当初复制内容的那个程序」临时提供的：
该程序一旦退出，内容就没了 —— 除非系统里运行着剪贴板管理器。
此时剪贴板并不是「从来没有内容」，而是**内容已丢失**，所以程序会明确提示
这一点，并列出每个来源的失败原因，而不是笼统地说「剪贴板为空」。

程序按以下顺序自动回退：

| 顺序 | 来源 | 说明 |
|---|---|---|
| 1 | `tk-clipboard` | Tk 的 `CLIPBOARD/STRING`，Windows / macOS 走这条 |
| 2 | `tk-primary` | X11 的 PRIMARY 选择区（与 CLIPBOARD 相互独立） |
| 3 | `wl-paste` | Wayland（需 `wl-clipboard`） |
| 4 | `xclip` / `xsel` | X11（需 `xclip` 或 `xsel`） |
| 5 | `Get-Clipboard` / `pbpaste` | Windows / macOS |

**解决办法（按推荐顺序）**

```bash
# Linux 最省事：装一个剪贴板管理器，内容就不会随来源程序退出而丢失
sudo apt install xclip          # 或 xsel
sudo apt install wl-clipboard   # Wayland

# 桌面环境里也可以装 CopyQ / clipman / GNOME 剪贴板扩展
```

**临时绕过**：在输入框里按 **鼠标中键**（X11 下 Tk 绑定了 `Button-2`，
粘贴的是 PRIMARY 选择区，和 CLIPBOARD 相互独立，常常还有内容）。

### 「复制结果」之后到别处粘贴不出来

同一个原因：程序退出后剪贴板内容随之消失。装上剪贴板管理器即可解决；
在此之前可以先粘贴到文本编辑器里保存。

### 检测结果里 Key 状态显示「未能验证」

不是 bug。OpenRouter 等网关的 `/models` 是公开的，空 Key 也能拉到完整列表，
因此**读到模型列表并不能证明 Key 有效**。程序会做一次「去掉 Key 再请求」的
对照实验来区分。如果需要真正确认，请勾选 **深度验证**（会产生极少量计费）。
详见[第二节](#二核心设计vmodels-返回-200-不能证明-key-有效)。

---

## 九、边界说明

本工具面向**你自己拥有或已获授权**的 API 凭据，用途是排查
"这个地址到底是哪家服务、我的 Key 到底能调哪些模型"。

以下能力**有意未实现**：

* 批量 Key 导入与并发校验
* 从 GitHub / Gist / Pastebin 等渠道获取泄露密钥
* User-Agent 随机化、代理轮换等规避检测手段

原因是这些功能只会服务于"用别人的 Key 干活"，而非本工具要解决的诊断问题。
若你的实际需求属于自有凭据的批量健康检查，用并发 + `/models` 轮询即可，
不必引入上述数据源。

请遵守所在地区的法律法规与各服务商的 Terms of Service。
使用他人凭据可能违反服务条款并带来法律风险。

---

## 十、许可

MIT
