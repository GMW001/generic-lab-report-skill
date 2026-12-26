#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Close ONE explicitly identified window with WM_CLOSE (no process kill).

For Tk/Qt windows this behaves like the window close button; e.g. closing a
Canvas window lets the program continue to a Turtle stage.  The IDE window is
refused unless --allow-ide is passed.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import win_ui  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="按 hwnd / 唯一标题关闭一个窗口（WM_CLOSE）")
    ap.add_argument("--hwnd", type=int)
    ap.add_argument("--title", help="标题包含片段；必须唯一，或配合 --first")
    ap.add_argument("--first", action="store_true", help="标题多匹配时取面积最大的窗口")
    ap.add_argument("--allow-ide", action="store_true", help="允许关闭 IDE 主窗口")
    ap.add_argument("--allow-empty-title", action="store_true")
    ap.add_argument("--list", action="store_true", help="列出可见窗口后退出")
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--out", help="结果 JSON 输出路径")
    args = ap.parse_args(argv)

    try:
        if args.list:
            print(json.dumps(win_ui.list_windows(), ensure_ascii=False, indent=2))
            return 0
        if args.hwnd is None and not args.title:
            raise ValueError("必须提供 --hwnd 或 --title")
        win = None
        if args.hwnd is not None:
            win = win_ui.get_window(args.hwnd)
            if win is None:
                print(json.dumps({"ok": True, "closed": True, "already_gone": True,
                                  "hwnd": int(args.hwnd)}, ensure_ascii=False))
                return 0
        else:
            matches = win_ui.find_windows(args.title)
            if not matches:
                raise LookupError("没有标题包含 %r 的可见窗口" % args.title)
            if len(matches) > 1 and not args.first:
                raise ValueError(
                    "标题包含 %r 的窗口有 %d 个；请用 --hwnd 或 --first：%s" %
                    (args.title, len(matches),
                     "；".join("%s=%s" % (m["hwnd"], m["title"]) for m in matches)))
            win = max(matches, key=lambda w: max(1, w["width"]) * max(1, w["height"]))
        title = (win.get("title") or "").lower()
        ide_titles = ("pycharm", "visual studio code", "clion", "dev-c++", "devcpp")
        if any(t in title for t in ide_titles) and not args.allow_ide:
            raise PermissionError(
                "目标窗口标题疑似 IDE；默认拒绝关闭 IDE。确认要关闭时加 --allow-ide。")
        if not win.get("title") and not args.allow_empty_title and args.hwnd is None:
            raise ValueError("窗口标题为空；请用 --hwnd --allow-empty-title")
        result = win_ui.close_window(win["hwnd"], timeout=args.timeout)
        result.update({"ok": bool(result.get("closed")), "title": win.get("title"),
                       "pid": win.get("pid")})
        text = json.dumps(result, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if result.get("ok") else 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False,
                         indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
