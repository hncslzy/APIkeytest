# -*- coding: utf-8 -*-
"""Tkinter 图形界面。

跨平台要点：

* 字体不写死。Windows 上优先微软雅黑，Linux 上依次回退到文泉驿/思源/Noto，
  全部缺失则交给 Tk 默认字体，避免出现方块字。
* 网络请求全部在后台线程执行，结果经 ``queue`` 回到主线程再更新控件 ——
  Tk 控件不是线程安全的，直接跨线程赋值会随机崩溃。
* 高 DPI 下用 ``tk.call('tk', 'scaling', ...)`` 补偿，Windows 需先调
  ``SetProcessDPIAware``，否则界面发虚。
"""

from __future__ import annotations

import json
import platform
import queue
import threading
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk
from typing import Any, Dict, List, Optional

from . import clipboard, detect, models as models_mod, providers as prov

# --------------------------------------------------------------------------
# 字体选择：按平台依次尝试，找不到就用默认
# --------------------------------------------------------------------------
_FONT_CANDIDATES = {
    "Windows": ["Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "Segoe UI"],
    "Darwin": ["PingFang SC", "Hiragino Sans GB", "Heiti SC", "Helvetica"],
    "Linux": [
        "WenQuanYi Micro Hei",
        "WenQuanYi Zen Hei",
        "Source Han Sans SC",
        "Noto Sans CJK SC",
        "Noto Sans CJK JP",
        "Droid Sans Fallback",
        "DejaVu Sans",
        "Sans",
    ],
}

MONO_CANDIDATES = {
    "Windows": ["Cascadia Mono", "Consolas", "NSimSun"],
    "Darwin": ["SF Mono", "Menlo", "Monaco"],
    "Linux": ["JetBrains Mono", "DejaVu Sans Mono", "Noto Sans Mono", "Courier New"],
}

# 预置的常见大模型供应商 base URL（按官方文档的推荐调用地址）。
# 用户既可直接下拉选择，也可在框内继续手动修改/填写自定义地址。
PRESET_API_URLS = [
    "https://api.openai.com/v1",
    "https://openrouter.ai/api/v1",
    "https://api.anthropic.com/v1",
    "https://generativelanguage.googleapis.com/v1beta",
    "https://api.deepseek.com/v1",
    "https://api.moonshot.cn/v1",
    "https://open.bigmodel.cn/api/paas/v4",
    "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "https://ark.cn-beijing.volces.com/api/v3",
    "https://api.siliconflow.cn/v1",
    "https://qianfan.baidubce.com/v2",
    "https://api.hunyuan.cloud.tencent.com/v1",
    "https://api.minimax.io/v1",
    "https://api.x.ai/v1",
    "https://api.mistral.ai/v1",
    "https://api.groq.com/openai/v1",
    "https://api.together.xyz/v1",
    "https://api.sambanova.ai/v1",
    "https://api.perplexity.ai",
    "https://api.stepfun.com/v1",
    "https://api.novita.ai/v3/openai",
]


def pick_font(root: tk.Misc, candidates: List[str], fallback: str):
    """在候选列表里挑第一个系统里真实存在的字体。"""
    available = set(tkfont.families(root))
    for name in candidates:
        if name in available:
            return name
    return fallback


class App(object):
    """主窗口。"""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("APIKey 检测工具  —  供应商 / 模型 / 协议识别")
        self.root.geometry("1020x700")
        self.root.minsize(880, 560)

        system = platform.system()
        self.font_family = pick_font(
            root, _FONT_CANDIDATES.get(system, []), "TkDefaultFont"
        )
        self.mono_family = pick_font(
            root, MONO_CANDIDATES.get(system, []), "TkFixedFont"
        )
        self._configure_fonts()

        self._build_style()
        self._build_input_frame()
        self._build_notebook()
        self._build_statusbar()

        self._result_queue: "queue.Queue[Any]" = queue.Queue()
        self._running = False
        self._last_report: Optional[detect.Report] = None

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(120, self._poll_queue)
        self.url_entry.focus_set()

    # ---------------------------------------------------------------- 字体
    def _configure_fonts(self) -> None:
        base = tkfont.nametofont("TkDefaultFont").actual()
        size = max(10, base.get("size", 10))
        self.f_base = (self.font_family, size)
        self.f_bold = (self.font_family, size, "bold")
        self.f_title = (self.font_family, size + 3, "bold")
        self.f_small = (self.font_family, max(9, size - 1))
        self.f_mono = (self.mono_family, max(9, size - 1))

    def _treeview_rowheight(self) -> int:
        """按当前字体行高推算 Treeview 每行高度，并留足上下内边距。

        之前用写死的 26 像素，在高 DPI / 大字体 / 特定字体（如中文字体带
        ascender+descender）下会纵向压扁文字。改用字体像素行高 + 内边距，
        让行高始终与文字高度相匹配。
        """
        try:
            f = tkfont.Font(root=self.root, font=self.f_base)
            # linespace 是字体一次完整排版的像素高度（含上下行距），
            # 再加 2 行被压缩的余量，既不让文字贴边，也不会过高。
            return max(22, f.metrics("linespace") + 4)
        except Exception:
            return 26  # 兜底：字体度量不可用时退回原值

    # ---------------------------------------------------------------- 样式
    def _build_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")  # clam 在所有平台外观一致
        except tk.TclError:
            pass
        style.configure("TFrame", background="#f5f6f8")
        style.configure(
            "Card.TFrame", background="#ffffff", relief="solid", borderwidth=1
        )
        style.configure("TLabel", background="#f5f6f8", font=self.f_base)
        style.configure("Card.TLabel", background="#ffffff", font=self.f_base)
        style.configure("Title.TLabel", background="#f5f6f8", font=self.f_title)
        style.configure(
            "Hint.TLabel", background="#f5f6f8", font=self.f_small, foreground="#6b7280"
        )
        style.configure("TButton", font=self.f_base, padding=(12, 6))
        style.configure("Accent.TButton", font=self.f_bold, padding=(18, 8))
        # 行高不再写死：按当前字体的实际行高推算，保证与文字高度相适应，
        # 避免高 DPI 或大字体下文字被纵向压缩。
        style.configure("Treeview", font=self.f_base, rowheight=self._treeview_rowheight())
        style.configure("Treeview.Heading", font=self.f_bold)
        style.configure("TNotebook", font=self.f_base)
        style.configure(
            "Status.TLabel", background="#e9ecef", font=self.f_small, padding=(8, 4)
        )

    # ------------------------------------------------------------ 输入区域
    def _build_input_frame(self) -> None:
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="x")

        ttk.Label(outer, text="APIKey 检测工具", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text="输入 API 地址与 Key，自动识别供应商、可调用模型与支持的协议。"
            "仅对你自己拥有或获授权的凭据使用。",
            style="Hint.TLabel",
        ).pack(anchor="w", pady=(2, 12))

        card = ttk.Frame(outer, style="Card.TFrame", padding=14)
        card.pack(fill="x")

        # -- URL（下拉预设常见供应商地址，同时可手动修改/填写自定义地址）
        ttk.Label(card, text="API 地址", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 10)
        )
        self.url_var = tk.StringVar()
        self.url_combo = ttk.Combobox(
            card,
            textvariable=self.url_var,
            values=PRESET_API_URLS,
            font=self.f_mono,
        )
        # 允许手动输入任意地址，但收起列表时回落成朴素 Entry 的行为
        self.url_combo.configure(state="normal")
        self.url_combo.grid(row=0, column=1, sticky="ew", padx=(10, 8), pady=(0, 10))
        ttk.Button(
            card, text="粘贴", width=6, command=lambda: self._paste_into(self.url_var)
        ).grid(row=0, column=2, pady=(0, 10))
        # 让 "url_entry" 这个既有引用名继续指向下拉框，避免改动其它逻辑
        self.url_entry = self.url_combo

        # -- Key
        ttk.Label(card, text="API Key", style="Card.TLabel").grid(
            row=1, column=0, sticky="w"
        )
        self.key_var = tk.StringVar()
        self.key_entry = ttk.Entry(
            card, textvariable=self.key_var, font=self.f_mono, show="*"
        )
        self.key_entry.grid(row=1, column=1, sticky="ew", padx=(10, 8))
        ttk.Button(
            card, text="粘贴", width=6, command=lambda: self._paste_into(self.key_var)
        ).grid(row=1, column=2)

        self.show_key_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            card,
            text="显示",
            variable=self.show_key_var,
            command=lambda: self.key_entry.configure(
                show="" if self.show_key_var.get() else "*"
            ),
        ).grid(row=1, column=3, sticky="w", padx=(4, 0))

        card.columnconfigure(1, weight=1)

        # -- 选项
        opts = ttk.Frame(card, style="Card.TFrame")
        opts.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(12, 0))

        self.deep_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            opts, text="深度验证（实际发起计费请求）", variable=self.deep_var
        ).pack(side="left")
        self.insecure_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="忽略证书错误", variable=self.insecure_var).pack(
            side="left", padx=(14, 0)
        )
        ttk.Label(opts, text="超时", style="Card.TLabel").pack(
            side="left", padx=(20, 4)
        )
        self.timeout_var = tk.StringVar(value="12")
        ttk.Spinbox(
            opts,
            from_=3,
            to=120,
            increment=1,
            width=5,
            textvariable=self.timeout_var,
            font=self.f_base,
        ).pack(side="left")
        ttk.Label(opts, text="秒", style="Card.TLabel").pack(side="left", padx=(4, 0))

        self.proxy_var = tk.StringVar()
        ttk.Label(opts, text="代理", style="Card.TLabel").pack(
            side="left", padx=(20, 4)
        )
        ttk.Entry(opts, textvariable=self.proxy_var, width=22, font=self.f_mono).pack(
            side="left"
        )

        # -- 操作
        acts = ttk.Frame(outer, padding=(0, 12, 0, 0))
        acts.pack(fill="x")
        self.run_btn = ttk.Button(
            acts, text="开始检测", style="Accent.TButton", command=self._on_run
        )
        self.run_btn.pack(side="left")
        ttk.Button(acts, text="复制结果", command=self._on_copy).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(acts, text="导出 JSON", command=self._on_export).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(acts, text="清空", command=self._on_clear).pack(
            side="left", padx=(8, 0)
        )

        self.url_entry.bind("<Return>", lambda _e: self._on_run())
        self.key_entry.bind("<Return>", lambda _e: self._on_run())

    # ------------------------------------------------------------ 笔记本
    def _build_notebook(self) -> None:
        wrap = ttk.Frame(self.root, padding=(14, 0))
        wrap.pack(fill="both", expand=True)

        self.nb = ttk.Notebook(wrap)
        self.nb.pack(fill="both", expand=True)

        self.nb.add(self._tab_overview(), text="概览")
        self.nb.add(self._tab_models(), text="模型列表")
        self.nb.add(self._tab_protocols(), text="协议支持")
        self.nb.add(self._tab_evidence(), text="证据链")
        self.nb.add(self._tab_raw(), text="原始数据")

    def _tab_overview(self) -> ttk.Frame:
        f = ttk.Frame(self.root, padding=16)
        self.ov_labels: Dict[str, ttk.Label] = {}
        rows = [
            ("provider", "识别供应商"),
            ("confidence", "置信度"),
            ("key", "Key 状态"),
            ("base", "实际生效地址"),
            ("input", "输入地址"),
            ("count", "模型总数"),
            ("family", "网关家族"),
        ]
        for i, (key, label) in enumerate(rows):
            ttk.Label(f, text=label, style="Hint.TLabel").grid(
                row=i, column=0, sticky="nw", pady=4
            )
            lbl = ttk.Label(
                f, text="—", font=self.f_base, wraplength=640, justify="left"
            )
            lbl.grid(row=i, column=1, sticky="w", pady=4, padx=(16, 0))
            self.ov_labels[key] = lbl
        f.columnconfigure(1, weight=1)

        ttk.Separator(f).grid(
            row=len(rows), column=0, columnspan=2, sticky="ew", pady=12
        )
        ttk.Label(f, text="提示 / 警告", style="Hint.TLabel").grid(
            row=len(rows) + 1, column=0, sticky="nw"
        )
        self.warn_text = tk.Text(
            f,
            height=8,
            font=self.f_base,
            wrap="word",
            background="#fff8e6",
            foreground="#7c4a03",
            relief="flat",
            padx=8,
            pady=6,
        )
        self.warn_text.grid(
            row=len(rows) + 1, column=1, sticky="nsew", padx=(16, 0), pady=4
        )
        self.warn_text.insert("1.0", "（无）")
        self.warn_text.configure(state="disabled")
        f.rowconfigure(len(rows) + 1, weight=1)
        return f

    def _tab_models(self) -> ttk.Frame:
        f = ttk.Frame(self.root, padding=10)

        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 8))
        self.filter_var = tk.StringVar()
        ttk.Label(bar, text="筛选", style="Hint.TLabel").pack(side="left")
        ttk.Entry(bar, textvariable=self.filter_var, width=26, font=self.f_mono).pack(
            side="left", padx=6
        )
        ttk.Button(bar, text="复制全部模型名", command=self._on_copy_models).pack(
            side="left", padx=(8, 0)
        )
        self.model_count_lbl = ttk.Label(bar, text="", style="Hint.TLabel")
        self.model_count_lbl.pack(side="right")

        cols = ("id", "cats", "owner", "ctx")
        self.model_tree = ttk.Treeview(f, columns=cols, show="headings")
        heads = {
            "id": "模型 ID",
            "cats": "能力分类",
            "owner": "归属",
            "ctx": "上下文长度",
        }
        widths = {"id": 420, "cats": 200, "owner": 130, "ctx": 100}
        for c in cols:
            self.model_tree.heading(c, text=heads[c])
            self.model_tree.column(c, width=widths[c], anchor="w")
        vsb = ttk.Scrollbar(f, orient="vertical", command=self.model_tree.yview)
        self.model_tree.configure(yscrollcommand=vsb.set)
        self.model_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self._all_models: List[models_mod.ModelInfo] = []
        self.filter_var.trace_add("write", lambda *_: self._render_models())
        return f

    def _tab_protocols(self) -> ttk.Frame:
        f = ttk.Frame(self.root, padding=10)
        self.proto_tree = ttk.Treeview(
            f,
            columns=("name", "supported", "status", "latency", "note"),
            show="headings",
        )
        heads = {
            "name": "协议",
            "supported": "支持",
            "status": "HTTP",
            "latency": "耗时(ms)",
            "note": "依据",
        }
        widths = {
            "name": 190,
            "supported": 80,
            "status": 70,
            "latency": 90,
            "note": 440,
        }
        for c in heads:
            self.proto_tree.heading(c, text=heads[c])
            self.proto_tree.column(c, width=widths[c], anchor="w")
        vsb = ttk.Scrollbar(f, orient="vertical", command=self.proto_tree.yview)
        self.proto_tree.configure(yscrollcommand=vsb.set)
        self.proto_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        return f

    def _tab_evidence(self) -> ttk.Frame:
        f = ttk.Frame(self.root, padding=10)
        self.step_tree = ttk.Treeview(
            f, columns=("idx", "name", "status", "ms", "detail"), show="headings"
        )
        heads = {
            "idx": "#",
            "name": "步骤",
            "status": "结果",
            "ms": "耗时",
            "detail": "详情",
        }
        widths = {"idx": 40, "name": 160, "status": 70, "ms": 70, "detail": 560}
        for c in heads:
            self.step_tree.heading(c, text=heads[c])
            self.step_tree.column(c, width=widths[c], anchor="w")
        vsb = ttk.Scrollbar(f, orient="vertical", command=self.step_tree.yview)
        self.step_tree.configure(yscrollcommand=vsb.set)
        self.step_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        return f

    def _tab_raw(self) -> ttk.Frame:
        f = ttk.Frame(self.root, padding=10)
        self.raw_text = tk.Text(
            f,
            font=self.f_mono,
            wrap="none",
            relief="flat",
            background="#1e1e1e",
            foreground="#d4d4d4",
            padx=10,
            pady=8,
        )
        sy = ttk.Scrollbar(f, orient="vertical", command=self.raw_text.yview)
        sx = ttk.Scrollbar(f, orient="horizontal", command=self.raw_text.xview)
        self.raw_text.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.raw_text.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        f.rowconfigure(0, weight=1)
        f.columnconfigure(0, weight=1)
        self.raw_text.insert("1.0", "（检测完成后在此显示完整 JSON）")
        return f

    # ------------------------------------------------------------ 状态栏
    def _build_statusbar(self) -> None:
        self.status = tk.StringVar(value="就绪")
        ttk.Label(
            self.root, textvariable=self.status, style="Status.TLabel", anchor="w"
        ).pack(fill="x", side="bottom")

    # -------------------------------------------------------------- 动作
    def _paste_into(self, var: tk.StringVar) -> None:
        """从剪贴板填入输入框。

        旧实现只 ``clipboard_get()`` 并把所有 ``TclError`` 都报成「剪贴板为空」，
        在 Linux/Wayland 上会把「内容已丢失」误报成「本来就没有」，用户完全
        不知道发生了什么。这里改用多级回退 + 可操作的失败说明。
        """
        result = clipboard.read_clipboard(self.root)
        if result.ok:
            text = result.text.strip()
            if not text:
                messagebox.showinfo(
                    "剪贴板为空", "剪贴板里没有可用文本（来源：%s）。" % result.source
                )
                return
            var.set(text)
            self.status.set("已从 %s 粘贴 %d 个字符" % (result.source, len(text)))
        else:
            messagebox.showwarning("读取剪贴板失败", clipboard.explain(result))

    def _on_run(self) -> None:
        if self._running:
            return
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("输入错误", "请填写 API 地址")
            return
        try:
            timeout = float(self.timeout_var.get())
            if timeout <= 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning("输入错误", "超时必须是正数")
            return

        proxy = self.proxy_var.get().strip() or None
        key = self.key_var.get().strip()

        self._running = True
        self.run_btn.configure(state="disabled")
        self.status.set(
            "检测中… %s  (Key: %s)" % (url, detect.httpclient.mask_key(key))
        )
        self._clear_results()

        args = dict(
            base_url=url,
            api_key=key,
            timeout=timeout,
            insecure=self.insecure_var.get(),
            proxy=proxy,
            deep=self.deep_var.get(),
        )
        threading.Thread(target=self._worker, args=(args,), daemon=True).start()

    def _worker(self, args: Dict[str, Any]) -> None:
        try:
            report = detect.probe(**args)
            self._result_queue.put(("ok", report))
        except Exception as exc:  # 后台线程崩了也要让 GUI 知道
            self._result_queue.put(("err", exc))

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._result_queue.get_nowait()
                if kind == "ok":
                    self._show_report(payload)
                else:
                    self._running = False
                    self.run_btn.configure(state="normal")
                    self.status.set("检测失败")
                    messagebox.showerror("检测失败", "内部错误：%s" % payload)
        except queue.Empty:
            pass
        self.root.after(120, self._poll_queue)

    # ------------------------------------------------------------ 渲染
    def _show_report(self, rep: detect.Report) -> None:
        self._running = False
        self.run_btn.configure(state="normal")
        self._last_report = rep

        self.ov_labels["provider"].configure(
            text="%s   [%s]"
            % (rep.provider_display, detect.LEVEL_TEXT.get(rep.level, rep.level))
        )
        self.ov_labels["confidence"].configure(text="%d / 100" % rep.confidence)
        self.ov_labels["key"].configure(
            text="%s\n%s"
            % (detect.KEY_STATUS_TEXT.get(rep.key_status, rep.key_status), rep.key_note)
        )
        self.ov_labels["base"].configure(text=rep.resolved_base or "—")
        self.ov_labels["input"].configure(
            text=rep.normalized_url or rep.input_url or "—"
        )
        self.ov_labels["count"].configure(text=str(rep.model_count))
        fam = rep.gateway_family or "未识别"
        for key, label, _ in prov.GATEWAY_FAMILIES:
            if label == fam:
                fam = label
                break
        self.ov_labels["family"].configure(text=fam)

        self._set_warnings(rep.warnings)

        self._all_models = rep.models
        self._render_models()

        self.proto_tree.delete(*self.proto_tree.get_children())
        for p in rep.protocols:
            if p.supported is True:
                sup = "支持 ✓" + ("（实测）" if p.verified else "（推断）")
            elif p.supported is False:
                sup = "不支持"
            else:
                sup = "未知"
            self.proto_tree.insert(
                "",
                "end",
                values=(
                    prov.PROTOCOL_LABELS.get(p.name, p.name),
                    sup,
                    p.status or "—",
                    p.latency_ms or "—",
                    p.note,
                ),
            )

        self.step_tree.delete(*self.step_tree.get_children())
        for i, s in enumerate(rep.steps, 1):
            self.step_tree.insert(
                "",
                "end",
                values=(i, s.name, _status_text(s.status), s.ms or "—", s.detail),
            )

        self.raw_text.delete("1.0", "end")
        self.raw_text.insert(
            "1.0", json.dumps(rep.to_dict(), ensure_ascii=False, indent=2)
        )

        self.status.set(
            "完成：%s ｜ 模型 %d 个 ｜ Key %s"
            % (
                rep.provider_display,
                rep.model_count,
                detect.KEY_STATUS_TEXT.get(rep.key_status, rep.key_status),
            )
        )

    def _set_warnings(self, warnings: List[str]) -> None:
        self.warn_text.configure(state="normal")
        self.warn_text.delete("1.0", "end")
        if warnings:
            self.warn_text.insert("1.0", "\n".join("• " + w for w in warnings))
        else:
            self.warn_text.insert("1.0", "（无）")
        self.warn_text.configure(state="disabled")

    def _render_models(self) -> None:
        self.model_tree.delete(*self.model_tree.get_children())
        needle = self.filter_var.get().strip().lower()
        shown = 0
        for m in self._all_models:
            row = (m.id, "/".join(m.categories), m.owned_by or "—", m.context or "—")
            if needle and needle not in (m.id + " " + " ".join(m.categories)).lower():
                continue
            self.model_tree.insert("", "end", values=row)
            shown += 1
        total = len(self._all_models)
        self.model_count_lbl.configure(
            text="显示 %d / 共 %d" % (shown, total) if needle else "共 %d 个" % total
        )

    # ------------------------------------------------------------ 导出
    def _on_copy(self) -> None:
        if not self._last_report:
            messagebox.showinfo("提示", "还没有检测结果")
            return
        rep = self._last_report
        lines = [
            "供应商：%s（置信度 %d/100，%s）"
            % (
                rep.provider_display,
                rep.confidence,
                detect.LEVEL_TEXT.get(rep.level, rep.level),
            ),
            "Key 状态：%s —— %s"
            % (detect.KEY_STATUS_TEXT.get(rep.key_status), rep.key_note),
            "生效地址：%s" % rep.resolved_base,
            "模型总数：%d" % rep.model_count,
            "",
        ]
        for cat, ids in sorted(rep.grouped.items()):
            lines.append("【%s】%d 个" % (cat, len(ids)))
            lines.append("、".join(ids))
            lines.append("")
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(lines))
        self.status.set("结果已复制到剪贴板")

    def _on_copy_models(self) -> None:
        if not self._all_models:
            messagebox.showinfo("提示", "没有可复制的模型")
            return
        needle = self.filter_var.get().strip().lower()
        ids = [m.id for m in self._all_models if not needle or needle in m.id.lower()]
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(ids))
        self.status.set("已复制 %d 个模型名" % len(ids))

    def _on_export(self) -> None:
        if not self._last_report:
            messagebox.showinfo("提示", "还没有检测结果")
            return
        from tkinter import filedialog

        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON 文件", "*.json")],
            initialfile="apikey-probe-result.json",
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(self._last_report.to_dict(), fh, ensure_ascii=False, indent=2)
        except (IOError, OSError) as exc:
            messagebox.showerror("导出失败", str(exc))
            return
        self.status.set("已导出到 %s" % path)

    def _on_clear(self) -> None:
        self._clear_results()
        self.status.set("就绪")

    def _clear_results(self) -> None:
        self._last_report = None
        self._all_models = []
        for lbl in getattr(self, "ov_labels", {}).values():
            lbl.configure(text="—")
        if hasattr(self, "model_tree"):
            self.model_tree.delete(*self.model_tree.get_children())
            self.proto_tree.delete(*self.proto_tree.get_children())
            self.step_tree.delete(*self.step_tree.get_children())
            self._set_warnings([])
            self.raw_text.delete("1.0", "end")
            self.model_count_lbl.configure(text="")

    def _on_close(self) -> None:
        if self._running:
            if not messagebox.askokcancel("退出", "检测仍在进行中，确定退出？"):
                return
        self.root.destroy()


def _status_text(status: str) -> str:
    return {
        "ok": "成功",
        "warn": "注意",
        "fail": "失败",
        "info": "信息",
        "skip": "跳过",
    }.get(status, status)


def enable_dpi_awareness() -> None:
    """Windows 高 DPI 下避免界面模糊。非 Windows 静默跳过。"""
    if platform.system() != "Windows":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main() -> None:
    enable_dpi_awareness()
    root = tk.Tk()
    App(root)
    root.mainloop()
