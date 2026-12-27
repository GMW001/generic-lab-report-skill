# -*- coding: utf-8 -*-
"""Declarative recipe screenshot adapter tests (ticket 02).

Covers the declarative descriptor / recipe format, placeholder + params mapping,
explicit runner registration through ticket 01's ``register_adapter_runner``,
the same ``run_adapter`` call/result/error envelope as the script adapter, and
real Tk single-window capture (launch -> actions -> crop -> verify.py) without
an IDE or CUA.

Two capture paths are exercised and kept distinct:

* **Real Tk window** (Windows only): ``tk_demo_app.py`` is launched by the
  shared recipe fixture, captured for real by ``capture_recipe`` and closed
  after the runner's signal; the real mainloop exit code is what
  ``run.json.run`` reports.  This is the ticket's live-window acceptance case.
* **Simulated window** for the DPI partial-PrintWindow fallback test: the
  ``core.screenshots`` window/capture primitives are patched to return a
  partial PrintWindow frame and a full screen frame, proving the declarative
  runner goes through the existing auto-fallback (it never fakes a real Tk
  window for that test).
"""
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
import uuid
import warnings
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import core.screenshot_adapters as adapters_module  # noqa: E402
from core.image_embed import png_size  # noqa: E402
from core.screenshot_adapters import (  # noqa: E402
    REQUEST_FILENAME,
    build_adapter_request,
    register_adapter_runner,
    registered_adapter_kinds,
    run_adapter,
)
from core.screenshot_declarative import (  # noqa: E402
    ADAPTER_KIND,
    SUPPORTED_LAYOUTS,
    DeclarativeRecipeError,
    compile_declarative_recipe,
    execute_declarative_recipe,
    register_declarative_recipe_runner,
    render_recipe_template,
)
from core.screenshots import list_windows  # noqa: E402

FIXTURE_DIR = ROOT / "tests" / "fixtures" / "screenshot_adapters"
TK_APP = FIXTURE_DIR / "tk_demo_app.py"
RECIPE_REL = "declarative/tk_single_window.recipe.json"
RECIPE_FILE = FIXTURE_DIR / RECIPE_REL
SCRIPT_FIXTURE = FIXTURE_DIR / "fixture_adapter.py"
VERIFY_SCRIPT = (ROOT / "integrations" / "ide-run-capture" / "scripts"
                 / "verify.py")
TMP = ROOT / "tests" / "_screenshot_declarative_tmp"

# Fields every ticket-01 canonical result carries (base() in screenshot_adapters).
STANDARD_RESULT_KEYS = frozenset({
    "ok", "status", "adapter_id", "adapter_kind", "adapter_version",
    "software_id", "software_label", "scene", "layout", "slot", "part_id",
    "error", "error_code", "next_actions", "evidence", "timings", "warnings",
    "details", "out_dir", "request_id", "request_path", "software_version",
    "os", "dpi",
})
EMPTY_EVIDENCE = {"run_json": None, "figures": [], "verification": None}


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _dir_snapshot(path):
    path = Path(path)
    snapshot = {}
    for item in sorted(path.rglob("*")):
        rel = item.relative_to(path).as_posix()
        snapshot[rel] = "dir" if item.is_dir() else _sha(item)
    return snapshot


def _close_tk_windows(title, timeout=4.0):
    """Best-effort teardown: ask our uniquely titled Tk fixture to close."""
    if os.name != "nt":
        return
    try:
        windows = list_windows(title)
    except Exception:
        return
    if not windows:
        return
    try:
        for window in windows:
            ctypes.windll.user32.PostMessageW(int(window["hwnd"]), 0x0010, 0, 0)
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(0.05)
            if not list_windows(title):
                return
        for window in list_windows(title):
            subprocess.run(["taskkill", "/PID", str(int(window["pid"])), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10)
    except Exception:
        pass


def _declarative_missing_window_adapter(title, **overrides):
    """A valid declarative descriptor whose window does not exist (no Tk)."""
    data = {
        "adapter_id": "decl.missing_window",
        "adapter_kind": ADAPTER_KIND,
        "software_id": "decl_test",
        "software_label": "Declarative Test",
        "scene": "decl_missing_window",
        "layout": "single_window",
        "version": "0.2.0",
        "recipe": {"windows": [{"name": "ghost", "title_contains": title}]},
        "evidence": {
            "kind": "console",
            "shot": "ghost",
            "figure": "fig_ghost.png",
            "run_result": {"file": "run_result.json", "signal_file": "_capture_done",
                           "timeout_s": 3.0},
        },
    }
    data.update(overrides)
    return data


def _declarative_missing_window_requirement(**overrides):
    data = {
        "software_id": "decl_test",
        "scene": "decl_missing_window",
        "layout": "single_window",
        "part_id": "part_001",
        "slot": "1.",
        "description": "missing-window failure path",
    }
    data.update(overrides)
    return data


def _bgra_gradient(width, height):
    """Non-black, varied BGRA frame covering the full rect (for fallback tests)."""
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            row += bytes(((x * 7 + y * 3) % 256, (x * 2 + y * 11) % 256,
                          (x * 5 + y * 5 + 40) % 256, 255))
        rows.append(bytes(row))
    return b"".join(rows)


class _DeclarativeTestCase(unittest.TestCase):
    """Temp root + adapter-runner registry snapshot/restore per test."""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        TMP.mkdir(parents=True)
        self.tmp = TMP
        self._registry_snapshot = dict(adapters_module._ADAPTER_RUNNERS)
        self._tk_titles = []
        # The real Tk fixture recipe launches the app with terminate=false so it
        # can close itself and write its real exit code after the capture
        # signal. CPython may emit this benign ResourceWarning when
        # capture_recipe's temporary Popen is collected while the self-exiting
        # app is still finishing; the real-window test asserts the window is
        # gone before teardown, so silence only this known warning per test.
        self._warnings_context = warnings.catch_warnings()
        self._warnings_context.__enter__()
        warnings.filterwarnings(
            "ignore", message=r"subprocess \d+ is still running",
            category=ResourceWarning)

    def tearDown(self):
        try:
            for title in self._tk_titles:
                _close_tk_windows(title)
            shutil.rmtree(self.tmp, ignore_errors=True)
            adapters_module._ADAPTER_RUNNERS.clear()
            adapters_module._ADAPTER_RUNNERS.update(self._registry_snapshot)
        finally:
            self._warnings_context.__exit__(None, None, None)

    def _register(self):
        return register_declarative_recipe_runner()

    def _assert_failure(self, result, error_code, *, empty_evidence=True):
        self.assertIs(result["ok"], False)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], error_code)
        self.assertIsInstance(result["error"], str)
        self.assertTrue(result["error"].strip())
        self.assertIsInstance(result["next_actions"], list)
        self.assertTrue(result["next_actions"], result)
        for action in result["next_actions"]:
            self.assertIsInstance(action, dict)
            self.assertTrue(action.get("action"))
            self.assertTrue(action.get("hint"))
        self.assertTrue(STANDARD_RESULT_KEYS <= set(result),
                        sorted(STANDARD_RESULT_KEYS - set(result)))
        self.assertIsInstance(result["timings"], dict)
        self.assertIn("total_ms", result["timings"])
        self.assertIn("adapter_ms", result["timings"].get("stages", {}))
        if empty_evidence:
            self.assertEqual(result["evidence"], EMPTY_EVIDENCE)
        json.dumps(result, ensure_ascii=False)  # result must stay JSON-safe


# ===========================================================================
# 1. Pure compile / template / descriptor tests (no window, no registration)
# ===========================================================================

class DeclarativeCompileTests(_DeclarativeTestCase):
    def _adapter(self, *, recipe=None, **overrides):
        data = {
            "adapter_id": "compile.tk_demo",
            "adapter_kind": ADAPTER_KIND,
            "software_id": "tk_demo",
            "software_label": "Tk Demo",
            "scene": "tk_single_window",
            "layout": "single_window",
            "version": "0.1.0",
            "recipe": ({"windows": [{"title_contains": "Demo"}]}
                       if recipe is None else recipe),
            "evidence": {"kind": "console", "shot": "demo"},
        }
        data.update(overrides)
        return data

    def _requirement(self, **overrides):
        data = {
            "software_id": "tk_demo",
            "scene": "tk_single_window",
            "layout": "single_window",
            "part_id": "part_007",
            "slot": "1.",
            "description": "Tk 7 * 6 = 42",
        }
        data.update(overrides)
        return data

    def _context(self, **overrides):
        data = {
            "project_dir": str(self.tmp / "project"),
            "source_files": [str(self.tmp / "project" / "demo.py")],
            "input_text": "7 * 6 = 42",
            "interaction_steps": ["focus the window", "capture once"],
        }
        data.update(overrides)
        return data

    def _compile(self, adapter, *, requirement=None, context=None,
                 out_name="out", python_executable=None):
        out_dir = self.tmp / out_name
        request = build_adapter_request(
            adapter,
            self._requirement() if requirement is None else requirement,
            self._context() if context is None else context,
            out_dir)
        plan = compile_declarative_recipe(adapter, request,
                                          python_executable=python_executable)
        return plan, request, out_dir

    # ---- template syntax -------------------------------------------------
    def test_render_template_keeps_native_types_and_does_not_reexpand(self):
        scope = {
            "requirement": {"slot": "1."},
            "context": {
                "title": "literal {{context.title}} text",
                "crop": [1, 2, 300, 200],
                "count": 3,
                "flag": True,
                "nothing": None,
                "project_dir": r"C:\work\demo",
                "source_files": ["a.py", "b.py"],
                "interaction_steps": ["step one", "step two"],
            },
        }
        rendered = render_recipe_template({
            "title": "{{context.title}}",          # whole -> string, not re-expanded
            "label": "slot {{requirement.slot}} count={{context.count}} "
                     "flag={{context.flag}} none={{context.nothing}}",
            "crop": "{{context.crop}}",            # whole -> native list
            "count": "{{context.count}}",          # whole -> native int
            "flag": "{{context.flag}}",            # whole -> native bool
            "nothing": "{{context.nothing}}",      # whole -> native None
            "first_source": "{{context.source_files[0]}}",
            "sources": "{{context.source_files}}",  # whole -> native list
            "steps": "{{context.interaction_steps}}",
            "project": "{{context.project_dir}}",
            "plain": "no placeholders here",
            # dict keys are NOT templated (only values are)
            "{{context.title}}": "{{context.count}}",
        }, scope)

        self.assertEqual(rendered["title"], "literal {{context.title}} text",
                         "rendered user text must not be scanned a second time")
        self.assertEqual(rendered["label"],
                         "slot 1. count=3 flag=true none=")
        self.assertEqual(rendered["crop"], [1, 2, 300, 200])
        self.assertIsInstance(rendered["crop"], list)
        self.assertEqual(rendered["count"], 3)
        self.assertIsInstance(rendered["count"], int)
        self.assertIs(rendered["flag"], True)
        self.assertIsNone(rendered["nothing"])
        self.assertEqual(rendered["first_source"], "a.py")
        self.assertEqual(rendered["sources"], ["a.py", "b.py"])
        self.assertEqual(rendered["steps"], ["step one", "step two"])
        self.assertEqual(rendered["project"], r"C:\work\demo")
        self.assertEqual(rendered["plain"], "no placeholders here")
        # key was left verbatim; its value was rendered as a native int
        self.assertEqual(rendered["{{context.title}}"], 3)

    def test_render_template_errors_are_structured(self):
        scope = {"context": {"present": "x"}, "requirement": {"slot": "1."}}
        cases = [
            "{{context.missing}}",          # missing path
            "{{nope.value}}",               # unknown root
            "{{context}} {{context.missing}}",  # embedded missing
            "{{context.present",            # malformed placeholder
            "prefix }} suffix",             # stray closing braces
            "{{}}",                         # empty placeholder
        ]
        for template in cases:
            with self.subTest(template=template):
                with self.assertRaises(DeclarativeRecipeError) as caught:
                    render_recipe_template(template, scope)
                self.assertEqual(caught.exception.error_code,
                                 "recipe_template_error")
                self.assertTrue(str(caught.exception).strip())
                self.assertTrue(caught.exception.next_actions)
                self.assertIsInstance(caught.exception.details, dict)

    # ---- params mapping --------------------------------------------------
    def test_params_mapping_uses_request_values_defaults_and_runtime(self):
        adapter = self._adapter(
            recipe={
                "launch": [{
                    "command": ["{{params.python}}", "{{params.app_path}}",
                                "{{requirement.slot}}", "{{params.input}}",
                                "{{context.source_files[0]}}"],
                    "wait": True,
                }],
                "windows": [{"title_contains": "{{params.title}}",
                             "crop": "{{params.crop}}"}],
            },
            params={
                "title": "{{context.title}}",
                "app_path": "{{context.app_path}}",
                "input": {"from": "context.input_text", "default": ""},
                "crop": {"from": "context.crop", "default": [0, 0, 320, 200]},
                "python": "{{runtime.python_executable}}",
                "fallback_file": {
                    "from": "context.missing_path",
                    "default": "{{request.out_dir}}/fallback.json",
                },
                "constant": "Tk Demo",
            },
        )
        context = self._context(
            title="Tk {{context.title}} literal",
            app_path=r"C:\apps\tk_demo_app.py",
            source_files=[r"C:\proj\a.py"],
            input_text="9 * 9 = 81",
        )
        out_dir = self.tmp / "params_out"
        plan, request, _ = self._compile(
            adapter, context=context, out_name="params_out",
            python_executable=sys.executable)

        self.assertEqual(plan["params"]["title"], "Tk {{context.title}} literal")
        self.assertEqual(plan["params"]["app_path"], r"C:\apps\tk_demo_app.py")
        self.assertEqual(plan["params"]["input"], "9 * 9 = 81")
        self.assertEqual(plan["params"]["crop"], [0, 0, 320, 200])
        self.assertEqual(plan["params"]["python"], sys.executable)
        self.assertEqual(Path(plan["params"]["fallback_file"]),
                         (out_dir / "fallback.json").resolve())
        self.assertEqual(plan["params"]["constant"], "Tk Demo")

        command = plan["recipe"]["launch"][0]["command"]
        self.assertEqual(command, [sys.executable, r"C:\apps\tk_demo_app.py",
                                   "1.", "9 * 9 = 81", r"C:\proj\a.py"])
        self.assertEqual(plan["recipe"]["windows"][0]["title_contains"],
                         "Tk {{context.title}} literal")
        self.assertEqual(plan["recipe"]["windows"][0]["crop"], [0, 0, 320, 200])
        self.assertEqual(plan["run_observation"]["method"], "launch_wait")
        self.assertEqual(plan["run_observation"]["launch_index"], 0)
        self.assertFalse(out_dir.exists(), "compile must not create out_dir")

        # optional context values fall back to defaults when absent
        context2 = self._context(
            title="T2", app_path=r"C:\apps\demo2.py", source_files=["x.py"])
        context2.pop("input_text")
        plan2, _, _ = self._compile(adapter, context=context2, out_name="p2")
        self.assertEqual(plan2["params"]["input"], "")
        self.assertEqual(plan2["params"]["crop"], [0, 0, 320, 200])

    def test_params_missing_source_without_default_is_template_error(self):
        adapter = self._adapter(params={"x": {"from": "context.does_not_exist"}})
        with self.assertRaises(DeclarativeRecipeError) as caught:
            self._compile(adapter)
        self.assertEqual(caught.exception.error_code, "recipe_template_error")
        self.assertEqual(caught.exception.details.get("param"), "x")
        self.assertTrue(caught.exception.next_actions)

    # ---- shared recipe file / parameterization ---------------------------
    def test_shared_recipe_is_placeholder_only_and_loaded_from_adapter_dir(self):
        text = RECIPE_FILE.read_text(encoding="utf-8")
        for token in ("{{params.app_path}}", "{{params.window_title}}",
                      "{{params.input_text}}", "{{params.crop}}",
                      "{{request.out_dir}}", "{{runtime.python_executable}}"):
            self.assertIn(token, text)
        for forbidden in (str(self.tmp), str(FIXTURE_DIR), str(ROOT),
                          "lab-declarative-tk", "D:\\", "C:\\"):
            self.assertNotIn(forbidden, text,
                             "shared recipe must not hard-code user paths/titles")
        json.loads(text)  # valid JSON object

        def descriptor(**overrides):
            data = {
                "adapter_id": "tk_demo.single_window",
                "adapter_kind": ADAPTER_KIND,
                "software_id": "tk_demo",
                "software_label": "Tk Demo",
                "scene": "tk_single_window",
                "layout": "single_window",
                "version": "0.1.0",
                "adapter_dir": str(FIXTURE_DIR),
                "recipe_path": RECIPE_REL,
                "params": {
                    "app_path": "{{context.app_path}}",
                    "window_title": "{{context.window_title}}",
                    "input_text": {"from": "context.input_text",
                                   "default": "7 * 6 = 42"},
                    "crop": {"from": "context.crop", "default": None},
                },
                "evidence": {
                    "kind": "console",
                    "shot": "tk_demo",
                    "figure": "fig_tk_demo.png",
                    "run_json": "run.json",
                    "run_result": {"file": "run_result.json",
                                   "signal_file": "_capture_done",
                                   "timeout_s": 15},
                },
            }
            data.update(overrides)
            return data

        plan_a, request_a, out_a = self._compile(
            descriptor(),
            context=self._context(
                project_dir=r"C:\one\project",
                app_path=r"C:\one\project\tk_demo_app.py",
                window_title="window-one",
                input_text="1 + 1 = 2",
            ),
            out_name="run_a")
        plan_b, request_b, out_b = self._compile(
            descriptor(),
            context=self._context(
                project_dir=r"C:\two\project",
                app_path=r"C:\two\project\tk_demo_app.py",
                window_title="window-two",
                input_text="6 * 7 = 42",
                crop=[10, 12, 360, 220],
            ),
            out_name="run_b")

        self.assertEqual(plan_a["recipe_path"], str(RECIPE_FILE.resolve()))
        cmd_a = plan_a["recipe"]["launch"][0]["command"]
        cmd_b = plan_b["recipe"]["launch"][0]["command"]
        self.assertEqual(cmd_a[1], r"C:\one\project\tk_demo_app.py")
        self.assertEqual(cmd_b[1], r"C:\two\project\tk_demo_app.py")
        self.assertIn("window-one", cmd_a)
        self.assertIn("window-two", cmd_b)
        self.assertIn("1 + 1 = 2", cmd_a)
        self.assertIn("6 * 7 = 42", cmd_b)
        self.assertIn(str(out_a.resolve()), " ".join(cmd_a))
        self.assertIn(str(out_b.resolve()), " ".join(cmd_b))
        self.assertEqual(plan_a["recipe"]["windows"][0]["title_contains"],
                         "window-one")
        self.assertEqual(plan_b["recipe"]["windows"][0]["title_contains"],
                         "window-two")
        self.assertIsNone(plan_a["recipe"]["windows"][0]["crop"])
        self.assertEqual(plan_b["recipe"]["windows"][0]["crop"],
                         [10, 12, 360, 220])
        self.assertEqual(plan_a["figure_rel"], "fig_tk_demo.png")
        self.assertEqual(plan_b["figure_rel"], "fig_tk_demo.png")
        self.assertEqual(Path(plan_a["figure_path"]).parent, out_a.resolve())
        self.assertEqual(Path(plan_b["figure_path"]).parent, out_b.resolve())
        self.assertEqual(plan_a["run_observation"]["method"], "run_result")
        self.assertEqual(plan_a["run_observation"]["file"], "run_result.json")
        self.assertEqual(plan_a["run_observation"]["signal_file"], "_capture_done")
        self.assertEqual(request_a["context"]["output_dir"], str(out_a.resolve()))
        self.assertEqual(request_b["context"]["output_dir"], str(out_b.resolve()))

    def test_recipe_path_lookup_errors_and_inline_string_path(self):
        base = self._adapter()
        base.pop("recipe")
        base["adapter_dir"] = str(self.tmp)

        missing = dict(base, recipe_path="no_such_recipe.json")
        with self.assertRaises(DeclarativeRecipeError) as caught:
            self._compile(missing)
        self.assertEqual(caught.exception.error_code, "recipe_not_found")
        self.assertIn("no_such_recipe.json", str(caught.exception))
        self.assertTrue(caught.exception.next_actions)

        bad = self.tmp / "bad_recipe.json"
        bad.write_text("{not valid json", encoding="utf-8")
        with self.assertRaises(DeclarativeRecipeError) as caught:
            self._compile(dict(base, recipe_path=bad.name))
        self.assertEqual(caught.exception.error_code, "recipe_invalid")
        self.assertIn("JSON", str(caught.exception))

        non_object = self.tmp / "list_recipe.json"
        non_object.write_text("[]", encoding="utf-8")
        with self.assertRaises(DeclarativeRecipeError) as caught:
            self._compile(dict(base, recipe_path=non_object.name))
        self.assertEqual(caught.exception.error_code, "recipe_invalid")

        both = dict(base, recipe_path=bad.name,
                    recipe={"windows": [{"title_contains": "Demo"}]})
        with self.assertRaises(DeclarativeRecipeError) as caught:
            self._compile(both)
        self.assertEqual(caught.exception.error_code, "invalid_adapter")

        neither = dict(base)
        with self.assertRaises(DeclarativeRecipeError) as caught:
            self._compile(neither)
        self.assertEqual(caught.exception.error_code, "invalid_adapter")

        good = self.tmp / "inline_string_recipe.json"
        good.write_text(json.dumps({
            "windows": [{"title_contains": "Demo"}]
        }), encoding="utf-8")
        plan, _, _ = self._compile(dict(
            base, recipe=good.name,
            evidence={"kind": "console", "shot": "demo", "exit_code": 0,
                      "exit_code_observed": True}))
        self.assertEqual(plan["recipe"]["windows"][0]["title_contains"], "Demo")
        self.assertEqual(plan["recipe_path"], str(good.resolve()))

    # ---- static recipe validation ---------------------------------------
    def test_invalid_recipe_shapes_raise_recipe_invalid(self):
        valid_window = {"title_contains": "Demo"}
        recipes = {
            "windows_missing": {},
            "windows_empty": {"windows": []},
            "windows_not_list": {"windows": "Demo"},
            "two_windows_for_single_window": {
                "windows": [{"title_contains": "A"}, {"title_contains": "B"}]},
            "window_without_locator": {"windows": [{"name": "x"}]},
            "window_not_object": {"windows": ["Demo"]},
            "crop_zero_size": {"windows": [{"title_contains": "A",
                                            "crop": [0, 0, 0, 10]}]},
            "crop_wrong_length": {"windows": [{"title_contains": "A",
                                               "crop": [0, 0, 10]}]},
            "crop_negative": {"windows": [{"title_contains": "A",
                                           "crop": [-1, 0, 10, 10]}]},
            "crop_dict_bad_type": {"windows": [{"title_contains": "A",
                                                "crop": {"x": 0, "y": 0,
                                                         "w": "10", "h": 10}}]},
            "bad_method": {"windows": [{"title_contains": "A",
                                        "method": "telepathy"}]},
            "launch_not_list": {"windows": [valid_window], "launch": {}},
            "launch_without_command": {"windows": [valid_window],
                                       "launch": [{"wait": True}]},
            "launch_command_not_strings": {
                "windows": [valid_window],
                "launch": [{"command": ["python", 3]}]},
            "actions_not_list": {"windows": [valid_window], "actions": "focus"},
            "action_not_object": {"windows": [valid_window], "actions": ["focus"]},
            "unknown_action": {"windows": [valid_window],
                               "actions": [{"type": "teleport"}]},
            "wait_file_without_path": {"windows": [valid_window],
                                       "actions": [{"type": "wait_file"}]},
            "focus_without_target": {"windows": [valid_window],
                                     "actions": [{"type": "focus"}]},
        }
        for name, recipe in recipes.items():
            with self.subTest(case=name):
                adapter = self._adapter(recipe=recipe)
                out_dir = self.tmp / ("invalid_" + name)
                request = build_adapter_request(
                    adapter, self._requirement(), self._context(), out_dir)
                with self.assertRaises(DeclarativeRecipeError) as caught:
                    compile_declarative_recipe(adapter, request)
                self.assertEqual(caught.exception.error_code, "recipe_invalid")
                self.assertTrue(str(caught.exception).strip())
                self.assertTrue(caught.exception.next_actions)
                self.assertFalse(out_dir.exists())

    def test_unsupported_layouts_are_rejected_before_touching_windows(self):
        # declarative recipe cannot honestly produce ide_plus_gui overlap metadata
        adapter = self._adapter(layout="ide_plus_gui")
        out_dir = self.tmp / "gui_layout"
        request = build_adapter_request(
            adapter, self._requirement(layout="ide_plus_gui"),
            self._context(), out_dir)
        with self.assertRaises(DeclarativeRecipeError) as caught:
            compile_declarative_recipe(adapter, request)
        self.assertEqual(caught.exception.error_code, "unsupported_layout")
        hints = " ".join(action.get("hint", "")
                         for action in caught.exception.next_actions)
        self.assertIn("gui-workflow", hints)
        self.assertIn("single_window", hints)
        self.assertFalse(out_dir.exists())

        # evidence kind=gui is also rejected for single_window
        adapter2 = self._adapter()
        adapter2["evidence"] = {"kind": "gui", "shot": "demo"}
        request2 = build_adapter_request(
            adapter2, self._requirement(), self._context(),
            self.tmp / "gui_kind")
        with self.assertRaises(DeclarativeRecipeError) as caught:
            compile_declarative_recipe(adapter2, request2)
        self.assertEqual(caught.exception.error_code, "unsupported_layout")

        self.assertEqual(SUPPORTED_LAYOUTS, ("single_window",))

    def test_run_observation_must_be_explicit_and_is_never_invented(self):
        window = {"windows": [{"title_contains": "Demo"}]}

        def compile_with(evidence=None, recipe=None, **adapter_overrides):
            data = self._adapter(recipe=recipe or window, **adapter_overrides)
            if evidence is None:
                data.pop("evidence")
            else:
                data["evidence"] = evidence
            request = build_adapter_request(
                data, self._requirement(), self._context(),
                self.tmp / "obs_out")
            return compile_declarative_recipe(data, request)

        # nothing declared -> cannot pass verify honestly
        with self.assertRaises(DeclarativeRecipeError) as caught:
            compile_with(evidence=None)
        self.assertEqual(caught.exception.error_code,
                         "run_result_unavailable")
        self.assertTrue(caught.exception.next_actions)
        hints = " ".join(a.get("hint", "") for a in caught.exception.next_actions)
        self.assertIn("run.exit_code", hints)

        # A: run_result file
        plan = compile_with(evidence={
            "kind": "console", "shot": "demo",
            "run_result": {"file": "exit_result.json", "signal_file": "_sig",
                           "timeout_s": 7}})
        obs = plan["run_observation"]
        self.assertEqual(obs["method"], "run_result")
        self.assertEqual(obs["file"], "exit_result.json")
        self.assertEqual(obs["signal_file"], "_sig")
        self.assertEqual(obs["timeout_s"], 7.0)

        # B: wait=true launch observes rc=0
        plan = compile_with(evidence={"kind": "console", "shot": "demo"},
                            recipe={
                                "launch": [{"command": ["python", "-c", "pass"],
                                            "wait": True}],
                                "windows": [{"title_contains": "Demo"}],
                            })
        self.assertEqual(plan["run_observation"]["method"], "launch_wait")
        self.assertEqual(plan["run_observation"]["launch_index"], 0)

        # C: explicit observed values from the caller/context
        plan = compile_with(evidence={
            "kind": "console", "shot": "demo",
            "exit_code": 0, "exit_code_observed": True,
            "exit_code_source": "observed by caller"})
        self.assertEqual(plan["run_observation"]["method"], "declared")
        self.assertEqual(plan["run_observation"]["exit_code"], 0)

        # observed=false is not success
        with self.assertRaises(DeclarativeRecipeError) as caught:
            compile_with(evidence={"kind": "console", "shot": "demo",
                                   "exit_code": 0,
                                   "exit_code_observed": False})
        self.assertEqual(caught.exception.error_code, "run_result_unobserved")

        # a non-zero observed exit code is not success
        with self.assertRaises(DeclarativeRecipeError) as caught:
            compile_with(evidence={"kind": "console", "shot": "demo",
                                   "exit_code": 3,
                                   "exit_code_observed": True})
        self.assertEqual(caught.exception.error_code, "run_exit_nonzero")
        self.assertEqual(caught.exception.details.get("exit_code"), 3)

        # exit_code without exit_code_observed is a descriptor error
        with self.assertRaises(DeclarativeRecipeError) as caught:
            compile_with(evidence={"kind": "console", "shot": "demo",
                                   "exit_code": 0})
        self.assertEqual(caught.exception.error_code, "invalid_adapter")


# ===========================================================================
# 2. Contract / failure tests through the one public entry (Windows)
# ===========================================================================

@unittest.skipUnless(os.name == "nt", "window capture / launch is Windows-only")
class DeclarativeContractFailureTests(_DeclarativeTestCase):
    def _run(self, name, adapter, requirement=None, context=None, **kwargs):
        out_dir = self.tmp / name
        result = run_adapter(
            adapter,
            _declarative_missing_window_requirement()
            if requirement is None else requirement,
            {} if context is None else context,
            out_dir, **kwargs)
        return result, out_dir

    def test_registration_is_explicit_and_enables_the_same_run_adapter_entry(self):
        # Start from an unregistered state regardless of module import order.
        adapters_module._ADAPTER_RUNNERS.pop(ADAPTER_KIND, None)
        self.assertNotIn(ADAPTER_KIND, registered_adapter_kinds())
        self.assertIn("script", registered_adapter_kinds())

        title = "lab-no-such-window-" + uuid.uuid4().hex
        adapter = _declarative_missing_window_adapter(title)

        before, out_before = self._run("registration_before", adapter)
        self._assert_failure(before, "unsupported_adapter_kind")
        self.assertEqual(before["adapter_kind"], ADAPTER_KIND)
        self.assertFalse((out_before / "verification.json").exists())
        self.assertFalse((out_before / "run.json").exists())

        previous = self._register()
        self.assertIsNone(previous)
        self.assertIn(ADAPTER_KIND, registered_adapter_kinds())
        self.assertEqual(registered_adapter_kinds(),
                         tuple(sorted(registered_adapter_kinds())))
        # idempotent: registering again returns the previous runner
        self.assertIs(self._register(), execute_declarative_recipe)

        after, out_after = self._run("registration_after", adapter)
        self._assert_failure(after, "window_not_found")
        self.assertEqual(after["adapter_id"], "decl.missing_window")
        self.assertEqual(after["adapter_kind"], ADAPTER_KIND)
        self.assertEqual(after["software_id"], "decl_test")
        self.assertEqual(after["scene"], "decl_missing_window")
        self.assertIn(title, after["error"])
        self.assertEqual(
            after["details"]["adapter"]["windows"][0]["title_contains"], title)
        self.assertTrue(any("title_contains" in a["hint"]
                            for a in after["next_actions"]))
        self.assertFalse((out_after / "verification.json").exists())
        self.assertFalse((out_after / "run.json").exists())
        self.assertFalse((out_after / "result.json").exists())

    def test_cooperative_timeout_is_adapter_timeout_not_success(self):
        self._register()
        adapter = {
            "adapter_id": "decl.slow_command",
            "adapter_kind": ADAPTER_KIND,
            "software_id": "decl_test",
            "scene": "decl_slow",
            "layout": "single_window",
            "version": "0.1.0",
            "recipe": {
                "launch": [{
                    "command": [sys.executable, "-c",
                                "import time; time.sleep(30)"],
                    "wait": True,
                    "wait_timeout_s": 30,
                }],
                "windows": [{"title_contains": "never-reached"}],
            },
            "evidence": {"kind": "console", "shot": "slow"},
        }
        requirement = _declarative_missing_window_requirement(
            scene="decl_slow", software_id="decl_test")
        started = time.perf_counter()
        result, out_dir = self._run("timeout", adapter, requirement,
                                    {"project_dir": str(self.tmp)},
                                    timeout_s=0.6)
        elapsed = time.perf_counter() - started
        self._assert_failure(result, "adapter_timeout")
        self.assertLess(elapsed, 8.0, "timeout must end promptly")
        self.assertGreaterEqual(elapsed, 0.4)
        self.assertEqual(result["details"]["adapter"]["timeout_s"], 0.6)
        self.assertTrue(any("timeout_s" in a["hint"]
                            for a in result["next_actions"]))
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "verification.json").exists())

    def test_recipe_layout_template_and_run_observation_failures_via_run_adapter(self):
        self._register()
        title = "lab-no-such-window-" + uuid.uuid4().hex
        valid_recipe = {"windows": [{"title_contains": title}]}
        cases = [
            ("recipe_not_found", {
                "adapter_dir": str(self.tmp),
                "recipe_path": "does_not_exist_recipe.json",
                "recipe": None,
            }, None, "recipe_not_found"),
            ("recipe_invalid", {"recipe": {"windows": []}}, None,
             "recipe_invalid"),
            ("template_error", {
                "recipe": {"windows": [
                    {"title_contains": "{{context.no_such_key}}"}]},
                "evidence": {"kind": "console", "shot": "tpl",
                             "run_result": {"file": "run_result.json"}},
            }, None, "recipe_template_error"),
            ("no_run_observation", {
                "recipe": valid_recipe,
                "evidence": {"kind": "console", "shot": "noobs"},
            }, None, "run_result_unavailable"),
            ("unobserved_exit", {
                "recipe": valid_recipe,
                "evidence": {"kind": "console", "shot": "unobs",
                             "exit_code": 0,
                             "exit_code_observed": False},
            }, None, "run_result_unobserved"),
            ("nonzero_exit", {
                "recipe": valid_recipe,
                "evidence": {"kind": "console", "shot": "nz",
                             "exit_code": 2,
                             "exit_code_observed": True},
            }, None, "run_exit_nonzero"),
            ("launch_failed", {
                "recipe": {
                    "launch": [{"command": ["lab-no-such-exe-"
                                            + uuid.uuid4().hex[:8]],
                                "wait": True}],
                    "windows": [{"title_contains": title}],
                },
                "evidence": {"kind": "console", "shot": "launch"},
            }, None, "launch_failed"),
            ("unsupported_layout", {
                "layout": "ide_plus_gui",
                "recipe": valid_recipe,
                "evidence": {"kind": "console", "shot": "gui"},
            }, {"layout": "ide_plus_gui"}, "unsupported_layout"),
        ]
        for name, overrides, requirement_overrides, expected in cases:
            with self.subTest(case=name):
                adapter = _declarative_missing_window_adapter(title)
                adapter.update(overrides)
                requirement = _declarative_missing_window_requirement(
                    **(requirement_overrides or {}))
                result, out_dir = self._run("errors_" + name, adapter,
                                            requirement,
                                            {"project_dir": str(self.tmp)})
                self._assert_failure(result, expected)
                self.assertEqual(result["adapter_id"], "decl.missing_window")
                self.assertEqual(result["adapter_kind"], ADAPTER_KIND)
                self.assertFalse((out_dir / "verification.json").exists())
                self.assertFalse((out_dir / "run.json").exists())
                self.assertFalse((out_dir / "result.json").exists())

        # the unsupported-layout case points at the overlap-capable adapters
        adapter = _declarative_missing_window_adapter(
            title, layout="ide_plus_gui")
        result, _ = self._run(
            "errors_unsupported_layout_hint", adapter,
            _declarative_missing_window_requirement(layout="ide_plus_gui"),
            {"project_dir": str(self.tmp)})
        hints = " ".join(a["hint"] for a in result["next_actions"])
        self.assertIn("gui-workflow", hints)
        self.assertIn("单帧重叠", hints)

    def test_requirement_mismatch_is_the_same_shared_contract(self):
        self._register()
        adapter = _declarative_missing_window_adapter(
            "lab-no-such-window-" + uuid.uuid4().hex)
        result, out_dir = self._run(
            "mismatch", adapter,
            _declarative_missing_window_requirement(layout="ide_plus_gui"),
            {"project_dir": str(self.tmp)})
        self._assert_failure(result, "requirement_mismatch")
        self.assertFalse((out_dir / "run.json").exists())


# ===========================================================================
# 3. Real Tk window end-to-end + DPI fallback + interchangeability
# ===========================================================================

@unittest.skipUnless(os.name == "nt", "real Tk window capture is Windows-only")
class DeclarativeTkEndToEndTests(_DeclarativeTestCase):
    def setUp(self):
        super().setUp()
        self.project = self.tmp / "project"
        self.project.mkdir()
        self.app_path = self.project / "tk_demo_app.py"
        shutil.copyfile(TK_APP, self.app_path)
        self.title = self._new_title("main")

    def _new_title(self, suffix):
        title = "lab-declarative-tk-%s-%s" % (suffix, uuid.uuid4().hex[:10])
        self._tk_titles.append(title)
        return title

    def _adapter(self, **overrides):
        data = {
            "adapter_id": "tk_demo.single_window",
            "adapter_kind": ADAPTER_KIND,
            "software_id": "tk_demo",
            "software_label": "Tk Demo",
            "scene": "tk_single_window",
            "layout": "single_window",
            "version": "0.1.0",
            "software_version": "tk-demo-fixture-1.0",
            "adapter_dir": str(FIXTURE_DIR),
            "recipe_path": RECIPE_REL,
            "params": {
                "app_path": "{{context.app_path}}",
                "window_title": "{{context.window_title}}",
                "input_text": {"from": "context.input_text",
                               "default": "7 * 6 = 42"},
                "crop": {"from": "context.crop", "default": None},
            },
            "evidence": {
                "kind": "console",
                "shot": "tk_demo",
                "figure": "fig_tk_demo.png",
                "run_json": "run.json",
                "run_result": {"file": "run_result.json",
                               "signal_file": "_capture_done",
                               "timeout_s": 15},
            },
        }
        data.update(overrides)
        return data

    def _requirement(self, **overrides):
        data = {
            "software_id": "tk_demo",
            "scene": "tk_single_window",
            "layout": "single_window",
            "part_id": "part_001",
            "slot": "1.",
            "description": "Tk 单窗口演示：7 * 6 = 42",
        }
        data.update(overrides)
        return data

    def _context(self, **overrides):
        data = {
            "project_dir": str(self.project),
            "source_files": [str(self.app_path)],
            "app_path": str(self.app_path),
            "window_title": self.title,
            "input_text": "7 * 6 = 42",
            "interaction_steps": ["focus the Tk demo window", "capture once"],
            "profile_settings": {"fixture": True},
        }
        data.update(overrides)
        return data

    def _run(self, name, *, adapter=None, requirement=None, context=None,
             **kwargs):
        out_dir = self.tmp / name
        result = run_adapter(
            self._adapter() if adapter is None else adapter,
            self._requirement() if requirement is None else requirement,
            self._context() if context is None else context,
            out_dir, **kwargs)
        return result, out_dir

    def _wait_window_gone(self, title, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not list_windows(title):
                return True
            time.sleep(0.05)
        return not list_windows(title)

    # ---- real Tk success -------------------------------------------------
    def test_real_tk_window_end_to_end_passes_existing_verify_strict(self):
        self._register()
        out_dir = self.tmp / "real_tk"
        recipe_dir_before = _dir_snapshot(FIXTURE_DIR / "declarative")
        project_before = _dir_snapshot(self.project)
        app_sha = _sha(self.app_path)

        result = run_adapter(self._adapter(), self._requirement(),
                             self._context(), out_dir, strict=True)

        self.assertIs(result["ok"], True, result.get("error"))
        self.assertEqual(result["status"], "success")
        self.assertIsNone(result["error"])
        self.assertIsNone(result["error_code"])
        self.assertEqual(result["next_actions"], [])
        self.assertEqual(result["adapter_id"], "tk_demo.single_window")
        self.assertEqual(result["adapter_kind"], ADAPTER_KIND)
        self.assertEqual(result["adapter_version"], "0.1.0")
        self.assertEqual(result["software_id"], "tk_demo")
        self.assertEqual(result["scene"], "tk_single_window")
        self.assertEqual(result["layout"], "single_window")
        self.assertEqual(result["slot"], "1.")
        self.assertEqual(result["part_id"], "part_001")
        self.assertEqual(result["software_version"], "tk-demo-fixture-1.0")
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["out_dir"], str(out_dir.resolve()))
        self.assertEqual(result["request_path"], REQUEST_FILENAME)
        self.assertTrue(result["request_id"])
        self.assertTrue(STANDARD_RESULT_KEYS <= set(result))

        # ---- timings (outer stages + inner declarative stages) -----------
        timings = result["timings"]
        self.assertEqual(set(timings["stages"]),
                         {"prepare_ms", "adapter_ms", "verify_ms"})
        self.assertGreater(timings["stages"]["adapter_ms"], 0)
        self.assertGreater(timings["stages"]["verify_ms"], 0)
        self.assertGreaterEqual(timings["total_ms"],
                                timings["stages"]["adapter_ms"])
        adapter_timings = timings["adapter"]
        self.assertIn("total_ms", adapter_timings)
        self.assertTrue({"compile_ms", "capture_ms", "run_result_ms",
                         "evidence_ms"} <= set(adapter_timings["stages"]))
        self.assertGreater(adapter_timings["stages"]["capture_ms"], 0)
        self.assertGreater(adapter_timings["stages"]["run_result_ms"], 0)

        # ---- request file: declarative adapter_kind + request parameters --
        request = _read_json(out_dir / REQUEST_FILENAME)
        self.assertEqual(request["adapter_id"], "tk_demo.single_window")
        self.assertEqual(request["adapter_kind"], ADAPTER_KIND)
        self.assertEqual(request["request_id"], result["request_id"])
        self.assertEqual(request["requirement"], self._requirement())
        self.assertEqual(request["out_dir"], str(out_dir.resolve()))
        self.assertEqual(request["context"]["output_dir"],
                         str(out_dir.resolve()))
        self.assertEqual(request["context"]["project_dir"],
                         str(self.project))
        self.assertEqual(request["context"]["source_files"],
                         [str(self.app_path)])
        self.assertEqual(request["context"]["window_title"], self.title)
        self.assertEqual(request["context"]["input_text"], "7 * 6 = 42")
        self.assertEqual(request["context"]["interaction_steps"],
                         ["focus the Tk demo window", "capture once"])

        # ---- standard evidence artifacts in the evidence directory --------
        expected_files = {
            REQUEST_FILENAME, "run.json", "verification.json",
            "fig_tk_demo.png", "run_result.json",
        }
        present = {p.name for p in out_dir.iterdir() if p.is_file()}
        self.assertTrue(expected_files <= present, present)
        self.assertNotIn("_capture_done", present,
                         "handshake signal file must be cleaned after success")
        self.assertFalse((out_dir / "result.json").exists(),
                         "no pre-gate success result.json may be left behind")

        run = _read_json(out_dir / "run.json")
        self.assertEqual(run["schema_version"], 1)
        self.assertEqual(run["kind"], "console")
        self.assertEqual(run["layout"], "single_window")
        self.assertEqual(run["adapter_id"], "tk_demo.single_window")
        self.assertEqual(run["adapter_kind"], ADAPTER_KIND)
        self.assertEqual(run["request_id"], result["request_id"])
        self.assertEqual(run["software_id"], "tk_demo")
        self.assertEqual(run["scene"], "tk_single_window")
        self.assertEqual(run["slot"], "1.")
        self.assertEqual(run["part_id"], "part_001")
        self.assertEqual(run["project"], str(self.project))
        self.assertEqual(run["requirement"], self._requirement())
        self.assertEqual(run["context"]["window_title"], self.title)
        self.assertEqual(run["context"]["input_text"], "7 * 6 = 42")
        self.assertEqual(run["context"]["interaction_steps"],
                         ["focus the Tk demo window", "capture once"])
        self.assertEqual(run["params"]["window_title"], self.title)
        self.assertEqual(run["params"]["app_path"], str(self.app_path))
        self.assertEqual(run["params"]["input_text"], "7 * 6 = 42")
        self.assertEqual(run["recipe"]["name"], "tk_single_window_demo")
        self.assertEqual(run["recipe"]["path"], str(RECIPE_FILE.resolve()))
        self.assertEqual([a.get("type") for a in run["recipe"]["actions"]],
                         ["focus", "sleep"])
        self.assertEqual(run["recipe"]["windows"][0]["title_contains"],
                         self.title)

        # ---- real window capture, not a synthetic fixture -----------------
        self.assertEqual(run["composites"], [])
        self.assertEqual(len(run["captures"]), 1)
        capture = run["captures"][0]
        self.assertEqual(capture["role"], "ide")
        self.assertEqual(capture["path"], "fig_tk_demo.png")
        figure_path = out_dir / "fig_tk_demo.png"
        self.assertTrue(figure_path.is_file())
        width, height = png_size(figure_path)
        self.assertGreaterEqual(width, 400)
        self.assertGreaterEqual(height, 300)
        self.assertGreaterEqual(figure_path.stat().st_size, 2000)
        self.assertEqual(capture["sha256"], _sha(figure_path))
        self.assertEqual((capture["width"], capture["height"]), (width, height))
        self.assertEqual(capture["bytes"], figure_path.stat().st_size)
        self.assertTrue(str(capture["method"]).startswith(("print", "screen")),
                        capture["method"])
        self.assertGreaterEqual(capture["content_coverage"], 0.88)
        self.assertIsInstance(capture["window"]["hwnd"], int)
        self.assertGreater(capture["window"]["hwnd"], 0)
        self.assertEqual(capture["window"]["title_contains"], self.title)
        self.assertIs(capture["single_frame"], True)
        self.assertIs(capture["composite"], False)
        self.assertIs(capture["overlap_confirmed"], False)
        self.assertIsNone(capture["crop"])
        self.assertEqual((run["windows"][0]["width"],
                          run["windows"][0]["height"]), (width, height))

        # ---- run exit code came from the real Tk mainloop exit ------------
        self.assertEqual(run["run"]["exit_code"], 0)
        self.assertIs(run["run"]["exit_code_observed"], True)
        self.assertFalse(run["run"]["capture_only"])
        self.assertIn("tk_demo_app.py:capture_complete",
                      run["run"]["exit_code_source"])
        self.assertTrue(run["run"]["started_at"])
        self.assertTrue(run["run"]["finished_at"])
        self.assertEqual(run["run"]["result_file"], "run_result.json")
        observed = _read_json(out_dir / "run_result.json")
        self.assertEqual(observed["exit_code"], 0)
        self.assertIs(observed["exit_code_observed"], True)
        self.assertEqual(observed["exit_code_source"],
                         "tk_demo_app.py:capture_complete")
        self.assertEqual(run["run"]["result_file_sha256"],
                         _sha(out_dir / "run_result.json"))

        # ---- source binding + cleanup -------------------------------------
        self.assertEqual(len(run["source_files"]), 1)
        self.assertEqual(run["source_files"][0]["path"], str(self.app_path))
        self.assertEqual(run["source_files"][0]["sha256"], app_sha)
        self.assertIs(run["cleanup"]["temp_files_removed"], True)
        self.assertIs(run["cleanup"]["user_files_restored"], True)
        self.assertTrue(run["cleanup"]["notes"])
        self.assertEqual(_sha(self.app_path), app_sha)

        # ---- canonical result evidence ------------------------------------
        evidence = result["evidence"]
        self.assertEqual(evidence["run_json"], "run.json")
        self.assertEqual(evidence["verification"], "verification.json")
        self.assertEqual(len(evidence["figures"]), 1)
        figure = evidence["figures"][0]
        self.assertEqual(figure["slot"], "1.")
        self.assertEqual(figure["path"], "fig_tk_demo.png")
        self.assertEqual(figure["sha256"], _sha(figure_path))
        self.assertEqual((figure["width"], figure["height"]), (width, height))
        self.assertEqual(figure["layout"], "single_window")
        self.assertIs(figure["single_frame"], True)
        self.assertIs(figure["composite"], False)
        self.assertIs(figure["overlap_confirmed"], False)
        self.assertIsNone(figure["overlap"])
        self.assertEqual(figure["role"], "ide")
        self.assertEqual(figure["shot"], "tk_demo")

        # ---- existing verify.py report written by the unified runner ------
        report = _read_json(out_dir / "verification.json")
        self.assertIs(report["ok"], True, report.get("errors"))
        self.assertIs(report["strict"], True)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["kind"], "console")
        self.assertIs(report["checks"]["raw_captures_present"], True)
        self.assertIs(report["checks"]["exit_code_zero_and_observed"], True)
        self.assertIs(report["checks"]["cleanup_acknowledged"], True)
        self.assertEqual(report["summary"]["raw_ide"], 1)
        self.assertEqual(report["summary"]["composites"], 0)

        # verify.py accepts the manifest independently (no second validator)
        independent = subprocess.run(
            [sys.executable, str(VERIFY_SCRIPT), "--manifest",
             str(out_dir / "run.json"), "--require-review", "--strict"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(independent.returncode, 0, independent.stderr)
        independent_report = json.loads(independent.stdout)
        self.assertIs(independent_report["ok"], True)
        self.assertEqual(independent_report["errors"], [])

        # ---- the real Tk window closed itself after the capture signal -----
        self.assertTrue(self._wait_window_gone(self.title),
                        "Tk demo window should exit after capture_complete")

        # ---- no writes outside out_dir (project / shared recipe unchanged) -
        self.assertEqual(_dir_snapshot(self.project), project_before)
        self.assertEqual(_dir_snapshot(FIXTURE_DIR / "declarative"),
                         recipe_dir_before)

    # ---- crop / output dimensions ----------------------------------------
    def test_real_tk_crop_changes_output_but_still_passes_gate(self):
        self._register()
        full_title = self._new_title("full")
        crop_title = self._new_title("crop")

        full, full_dir = self._run(
            "tk_full", context=self._context(window_title=full_title),
            strict=True)
        self.assertIs(full["ok"], True, full.get("error"))
        full_w, full_h = png_size(full_dir / "fig_tk_demo.png")
        full_sha = _sha(full_dir / "fig_tk_demo.png")
        full_run = _read_json(full_dir / "run.json")
        self.assertIsNone(full_run["captures"][0]["crop"])

        crop_rect = [20, 16, 430, 280]
        cropped, crop_dir = self._run(
            "tk_cropped",
            context=self._context(window_title=crop_title, crop=crop_rect),
            strict=True)
        self.assertIs(cropped["ok"], True, cropped.get("error"))
        crop_w, crop_h = png_size(crop_dir / "fig_tk_demo.png")
        self.assertEqual((crop_w, crop_h), (430, 280))
        self.assertGreater(full_w, crop_w)
        self.assertGreater(full_h, crop_h)
        self.assertNotEqual(_sha(crop_dir / "fig_tk_demo.png"), full_sha)
        self.assertEqual(cropped["evidence"]["figures"][0]["width"], 430)
        self.assertEqual(cropped["evidence"]["figures"][0]["height"], 280)
        self.assertIs(cropped["evidence"]["figures"][0]["single_frame"], True)
        self.assertIs(cropped["evidence"]["figures"][0]["composite"], False)

        crop_run = _read_json(crop_dir / "run.json")
        capture = crop_run["captures"][0]
        self.assertEqual(capture["crop"], crop_rect)
        self.assertEqual((capture["width"], capture["height"]), (430, 280))
        self.assertEqual(crop_run["windows"][0]["crop"], crop_rect)
        self.assertEqual(capture["sha256"], _sha(crop_dir / "fig_tk_demo.png"))
        report = _read_json(crop_dir / "verification.json")
        self.assertIs(report["ok"], True, report.get("errors"))
        self.assertEqual(report["warnings"], [])
        self.assertTrue(self._wait_window_gone(full_title))
        self.assertTrue(self._wait_window_gone(crop_title))

    # ---- evidence gate failure comes from the existing verify.py ---------
    def test_real_tk_gate_failure_is_structured_and_not_success(self):
        self._register()
        bad_title = self._new_title("tiny")
        tiny = [0, 0, 120, 80]
        result, out_dir = self._run(
            "tk_gate_fail",
            context=self._context(window_title=bad_title, crop=tiny))

        self._assert_failure(result, "verification_failed",
                             empty_evidence=False)
        self.assertEqual(result["adapter_id"], "tk_demo.single_window")
        self.assertEqual(result["adapter_kind"], ADAPTER_KIND)
        self.assertIn("verify.py", result["error"])
        self.assertIn("过小", result["error"])
        self.assertEqual(result["evidence"]["run_json"], "run.json")
        self.assertEqual(result["evidence"]["verification"],
                         "verification.json")
        self.assertEqual(result["evidence"]["figures"], [])
        self.assertIs(result["details"]["verification"]["ok"], False)

        # capture itself succeeded (real Tk window, 120x80 crop) ...
        run = _read_json(out_dir / "run.json")
        self.assertEqual(run["captures"][0]["crop"], tiny)
        self.assertEqual((run["captures"][0]["width"],
                          run["captures"][0]["height"]), (120, 80))
        self.assertEqual(png_size(out_dir / "fig_tk_demo.png"), (120, 80))
        # ... but the existing gate rejected it, so the final result is failed.
        report = _read_json(out_dir / "verification.json")
        self.assertIs(report["ok"], False)
        self.assertTrue(any("过小" in e for e in report["errors"]),
                        report["errors"])
        self.assertFalse((out_dir / "result.json").exists(),
                         "gate failure must not leave a pre-gate ok=true result")
        self.assertTrue(any("verify" in a["hint"].lower()
                            or "verification.json" in a["hint"]
                            for a in result["next_actions"]))
        self.assertTrue(self._wait_window_gone(bad_title))

    # ---- DPI partial-PrintWindow fallback is reused (simulated window) ----
    def test_partial_printwindow_auto_falls_back_through_capture_recipe(self):
        self._register()
        width, height = 420, 260
        partial = bytearray(width * height * 4)
        # Only a 100x60 top-left region is painted -> coverage ~0.055 (< 0.88).
        for y in range(60):
            for x in range(100):
                i = (y * width + x) * 4
                partial[i:i + 4] = bytes((200, 120, 40, 255))
        full = _bgra_gradient(width, height)
        title = "lab-sim-partial-" + uuid.uuid4().hex[:10]
        source = self.tmp / "sim_source.py"
        source.write_text("print('3 + 5 = 8')\n", encoding="utf-8")
        adapter = {
            "adapter_id": "decl.simulated_fallback",
            "adapter_kind": ADAPTER_KIND,
            "software_id": "sim_soft",
            "software_label": "Simulated Window",
            "scene": "sim_single_window",
            "layout": "single_window",
            "version": "0.1.0",
            "recipe": {
                "launch": [{
                    "command": [sys.executable, "-c", "print('sim run ok')"],
                    "wait": True,
                    "wait_timeout_s": 20,
                }],
                "windows": [{"name": "sim", "title_contains": title,
                             "method": "auto"}],
            },
            "evidence": {"kind": "console", "shot": "sim",
                         "figure": "fig_sim.png"},
        }
        requirement = {
            "software_id": "sim_soft", "scene": "sim_single_window",
            "layout": "single_window", "part_id": "part_009", "slot": "2.",
            "description": "simulated DPI fallback window",
        }
        context = {"project_dir": str(self.tmp),
                   "source_files": [str(source)]}
        out_dir = self.tmp / "sim_fallback"
        fake_windows = [{
            "hwnd": 4242, "title": title, "pid": 4242,
            "rect": [0, 0, width, height], "width": width, "height": height,
        }]
        with patch("core.screenshots.find_windows",
                   return_value=fake_windows) as find_mock, \
                patch("core.screenshots._window_rect",
                      return_value=[0, 0, width, height]), \
                patch("core.win_capture.grab_window",
                      return_value=bytes(partial)) as print_mock, \
                patch("core.screenshots._capture_window_screen",
                      return_value=full) as screen_mock:
            result = run_adapter(adapter, requirement, context, out_dir,
                                 strict=True)

        self.assertIs(result["ok"], True, result.get("error"))
        self.assertEqual(result["adapter_kind"], ADAPTER_KIND)
        self.assertEqual(result["evidence"]["figures"][0]["path"], "fig_sim.png")
        self.assertEqual(png_size(out_dir / "fig_sim.png"), (width, height))
        run = _read_json(out_dir / "run.json")
        capture = run["captures"][0]
        self.assertTrue(capture["method"].startswith(
            "screen(auto:partial_content_"), capture["method"])
        self.assertTrue(str(capture["fallback_reason"]).startswith(
            "partial_content_"), capture["fallback_reason"])
        self.assertGreaterEqual(capture["content_coverage"], 0.88)
        self.assertEqual(capture["window"]["hwnd"], 4242)
        self.assertEqual(run["run"]["exit_code"], 0)
        self.assertIs(run["run"]["exit_code_observed"], True)
        self.assertEqual(run["run"]["exit_code_source"],
                         "recipe.launch[0].wait")
        self.assertIs(run["cleanup"]["temp_files_removed"], True)
        self.assertIs(run["cleanup"]["user_files_restored"], True)
        report = _read_json(out_dir / "verification.json")
        self.assertIs(report["ok"], True, report.get("errors"))
        self.assertEqual(report["warnings"], [])
        # the fallback primitives were reused, not re-implemented
        self.assertEqual(print_mock.call_count, 1)
        self.assertEqual(screen_mock.call_count, 1)
        self.assertEqual(find_mock.call_count, 1)
        self.assertTrue(self._wait_window_gone(title, timeout=0.2),
                        "simulated window never existed; nothing should linger")

    # ---- declarative and script adapters are interchangeable --------------
    def test_declarative_and_script_adapters_share_one_contract(self):
        self._register()
        script_adapter = {
            "adapter_id": "fixture.ide_plus_gui_calc",
            "adapter_kind": "script",
            "entry": str(SCRIPT_FIXTURE),
            "software_id": "fixture_ide",
            "software_label": "Fixture IDE",
            "scene": "fixture_calc_overlap",
            "layout": "ide_plus_gui",
            "version": "1.0.0",
        }
        script_requirement = {
            "software_id": "fixture_ide",
            "scene": "fixture_calc_overlap",
            "layout": "ide_plus_gui",
            "part_id": "part_001",
            "slot": "1.",
            "description": "计算器 3+5=8",
        }
        script_context = {
            "project_dir": str(self.project),
            "source_files": [],
            "input_text": "3+5",
            "interaction_steps": ["输入 3 + 5", "按 ="],
            "profile_settings": {"fixture": True},
        }

        script_out = self.tmp / "script_success"
        script_result = run_adapter(script_adapter, script_requirement,
                                    script_context, script_out)
        declarative_result, decl_out = self._run("decl_success")

        self.assertIs(script_result["ok"], True, script_result.get("error"))
        self.assertIs(declarative_result["ok"], True,
                      declarative_result.get("error"))
        # Same invocation signature, same canonical envelope, same evidence keys;
        # only metadata (adapter_kind / adapter_id) differs.
        self.assertEqual(set(script_result), set(declarative_result))
        self.assertTrue(STANDARD_RESULT_KEYS <= set(declarative_result))
        self.assertEqual(set(script_result["evidence"]),
                         set(declarative_result["evidence"]))
        self.assertEqual(set(script_result["timings"]["stages"]),
                         set(declarative_result["timings"]["stages"]))
        self.assertEqual(script_result["adapter_kind"], "script")
        self.assertEqual(declarative_result["adapter_kind"], ADAPTER_KIND)
        self.assertEqual(script_result["status"], "success")
        self.assertEqual(declarative_result["status"], "success")
        self.assertEqual(script_result["error_code"], None)
        self.assertEqual(declarative_result["error_code"], None)
        self.assertEqual(script_result["next_actions"], [])
        self.assertEqual(declarative_result["next_actions"], [])
        self.assertTrue((script_out / "run.json").is_file())
        self.assertTrue((decl_out / "run.json").is_file())
        self.assertTrue((script_out / "verification.json").is_file())
        self.assertTrue((decl_out / "verification.json").is_file())

        # Same error envelope shape for structured failures of both kinds.
        script_fail_req = dict(script_requirement, fixture_mode="adapter_failure")
        script_failure = run_adapter(script_adapter, script_fail_req,
                                     script_context, self.tmp / "script_failure")
        missing_adapter = _declarative_missing_window_adapter(
            "lab-no-such-window-" + uuid.uuid4().hex)
        decl_failure = run_adapter(
            missing_adapter, _declarative_missing_window_requirement(),
            {"project_dir": str(self.project)}, self.tmp / "decl_failure")

        self._assert_failure(script_failure, "fixture_refused")
        self._assert_failure(decl_failure, "window_not_found")
        self.assertEqual(set(script_failure), set(decl_failure))
        for failure in (script_failure, decl_failure):
            self.assertTrue(failure["next_actions"])
            self.assertIsInstance(failure["error"], str)
            self.assertTrue(failure["error"].strip())
            self.assertEqual(failure["evidence"], EMPTY_EVIDENCE)
            self.assertIn("adapter_ms", failure["timings"]["stages"])


if __name__ == "__main__":
    unittest.main()
