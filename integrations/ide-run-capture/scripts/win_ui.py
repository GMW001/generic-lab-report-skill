# -*- coding: utf-8 -*-
"""Small Win32 UI helper library for ide-run-capture.

Only Python's standard library is required.  It provides:
  * visible-window enumeration / focus / foreground inspection;
  * keybd_event hotkeys + Unicode clipboard paste;
  * PrintWindow capture with screen-fallback (DPI-aware physical pixels);
  * WM_CLOSE for a specific window.

It intentionally does NOT launch or guess an IDE process.  Callers must name
the project/file/target window explicitly.
"""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import time

from win_capture import enable_dpi_awareness

enable_dpi_awareness()

IS_WINDOWS = os.name == "nt"


def require_windows():
    if not IS_WINDOWS:
        raise OSError("ide-run-capture 当前只在 Windows 上验证/可用")


def _user32():
    require_windows()
    return ctypes.windll.user32


def list_windows(title_contains=None, visible_only=True, include_empty=False):
    """Return top-level windows with hwnd/title/class_name/pid/rect."""
    user32 = _user32()
    result = []
    enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam):
        if visible_only and not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
        if not title and not include_empty:
            return True
        if title_contains and title_contains not in title:
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        cls_buf = ctypes.create_unicode_buffer(256)
        try:
            user32.GetClassNameW(hwnd, cls_buf, 256)
        except Exception:
            pass
        result.append({
            "hwnd": int(hwnd),
            "title": title,
            "class_name": cls_buf.value,
            "pid": int(pid.value),
            "rect": [int(rect.left), int(rect.top),
                     int(rect.right), int(rect.bottom)],
            "width": int(rect.right - rect.left),
            "height": int(rect.bottom - rect.top),
        })
        return True

    user32.EnumWindows(enum_proc_type(_callback), 0)
    return result


def find_windows(title_contains, visible_only=True):
    return list_windows(title_contains=title_contains, visible_only=visible_only)


def get_foreground_window():
    if not IS_WINDOWS:
        return None
    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def get_window(hwnd):
    hwnd = int(hwnd)
    for w in list_windows(include_empty=True):
        if w["hwnd"] == hwnd:
            return w
    return None


def _thread_ids_for_window(hwnd):
    user32 = _user32()
    pid = wintypes.DWORD()
    tid = user32.GetWindowThreadProcessId(wintypes.HWND(int(hwnd)), ctypes.byref(pid))
    return int(tid or 0), int(pid.value)


def focus_window(hwnd, allow_alt_trick=True):
    """Focus a window even when it was minimized or belongs to another thread.

    On Windows, a plain SetForegroundWindow from an agent process fails because
    only the foreground process may change foreground focus.  The validated
    workaround is:
        IsIconic → SW_RESTORE (only when minimized)
        AttachThreadInput(current, foreground) + AttachThreadInput(current, target)
        BringWindowToTop → SetForegroundWindow
    SW_RESTORE is never called for a merely unfocused maximized window.
    """
    user32 = _user32()
    hwnd = int(hwnd)
    was_iconic = bool(user32.IsIconic(hwnd))
    if was_iconic:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE, only when minimized
        time.sleep(0.2)
    if get_foreground_window() == hwnd:
        return True
    current_tid = int(ctypes.windll.kernel32.GetCurrentThreadId())
    attached = []
    try:
        foreground = user32.GetForegroundWindow()
        for candidate in (foreground, hwnd):
            if not candidate:
                continue
            tid, _pid = _thread_ids_for_window(candidate)
            if tid and tid != current_tid and tid not in attached:
                try:
                    if user32.AttachThreadInput(current_tid, tid, True):
                        attached.append(tid)
                except Exception:
                    pass
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.25)
        if get_foreground_window() != hwnd and allow_alt_trick:
            # ALT tap lifts the foreground lock in some desktop sessions.
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            time.sleep(0.08)
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.25)
    finally:
        for tid in attached:
            try:
                user32.AttachThreadInput(current_tid, tid, False)
            except Exception:
                pass
    return get_foreground_window() == hwnd


_VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12,
    "win": 0x5B, "enter": 0x0D, "return": 0x0D, "esc": 0x1B,
    "escape": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24,
    "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "up": 0x26,
    "down": 0x28, "left": 0x25, "right": 0x27,
}
_VK.update({"f%d" % i: 0x6F + i for i in range(1, 13)})


def parse_hotkey(value):
    """Turn 'shift+f10' or ['shift','f10'] into virtual-key codes."""
    if isinstance(value, str):
        parts = [p.strip() for p in re.split(r"\+", value) if p.strip()]
    elif isinstance(value, (list, tuple)):
        parts = [str(p).strip() for p in value if str(p).strip()]
    else:
        raise ValueError("hotkey 需要字符串或列表：%r" % (value,))
    if not parts:
        raise ValueError("hotkey 不能为空")
    codes = []
    for part in parts:
        low = part.lower()
        if low in _VK:
            codes.append(_VK[low])
        elif len(part) == 1:
            codes.append(ord(part.upper()))
        else:
            raise ValueError("未知按键：%r" % part)
    return codes


def send_hotkey(keys, hold=0.02):
    """Send a real OS key chord to the current foreground window."""
    user32 = _user32()
    codes = parse_hotkey(keys)
    for vk in codes:
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(hold)
    for vk in reversed(codes):
        user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
        time.sleep(hold)


def click_screen(x, y, button="left", hold=0.06):
    """Send one real mouse click at physical screen coordinates."""
    user32 = _user32()
    down_up = {
        "left": (0x0002, 0x0004),
        "right": (0x0008, 0x0010),
        "middle": (0x0020, 0x0040),
    }
    if button not in down_up:
        raise ValueError("mouse button 不支持：%r" % button)
    down, up = down_up[button]
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    user32.mouse_event(down, 0, 0, 0, 0)
    time.sleep(hold)
    user32.mouse_event(up, 0, 0, 0, 0)
    time.sleep(0.08)


def set_clipboard_text(text):
    """Put Unicode text on the Windows clipboard (ctypes only)."""
    user32 = _user32()
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    payload = (str(text).replace("\x00", "") + "\x00").encode("utf-16-le")
    opened = False
    for _ in range(20):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
        raise RuntimeError("无法打开 Windows 剪贴板")
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
        if not handle:
            raise MemoryError("GlobalAlloc 失败")
        locked = kernel32.GlobalLock(handle)
        if not locked:
            kernel32.GlobalFree(handle)
            raise MemoryError("GlobalLock 失败")
        ctypes.memmove(locked, payload, len(payload))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            raise RuntimeError("SetClipboardData 失败")
    finally:
        user32.CloseClipboard()


def paste_text(text, hotkey=("ctrl", "v"), settle=0.25):
    """Paste Unicode text into the current foreground control via clipboard."""
    set_clipboard_text(text)
    send_hotkey(hotkey)
    time.sleep(settle)


def wait_for_condition(fn, timeout=10.0, interval=0.2):
    deadline = time.time() + float(timeout)
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(interval)
    return None


def wait_for_window(title_contains, timeout=20.0):
    return wait_for_condition(lambda: find_windows(title_contains), timeout=timeout)


def wait_foreground_change(previous_hwnd, timeout=3.0):
    """Wait until foreground leaves the IDE (e.g. a Go-to-File popup opens)."""
    def _check():
        fg = get_foreground_window()
        if fg and fg != int(previous_hwnd):
            return fg
        return None
    return wait_for_condition(_check, timeout=timeout)


def _window_rect(hwnd):
    user32 = _user32()
    rect = wintypes.RECT()
    if not user32.GetWindowRect(wintypes.HWND(int(hwnd)), ctypes.byref(rect)):
        raise OSError("GetWindowRect 失败：hwnd=%r" % hwnd)
    return [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)]


def _looks_blank_bgra(data, width, height):
    """Heuristic: PrintWindow can return all-black for console/DirectX windows."""
    total = dark = 0
    lo, hi = 255, 0
    distinct = set()
    step = max(1, min(width, height) // 48)
    for y in range(0, height, step):
        for x in range(0, width, step):
            i = (y * width + x) * 4
            b, g, r = data[i], data[i + 1], data[i + 2]
            total += 1
            v = (r, g, b)
            distinct.add(v)
            mn, mx = min(v), max(v)
            lo, hi = min(lo, mn), max(hi, mx)
            if r < 8 and g < 8 and b < 8:
                dark += 1
    if total == 0:
        return True
    if len(distinct) <= 2 and hi - lo < 8:
        return True
    return dark / total > 0.999


def _content_bbox_bgra(data, width, height, threshold=10):
    """Use Pillow's native pixel operations when available; keep exact sampling."""
    if width <= 0 or height <= 0 or len(data) < width * height * 4:
        return None
    if not 0 <= threshold < 255:
        return _content_bbox_python(data, width, height, threshold)
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return _content_bbox_python(data, width, height, threshold)

    step = 2 if width * height > 1_000_000 else 1
    if step == 1:
        r, g, b = Image.frombytes("RGB", (width, height), data, "raw", "BGRX").split()
    else:
        stride = width * 4
        size = ((width + 1) // 2, (height + 1) // 2)
        channels = []
        for offset in range(3):
            sampled = b"".join(data[y * stride + offset:(y + 1) * stride:8]
                               for y in range(0, height, 2))
            channels.append(Image.frombytes("L", size, sampled))
        b, g, r = channels
    maximum = ImageChops.lighter(ImageChops.lighter(r, g), b)
    box = maximum.point([255 if v > threshold else 0 for v in range(256)]).getbbox()
    if box is None:
        return None
    x0, y0, x1, y1 = box
    return [x0 * step, y0 * step, (x1 - x0 - 1) * step + 1, (y1 - y0 - 1) * step + 1]


def _content_bbox_python(data, width, height, threshold=10):
    """Bounding box of non-black painted pixels (detect clipped PaintWindow)."""
    if width <= 0 or height <= 0 or len(data) < width * height * 4:
        return None
    step = 2 if width * height > 1_000_000 else 1
    min_x, min_y, max_x, max_y = width, height, -1, -1
    for y in range(0, height, step):
        base = y * width * 4
        for x in range(0, width, step):
            i = base + x * 4
            if max(data[i], data[i + 1], data[i + 2]) > threshold:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < 0:
        return None
    return [min_x, min_y, max_x - min_x + 1, max_y - min_y + 1]


def get_dpi_for_window(hwnd):
    try:
        fn = ctypes.windll.user32.GetDpiForWindow
        fn.argtypes = [wintypes.HWND]
        fn.restype = wintypes.UINT
        return int(fn(wintypes.HWND(int(hwnd))))
    except Exception:
        return None


def _bbox_coverage(bbox, width, height):
    if not bbox or not width or not height:
        return 0.0
    return min(1.0, (bbox[2] / float(width)) * (bbox[3] / float(height)))


def capture_window(hwnd, out_path, allow_screen_fallback=True):
    """Capture a window as raw PNG, guarding against DPI-virtualised clipping.

    PrintWindow lets a DPI-unaware Tk window draw its 256x336 logical content
    into the top-left of a 512x672 physical bitmap; the rest is black.  A
    partly-black image is NOT "blank" by the old heuristic, so we inspect the
    non-black content bbox and fall back to a physical screen grab when the
    print result clearly does not fill the physical window rect.
    """
    import win_capture
    user32 = _user32()
    hwnd = int(hwnd)
    rect = _window_rect(hwnd)
    width = rect[2] - rect[0]
    height = rect[3] - rect[1]
    if width <= 0 or height <= 0:
        raise ValueError("窗口尺寸无效：%dx%d (hwnd=%s)" % (width, height, hwnd))
    dpi = get_dpi_for_window(hwnd)
    data = win_capture.grab_window(hwnd, width, height)
    method = "printwindow"
    bbox = _content_bbox_bgra(data, width, height)
    coverage = _bbox_coverage(bbox, width, height)
    blank = _looks_blank_bgra(data, width, height)
    fallback_reason = None
    if coverage < 0.88:
        fallback_reason = "partial_content_%0.2f" % coverage
    elif blank:
        fallback_reason = "blank_printwindow"
    if allow_screen_fallback and fallback_reason:
        previous = user32.GetForegroundWindow()
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        time.sleep(0.25)
        try:
            rect = _window_rect(hwnd)
            width = rect[2] - rect[0]
            height = rect[3] - rect[1]
            data, _w, _h = win_capture.grab(rect[0], rect[1], width, height)
            method = "screen"
            bbox = _content_bbox_bgra(data, width, height)
            coverage = _bbox_coverage(bbox, width, height)
        finally:
            if previous and int(previous) != hwnd:
                user32.SetForegroundWindow(int(previous))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = win_capture.save_png(data, width, height, str(out_path))
    info = {
        "path": str(out_path.resolve()),
        "width": width,
        "height": height,
        "bytes": int(size),
        "method": method,
        "hwnd": hwnd,
        "dpi": dpi,
        "content_bbox": bbox,
        "content_coverage": round(coverage, 4),
        "fallback_reason": fallback_reason,
        "capture_warning": (
            "content covers only %.0f%% of window; suspect DPI clipping/black border"
            % (coverage * 100) if coverage < 0.88 else None),
    }
    return info


def capture_screen(out_path):
    import win_capture
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = win_capture.capture_screen(str(out_path))
    return {"path": str(out_path.resolve()), "bytes": int(size),
            "width": ctypes.windll.user32.GetSystemMetrics(0),
            "height": ctypes.windll.user32.GetSystemMetrics(1)}


WM_CLOSE = 0x0010


def is_window(hwnd):
    if not IS_WINDOWS:
        return False
    return bool(ctypes.windll.user32.IsWindow(int(hwnd)))


def close_window(hwnd, timeout=5.0):
    """Ask one specific top-level window to close with WM_CLOSE (no process kill)."""
    user32 = _user32()
    hwnd = int(hwnd)
    if not user32.IsWindow(hwnd):
        return {"hwnd": hwnd, "closed": True, "already_gone": True}
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    gone = wait_for_condition(lambda: not user32.IsWindow(hwnd), timeout=timeout)
    return {"hwnd": hwnd, "closed": bool(gone), "already_gone": False}
