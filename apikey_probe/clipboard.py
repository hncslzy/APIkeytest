# -*- coding: utf-8 -*-
"""跨平台剪贴板读取，带多级回退。

## 为什么要单独抽一个模块

Tk 的 ``clipboard_get()`` 在 Linux 上极易失败，而且**失败原因不止一种**：

1. 剪贴板确实是空的；
2. **内容已经丢失** —— X11 的 CLIPBOARD 由「持有内容的那个进程」提供，
   该进程一退出内容就没了（除非系统里跑着 clipboard manager）；
   Wayland 下没有 clipboard manager 时更是必然如此。
3. Tk 拿不到 X server 的 selection（SSH/X11 转发、受限沙箱等）。

只捕获 ``tk.TclError`` 然后统一提示「剪贴板为空」是错的 —— 情况 2 里用户
明明刚复制过东西，却被告知剪贴板是空的，只能干瞪眼。

本模块按顺序尝试多个来源，并把**每个来源的失败原因**记录下来，供界面
给出可操作的提示，而不是一句「失败了」。

## 回退顺序

* ``tk-clipboard``  Tk 的 ``CLIPBOARD/STRING``（最常见，Windows/macOS 走这条）
* ``tk-primary``    Tk 的 ``PRIMARY``（X11 中键选择区，与 CLIPBOARD 相互独立）
* 外部命令         ``wl-paste`` / ``xclip`` / ``xsel`` / ``Get-Clipboard`` / ``pbpaste``

外部命令是很多桌面环境真正存放剪贴板的地方，Tk 反而读不到，所以作为兜底。

注意：Tk ``Entry`` 控件本身绑定了 ``<Button-2>``（X11 中键）直接粘贴 PRIMARY，
所以即使按钮失败，用户仍可中键粘贴。
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from typing import Callable, List, Optional, Tuple

__all__ = ["ClipboardResult", "read_clipboard", "read_clipboard_text"]


class ClipboardResult(object):
    """一次剪贴板读取的结果。"""

    __slots__ = ("ok", "text", "source", "attempts")

    def __init__(
        self,
        ok: bool,
        text: str = "",
        source: str = "",
        attempts: Optional[List[Tuple[str, str]]] = None,
    ) -> None:
        self.ok = ok
        self.text = text
        self.source = source
        #: [(来源名, 失败原因), ...] 按尝试顺序记录，用于生成提示
        self.attempts = attempts or []

    @property
    def reason(self) -> str:
        """所有来源的失败原因拼成的简短说明（按来源去重）。"""
        if self.ok:
            return ""
        seen: dict = {}
        for name, err in self.attempts:
            seen.setdefault(name, err)
        return "；".join("%s: %s" % (name, err) for name, err in seen.items())

    def __repr__(self) -> str:  # pragma: no cover
        if self.ok:
            return "<ClipboardResult ok via %s, %d chars>" % (
                self.source,
                len(self.text),
            )
        return "<ClipboardResult failed, %d attempts>" % len(self.attempts)


# --------------------------------------------------------------------------
# 外部命令候选：按平台排序，但全部尝试（桌面环境常与系统不符）
# --------------------------------------------------------------------------
def _external_commands() -> List[Tuple[str, List[str]]]:
    sysname = platform.system()
    cmds: List[Tuple[str, List[str]]] = []

    if sysname == "Windows":
        cmds += [
            (
                "powershell",
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "Get-Clipboard",
                ],
            ),
        ]
        return cmds

    if sysname == "Darwin":
        cmds.append(("pbpaste", ["pbpaste"]))
        return cmds

    # Linux / BSD：Wayland 在前（Wayland 会话里 X11 selection 常为空壳）
    cmds += [
        ("wl-paste", ["wl-paste", "--no-newline"]),
        ("wl-paste", ["wl-paste", "-p"]),
        ("xclip", ["xclip", "-selection", "clipboard", "-o", "-t", "UTF8_STRING"]),
        ("xclip", ["xclip", "-selection", "primary", "-o", "-t", "UTF8_STRING"]),
        ("xsel", ["xsel", "--clipboard", "--output"]),
        ("xsel", ["xsel", "--primary", "--output"]),
    ]
    return cmds


def _run(
    cmd: List[str], timeout: float = 3.0, runner: Optional[Callable] = None
) -> Tuple[bool, str]:
    """执行外部命令，返回 (是否拿到非空内容, 内容或错误信息)。"""
    # 只有在用默认执行器时才检查可执行文件是否存在；调用方显式注入了
    # runner，说明它自己知道能不能跑，此时再拦一道纯属多此一举。
    if runner is None and shutil.which(cmd[0]) is None:
        return False, "未安装 %s" % cmd[0]
    run = runner or _default_runner
    try:
        proc = run(cmd, timeout)
    except Exception as exc:
        return False, str(exc)[:80]
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()
        return False, err[:80] or "退出码 %d" % proc.returncode
    out = (proc.stdout or b"").decode("utf-8", "replace")
    if not out.strip():
        return False, "返回空内容"
    return True, out


def _default_runner(cmd: List[str], timeout: float):
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


# --------------------------------------------------------------------------
# Tk 读取
# --------------------------------------------------------------------------
def _try_tk(widget, sel_type: str) -> Tuple[bool, str]:
    if widget is None:
        return False, "无 Tk 上下文"
    try:
        value = widget.clipboard_get(type=sel_type)
    except Exception as exc:
        return False, str(exc).split("\n")[0][:90]
    if not value or not value.strip():
        return False, "内容为空"
    return True, value


def read_clipboard(
    widget=None,
    use_external: bool = True,
    timeout: float = 3.0,
    runner: Optional[Callable] = None,
) -> ClipboardResult:
    """读取剪贴板，逐级回退。

    :param widget: Tk 根控件（用于 ``clipboard_get``）
    :param use_external: 是否尝试外部命令（wl-paste / xclip / …）
    :param timeout: 单个外部命令的超时秒数
    :param runner: 外部命令执行器，测试时可注入
    """
    attempts: List[Tuple[str, str]] = []

    for name, sel in (("tk-clipboard", "STRING"), ("tk-primary", "PRIMARY")):
        ok, payload = _try_tk(widget, sel)
        if ok:
            return ClipboardResult(True, payload, name, attempts)
        attempts.append((name, payload))

    if use_external:
        for name, cmd in _external_commands():
            ok, payload = _run(cmd, timeout, runner)
            if ok:
                return ClipboardResult(True, payload, name, attempts)
            attempts.append((name, payload))

    return ClipboardResult(False, "", "", attempts)


def read_clipboard_text(widget=None, **kwargs) -> str:
    """便捷版：只要文本，失败返回空串。"""
    return read_clipboard(widget, **kwargs).text


# --------------------------------------------------------------------------
# 面向用户的提示
# --------------------------------------------------------------------------
#: 各失败来源对应的排查建议
_HINTS = [
    (
        "tk-primary",
        "内容可能在 X11 的 PRIMARY 选择区里 —— 试试在输入框中按**鼠标中键**粘贴。",
    ),
    (
        "xclip",
        "安装 xclip / xsel 可显著提升 Linux 下的读取成功率：`sudo apt install xclip`。",
    ),
    (
        "wl-paste",
        "Wayland 环境建议安装 wl-clipboard，并确保有剪贴板管理器"
        "（如 GNOME 的扩展、clipman、CopyQ）。",
    ),
    ("powershell", "可尝试手动执行 `Get-Clipboard` 确认系统剪贴板本身是否有内容。"),
    ("pbpaste", "可尝试手动执行 `pbpaste` 确认系统剪贴板本身是否有内容。"),
]


def explain(result: ClipboardResult) -> str:
    """把失败结果转成一段可操作的说明（而不是一句「剪贴板为空」）。"""
    if result.ok:
        return ""

    # 同一来源可能试了多条命令（如 xclip 的 clipboard 与 primary），
    # 展示时按来源名去重，避免刷屏。
    seen: dict = {}
    for name, err in result.attempts:
        seen.setdefault(name, err)
    names = set(seen)

    lines = [
        "读取剪贴板失败。已尝试 %d 个来源：" % len(seen),
    ]
    for name, err in seen.items():
        lines.append("  • %s —— %s" % (name, err))

    lines.append("")
    lines.append(
        "最常见的原因：Linux/Wayland 下剪贴板由「复制内容的那个程序」临时提供，"
        "该程序退出后内容就没了（系统没有剪贴板管理器时必然如此）。"
        "这种情况下剪贴板并非「从未复制过」，而是内容已丢失。"
    )

    tips = [hint for name, hint in _HINTS if name in names]
    if tips:
        lines.append("")
        lines.append("可以试试：")
        for t in tips:
            lines.append("  • " + t)
    lines.append(
        "  • 直接在输入框里手动输入；若刚用 Ctrl+C 复制过，请确认来源程序仍在运行。"
    )

    return "\n".join(lines)
