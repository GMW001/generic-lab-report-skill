#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prototype CLI: inspect a template and resolve default settings."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.template_parser import inspect_template  # noqa: E402
from core.settings_resolver import resolve_defaults  # noqa: E402
from core.fill_planner import resolve_fill_request  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="通用实验报告 Skill 原型核心")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="读取模板候选区域与结构指纹")
    p.add_argument("template")
    p.add_argument("--out")

    p = sub.add_parser("defaults", help="从 inspect 结果生成默认设置与汇总文字")
    p.add_argument("contract")
    p.add_argument("--out")

    p = sub.add_parser("plan", help="按已确认的部分编号解析本次填充范围")
    p.add_argument("contract")
    p.add_argument("--request", default="全部")
    p.add_argument("--out")

    args = ap.parse_args(argv)
    if args.command == "inspect":
        result = inspect_template(args.template)
    elif args.command == "defaults":
        contract = json.loads(Path(args.contract).read_text(encoding="utf-8"))
        result = resolve_defaults(contract)
    else:
        contract = json.loads(Path(args.contract).read_text(encoding="utf-8"))
        parts = contract.get("parts", [])
        result = {"part_ids": resolve_fill_request(args.request, parts)}
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("written=%s" % args.out)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
