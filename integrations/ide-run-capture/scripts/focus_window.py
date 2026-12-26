#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Restore + focus a window using the validated AttachThreadInput sequence.

This is the standalone entry for the failure mode where CUA sees a window
minimized/invisible and repeated clicks do nothing:
  IsIconic → SW_RESTORE → AttachThreadInput(current, foreground/target)
  → BringWindowToTop → SetForegroundWindow.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import win_ui  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="恢复并聚焦窗口（AttachThreadInput 方案）")
    ap.add_argument("--hwnd", type=int)
    ap.add_argument("--title", help="标题包含片段")
    ap.add_argument("--first", action="store_true", help="多匹配时取面积最大的窗口")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    try:
        if args.list:
            print(json.dumps(win_ui.list_windows(), ensure_ascii=False, indent=2))
            return 0
        win = None
        if args.hwnd is not None:
            win = win_ui.get_window(args.hwnd)
            if not win:
                raise LookupError("窗口不存在：hwnd=%s" % args.hwnd)
        elif args.title:
            matches = win_ui.find_windows(args.title)
            if not matches:
                raise LookupError("没有标题包含 %r 的可见窗口" % args.title)
            if len(matches) > 1 and not args.first:
                raise ValueError(
                    "标题包含 %r 的窗口有多个；请用 --hwnd 或 --first：%s" %
                    (args.title, "；".join("%s=%s" % (m["hwnd"], m["title"])
                                            for m in matches)))
            win = max(matches, key=lambda w: max(1, w["width"]) * max(1, w["height"]))
        else:
            raise ValueError("需要 --hwnd 或 --title")
        was_iconic = bool(win_ui._user32().IsIconic(int(win["hwnd"])))
        ok = win_ui.focus_window(win["hwnd"])
        fg = win_ui.get_foreground_window()
        result = {
            "ok": ok, "hwnd": win["hwnd"], "title": win.get("title"),
            "was_iconic": was_iconic, "foreground": fg,
            "rect": win.get("rect"),
        }
        if not ok:
            result["next_actions"] = [{
                "action": "focus_failed",
                "hint": "窗口可能被锁屏/权限不同/被模态框占用；确认桌面解锁后重试，"
                        "或用 CUA 查看窗口状态再决定。不要盲目连续点击。",
            }]
        text = json.dumps(result, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if ok else 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False,
                         indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
