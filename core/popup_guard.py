# -*- coding: utf-8 -*-
"""Popup / modal-dialog detection and watchdog (ticket 13).

An adapter that spawns an IDE can otherwise hang forever on a modal dialog
(Trust Project, sign-in, license, Start Failed, SDK picker, update prompt,
Tip of the Day, a Tk messagebox, ...).  ``PopupWatch`` runs beside the adapter
subprocess, watches only windows owned by the adapter/IDE process tree, and:

* auto-closes a small allow-list of harmless informational popups (Tip of the
  Day / release notes / what's new) and records that it did so;
* for any other persistent blocking dialog, **generically answers it with the
  Windows default action** (Enter = the dialog's default button) — the same
  thing a user pressing Enter would do.  There is no per-application branch:
  the decision is based only on the dialog's own title + visible control text.
  If the dialog disappears the adapter keeps going; if it persists after
  ``grace_s`` it is killed and ``run_adapter`` returns ``popup_blocking``;
* only dialogs asking for credentials / payment / licence data (password,
  sign in, 登录, license, 激活, 支付, ...) are never auto-answered.

The watchdog also writes an ``auto_answered`` entry into ``handled`` so the
caller can report which window was answered (and with what).
"""
from __future__ import annotations

import os
import re
import threading
import time

IS_WINDOWS = os.name == "nt"

# Convenience defaults for the built-in IDE adapters; adapters for other
# software can declare their own process names (or simply launch the target
# from the adapter process tree).  Generic detection does not depend on these.
ALLOWED_IDE_PROCESSES = {
    "pycharm64.exe", "pycharm.exe", "code.exe", "codeblocks17.exe",
    "cb_console_runner.exe",
}

GLOBAL_IGNORE_PROCESSES = {
    "explorer.exe", "searchhost.exe", "shellexperiencehost.exe",
    "startmenuexperiencehost.exe", "textinputhost.exe",
    "applicationframehost.exe", "systemsettings.exe", "progman.exe",
}

IGNORE_TITLE_SUBSTRINGS = (
    "go to file", "search everywhere", "find in files", "find in path",
    "replace in path", "open file", "goto file", "go to symbol",
    "转到文件", "搜索所有", "查找", "替换", "打开文件",
)

BENIGN_POPUP_PHRASES = (
    "tip of the day", "daily tip", "release notes", "what's new",
    "what’s new", "welcome to pycharm", "welcome to vs code",
)

USER_ACTION_PHRASES = (
    "start failed", "do you trust", "trust project", "trust", "信任",
    "workspace trust", "restricted mode", "restricted", "sign in", "sign-in",
    "登录", "login", "license", "许可证", "许可协议", "激活", "activate",
    "trial", "试用", "expired", "过期", "python interpreter", "select interpreter",
    "选择解释器", "配置解释器", "sdk", "missing", "缺少", "update", "更新",
    "restart", "重启", "are you sure", "是否继续", "confirm", "确认",
    "permission", "权限", "denied", "拒绝", "unable to", "无法", "error",
    "错误", "failed", "失败", "account", "账号", "install", "安装",
)

DIALOG_CLASSES = {
    "#32770", "SunAwtDialog", "TaskDialog", "TMainDialog", "TFormDialog",
}


def _norm(value):
    return str(value or "").strip()


def classify_popup(window):
    """Return ``benign`` / ``user_required`` / ``unknown`` for a popup window."""
    title = _norm(window.get("title")).lower()
    class_name = _norm(window.get("class_name"))
    if any(p in title for p in BENIGN_POPUP_PHRASES):
        return {"kind": "benign", "reason": "无害提示/更新说明弹窗"}
    if any(p in title for p in USER_ACTION_PHRASES):
        return {"kind": "user_required",
                "reason": "需要用户本人处理的提示（信任/登录/许可/权限/配置/更新等）"}
    if class_name in DIALOG_CLASSES:
        return {"kind": "user_required",
                "reason": "模态对话框（%s）阻塞了当前操作" % class_name}
    return {"kind": "unknown", "reason": "新出现的可疑阻塞窗口"}


# 0.42.0 通用弹窗自决：这些主题的弹窗需要只有用户才有的信息（密码/验证码/
# 许可/付款），不能靠「按默认按钮」回答。其余弹窗一律先试默认动作。
NO_AUTO_ANSWER_PHRASES = (
    "password", "passcode", "密码", "sign in", "sign-in", "login", "log in",
    "登录", "two-factor", "2fa", "verification code", "验证码", "license",
    "许可证", "许可协议", "激活", "activate", "activation", "payment",
    "支付", "购买", "purchase", "subscription", "订阅", "credit card",
    "信用卡",
)


def is_auto_answerable(window, texts=()):
    """Can a blocking dialog be answered by its default action? (app-agnostic)

    Only the dialog's own title + visible control texts are inspected; there
    is no dependency on an application name or class.  Credential / payment /
    licence dialogs need data only the user has -> False.  Everything else is
    treated as answerable with Windows' default action (Enter / default button).
    """
    blob = " ".join(
        [_norm(window.get("title"))] + [str(t or "") for t in (texts or ())],
    ).lower()
    for phrase in NO_AUTO_ANSWER_PHRASES:
        if phrase in blob:
            return False, "需要用户提供凭据/授权/付款信息（命中 %r）" % phrase
    return True, "按默认按钮（Enter）自动应答"


def popup_grace_seconds(window, grace_s=4.5, untitled_grace_s=20.0):
    """Titled dialogs fail after the normal grace; untitled ones get longer.

    PyCharm/JetBrains startup uses untitled ``SunAwtDialog`` progress/loading
    windows during cold start/indexing; killing them at 4.5s breaks perfectly
    healthy startup.  Truly stuck untitled dialogs are still detected after
    ``untitled_grace_s`` (default 20s), while titled prompts (Trust/Login/
    License/...) are caught quickly at ``grace_s``.
    """
    return float(untitled_grace_s) if not _norm(window.get("title")) else float(grace_s)


def is_popup_candidate(window, *, allowed_pids=None, allowed_processes=None,
                       ignore_title_substrings=IGNORE_TITLE_SUBSTRINGS,
                       baseline_hwnds=None, global_fallback=False):
    """Pure classifier over a window dict (no Win32 calls; easy to unit test)."""
    pid = window.get("pid")
    process = _norm(window.get("process")).lower()
    title = _norm(window.get("title"))
    low = title.lower()
    class_name = _norm(window.get("class_name"))
    allowed_processes = {
        str(x).lower() for x in
        (allowed_processes if allowed_processes is not None
         else ALLOWED_IDE_PROCESSES)}
    in_scope = (pid in (allowed_pids or set())) or process in allowed_processes
    hwnd = window.get("hwnd")
    global_ok = bool(global_fallback) and (
        baseline_hwnds is None or hwnd not in set(baseline_hwnds))
    if not in_scope and not global_ok:
        return False
    if global_ok and not in_scope and process in GLOBAL_IGNORE_PROCESSES:
        return False
    if not title and class_name not in DIALOG_CLASSES:
        return False
    if any(x in low for x in ignore_title_substrings or ()):
        return False
    phrase = any(p in low for p in BENIGN_POPUP_PHRASES + USER_ACTION_PHRASES)
    ex_style = int(window.get("ex_style") or 0)
    owner = int(window.get("owner") or 0)
    modal_frame = bool(ex_style & 0x00000001)  # WS_EX_DLGMODALFRAME
    if class_name in DIALOG_CLASSES:
        return True
    if modal_frame:
        return True
    if phrase:
        return True
    if owner and ("message" in class_name.lower() or "dialog" in class_name.lower()):
        return True
    return False


def scan_popups(windows, *, allowed_pids=None, allowed_processes=None,
                ignore_title_substrings=IGNORE_TITLE_SUBSTRINGS,
                baseline_hwnds=None, global_fallback=False):
    """Return classified popup dicts from an already-enumerated window list."""
    out = []
    for win in windows or []:
        if not is_popup_candidate(
                win, allowed_pids=allowed_pids,
                allowed_processes=allowed_processes,
                ignore_title_substrings=ignore_title_substrings,
                baseline_hwnds=baseline_hwnds,
                global_fallback=global_fallback):
            continue
        item = dict(win)
        item.update(classify_popup(win))
        out.append(item)
    return out


def popup_error_message(popups):
    parts = []
    for p in popups or []:
        title = _norm(p.get("title")) or "（无标题窗口）"
        parts.append("%s [%s / %s]" % (title, p.get("process") or "?",
                                       p.get("class_name") or "?"))
    return "检测到阻塞弹窗，已中止适配器进程：" + "；".join(parts)


def scan_current():
    """Scan the current desktop for blocking popups from ANY application.

    Used by the stand-alone ``popup-scan`` CLI when an Agent notices a dialog
    outside the adapter runner.  Returns classified windows; no dismissal.
    """
    try:
        windows = list_top_windows()
    except Exception:
        windows = []
    found = scan_popups(
        windows, allowed_pids=set(), allowed_processes=set(),
        global_fallback=True, baseline_hwnds=None)
    for item in found:
        item["scope"] = "global"
        answerable, reason = is_auto_answerable(item, dialog_texts(item["hwnd"]))
        item["auto_answerable"] = item["kind"] != "benign" and answerable
        if item["kind"] != "benign":
            item["auto_answer_reason"] = reason
    return found


if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = [_EnumWindowsProc, wintypes.LPARAM]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    _kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]

    def _process_name(pid):
        try:
            h = _kernel32.OpenProcess(0x1000, False, int(pid))
            if not h:
                return ""
            try:
                buf = ctypes.create_unicode_buffer(32768)
                size = wintypes.DWORD(len(buf))
                if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    return os.path.basename(buf.value)
            finally:
                _kernel32.CloseHandle(h)
        except Exception:
            pass
        return ""

    def list_top_windows():
        """Enumerate visible top-level windows with pid/process/title/class."""
        out = []

        def _cb(hwnd, _lparam):
            try:
                if not _user32.IsWindowVisible(hwnd):
                    return True
                n = _user32.GetWindowTextLengthW(hwnd)
                title = ""
                if n > 0:
                    buf = ctypes.create_unicode_buffer(n + 2)
                    _user32.GetWindowTextW(hwnd, buf, n + 2)
                    title = buf.value
                cls = ctypes.create_unicode_buffer(256)
                _user32.GetClassNameW(hwnd, cls, 256)
                pid = wintypes.DWORD(0)
                _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if not title and cls.value not in DIALOG_CLASSES:
                    return True
                ex = _user32.GetWindowLongW(hwnd, -20)
                owner = _user32.GetWindow(hwnd, 4)
                out.append({
                    "hwnd": int(hwnd), "pid": int(pid.value),
                    "process": _process_name(pid.value),
                    "title": title, "class_name": cls.value,
                    "ex_style": int(ex or 0),
                    "owner": int(owner or 0),
                })
            except Exception:
                pass
            return True

        try:
            _user32.EnumWindows(_EnumWindowsProc(_cb), 0)
        except Exception:
            pass
        return out

    def _process_table():
        parent, names = {}, {}
        try:
            snap = _kernel32.CreateToolhelp32Snapshot(0x2, 0)
            if snap in (0, wintypes.HANDLE(-1).value):
                return parent, names
            try:
                entry = _PROCESSENTRY32W()
                entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
                ok = _kernel32.Process32FirstW(snap, ctypes.byref(entry))
                while ok:
                    pid = int(entry.th32ProcessID)
                    names[pid] = str(entry.szExeFile)
                    parent[pid] = int(entry.th32ParentProcessID)
                    ok = _kernel32.Process32NextW(snap, ctypes.byref(entry))
            finally:
                _kernel32.CloseHandle(snap)
        except Exception:
            pass
        return parent, names

    def _descendants(parent, roots):
        children = {}
        for pid, ppid in parent.items():
            children.setdefault(ppid, []).append(pid)
        out, stack = set(), [int(x) for x in roots if x]
        while stack:
            pid = stack.pop()
            if pid in out:
                continue
            out.add(pid)
            stack.extend(children.get(pid, []))
        return out

    def dismiss_window(hwnd):
        """Ask a harmless dialog to close (WM_CLOSE), never click buttons."""
        try:
            return bool(_user32.PostMessageW(int(hwnd), 0x0010, 0, 0))
        except Exception:
            return False

    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.BringWindowToTop.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD,
                                    ctypes.c_void_p]
    _EnumChildProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumChildWindows.argtypes = [wintypes.HWND, _EnumChildProc, wintypes.LPARAM]

    def dialog_texts(hwnd):
        """Visible text of a dialog's child controls (best effort, any app)."""
        out = []

        def _cb(child, _lparam):
            try:
                n = _user32.GetWindowTextLengthW(child)
                if n > 0:
                    buf = ctypes.create_unicode_buffer(n + 2)
                    _user32.GetWindowTextW(child, buf, n + 2)
                    txt = buf.value.strip()
                    if txt:
                        out.append(txt)
            except Exception:
                pass
            return True

        try:
            _user32.EnumChildWindows(wintypes.HWND(int(hwnd)), _EnumChildProc(_cb), 0)
        except Exception:
            pass
        return out[:60]

    def _bring_to_front(hwnd):
        hwnd = int(hwnd)
        attached = set()
        try:
            if _user32.IsIconic(hwnd):
                _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                time.sleep(0.15)
            if _user32.GetForegroundWindow() == hwnd:
                return True
            tid = ctypes.windll.kernel32.GetCurrentThreadId()
            fg = _user32.GetForegroundWindow()
            for w in (fg, hwnd):
                if not w:
                    continue
                wtid = _user32.GetWindowThreadProcessId(w, None)
                if wtid and wtid != tid and wtid not in attached:
                    if _user32.AttachThreadInput(tid, wtid, True):
                        attached.add(wtid)
            _user32.BringWindowToTop(hwnd)
            _user32.SetForegroundWindow(hwnd)
            time.sleep(0.2)
        except Exception:
            return False
        finally:
            for wtid in attached:
                _user32.AttachThreadInput(tid, wtid, False)
        return _user32.GetForegroundWindow() == hwnd

    def send_default_action(hwnd, key="enter"):
        """Press the default action only when the target has keyboard focus."""
        vk = 0x0D if key == "enter" else 0x1B
        try:
            if not _bring_to_front(hwnd) or _user32.GetForegroundWindow() != int(hwnd):
                return False
            _user32.keybd_event(vk, 0, 0, 0)
        except Exception:
            return False
        try:
            time.sleep(0.03)
        finally:
            try:
                _user32.keybd_event(vk, 0, 2, 0)
            except OSError:
                pass
        return True

else:  # pragma: no cover - non-Windows
    def list_top_windows():
        return []

    def dismiss_window(hwnd):
        return False

    def dialog_texts(hwnd):
        return []

    def send_default_action(hwnd, key="enter"):
        return False

    def _process_table():
        return {}, {}

    def _descendants(parent, roots):
        return set(roots or [])


class PopupWatch:
    """Background watchdog for one adapter subprocess."""

    def __init__(self, root_pid=None, *, config=None, on_blocked=None,
                 interval=None, grace_s=None):
        config = config if isinstance(config, dict) else {}
        self.root_pid = root_pid
        self.config = config
        self.on_blocked = on_blocked
        self.interval = float(config.get("interval_s", interval or 0.8))
        self.grace_s = float(config.get("grace_s", grace_s or 4.5))
        self.untitled_grace_s = float(config.get("untitled_grace_s", 20.0))
        self.auto_dismiss_benign = bool(config.get("auto_dismiss_benign", True))
        # 0.42.0: 通用弹窗自决（默认开）。关掉后回到旧行为：非无害弹窗直接中止。
        self.auto_answer = bool(config.get("auto_answer", True))
        # Retry a transient foreground denial once, without ever sending a
        # key to the wrong window or repeating a successful keypress.
        self._focus_failed = set()
        self.allowed_processes = {
            str(x).lower() for x in
            (config.get("allowed_processes") or ALLOWED_IDE_PROCESSES)}
        self.target_pids = {int(x) for x in (config.get("target_pids") or [])
                            if str(x).strip()}
        self.global_fallback = bool(config.get("global_fallback", True))
        self.ignore_titles = tuple(config.get("ignore_title_substrings")
                                   or IGNORE_TITLE_SUBSTRINGS)
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._seen = {}
        self._answered = {}
        self._baseline = set()
        self.blocked = []
        self.handled = []
        self.error = None

    def _allowed_pids(self):
        parent, names = _process_table()
        roots = set()
        if self.root_pid:
            roots.add(int(self.root_pid))
        roots.update(self.target_pids)
        for pid, name in names.items():
            if str(name).lower() in self.allowed_processes:
                roots.add(pid)
        return _descendants(parent, roots)

    def poll_once(self, now=None):
        now = time.monotonic() if now is None else now
        allowed = self._allowed_pids()
        wins = list_top_windows()
        candidates = scan_popups(
            wins, allowed_pids=allowed,
            allowed_processes=self.allowed_processes,
            ignore_title_substrings=self.ignore_titles,
            baseline_hwnds=self._baseline,
            global_fallback=self.global_fallback)
        for cand in candidates:
            cand["scope"] = (
                "scoped" if (cand.get("pid") in allowed
                             or str(cand.get("process") or "").lower()
                             in self.allowed_processes) else "global")
        current = {}
        for cand in candidates:
            hwnd = cand.get("hwnd")
            if hwnd in self._seen:
                first_seen = self._seen[hwnd]
            else:
                first_seen = now
                self._seen[hwnd] = now
            current[hwnd] = (first_seen, cand)
        for hwnd in list(self._seen):
            if hwnd not in current:
                self._seen.pop(hwnd, None)
                self._answered.pop(hwnd, None)
                self._focus_failed.discard(hwnd)
        for hwnd, (first_seen, cand) in current.items():
            if now - first_seen < popup_grace_seconds(
                    cand, self.grace_s, self.untitled_grace_s):
                continue
            if cand["kind"] == "benign" and self.auto_dismiss_benign:
                dismiss_window(hwnd)
                item = dict(cand, auto_dismissed=True, at=time.time())
                with self._lock:
                    self.handled.append(item)
                self._seen.pop(hwnd, None)
                continue
            # 0.42.0 通用自决：任何应用的阻塞弹窗，先用 Windows 默认动作（Enter）
            # 试一次 —— 不按应用名分类，只看弹窗自己的标题与控件文字。
            if self.auto_answer and hwnd not in self._answered:
                texts = dialog_texts(hwnd)
                answerable, why = is_auto_answerable(cand, texts)
                if answerable:
                    if send_default_action(hwnd):
                        self._answered[hwnd] = now
                        item = dict(cand, auto_answered=True,
                                    method="default_button",
                                    reason=why, at=time.time())
                        with self._lock:
                            self.handled.append(item)
                        continue
                    if hwnd not in self._focus_failed:
                        self._focus_failed.add(hwnd)
                        continue
            if hwnd in self._answered:
                # 已经按过默认按钮，仍卡在同一个弹窗：再等一个 grace 就判阻塞。
                if now - self._answered[hwnd] < self.grace_s:
                    continue
            item = dict(cand, first_seen=first_seen, detected_at=time.time())
            if hwnd in self._answered:
                item["auto_answer_tried"] = True
            elif hwnd in self._focus_failed:
                item["auto_answer_failure"] = "foreground_unavailable"
                item["reason"] = "未能确认弹窗在前台；未发送 Enter，请用户关闭或处理弹窗"
            with self._lock:
                self.blocked = [item]
            return item
        return None

    def _run(self):
        self._seen = {}
        self._answered = {}
        try:
            while not self._stop.wait(self.interval):
                item = self.poll_once()
                if item is None:
                    continue
                try:
                    if callable(self.on_blocked):
                        self.on_blocked([item])
                except Exception as exc:
                    self.error = str(exc)
                return
        except Exception as exc:
            self.error = str(exc)

    def start(self):
        self._seen = {}
        self._answered = {}
        self._focus_failed.clear()
        try:
            self._baseline = {w.get("hwnd") for w in list_top_windows()}
        except Exception:
            self._baseline = set()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="screenshot-popup-watch")
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        return self


def summarize_windows(windows=None):
    """Small helper for diagnostics/tests: visible non-empty titles."""
    rows = windows if windows is not None else list_top_windows()
    return [{"title": w.get("title"), "class_name": w.get("class_name"),
             "process": w.get("process"), "pid": w.get("pid")}
            for w in rows if w.get("title") or w.get("class_name") in DIALOG_CLASSES]
