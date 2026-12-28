# -*- coding: utf-8 -*-
"""Generic Windows screenshot helpers (ctypes, no third-party packages).

These are low-level providers: the Skill asks the user to open the target
window, then captures it by hwnd/title. It does not launch IDEs or fake output.
"""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import subprocess
import time

if os.name == "nt":
    try:
        from .win_capture import enable_dpi_awareness
        enable_dpi_awareness()
    except Exception:
        pass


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
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        result.append({
            "hwnd": int(hwnd),
            "title": title,
            "pid": int(pid.value),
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
    """Capture a window, falling back to a screen grab when PrintWindow is
    blank or DPI-clipped (partial black border on non-100% scaling).

    Returns content_coverage / method / fallback_reason so callers can reject
    a still-partial capture.  ``capture_window_by_title`` uses this path.
    """
    _require_windows()
    rect = _window_rect(hwnd)
    width, height = rect[2] - rect[0], rect[3] - rect[1]
    if width <= 0 or height <= 0:
        raise ValueError("窗口尺寸无效：%dx%d" % (width, height))
    from . import win_capture
    shot = _capture_window_data(hwnd, rect, method="auto")
    data, width, height = shot["data"], shot["width"], shot["height"]
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = win_capture.save_png(data, width, height, str(out_path))
    out = {"path": str(out_path), "width": width, "height": height,
           "bytes": size, "method": shot["method_used"],
           "content_coverage": shot["content_coverage"],
           "fallback_reason": shot["fallback_reason"]}
    warning = _capture_warning(shot)
    if warning:
        out["capture_warning"] = warning
    return out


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


def _crop_bgra(data, width, height, crop):
    """Crop top-down BGRA bytes with a window-relative [x, y, w, h] box."""
    if isinstance(crop, dict):
        x, y = int(crop.get("x", 0)), int(crop.get("y", 0))
        w, h = int(crop.get("w", width - x)), int(crop.get("h", height - y))
    else:
        x, y, w, h = [int(v) for v in crop]
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
        raise ValueError("crop 越界：%r（窗口 %dx%d）" % (crop, width, height))
    stride = width * 4
    rows = [data[(y + i) * stride + x * 4:(y + i) * stride + (x + w) * 4]
            for i in range(h)]
    return b"".join(rows), w, h


def _window_rect(hwnd):
    user32 = ctypes.windll.user32
    rect = wintypes.RECT()
    if not user32.GetWindowRect(wintypes.HWND(int(hwnd)), ctypes.byref(rect)):
        raise OSError("GetWindowRect 失败：hwnd=%r" % hwnd)
    return [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)]


def _resolve_recipe_window(spec):
    if spec.get("hwnd") is not None:
        return int(spec["hwnd"])
    title = spec.get("title_contains")
    if not title:
        raise ValueError("窗口项需要 hwnd 或 title_contains：%r" % spec)
    matches = find_windows(title)
    if not matches:
        raise LookupError("没有标题包含 %r 的可见窗口" % title)
    if len(matches) > 1 and spec.get("require_unique", True):
        raise ValueError("标题包含 %r 的窗口有多个，请改用 hwnd：%s" % (
            title, "；".join("%s=%s" % (m["hwnd"], m["title"]) for m in matches)))
    return matches[0]["hwnd"]


def _looks_blank_bgra(data, width, height):
    """Heuristic: PrintWindow often returns all-black for console/DirectX windows."""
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
    """Bounding box of painted (non-black) pixels; detects clipped PrintWindow."""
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


def _bbox_coverage(bbox, width, height):
    if not bbox or not width or not height:
        return 0.0
    return min(1.0, (bbox[2] / float(width)) * (bbox[3] / float(height)))


def _content_coverage(data, width, height):
    return _bbox_coverage(_content_bbox_bgra(data, width, height), width, height)


def _capture_warning(shot):
    if shot.get("content_coverage", 1.0) < 0.88:
        return ("window capture fills only %.0f%% of the window rect; possible "
                "DPI clipping/black border (method=%s)"
                % (shot["content_coverage"] * 100, shot.get("method_used")))
    return None


def _capture_window_data(hwnd, rect, method="auto", screen_guard=None):
    """Capture BGRA with auto fallback on blank OR partial (DPI-clipped) output.

    Explicit method='print' keeps the raw PrintWindow output; method='screen'
    always screen-grabs.  Returns width/height/method_used/content_coverage and
    fallback_reason.  Screen fallback can still be occluded/blocked, so callers
    should surface a low coverage warning instead of silently delivering it.
    """
    from . import win_capture
    width, height = rect[2] - rect[0], rect[3] - rect[1]
    if width <= 0 or height <= 0:
        raise ValueError("窗口尺寸无效：%dx%d (hwnd=%s)" % (width, height, hwnd))
    method = str(method or "auto").lower()
    used = method
    fallback = None
    blank = False
    coverage = 1.0
    if method in ("print", "auto"):
        data = win_capture.grab_window(hwnd, width, height)
        coverage = _content_coverage(data, width, height)
        blank = _looks_blank_bgra(data, width, height)
        if method == "auto":
            if blank:
                fallback = "blank_printwindow"
            elif coverage < 0.88:
                fallback = "partial_content_%.2f" % coverage
            if fallback:
                data = (_capture_window_screen(hwnd, rect) if screen_guard is None
                        else _capture_window_screen(hwnd, rect, screen_guard))
                used = "screen(auto:%s)" % fallback
                coverage = _content_coverage(data, width, height)
                blank = _looks_blank_bgra(data, width, height)
        else:
            used = "print"
    elif method == "screen":
        data = (_capture_window_screen(hwnd, rect) if screen_guard is None
                else _capture_window_screen(hwnd, rect, screen_guard))
        used = "screen"
        coverage = _content_coverage(data, width, height)
        blank = _looks_blank_bgra(data, width, height)
    else:
        raise ValueError("窗口 method 只能是 auto / print / screen：%r" % method)
    return {"data": data, "width": width, "height": height,
            "method_used": used, "content_coverage": round(coverage, 4),
            "fallback_reason": fallback, "blank": bool(blank)}


def _force_foreground(hwnd):
    """AttachThreadInput foreground trick (same as ide-run-capture win_ui)."""
    user32 = ctypes.windll.user32
    hwnd = int(hwnd)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # restore only when minimized
        time.sleep(0.2)
    current_tid = int(ctypes.windll.kernel32.GetCurrentThreadId())
    attached = []
    try:
        foreground = user32.GetForegroundWindow()
        for candidate in (foreground, hwnd):
            if not candidate:
                continue
            pid = wintypes.DWORD()
            tid = user32.GetWindowThreadProcessId(wintypes.HWND(int(candidate)),
                                                  ctypes.byref(pid))
            if tid and int(tid) != current_tid and int(tid) not in attached:
                try:
                    if user32.AttachThreadInput(current_tid, int(tid), True):
                        attached.append(int(tid))
                except Exception:
                    pass
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.25)
        if user32.GetForegroundWindow() != hwnd:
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
    return user32.GetForegroundWindow() == hwnd


def _capture_window_screen(hwnd, rect, screen_guard=None):
    """Bring window forward briefly (AttachThreadInput), screen-grab, restore."""
    from . import win_capture
    user32 = ctypes.windll.user32
    previous = user32.GetForegroundWindow()
    try:
        focused = _force_foreground(hwnd)
        if screen_guard is not None:
            if not focused:
                raise OSError("无法在屏幕回退前确认目标窗口取得焦点")
            screen_guard(hwnd)
            rect = _window_rect(hwnd)
        data, _w, _h = win_capture.grab(rect[0], rect[1],
                                         rect[2] - rect[0], rect[3] - rect[1])
        return data
    finally:
        if previous and int(previous) != int(hwnd):
            user32.SetForegroundWindow(int(previous))


def _stop_launches(launched):
    for item in launched:
        proc = item["proc"]
        if item["spec"].get("terminate") and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except OSError:
                pass
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)


def _start_launches(recipe):
    """Launch recipe.command entries; optional wait_for/wait_timeout_s/sleep_s."""
    launched = []
    for i, item in enumerate(recipe.get("launch") or []):
        if isinstance(item, (list, tuple)):
            spec = {"command": list(item)}
        elif isinstance(item, str):
            spec = {"command": [item]}
        else:
            spec = dict(item)
        command = spec.get("command")
        if not command:
            raise ValueError("launch[%d] 缺少 command" % i)
        flags = subprocess.CREATE_NEW_CONSOLE if (spec.get("new_console") and os.name == "nt") else 0
        proc = subprocess.Popen(command, cwd=spec.get("cwd"), creationflags=flags)
        entry = {"proc": proc, "spec": spec, "pid": proc.pid,
                 "command": command if isinstance(command, str) else list(command)}
        launched.append(entry)
        if spec.get("wait"):
            try:
                rc = proc.wait(timeout=float(spec.get("wait_timeout_s", 60)))
            except subprocess.TimeoutExpired:
                proc.terminate()
                _stop_launches(launched)
                raise RuntimeError("launch[%d] 命令执行超时" % i)
            if rc != 0:
                _stop_launches(launched)
                raise RuntimeError("launch[%d] 命令退出码 %d" % (i, rc))
        wait = spec.get("wait_for")
        if wait:
            title = wait if isinstance(wait, str) else (wait or {}).get("title_contains")
            if title:
                deadline = time.time() + float(spec.get("wait_timeout_s", 20))
                matched = False
                while time.time() < deadline:
                    if find_windows(title):
                        matched = True
                        break
                    time.sleep(0.2)
                if not matched:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                    _stop_launches(launched)
                    raise RuntimeError("launch[%d] 等待窗口超时：%r" % (i, title))
        if spec.get("sleep_s"):
            time.sleep(float(spec["sleep_s"]))
    return launched


_VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12,
    "win": 0x5B, "enter": 0x0D, "return": 0x0D, "esc": 0x1B,
    "escape": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24,
    "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "up": 0x26,
    "down": 0x28, "left": 0x25, "right": 0x27,
}
_VK.update({"f%d" % i: 0x6F + i for i in range(1, 13)})


def _parse_hotkey(value):
    """Turn "shift+f10" or ["shift", "f10"] into virtual-key codes."""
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


def _send_hotkey(keys):
    _require_windows()
    user32 = ctypes.windll.user32
    codes = _parse_hotkey(keys)
    for vk in codes:
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.02)
    for vk in reversed(codes):
        user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
        time.sleep(0.02)


def _set_clipboard_text(text):
    """Put Unicode text on the Windows clipboard (stdlib ctypes only)."""
    _require_windows()
    user32 = ctypes.windll.user32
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


def _focus_window(hwnd):
    user32 = ctypes.windll.user32
    if user32.IsIconic(int(hwnd)):
        user32.ShowWindow(int(hwnd), 9)  # SW_RESTORE only if minimized
    user32.SetForegroundWindow(int(hwnd))
    user32.BringWindowToTop(int(hwnd))
    time.sleep(0.25)


def _wait_window(title, timeout_s=20):
    deadline = time.time() + float(timeout_s)
    while time.time() < deadline:
        if find_windows(title):
            return True
        time.sleep(0.2)
    return False


def _run_actions(recipe):
    """Run optional UI actions after launch and before capture.

    Supported action types: focus (title_contains/hwnd), hotkey (keys or
    combo, optional window), type_text/paste_text (text/value; uses clipboard
    then Ctrl+V into the focused control, for feeding stdin to an IDE's Run
    console), sleep (seconds), wait_window (title_contains, timeout_s),
    wait_file (path, timeout_s).
    """
    for i, action in enumerate(recipe.get("actions") or []):
        if not isinstance(action, dict):
            raise ValueError("actions[%d] 必须是对象" % i)
        kind = str(action.get("type") or action.get("action") or "").lower()
        if kind == "sleep":
            time.sleep(float(action.get("seconds", action.get("sleep_s", 0.5))))
        elif kind in ("focus", "window"):
            hwnd = _resolve_recipe_window(action)
            _focus_window(hwnd)
        elif kind == "hotkey":
            window_spec = action.get("window")
            if isinstance(window_spec, dict):
                _focus_window(_resolve_recipe_window(window_spec))
            elif action.get("title_contains") or action.get("hwnd") is not None:
                _focus_window(_resolve_recipe_window(action))
            _send_hotkey(action.get("keys", action.get("combo")))
            time.sleep(float(action.get("after_sleep_s", 0.1)))
        elif kind in ("type_text", "paste_text", "paste", "type", "input_text"):
            text = action.get("text", action.get("value", ""))
            if text is None:
                text = ""
            if action.get("press_enter") and not str(text).endswith("\n"):
                text = str(text) + "\n"
            _set_clipboard_text(text)
            _send_hotkey(action.get("hotkey", ["ctrl", "v"]))
            time.sleep(float(action.get("after_sleep_s", 0.2)))
        elif kind == "wait_window":
            title = action.get("title_contains") or ""
            if not title or not _wait_window(title, action.get("timeout_s", 20)):
                raise RuntimeError("actions[%d] 等待窗口超时：%r" % (i, title))
        elif kind == "wait_file":
            path = Path(action.get("path", ""))
            if not str(path):
                raise ValueError("actions[%d] wait_file 缺少 path" % i)
            deadline = time.time() + float(action.get("timeout_s", 20))
            while time.time() < deadline:
                if path.is_file():
                    break
                time.sleep(0.15)
            else:
                raise RuntimeError("actions[%d] 等待文件超时：%s" % (i, path))
        else:
            raise ValueError("未知 actions[%d] 类型：%r" % (i, kind))


def _overlay_xy(base_w, base_h, over_w, over_h, recipe):
    """Return top-left (x, y) and anchor for an overlay window on a base image."""
    anchor = str(recipe.get("overlay_anchor", "top-right")).strip().lower()
    margin = int(recipe.get("overlay_margin", 24))
    pos = recipe.get("overlay_position")
    if pos is not None:
        if isinstance(pos, dict):
            x, y = int(pos.get("x", 0)), int(pos.get("y", 0))
        else:
            if len(pos) != 2:
                raise ValueError("overlay_position 需要 [x, y]")
            x, y = int(pos[0]), int(pos[1])
    else:
        anchors = {
            "top-left": (margin, margin),
            "top-center": ((base_w - over_w) // 2, margin),
            "top-right": (base_w - over_w - margin, margin),
            "center": ((base_w - over_w) // 2, (base_h - over_h) // 2),
            "bottom-left": (margin, base_h - over_h - margin),
            "bottom-center": ((base_w - over_w) // 2, base_h - over_h - margin),
            "bottom-right": (base_w - over_w - margin, base_h - over_h - margin),
        }
        if anchor not in anchors:
            raise ValueError("overlay_anchor 只能是 %s：%r"
                             % (" / ".join(anchors), anchor))
        x, y = anchors[anchor]
    x = max(0, min(x, max(0, base_w - 1)))
    y = max(0, min(y, max(0, base_h - 1)))
    return x, y, anchor


def _compose_overlay(base_rows, base_w, base_h, front_rows, front_w, front_h, recipe):
    """Draw ``front_rows`` over ``base_rows`` without stitching; return rows + meta."""
    x, y, anchor = _overlay_xy(base_w, base_h, front_w, front_h, recipe)
    rows = [bytearray(row) for row in base_rows]
    clip_w = max(0, min(front_w, base_w - x))
    clip_h = max(0, min(front_h, base_h - y))
    for row_i in range(clip_h):
        start = x * 3
        rows[y + row_i][start:start + clip_w * 3] = front_rows[row_i][:clip_w * 3]
    return [bytes(row) for row in rows], {
        "x": x, "y": y, "width": clip_w, "height": clip_h, "anchor": anchor,
    }


def _resize_rgb_rows(rows, width, height, new_width, new_height):
    """Resize RGB rows with center-aligned bilinear sampling (stdlib only)."""
    if (width, height) == (new_width, new_height):
        return rows
    if new_width < 1 or new_height < 1:
        raise ValueError("缩略尺寸必须为正：%dx%d" % (new_width, new_height))
    x_pairs = []
    for x in range(new_width):
        sx = (x + 0.5) * width / new_width - 0.5
        sx = 0.0 if sx < 0 else (width - 1.0 if sx > width - 1 else sx)
        x0 = int(sx)
        x1 = min(width - 1, x0 + 1)
        x_pairs.append((x0 * 3, x1 * 3, sx - x0))
    out = []
    for y in range(new_height):
        sy = (y + 0.5) * height / new_height - 0.5
        sy = 0.0 if sy < 0 else (height - 1.0 if sy > height - 1 else sy)
        y0 = int(sy)
        y1 = min(height - 1, y0 + 1)
        wy = sy - y0
        top, bottom = rows[y0], rows[y1]
        buf = bytearray(new_width * 3)
        j = 0
        for a, b, wx in x_pairs:
            for c in range(3):
                upper = top[a + c] * (1.0 - wx) + top[b + c] * wx
                lower = bottom[a + c] * (1.0 - wx) + bottom[b + c] * wx
                buf[j + c] = int(upper * (1.0 - wy) + lower * wy + 0.5)
            j += 3
        out.append(bytes(buf))
    return out


def _fit_horizontal(shots, rgb, recipe):
    """Equal-height adaptation for horizontal side-by-side compositions.

    Default ``fit="height"`` scales the taller window(s) down to the shorter
    window's height, removing the white filler block. ``fit="crop"`` crops the
    taller window(s) from the top instead (keeps pixels 1:1). ``fit="none"``
    restores the legacy pad-to-tallest layout.
    """
    raw_fit = recipe.get("fit")
    fit_height = recipe.get("fit_height")
    if raw_fit is None:
        mode = "height"
    else:
        mode = str(raw_fit).strip().lower()
    if mode in ("none", "off", "false", "0", "no", "original", "padded"):
        return shots, rgb, None
    if mode in ("true", "on", "yes", "1", "match", "match_height", "height", "scale"):
        mode = "height"
    elif mode in ("crop", "cut", "trim"):
        mode = "crop"
    else:
        raise ValueError("fit 只能是 height / crop / none：%r" % raw_fit)
    heights = [s["height"] for s in shots]
    target = int(fit_height) if fit_height is not None else min(heights)
    if target < 1:
        raise ValueError("fit_height 必须是正整数：%r" % fit_height)
    if mode == "crop" and target > min(heights):
        raise ValueError("fit=crop 时 fit_height 不能大于最矮窗口高度 %d" % min(heights))
    info = {"mode": mode, "target_height": target, "windows": []}
    new_shots, new_rgb = [], []
    for index, (shot, rows) in enumerate(zip(shots, rgb)):
        entry = {"index": index, "name": shot.get("name"),
                 "original_width": shot["width"], "original_height": shot["height"]}
        if shot["height"] == target:
            new_shots.append(shot)
            new_rgb.append(rows)
            entry.update({"width": shot["width"], "height": shot["height"],
                          "resized": False, "scale": 1.0})
        elif mode == "crop":
            cropped = rows[:target]
            new_shots.append({**shot, "height": target,
                              "original_width": shot["width"],
                              "original_height": shot["height"]})
            new_rgb.append(cropped)
            entry.update({"width": shot["width"], "height": target,
                          "resized": False, "scale": 1.0,
                          "cropped_bottom": shot["height"] - target})
        else:
            new_width = max(1, int(round(shot["width"] * target / shot["height"])))
            new_shots.append({**shot, "width": new_width, "height": target,
                              "original_width": shot["width"],
                              "original_height": shot["height"]})
            new_rgb.append(_resize_rgb_rows(rows, shot["width"], shot["height"],
                                            new_width, target))
            entry.update({"width": new_width, "height": target, "resized": True,
                          "scale": round(target / shot["height"], 4)})
        info["windows"].append(entry)
    return new_shots, new_rgb, info


def _capture_recipe_impl(recipe, out_path=None, raw_dir=None, screen_guard=None):
    """Capture one or more windows and compose them into one PNG.

    recipe JSON shape::
        {"windows": [
            {"name": "editor", "title_contains": "main.cpp - Visual Studio Code"},
            {"name": "output", "hwnd": 12345, "method": "screen",
             "crop": [0, 0, 900, 500]}
         ],
         "layout": "horizontal", "gap_px": 12,
         "background": [255, 255, 255], "gap_color": [200, 200, 200]}

    For ``layout="overlay"`` the first window is the program-interface base
    and the second window is the run-result overlay, drawn on top.  Optional
    ``overlay_anchor`` (default ``top-right``), ``overlay_margin`` (24 px) or
    ``overlay_position`` ([x, y] in base-image pixels) controls its position.
    For ``layout="horizontal"`` (side-by-side), the default ``fit="height"``
    scales the taller window(s) to the shorter window's height so no white
    filler block is produced. ``fit="crop"`` keeps 1:1 pixels and crops the
    taller window from the top; ``fit="none"`` restores legacy padding.

    Window method: "auto" (PrintWindow, falling back to screen when the result
    is blank/black; default), "print", or "screen". ``crop`` is window-relative
    [x,y,w,h]. Top-level ``launch`` can start IDE/console commands; each may
    declare ``wait_for`` (unique title fragment), ``wait_timeout_s``,
    ``sleep_s``, ``new_console`` and ``terminate``.
    """
    _require_windows()
    from . import win_capture
    windows = recipe.get("windows") or []
    if not windows:
        raise ValueError("recipe.windows 不能为空")
    raw_out = out_path or recipe.get("out")
    if not raw_out:
        raise ValueError("缺少输出路径")
    out = Path(raw_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    shots = []
    for i, spec in enumerate(windows):
        hwnd = _resolve_recipe_window(spec)
        rect = _window_rect(hwnd)
        width, height = rect[2] - rect[0], rect[3] - rect[1]
        if width <= 0 or height <= 0:
            raise ValueError("窗口尺寸无效：%dx%d (hwnd=%s)" % (width, height, hwnd))
        method = str(spec.get("method", "auto")).lower()
        if screen_guard is None:
            shot = _capture_window_data(hwnd, rect, method=method)
        else:
            shot = _capture_window_data(hwnd, rect, method=method, screen_guard=screen_guard)
        data = shot["data"]
        used_method = shot["method_used"]
        if spec.get("crop") is not None:
            data, width, height = _crop_bgra(data, width, height, spec["crop"])
        shots.append({"name": spec.get("name") or "window%d" % i,
                      "hwnd": hwnd, "width": width, "height": height,
                      "data": data, "method_used": used_method,
                      "content_coverage": shot["content_coverage"],
                      "fallback_reason": shot["fallback_reason"]})
        warning = _capture_warning(shot)
        if screen_guard is not None and shot.get("blank"):
            warning = warning or "抓图为空白/纯色；不能作为实际运行证据"
        if warning:
            shots[-1]["capture_warning"] = warning
    if raw_dir is not None:
        raw_dir = Path(raw_dir)
        raw_dir.mkdir(parents=True, exist_ok=True)
        for i, panel in enumerate(shots):
            p = raw_dir / ("raw_%02d.png" % i)
            win_capture.save_png(panel["data"], panel["width"], panel["height"], str(p))
            panel["raw_path"] = str(p.resolve())
    bg = bytes(int(v) for v in recipe.get("background", [255, 255, 255]))
    gap_color = bytes(int(v) for v in recipe.get("gap_color", [200, 200, 200]))
    gap = int(recipe.get("gap_px", 12))
    layout = str(recipe.get("layout", "horizontal")).lower()
    rgb = [win_capture.bgra_to_rgb_rows(s["data"], s["width"], s["height"]) for s in shots]
    overlay_meta = None
    fit_info = None
    if layout == "horizontal" and len(shots) > 1:
        shots, rgb, fit_info = _fit_horizontal(shots, rgb, recipe)
    if len(shots) == 1:
        rows = rgb[0]
        out_w, out_h = shots[0]["width"], shots[0]["height"]
    elif layout == "horizontal":
        out_h = max(s["height"] for s in shots)
        out_w = sum(s["width"] for s in shots) + gap * (len(shots) - 1)
        rows = []
        for y in range(out_h):
            parts = []
            for s, im in zip(shots, rgb):
                row = im[y] if y < s["height"] else bytes(bg) * s["width"]
                parts.append(row)
            rows.append((gap_color * gap).join(parts) if gap else b"".join(parts))
    elif layout == "vertical":
        out_w = max(s["width"] for s in shots)
        out_h = sum(s["height"] for s in shots) + gap * (len(shots) - 1)
        rows = []
        for s, im in zip(shots, rgb):
            for row in im:
                rows.append(row + bytes(bg) * (out_w - s["width"]))
            if gap and s is not shots[-1]:
                for _ in range(gap):
                    rows.append(gap_color * out_w)
    elif layout in ("overlay", "overlap"):
        if len(shots) != 2:
            raise ValueError(
                "overlay 需要正好 2 个窗口：第 1 个是程序界面底图，第 2 个是运行结果浮窗")
        base, front = shots
        base_rows, front_rows = rgb
        out_w, out_h = base["width"], base["height"]
        rows, overlay_meta = _compose_overlay(
            base_rows, out_w, out_h, front_rows,
            front["width"], front["height"], recipe)
    else:
        raise ValueError("layout 只能是 horizontal / vertical / overlay：%r" % layout)
    size = win_capture.save_rgb_png(rows, out_w, out_h, str(out))
    result = {"path": str(out), "width": out_w, "height": out_h, "bytes": size,
              "layout": ("overlay" if layout in ("overlay", "overlap") else layout)
                        if len(shots) > 1 else "single",
              "windows": [{k: v for k, v in s.items() if k != "data"} for s in shots]}
    warnings = [s.get("capture_warning") for s in shots if s.get("capture_warning")]
    if warnings:
        result["warnings"] = warnings
    if overlay_meta:
        result["overlay"] = overlay_meta
    if fit_info:
        result["fit"] = fit_info
    return result


def capture_recipe(recipe, out_path=None):
    """Capture a recipe, optionally launching the specified editor/console commands."""
    launched = _start_launches(recipe)
    try:
        _run_actions(recipe)
        result = _capture_recipe_impl(recipe, out_path)
        if launched:
            result["launch"] = [{"pid": x["pid"], "command": x["command"]}
                                 for x in launched]
        return result
    finally:
        _stop_launches(launched)


SCREENSHOT_MODES = [
    {"id": "single_window", "name": "同软件运行截图",
     "description": "在代码所在的编程软件里运行代码，再截取这个软件窗口；代码和软件自己的 Run 输出在同一张图里。",
     "use_when": "IDE 自带 Run/输出面板，且运行结果显示在同一窗口时（默认推荐）。用 recipe 的 actions 触发该软件自己的 Run，并用 type_text 向 Run 控制台输入 stdin。",
     "next_steps": ["在 IDE 内配置解释器并确认 Run 能运行当前代码",
                    "写 1 窗 recipe：windows 指 IDE；actions 依次 focus → 运行快捷键 → 输入（type_text）",
                    "screenshot-apply --mode single_window --recipe ..."]},
    {"id": "ide_plus_gui", "name": "GUI 单帧重叠",
     "description": "程序窗口直接叠在 IDE 上：同一张单帧截图同时看到 IDE 代码/Run 面板和真实 GUI 窗口；整屏抓取后裁 IDE 可见区域，不做两张分拍拼接。",
     "use_when": "Tkinter/Qt/WinForms 等 GUI 程序，运行结果在独立应用窗口时（唯一允许的 GUI 自动截图模式）。用内置 integrations/ide-run-capture/scripts/gui-workflow.py 自动完成 z-order 重排、重叠校验与单帧抓图，再由 completion-check --evidence 校验。",
     "next_steps": ["用 integrations/ide-run-capture/scripts/gui-workflow.py --profile ... 真实运行并自动采集",
                    "每步自动生成 fig_<shot>.png（single_frame=true, composite=false, overlap_confirmed=true）",
                    "bundle_evidence.py → embed-figures → completion-check --evidence；禁止 compose_evidence 横向拼接"]},
    {"id": "overlay", "name": "叠窗截图",
     "description": "程序界面整窗作为底图，运行结果窗口浮在它上面；不拼接。",
     "use_when": "运行结果出现在独立的控制台窗口，又想保留 IDE 完整界面时；注意叠窗是合成图，运行发生在外部窗口，不是 IDE 内运行。",
     "next_steps": ["打开/launch 程序窗口和结果窗口；先截底图窗口再截结果窗口",
                    "写 2 窗 recipe：第 1 窗是程序界面，第 2 窗是运行结果；layout=overlay",
                    "screenshot-apply --mode overlay --recipe ..."]},
    {"id": "side_by_side", "name": "并排截图",
     "description": "编辑器窗口 + 控制台窗口分别截图并左右拼接；默认等高适配（较高的窗口等比缩到较矮窗口高度），不再用白底填补空白。",
     "use_when": "代码和运行结果分属两个窗口且必须左右并排时；能同窗/叠窗时优先用 single_window / overlay。",
     "next_steps": ["打开/launch 两个窗口", "screenshot-list 获取 hwnd/标题",
                    "写 2 窗 recipe，layout=horizontal（默认 fit=height；可选 crop/none）",
                    "screenshot-apply --mode side_by_side --recipe ..."]},
    {"id": "full_screen", "name": "整屏截图",
     "description": "截取整个主屏幕。",
     "use_when": "需要保留桌面上下文、或多个窗口布局已摆好时。",
     "next_steps": ["用户明确同意后", "screenshot-apply --mode full_screen"]},
    {"id": "existing_file", "name": "已有截图直接插入",
     "description": "使用用户已有的 PNG 截图，不再重新截屏。",
     "use_when": "用户已有符合条件的截图。",
     "next_steps": ["记录文件路径", "screenshot-apply --mode existing_file --image ..."]},
]


def screenshot_choices():
    """The five screenshot choices to show the user (never auto-pick full screen)."""
    return [dict(x) for x in SCREENSHOT_MODES]
