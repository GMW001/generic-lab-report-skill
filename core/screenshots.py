# -*- coding: utf-8 -*-
"""Generic Windows screenshot helpers (ctypes, no third-party packages).

These are low-level providers: the Skill asks the user to open the target
window, then captures it by hwnd/title. It does not launch IDEs or fake output.
"""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path


def is_supported():
    return os.name == "nt"


def _require_windows():
    if os.name != "nt":
        raise OSError("窗口截图只支持 Windows")


def list_windows(title_contains=None, visible_only=True):
    """Enumerate top-level windows (no screenshot is taken)."""
    _require_windows()
    user32 = ctypes.windll.user32
    result = []
    enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam):
        if visible_only and not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if title_contains and title_contains not in title:
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        result.append({
            "hwnd": int(hwnd),
            "title": title,
            "rect": [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)],
            "width": int(rect.right - rect.left),
            "height": int(rect.bottom - rect.top),
        })
        return True

    user32.EnumWindows(enum_proc_type(_callback), 0)
    return result


def find_windows(title_contains):
    return list_windows(title_contains=title_contains)


def capture_window(hwnd, out_path):
    """PrintWindow-based capture; works when the window is not covered/minimized."""
    _require_windows()
    user32 = ctypes.windll.user32
    rect = wintypes.RECT()
    if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        raise OSError("GetWindowRect 失败：hwnd=%r" % hwnd)
    width, height = int(rect.right - rect.left), int(rect.bottom - rect.top)
    if width <= 0 or height <= 0:
        raise ValueError("窗口尺寸无效：%dx%d" % (width, height))
    from . import win_capture
    data = win_capture.grab_window(hwnd, width, height)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = win_capture.save_png(data, width, height, str(out_path))
    return {"path": str(out_path), "width": width, "height": height, "bytes": size}


def capture_window_by_title(title_contains, out_path, require_unique=True):
    matches = find_windows(title_contains)
    if not matches:
        raise LookupError("没有标题包含 %r 的可见窗口" % title_contains)
    if require_unique and len(matches) > 1:
        raise ValueError("标题包含 %r 的窗口有多个，请改用 --hwnd 选择：%s" % (
            title_contains,
            "；".join("%s=%s" % (w["hwnd"], w["title"]) for w in matches)))
    return capture_window(matches[0]["hwnd"], out_path)


def capture_screen(out_path):
    """Capture the entire primary screen. Use only when the user explicitly asks."""
    _require_windows()
    from . import win_capture
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = win_capture.capture_screen(str(out_path))
    return {"path": str(out_path), "bytes": size}


def capture_rect(x, y, width, height, out_path):
    """Capture a screen rectangle (x/y are screen pixels)."""
    _require_windows()
    from . import win_capture
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = win_capture.capture_rect(int(x), int(y), int(width), int(height), str(out_path))
    return {"path": str(out_path), "x": int(x), "y": int(y),
            "width": int(width), "height": int(height), "bytes": size}
