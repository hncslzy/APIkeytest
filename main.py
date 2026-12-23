#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""APIKey 检测工具 —— 图形界面入口。

用法::

    python main.py              # 启动图形界面
    python main.py --cli URL KEY # 命令行模式（无图形环境时使用）
"""

from __future__ import annotations

import argparse
import json
import sys


def _cli(argv) -> int:
    parser = argparse.ArgumentParser(
        prog="apikey-probe", description="识别 API 供应商与可调用模型"
    )
    parser.add_argument("url", help="API 地址，可填 base 或完整端点")
    parser.add_argument("key", nargs="?", default="", help="API Key（本地服务可省略）")
    parser.add_argument(
        "--deep", action="store_true", help="发起实际计费请求以验证 Key 与协议"
    )
    parser.add_argument(
        "--timeout", type=float, default=12.0, help="单次请求超时（秒）"
    )
    parser.add_argument("--proxy", default=None, help="HTTP/SOCKS 代理")
    parser.add_argument("--insecure", action="store_true", help="忽略 TLS 证书错误")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    from apikey_probe import detect

    rep = detect.probe(
        args.url,
        args.key,
        timeout=args.timeout,
        insecure=args.insecure,
        proxy=args.proxy,
        deep=args.deep,
    )

    if args.json:
        print(json.dumps(rep.to_dict(), ensure_ascii=False, indent=2))
        return 0

    print(
        "供应商      : %s（置信度 %d/100，%s）"
        % (rep.provider_display, rep.confidence, detect.LEVEL_TEXT.get(rep.level, ""))
    )
    print(
        "Key 状态    : %s" % detect.KEY_STATUS_TEXT.get(rep.key_status, rep.key_status)
    )
    print("            : %s" % rep.key_note)
    print("生效地址    : %s" % (rep.resolved_base or "-"))
    print("模型总数    : %d" % rep.model_count)
    if rep.gateway_family:
        print("网关家族    : %s" % rep.gateway_family)

    print("\n协议支持：")
    for p in rep.protocols:
        mark = {True: "支持", False: "不支持", None: "未知"}[p.supported]
        extra = "（实测）" if p.verified else ""
        print("  [%s%s] %s — %s" % (mark, extra, p.name, p.note))

    print("\n模型列表：")
    for cat, ids in sorted(rep.grouped.items()):
        print("  【%s】%d 个" % (cat, len(ids)))
        for mid in ids:
            print("      %s" % mid)

    if rep.warnings:
        print("\n提示：")
        for w in rep.warnings:
            print("  * %s" % w)
    return 0


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] == "--cli":
        return _cli(argv[1:])

    if not argv:
        try:
            from apikey_probe import gui
        except ImportError as exc:
            print("无法加载图形界面（可能缺少 tkinter）：%s" % exc, file=sys.stderr)
            print("可改用命令行模式：python main.py --cli <URL> <KEY>", file=sys.stderr)
            return 1
        gui.main()
        return 0

    print(__doc__)
    return _cli(argv)


if __name__ == "__main__":
    sys.exit(main())
