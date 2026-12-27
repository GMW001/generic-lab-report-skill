#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VS Code + Tk 单帧重叠演示：3 + 5 = 8 计算器。

由 VS Code 的默认 build task（Ctrl+Shift+B，见 .vscode/tasks.json）启动，
Tk 窗口独立弹出。按钮位置来自同目录 ``ui_layout.json``（按比例 ``place``），
适配器读取同一份布局，用当前窗口的客户区尺寸把按钮名换算成屏幕坐标，因此
不需要按 DPI 手调 button_map。

交互（真实点击）::

    3  →  +  →  5  →  =     显示 “3 + 5 = 8”
    退出（或关闭窗口）          进程以 0 退出，VS Code 终端显示退出代码

每次按键都向 stdout 打印一行，VS Code 集成终端在最终画面里能看到交互记录。
"""
from __future__ import annotations

import json
import re
import tkinter as tk
from pathlib import Path

BASE = Path(__file__).resolve().parent
LAYOUT = json.loads((BASE / "ui_layout.json").read_text(encoding="utf-8"))
TITLE = LAYOUT["title"]
DISPLAY = LAYOUT["display"]
GRID = LAYOUT["grid"]

_OP_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([+\-*/])\s*(\d+(?:\.\d+)?)\s*$")
_PRETTY_RE = re.compile(r"\s*([+\-*/])\s*")


def pretty(expression: str) -> str:
    """Turn ``3+5`` into ``3 + 5`` while leaving digits/point untouched."""
    if not expression:
        return ""
    return _PRETTY_RE.sub(lambda m: " %s " % m.group(1), expression).strip()


def evaluate(expression: str) -> tuple[bool, str]:
    """Evaluate one binary arithmetic expression (never uses eval)."""
    match = _OP_RE.match(expression)
    if not match:
        return False, ""
    left, op, right = match.group(1), match.group(2), match.group(3)
    a, b = float(left), float(right)
    if op == "+":
        value = a + b
    elif op == "-":
        value = a - b
    elif op == "*":
        value = a * b
    else:
        if b == 0:
            return False, ""
        value = a / b
    return True, "%g" % value


class Calculator:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.expression = ""
        root.title(TITLE)
        root.geometry(LAYOUT["geometry"])
        root.resizable(False, False)
        root.configure(bg="#eef2f7")
        self.display = tk.Label(root, text="就绪", font=("Microsoft YaHei", 21),
                                bg="#1e293b", fg="#ffffff")
        self.display.place(relx=DISPLAY["relx"], rely=DISPLAY["rely"],
                           relwidth=DISPLAY["relwidth"],
                           relheight=DISPLAY["relheight"])
        for label, row, col in LAYOUT["buttons"]:
            button = tk.Button(root, text=label, font=("Microsoft YaHei", 14),
                               command=lambda text=label: self.press(text))
            button.place(relx=GRID["left"] + col * GRID["col_step"],
                         rely=GRID["top"] + row * GRID["row_step"],
                         relwidth=GRID["width"], relheight=GRID["height"])
        root.bind("<Key>", self._on_key)

    def _show(self, text: str) -> None:
        self.display.config(text=text)

    def press(self, key: str) -> None:
        if key == "退出":
            print("[tk_calculator] 退出：关闭窗口", flush=True)
            self.root.destroy()
            return
        if key == "C":
            self.expression = ""
            self._show("就绪")
            print("[tk_calculator] C -> 就绪", flush=True)
            return
        if key == "=":
            ok, result = evaluate(self.expression)
            if ok:
                shown = "%s = %s" % (pretty(self.expression), result)
                self.expression = result
                self._show(shown)
                print("[tk_calculator] = -> %s" % shown, flush=True)
            else:
                self.expression = ""
                self._show("错误：请输入 数字 运算符 数字")
                print("[tk_calculator] = -> 表达式无效", flush=True)
            return
        if key in "+-*/" and (not self.expression
                              or self.expression[-1] in "+-*/"):
            return
        if key == "." and (not self.expression or self.expression.endswith(".")):
            return
        self.expression += key
        shown = pretty(self.expression)
        self._show(shown)
        print("[tk_calculator] %s -> %s" % (key, shown), flush=True)

    def _on_key(self, event) -> None:
        if event.char and (event.char.isdigit() or event.char in "+-*/."):
            self.press(event.char)
        elif event.keysym in ("Return", "KP_Enter"):
            self.press("=")
        elif event.keysym == "Escape":
            self.press("退出")
        elif event.keysym == "BackSpace":
            self.press("C")


def main() -> int:
    print("[tk_calculator] 已启动：点击 3 → + → 5 → = 得到 8；"
          "点击“退出”或关闭窗口结束。", flush=True)
    root = tk.Tk()
    Calculator(root)
    try:
        root.mainloop()
    finally:
        print("[tk_calculator] 窗口关闭，进程退出代码 0", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
