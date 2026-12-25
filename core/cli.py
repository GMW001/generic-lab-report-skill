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
from core.contract_tools import make_parts  # noqa: E402
from core.renderer import render_document  # noqa: E402


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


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

    p = sub.add_parser("parts", help="从候选区域生成待用户确认的 parts 草稿")
    p.add_argument("contract")
    p.add_argument("--ids", nargs="*", help="选中的 region id；省略则取所有非空区域")
    p.add_argument("--out")

    p = sub.add_parser("render", help="把 JSON 内容写入选中的模板区域")
    p.add_argument("template")
    p.add_argument("contract", help="包含已确认 parts 的 contract JSON")
    p.add_argument("content", help="JSON：{part_id: 文本或行数组}")
    p.add_argument("--out", required=True)
    p.add_argument("--only", help="只写这些 part id，逗号分隔；默认全部 fillable")

    args = ap.parse_args(argv)
    if args.command == "inspect":
        result = inspect_template(args.template)
    elif args.command == "defaults":
        contract = _read_json(args.contract)
        result = resolve_defaults(contract)
    elif args.command == "plan":
        contract = _read_json(args.contract)
        parts = contract.get("parts", [])
        result = {"part_ids": resolve_fill_request(args.request, parts)}
    elif args.command == "parts":
        contract = _read_json(args.contract)
        result = dict(contract)
        result["parts"] = make_parts(contract, args.ids or None)
    else:
        contract = _read_json(args.contract)
        content = _read_json(args.content)
        selected = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
        result = render_document(args.template, args.out, contract,
                                 contract.get("parts", []), content, selected)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("written=%s" % args.out)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
