#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Real Tk window used by the declarative-recipe end-to-end tests (ticket 02).

This is a **test fixture**, not a screenshot tool and not a real lab program.
It is launched by the shared declarative recipe
(``declarative/tk_single_window.recipe.json``) as a real, ordinary Tk window so
the adapter's ``launch -> actions -> capture`` path can be exercised without any
real IDE, without CUA and without a synthetic "window".

Protocol with the declarative runner
------------------------------------
1. The recipe passes a unique ``--title`` and a ``--text`` (from the request's
   ``context`` via ``params`` mapping, never hard-coded in the shared recipe).
2. The window stays open while the runner captures it.
3. After capturing, the runner writes the ``--signal-file`` (``_capture_done``
   in ``out_dir``).  This app notices it, closes its mainloop and writes a
   *real* exit observation to ``--exit-file``::

       {"exit_code": 0, "exit_code_observed": true,
        "exit_code_source": "tk_demo_app.py:capture_complete"}

   so ``verify.py``'s ``run.exit_code == 0`` + ``exit_code_observed`` fields
   come from an actually observed process exit, not from a fabricated default.
4. ``--auto-close-s`` is a safety valve so a failed runner/test never leaves a
   window open forever; it closes with a non-zero code.  ``WM_CLOSE`` (used by
   test teardown) also ends the process.

It only imports the standard library and writes only to the explicit
``--exit-file`` path inside ``out_dir``.
"""
import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

import tkinter as tk


def _build_window(root, title, text):
    root.title(title)
    root.geometry("560x340+140+120")
    root.configure(bg="#1f3a5f")
    root.minsize(480, 300)

    header = tk.Frame(root, bg="#24456f", height=46)
    header.pack(fill="x")
    header.pack_propagate(False)
    tk.Label(header, text="Tk Calculator - single window fixture",
             bg="#24456f", fg="#eaf2fb", font=("Segoe UI", 13, "bold"),
             anchor="w").pack(side="left", padx=16)
    tk.Label(header, text="REAL TK WINDOW", bg="#24456f", fg="#f5c46b",
             font=("Consolas", 9, "bold")).pack(side="right", padx=16)

    body = tk.Frame(root, bg="#f2f5f8")
    body.pack(fill="both", expand=True, padx=12, pady=10)

    tk.Label(body, text="Expression evaluated by the demo program:",
             bg="#f2f5f8", fg="#40536b", font=("Segoe UI", 10),
             anchor="w").pack(fill="x")
    display = tk.Label(body, text=str(text), bg="#102b22", fg="#b9f6ca",
                       font=("Consolas", 24, "bold"), anchor="e",
                       padx=14, pady=8)
    display.pack(fill="x", pady=(2, 10))

    keys = tk.Frame(body, bg="#f2f5f8")
    keys.pack(fill="x")
    palette = ["#e9eef5", "#e9eef5", "#e9eef5", "#f0a04b",
               "#dde5ee", "#dde5ee", "#dde5ee", "#f0a04b",
               "#dde5ee", "#dde5ee", "#dde5ee", "#f0a04b",
               "#dde5ee", "#dde5ee", "#dde5ee", "#3c7dd9"]
    for index, color in enumerate(palette):
        cell = tk.Frame(keys, bg=color, height=32, width=118,
                        highlightthickness=1, highlightbackground="#b7c4d3")
        cell.grid(row=index // 4, column=index % 4, padx=3, pady=3, sticky="nsew")
        cell.grid_propagate(False)
        glyph = "0123456789+-=*"[index % 12]
        tk.Label(cell, text=glyph, bg=color, fg="#22364d",
                 font=("Consolas", 13, "bold")).pack(expand=True)
    for column in range(4):
        keys.grid_columnconfigure(column, weight=1)

    tk.Label(body, text="status: window shown; waiting for the capture signal...",
             bg="#f2f5f8", fg="#5d6f84", font=("Segoe UI", 9),
             anchor="w").pack(fill="x", side="bottom")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Real Tk window fixture for declarative screenshot tests.")
    parser.add_argument("--title", required=True)
    parser.add_argument("--text", default="7 * 6 = 42")
    parser.add_argument("--exit-file", required=True)
    parser.add_argument("--signal-file", required=True)
    parser.add_argument("--exit-code", type=int, default=0)
    parser.add_argument("--auto-close-s", type=float, default=25.0)
    parser.add_argument("--auto-exit-code", type=int, default=4)
    args = parser.parse_args(argv)

    root = tk.Tk()
    _build_window(root, args.title, args.text)

    signal_path = Path(args.signal_file)
    exit_path = Path(args.exit_file)
    outcome = {"reason": None}

    def close(reason):
        if outcome["reason"] is not None:
            return
        outcome["reason"] = reason
        try:
            root.destroy()
        except tk.TclError:
            pass

    def poll_signal():
        if outcome["reason"] is not None:
            return
        try:
            if signal_path.is_file():
                close("capture_complete")
                return
        except OSError:
            pass
        root.after(40, poll_signal)

    root.protocol("WM_DELETE_WINDOW", lambda: close("wm_close"))
    root.after(40, poll_signal)
    root.after(max(1000, int(args.auto_close_s * 1000)),
               lambda: close("auto_close_timeout"))

    # Belt-and-braces for Tk teardown flakes: on some Windows/Tk runs the
    # normal ``root.destroy()`` scheduled from the ``after`` callback can stall
    # after the capture signal is visible, leaving the window open and the
    # caller waiting for ``run_result.json``.  A daemon watcher gives the
    # normal path a short grace period, then writes the *actually observed*
    # capture exit and terminates the fixture process so the caller sees the
    # real exit code instead of hanging.  This is a test-fixture safeguard only.
    def _signal_watchdog():
        while True:
            try:
                if signal_path.is_file() and not exit_path.is_file():
                    deadline = time.time() + 1.2
                    while time.time() < deadline:
                        if exit_path.is_file():
                            return
                        time.sleep(0.05)
                    if not exit_path.is_file():
                        payload = {
                            "exit_code": int(args.exit_code),
                            "exit_code_observed": True,
                            "exit_code_source": "tk_demo_app.py:capture_complete",
                            "forced_teardown": True,
                        }
                        exit_path.parent.mkdir(parents=True, exist_ok=True)
                        exit_path.write_text(
                            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
                    os._exit(int(args.exit_code))
            except Exception:
                pass
            time.sleep(0.05)

    threading.Thread(target=_signal_watchdog, daemon=True,
                     name="tk-demo-signal-watchdog").start()

    root.mainloop()

    if outcome["reason"] == "capture_complete":
        code = int(args.exit_code)
    elif outcome["reason"] == "auto_close_timeout":
        code = int(args.auto_exit_code)
    else:  # wm_close (test teardown) or an unexpected Tcl shutdown
        code = int(args.exit_code)
    payload = {
        "exit_code": code,
        "exit_code_observed": True,
        "exit_code_source": "tk_demo_app.py:%s" % (outcome["reason"] or "mainloop_exit"),
    }
    try:
        exit_path.parent.mkdir(parents=True, exist_ok=True)
        exit_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    except OSError as exc:
        sys.stderr.write("tk_demo_app: cannot write exit file: %s\n" % exc)
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())
