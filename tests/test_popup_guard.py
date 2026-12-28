# -*- coding: utf-8 -*-
"""Popup classifier and adapter watchdog tests (ticket 13)."""
import json
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import popup_guard  # noqa: E402
from core.popup_guard import (  # noqa: E402
    classify_popup,
    is_popup_candidate,
    popup_grace_seconds,
    scan_popups,
)
from core.screenshot_adapters import run_adapter  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "screenshot_adapters" / "fixture_adapter.py"


def _win(**kw):
    data = {"hwnd": 101, "pid": 500, "process": "pycharm64.exe",
            "title": "Trust Project", "class_name": "SunAwtDialog"}
    data.update(kw)
    return data


class PopupClassifierTests(unittest.TestCase):
    def test_trust_and_other_user_action_dialogs_need_user(self):
        trust = _win()
        self.assertTrue(is_popup_candidate(trust, allowed_pids={500}))
        info = classify_popup(trust)
        self.assertEqual(info["kind"], "user_required")
        self.assertIn("用户", info["reason"])
        start_failed = _win(title="Start Failed", class_name="#32770")
        self.assertEqual(classify_popup(start_failed)["kind"], "user_required")
        sign_in = _win(title="Sign in to JetBrains Account", class_name="SunAwtDialog")
        self.assertEqual(classify_popup(sign_in)["kind"], "user_required")
        license_ = _win(title="License Activation", class_name="#32770")
        self.assertEqual(classify_popup(license_)["kind"], "user_required")

    def test_benign_info_popups_are_identified(self):
        self.assertEqual(classify_popup(
            _win(title="Tip of the Day", class_name="SunAwtDialog"))["kind"], "benign")
        self.assertEqual(classify_popup(
            _win(title="Release Notes", class_name="SunAwtDialog"))["kind"], "benign")

    def test_untitled_startup_dialog_gets_longer_grace_than_titled_prompt(self):
        titled = _win(title="Trust Project", class_name="SunAwtDialog")
        untitled = _win(title="", class_name="SunAwtDialog")
        self.assertEqual(popup_grace_seconds(titled, 4.5, 20.0), 4.5)
        self.assertEqual(popup_grace_seconds(untitled, 4.5, 20.0), 20.0)
        # Still a candidate (so a permanently stuck untitled dialog is caught later).
        self.assertTrue(is_popup_candidate(untitled, allowed_pids={500}))

    def test_normal_windows_and_transient_go_to_file_are_not_popups(self):
        main = _win(title="tk_calculator – main.py", class_name="SunAwtFrame")
        self.assertFalse(is_popup_candidate(main, allowed_pids={500}))
        go_to = _win(title="Go to File", class_name="SunAwtDialog")
        self.assertFalse(is_popup_candidate(go_to, allowed_pids={500}))
        browser = _win(title="Trust dialog in browser", class_name="#32770",
                       pid=900, process="msedge.exe")
        self.assertFalse(is_popup_candidate(browser, allowed_pids={500}))
        vscode_main = _win(title="main.py - tk_calculator - Visual Studio Code",
                           class_name="Chrome_WidgetWin_1", process="Code.exe",
                           pid=501)
        self.assertFalse(is_popup_candidate(vscode_main, allowed_pids={501}))
        # A VS Code window whose title carries an actual trust prompt is caught.
        vs_trust = _win(title="Do you trust the authors of the files in this folder?",
                        class_name="Chrome_WidgetWin_1", process="Code.exe", pid=501)
        self.assertTrue(is_popup_candidate(vs_trust, allowed_pids={501}))
        self.assertEqual(classify_popup(vs_trust)["kind"], "user_required")

    def test_scan_returns_only_allowed_classified_popups(self):
        windows = [
            _win(hwnd=1, title="Tip of the Day"),
            _win(hwnd=2, title="Go to File"),
            _win(hwnd=3, title="Normal main", class_name="SunAwtFrame"),
            _win(hwnd=4, title="License Activation", class_name="#32770"),
        ]
        found = scan_popups(windows, allowed_pids={500})
        self.assertEqual([x["hwnd"] for x in found], [1, 4])
        self.assertEqual([x["kind"] for x in found], ["benign", "user_required"])

    def test_global_fallback_catches_new_modal_popups_from_any_app(self):
        # Not an IDE at all: e.g. an Excel/Qt/Tk app launched by a future adapter.
        excel_dialog = _win(hwnd=41, pid=900, process="excel.exe",
                            title="Microsoft Excel", class_name="#32770")
        self.assertFalse(is_popup_candidate(excel_dialog, allowed_pids={500}))
        self.assertTrue(is_popup_candidate(
            excel_dialog, allowed_pids={500}, global_fallback=True,
            baseline_hwnds={1, 2}))
        # A window that already existed before the adapter started is the user's
        # own window, not a new blocker.
        self.assertFalse(is_popup_candidate(
            excel_dialog, allowed_pids={500}, global_fallback=True,
            baseline_hwnds={41}))
        # A new *main* window (not dialog-like) in an unknown app is not a popup.
        excel_main = _win(hwnd=42, pid=900, process="excel.exe",
                          title="Book1 - Excel", class_name="XLMAIN")
        self.assertFalse(is_popup_candidate(
            excel_main, allowed_pids={500}, global_fallback=True,
            baseline_hwnds={1}))
        # OS shell windows are never treated as app popup blockers.
        shell = _win(hwnd=43, pid=901, process="explorer.exe",
                     title="Some shell dialog", class_name="#32770")
        self.assertFalse(is_popup_candidate(
            shell, allowed_pids={500}, global_fallback=True,
            baseline_hwnds={1}))
        # A Qt/QMessageBox-style owned modal frame is generic too.
        qt_box = {"hwnd": 44, "pid": 902, "process": "excel.exe",
                  "title": "Book1 - Excel", "class_name": "Qt5QWindowIcon",
                  "ex_style": 0x1, "owner": 900}
        self.assertTrue(is_popup_candidate(
            qt_box, allowed_pids={500}, global_fallback=True,
            baseline_hwnds={1}))

    @unittest.skipUnless(sys.platform == "win32", "Windows foreground API")
    def test_default_action_never_sends_to_wrong_foreground(self):
        for focus_result in (False, True):
            with self.subTest(focus_result=focus_result), \
                    mock.patch.object(popup_guard, "_bring_to_front", return_value=focus_result), \
                    mock.patch.object(popup_guard, "_user32") as user32:
                user32.GetForegroundWindow.return_value = 999
                self.assertFalse(popup_guard.send_default_action(101))
                user32.keybd_event.assert_not_called()

    def test_enumeration_smoke_on_current_platform(self):
        rows = popup_guard.list_top_windows()
        self.assertIsInstance(rows, list)
        if rows:
            self.assertIn("hwnd", rows[0])
            self.assertIn("title", rows[0])

    def test_scan_current_is_generic_and_ignores_normal_windows(self):
        windows = [
            _win(hwnd=11, pid=700, process="excel.exe", title="Book1 - Excel",
                 class_name="XLMAIN"),
            _win(hwnd=12, pid=701, process="excel.exe", title="Microsoft Excel",
                 class_name="#32770"),
            _win(hwnd=13, pid=702, process="pycharm64.exe",
                 title="Trust Project", class_name="SunAwtDialog"),
        ]
        with mock.patch("core.popup_guard.list_top_windows", return_value=windows):
            found = popup_guard.scan_current()
        self.assertEqual(sorted(x["hwnd"] for x in found), [12, 13])
        self.assertTrue(all(x["scope"] == "global" for x in found))


class PopupWatchdogIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_popup_guard_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.adapter = {
            "adapter_id": "fixture.ide_plus_gui_calc",
            "adapter_kind": "script", "entry": str(FIXTURE),
            "software_id": "fixture_ide", "scene": "fixture_calc_overlap",
            "layout": "ide_plus_gui", "version": "1.0.0",
        }
        self.requirement = {
            "software_id": "fixture_ide", "scene": "fixture_calc_overlap",
            "layout": "ide_plus_gui", "part_id": "part_001", "slot": "1.",
            "description": "计算器 3+5=8",
        }
        self.context = {"project_dir": str(self.tmp)}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_blocking_popup_aborts_adapter_and_returns_actionable_error(self):
        class BlockingWatch:
            def __init__(self, root_pid=None, config=None, on_blocked=None, **kw):
                self.blocked, self.handled, self.error = [], [], None
                self.on_blocked = on_blocked

            def start(self):
                item = {"hwnd": 777, "pid": 123, "process": "pycharm64.exe",
                        "title": "Trust Project", "class_name": "SunAwtDialog",
                        "kind": "user_required",
                        "reason": "需要用户本人处理的提示（信任/登录/许可/权限/配置/更新等）"}
                self.blocked = [item]
                if self.on_blocked:
                    self.on_blocked([item])

            def stop(self):
                return self

        with mock.patch("core.popup_guard.PopupWatch", BlockingWatch):
            result = run_adapter(self.adapter, self.requirement, self.context,
                                 self.tmp / "out_blocked", require_review=False,
                                 timeout_s=10)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "popup_blocking")
        self.assertIn("Trust Project", result["error"])
        self.assertTrue(result["next_actions"])
        self.assertEqual(result["details"]["popups"][0]["title"], "Trust Project")
        self.assertNotIn("timed_out", result["error"].lower())

    def test_codeblocks_script_runner_uses_shared_focus_retry(self):
        from core.screenshot_memory import resolve_adapter_descriptor

        memory = ROOT / "screenshot_memory" / "builtin"
        entries = json.loads((memory / "index.json").read_text(encoding="utf-8"))["entries"]
        row = next(entry for entry in entries
                   if entry["adapter_id"] == "codeblocks17.console_compact")
        descriptor = resolve_adapter_descriptor(dict(row, _root=str(memory)))
        requirement = {**self.requirement, **{key: descriptor[key]
                       for key in ("software_id", "scene", "layout")}}
        popup = _win(hwnd=556, title="Open Project", process="codeblocks17.exe",
                     class_name="#32770", pid=500)

        def poll_without_timer(watch):
            with mock.patch.object(watch, "_allowed_pids", return_value={500}):
                for now in (100.0, 105.0, 106.0):
                    blocked = watch.poll_once(now=now)
                    if blocked:
                        watch.on_blocked([blocked])
                        return

        with mock.patch.object(popup_guard.PopupWatch, "start", poll_without_timer), \
             mock.patch.object(popup_guard, "list_top_windows", return_value=[popup]), \
             mock.patch.object(popup_guard, "dialog_texts", return_value=[]), \
             mock.patch.object(popup_guard, "send_default_action", return_value=False) as sent:
            result = run_adapter(descriptor, requirement, self.context,
                                 self.tmp / "out_cb_focus", timeout_s=10)
        self.assertEqual(result["error_code"], "popup_blocking", result)
        item = result["details"]["popups"][0]
        self.assertEqual(item["process"], "codeblocks17.exe")
        self.assertEqual(item["auto_answer_failure"], "foreground_unavailable")
        self.assertEqual(sent.call_count, 2)

    def test_benign_auto_dismiss_is_reported_only_as_warning(self):
        class BenignWatch:
            def __init__(self, root_pid=None, config=None, on_blocked=None, **kw):
                self.blocked = []
                self.handled = [{"hwnd": 888, "title": "Tip of the Day",
                                 "process": "pycharm64.exe", "kind": "benign"}]
                self.error = None

            def start(self):
                return self

            def stop(self):
                return self

        with mock.patch("core.popup_guard.PopupWatch", BenignWatch):
            result = run_adapter(self.adapter, self.requirement, self.context,
                                 self.tmp / "out_benign", require_review=False,
                                 timeout_s=20)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(any("已自动关闭无害弹窗" in w for w in result["warnings"]),
                        result["warnings"])
        self.assertTrue((self.tmp / "out_benign" / "run.json").is_file())



class GenericDialogAutoAnswerTests(unittest.TestCase):
    """0.42.0: generic (app-agnostic) default-action auto answer."""

    def test_auto_answer_verdict_is_content_based_not_app_based(self):
        open_project = _win(hwnd=551, title="Open Project", class_name="SunAwtDialog")
        # Existing classifier still marks generic modal dialogs as user_required;
        # auto-answering is decided separately, by dialog content only.
        self.assertEqual(classify_popup(open_project)["kind"], "user_required")
        self.assertTrue(popup_guard.is_auto_answerable(open_project)[0])
        self.assertTrue(popup_guard.is_auto_answerable(
            {"hwnd": 1, "title": "Some App", "class_name": "#32770",
             "process": "excel.exe"}, ["Do you want to continue?"])[0])
        for title in ("Sign in to JetBrains Account", "License Activation",
                      "Enter Password", "登录"):
            self.assertFalse(popup_guard.is_auto_answerable(_win(title=title))[0], title)
        self.assertFalse(popup_guard.is_auto_answerable(
            open_project, ["Please enter your password"])[0])

    def test_watch_auto_answers_generic_dialog_then_blocks_if_it_persists(self):
        win = _win(hwnd=552, pid=500, title="Open Project", class_name="SunAwtDialog")
        watch = popup_guard.PopupWatch(root_pid=500)
        watch._allowed_pids = lambda: {500}
        with mock.patch.object(popup_guard, "list_top_windows", return_value=[win]), \
             mock.patch.object(popup_guard, "dialog_texts", return_value=["This Window"]), \
             mock.patch.object(popup_guard, "send_default_action", return_value=True) as sent:
            self.assertIsNone(watch.poll_once(now=100.0))   # inside grace
            self.assertEqual(sent.call_count, 0)
            self.assertIsNone(watch.poll_once(now=106.0))   # grace passed -> default action
            self.assertEqual(sent.call_count, 1)
            self.assertTrue(watch.handled and watch.handled[-1].get("auto_answered"))
            item = watch.poll_once(now=112.0)
            self.assertIsNotNone(item)                      # still there -> blocked
            self.assertEqual(item["hwnd"], 552)

    def test_transient_foreground_denial_retries_once_without_duplicate_keypress(self):
        win = _win(hwnd=554, title="Open Project")
        watch = popup_guard.PopupWatch(root_pid=500)
        watch._allowed_pids = lambda: {500}
        with mock.patch.object(popup_guard, "list_top_windows", return_value=[win]), \
             mock.patch.object(popup_guard, "dialog_texts", return_value=[]), \
             mock.patch.object(popup_guard, "send_default_action", side_effect=[False, True]) as sent:
            self.assertIsNone(watch.poll_once(now=100.0))
            self.assertIsNone(watch.poll_once(now=105.0))
            self.assertIsNone(watch.poll_once(now=106.0))
            self.assertIsNone(watch.poll_once(now=107.0))
            self.assertEqual(sent.call_count, 2)
            self.assertTrue(watch.handled[0]["auto_answered"])

    def test_persistent_foreground_denial_returns_popup_blocker(self):
        win = _win(hwnd=555, title="Open Project")
        watch = popup_guard.PopupWatch(root_pid=500)
        watch._allowed_pids = lambda: {500}
        with mock.patch.object(popup_guard, "list_top_windows", return_value=[win]), \
             mock.patch.object(popup_guard, "dialog_texts", return_value=[]), \
             mock.patch.object(popup_guard, "send_default_action", return_value=False) as sent:
            watch.poll_once(now=100.0)
            self.assertIsNone(watch.poll_once(now=105.0))
            item = watch.poll_once(now=106.0)
            self.assertEqual(item["auto_answer_failure"], "foreground_unavailable")
            self.assertEqual(sent.call_count, 2)
            self.assertFalse(watch.handled)

    def test_watch_does_not_auto_answer_credential_dialogs(self):
        win = _win(hwnd=553, pid=500, title="Sign in to JetBrains Account",
                   class_name="SunAwtDialog")
        watch = popup_guard.PopupWatch(root_pid=500)
        watch._allowed_pids = lambda: {500}
        with mock.patch.object(popup_guard, "list_top_windows", return_value=[win]), \
             mock.patch.object(popup_guard, "dialog_texts", return_value=["Sign in"]), \
             mock.patch.object(popup_guard, "send_default_action", return_value=True) as sent:
            watch.poll_once(now=100.0)
            item = watch.poll_once(now=106.0)
            self.assertIsNotNone(item)
            self.assertEqual(sent.call_count, 0)

if __name__ == "__main__":
    unittest.main()
