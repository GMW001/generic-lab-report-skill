# -*- coding: utf-8 -*-
"""Ticket 10: Code::Blocks 17 旧截图迁移为 ``ported`` 脚本适配器。

不启动真实 Code::Blocks，也不触碰桌面/CUA：

* 描述符 / 记忆元数据：明确 ``status=ported``、``verified=False``，不含任何
  verified 宣称；复用 ``core.codeblocks`` 的旧实现说明保留在 legacy_baseline。
* 成功路径：通过 ticket 01 的**统一 run_adapter** 启动本模块脚本入口
  （``--request`` / ``--out-dir``），由测试双 ``simulated_capture.py`` 模拟
  ``core.codeblocks.compile_and_capture``（参数/输入真实传递），再走**现有**
  ``integrations/ide-run-capture/scripts/verify.py`` 门禁。覆盖 compact /
  overlap 两种旧版式和多个 job / 输入映射。
* 失败路径：缺 Code::Blocks 17（真实子进程 + 显式空 cb_dir）、编译失败、
  程序退出码非 0、退出码未观测、缺截图、非法参数。全部结构化、不误判成功。
* 无 CUA：适配器不 import 任何 CUA/桌面自动化模块。

``simulated_capture.py`` 生成的 PNG 是**合成测试图**，仅用于证明契约/证据
转换；它们不是真实 Code::Blocks 截图，不能作为真实验收证据。真实环境复验
（并按 ticket 06 升级 verified）仍是未完成项，见 descriptor.known_limitations。
"""
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.screenshot_adapters import (  # noqa: E402
    AdapterContractError,
    build_adapter_request,
    run_adapter,
)
import core.screenshot_codeblocks_adapter as cba  # noqa: E402

SIMULATOR = (ROOT / "tests" / "fixtures" / "screenshot_codeblocks"
             / "simulated_capture.py")
VERIFY_SCRIPT = (ROOT / "integrations" / "ide-run-capture" / "scripts"
                 / "verify.py")
TMP_NAME = "_codeblocks_adapter_tmp"


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _assert_no_verified_claim(testcase, value, path="root"):
    """Recursively assert no metadata claims verified=true / a verification date."""
    if isinstance(value, dict):
        if "verified" in value:
            testcase.assertIs(value["verified"], False,
                              "%s.verified 必须为 false" % path)
        for key in ("verified_on", "verified_at", "verification_date"):
            if key in value:
                testcase.assertIsNone(value[key], "%s.%s 必须为 null" % (path, key))
        for key, child in value.items():
            _assert_no_verified_claim(testcase, child, "%s.%s" % (path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _assert_no_verified_claim(testcase, child,
                                      "%s[%d]" % (path, index))


class _CodeBlocksTestBase(unittest.TestCase):
    """Shared temp root + fake Code::Blocks directory (no real installs)."""

    def setUp(self):
        self.tmp = ROOT / "tests" / TMP_NAME
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.src = self.tmp / "project_src"
        self.src.mkdir()
        (self.src / "calc.cpp").write_text(
            '#include <iostream>\nint main(){ int a=3,b=5; '
            'std::cout << a+b << "\\n"; return 0; }\n', encoding="utf-8")
        (self.src / "first.cpp").write_text(
            'int main(){ return 0; }\n// first program\n', encoding="utf-8")
        (self.src / "second.cpp").write_text(
            'int main(){ return 0; }\n// second program\n', encoding="utf-8")
        self.cb = self._make_fake_codeblocks(self.tmp / "cb_fake")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- builders ---------------------------------------------------------
    @staticmethod
    def _make_fake_codeblocks(root):
        root = Path(root)
        (root / "MinGW" / "bin").mkdir(parents=True)
        (root / "codeblocks17.exe").write_bytes(b"")
        (root / "cb_console_runner.exe").write_bytes(b"")
        (root / "MinGW" / "bin" / "g++.exe").write_bytes(b"")
        return root

    def _adapter(self, style="compact"):
        return cba.build_adapter_descriptor(style)

    def _requirement(self, style="compact", **overrides):
        data = {
            "software_id": cba.SOFTWARE_ID,
            "scene": cba._STYLE_DATA[style]["scene"],
            "layout": cba.LAYOUT,
            "part_id": "part_001",
            "slot": "1.",
            "description": "运行 calc 并截图",
        }
        data.update(overrides)
        return data

    def _context(self, **overrides):
        data = {
            "project_dir": str(self.src),
            "src_dir": str(self.src),
            "source_files": [str(self.src / "calc.cpp")],
            "input_text": "3 5",
            "cb_dir": str(self.cb),
            "mingw_dir": str(self.cb / "MinGW"),
        }
        data.update(overrides)
        return data

    def _raw_request(self, context=None, requirement=None, style="compact"):
        return {
            "schema_version": 1,
            "request_id": "test-request",
            "adapter_id": self._adapter(style)["adapter_id"],
            "adapter_kind": "script",
            "requirement": (self._requirement(style)
                            if requirement is None else requirement),
            "context": (self._context() if context is None else context),
            "out_dir": str(self.tmp / "raw_out"),
        }

    # ---- unified runner helper -------------------------------------------
    def _run_adapter(self, style="compact", *, out_name=None,
                     context=None, requirement=None, mode="success",
                     adapter=None, **kwargs):
        out_name = out_name or ("out_" + style)
        out_dir = self.tmp / out_name
        env = {
            cba.CAPTURE_BACKEND_ENV: str(SIMULATOR),
            "SCREENSHOT_CODEBLOCKS_SIM_MODE": mode,
        }
        result = run_adapter(
            adapter or self._adapter(style),
            self._requirement(style) if requirement is None else requirement,
            self._context() if context is None else context,
            out_dir,
            timeout_s=120,
            env=env,
            **kwargs)
        return result, out_dir

    def _sim_record(self, out_dir):
        return _read_json(Path(out_dir) / "legacy" / "shots"
                          / "_simulation_call.json")

    def _snapshot_outside(self, out_dir):
        out_dir = Path(out_dir).resolve()
        snapshot = {}
        for item in sorted(self.tmp.rglob("*")):
            if not item.is_file():
                continue
            try:
                item.resolve().relative_to(out_dir)
            except ValueError:
                pass
            else:
                continue
            snapshot[item.relative_to(self.tmp).as_posix()] = _sha(item)
        return snapshot

    def _assert_failure(self, result, error_code):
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
        self.assertEqual(result["evidence"],
                         {"run_json": None, "figures": [],
                          "verification": None})
        self.assertTrue(any("ported" in item for item in result["warnings"]),
                        result["warnings"])
        self.assertIn("total_ms", result["timings"])
        for key in ("ok", "status", "error", "error_code", "next_actions",
                    "evidence", "adapter_id", "software_id", "scene",
                    "timings", "warnings"):
            self.assertIn(key, result)
        # no verified claim on failure either (canonical envelope has no
        # top-level verified field; the ported version + warning carry it)
        self.assertIsNot(result.get("verified"), True)
        self.assertIn("ported", result["adapter_version"])
        self.assertTrue(any("ported" in w for w in result["warnings"]))


class CodeBlocksDescriptorTests(_CodeBlocksTestBase):
    def test_descriptors_are_port_script_adapters_reusing_legacy_modules(self):
        for style in ("compact", "overlap"):
            with self.subTest(style=style):
                descriptor = self._adapter(style)
                self.assertEqual(descriptor["adapter_kind"], "script")
                self.assertEqual(descriptor["status"], "ported")
                self.assertIs(descriptor["ported"], True)
                self.assertIs(descriptor["verified"], False)
                self.assertIsNone(descriptor["verified_on"])
                self.assertIsNone(descriptor["verified_at"])
                self.assertIs(descriptor["revalidation_required"], True)
                self.assertEqual(descriptor["lifecycle"]["status"], "ported")
                self.assertIs(descriptor["lifecycle"]["verified"], False)
                self.assertEqual(descriptor["verification"]["status"], "ported")
                self.assertIs(
                    descriptor["verification"]["revalidated_under_new_contract"],
                    False)
                self.assertIs(descriptor["revalidation"]["required"], True)
                self.assertIs(descriptor["revalidation"]["verified"], False)

                self.assertIn("ported", descriptor["version"])
                self.assertEqual(descriptor["version"], cba.ADAPTER_VERSION)
                self.assertEqual(descriptor["software_id"], "codeblocks17")
                self.assertIn("Code::Blocks 17", descriptor["software_label"])
                self.assertEqual(descriptor["layout"], cba.LAYOUT)
                self.assertEqual(descriptor["scene"],
                                 cba._STYLE_DATA[style]["scene"])
                self.assertEqual(
                    descriptor["adapter_id"],
                    cba._STYLE_DATA[style]["adapter_id"])
                self.assertEqual(descriptor["entry"], str(cba.ADAPTER_SCRIPT))
                self.assertTrue(Path(descriptor["entry"]).is_file())
                self.assertIn("compile_and_capture",
                              " ".join(descriptor["capabilities"]))
                self.assertIn("programmatic_capture_no_cua",
                              descriptor["capabilities"])

                # legacy baseline: migrated vs not revalidated are both explicit
                baseline = descriptor["legacy_baseline"]
                migrated = "\n".join(baseline["migrated"])
                pending = "\n".join(baseline["not_migrated_or_not_revalidated"])
                for token in ("compile_codeblocks.py", "capture_results.py",
                              "compact", "overlap", "cb_console_runner",
                              "taskkill /IM", "core/codeblocks.py"):
                    self.assertIn(token, migrated)
                self.assertIn("真实", pending)
                self.assertIn("Code::Blocks 17", pending)
                self.assertIn("raw_ide", pending)
                self.assertIn("verified", pending)

                limitations = "\n".join(descriptor["known_limitations"])
                for token in ("ported", "Code::Blocks 17", "raw_ide",
                              "raw_app", "bundle_evidence.py", "single_window",
                              "ASCII", "Process returned 0"):
                    self.assertIn(token, limitations)
                self.assertEqual(descriptor["reference_samples"], [])
                self.assertEqual(descriptor["memory_source"], "builtin")
                self.assertEqual(descriptor["provenance"]["origin"],
                                 "pdsu-lab-report")
                self.assertIn("compile_codeblocks.py",
                              " ".join(descriptor["provenance"]["legacy_scripts"]))
                for key in ("source", "jobs", "inputs", "slots", "cb_dir",
                            "mingw_dir", "bin_dir", "style"):
                    self.assertIn(key, descriptor["parameters"])
                self.assertEqual(descriptor["defaults"]["style"], style)
                self.assertIs(descriptor["verification"]["real_run_under_new_contract"],
                              False)

                # JSON-serialisable and directly usable with ticket 01 builder
                self.assertEqual(json.loads(json.dumps(descriptor)), descriptor)
                request = build_adapter_request(
                    descriptor, {"slot": "1.", "part_id": "p1"}, {},
                    self.tmp / "descriptor_req_out")
                self.assertEqual(request["adapter_kind"], "script")
                self.assertEqual(request["adapter_id"], descriptor["adapter_id"])
                self.assertEqual(request["requirement"]["software_id"],
                                 "codeblocks17")
                self.assertEqual(request["requirement"]["scene"],
                                 descriptor["scene"])
                self.assertEqual(request["requirement"]["layout"],
                                 "single_window")
                self.assertFalse((self.tmp / "descriptor_req_out").exists(),
                                 "build_adapter_request must stay pure")
                _assert_no_verified_claim(self, descriptor)

        compact = self._adapter("compact")
        overlap = self._adapter("overlap")
        self.assertNotEqual(compact["adapter_id"], overlap["adapter_id"])
        self.assertNotEqual(compact["scene"], overlap["scene"])

        # requirement identity is still validated by the ticket-01 contract
        with self.assertRaises(AdapterContractError) as ctx:
            build_adapter_request(
                compact, self._requirement("overlap"), {},
                self.tmp / "mismatch_out")
        self.assertEqual(ctx.exception.error_code, "requirement_mismatch")

    def test_memory_entries_carry_ported_card_without_verified_claims(self):
        entries = cba.list_memory_entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual({e["adapter_id"] for e in entries},
                         {self._adapter("compact")["adapter_id"],
                          self._adapter("overlap")["adapter_id"]})
        for entry in entries:
            with self.subTest(adapter_id=entry["adapter_id"]):
                self.assertEqual(entry["status"], "ported")
                self.assertIs(entry["ported"], True)
                self.assertIs(entry["verified"], False)
                self.assertIsNone(entry["verification_date"])
                self.assertIsNone(entry["verified_on"])
                self.assertEqual(entry["source"], "builtin")
                self.assertEqual(entry["layout"], "single_window")
                self.assertIn("ported", entry["version"])
                self.assertEqual(entry["reference_samples"], [])
                self.assertIs(entry["revalidation_required"], True)
                self.assertIs(entry["requires_revalidation"], True)
                self.assertTrue(entry["what_it_does"])
                self.assertTrue(entry["known_limitations"])
                self.assertEqual(entry["provenance"]["origin"],
                                 "pdsu-lab-report")
                self.assertEqual(entry["adapter"]["status"], "ported")
                # ticket-04 memory store compatible top-level invocation keys
                self.assertEqual(entry["entry"], str(cba.ADAPTER_SCRIPT))
                self.assertEqual(entry["adapter_kind"], "script")
                self.assertTrue(Path(entry["adapter_dir"]).is_dir())
                self.assertTrue(entry["description"])
                self.assertEqual(entry["scene_label"],
                                 entry["adapter"]["scene_label"])
                self.assertEqual(entry["description"],
                                 entry["adapter"]["description"])

                card = entry["memory_card"]
                self.assertEqual(card["status"], "ported")
                self.assertIsNone(card["verification_date"])
                self.assertIsNone(card["reference_sample"])
                text = "\n".join(card["summary_lines"])
                self.assertIn("ported", text)
                self.assertIn("未", text)
                self.assertIn("复验", text)
                self.assertIn("Code::Blocks 17", text)
                self.assertIn("参考样张：无", text)
                self.assertIn("raw_ide", text)
                _assert_no_verified_claim(self, entry)

        self.assertEqual(cba.memory_entries(), entries)
        written = cba.write_memory_entry(self.tmp / "memory_compact.json",
                                         "compact")
        self.assertEqual(_read_json(written)["status"], "ported")
        desc_path = cba.write_adapter_descriptor(
            self.tmp / "adapter_overlap.json", "overlap")
        written_desc = _read_json(desc_path)
        self.assertEqual(written_desc["status"], "ported")
        self.assertEqual(written_desc["adapter_id"],
                         "codeblocks17.console_overlap")

    def test_memory_entry_integrates_with_screenshot_memory_and_runs(self):
        """The ticket-04 store can match the ported entry and resolve it."""
        from core.screenshot_memory import (
            match_memory, memory_card, resolve_adapter_descriptor,
        )

        root = self.tmp / "builtin_memory"
        root.mkdir()
        (root / "index.json").write_text(json.dumps({
            "schema_version": 1,
            "entries": cba.memory_entries(),
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        matches = match_memory("codeblocks17", "console_compact",
                               roots=[("builtin", root)])
        self.assertEqual(len(matches), 1)
        entry = matches[0]
        self.assertEqual(entry["status"], "ported")
        self.assertEqual(entry["source"], "builtin")
        self.assertIsNone(entry["verified_at"])
        self.assertIsNone(entry["verified_on"])
        card = memory_card(entry)
        self.assertEqual(card["status"], "ported")
        self.assertIn("已迁移", card["status_label"])
        self.assertIn("Code::Blocks 17", card["software_label"])
        self.assertIn("验证时间：未记录", card["card_text"])
        self.assertIn("已知限制", card["card_text"])
        self.assertEqual(card["reference_samples"], [])
        self.assertEqual(card["layout"], "single_window")

        # requirement-level match keys (software_id + scene), not version
        self.assertEqual(
            len(match_memory("codeblocks17", "console_overlap",
                             roots=[("builtin", root)])), 1)
        self.assertEqual(
            match_memory("pycharm", "console_compact",
                         roots=[("builtin", root)]), [])

        # memory entry -> ticket-01 descriptor (store-only keys stripped)
        desc = resolve_adapter_descriptor(entry)
        self.assertNotIn("_root", desc)
        self.assertNotIn("source", desc)
        self.assertEqual(desc["adapter_id"], "codeblocks17.console_compact")
        self.assertIs(desc["ported"], True)
        self.assertIs(desc["verified"], False)
        self.assertTrue(Path(desc["entry"]).is_absolute())
        self.assertTrue(Path(desc["adapter_dir"]).is_absolute())
        self.assertEqual(Path(desc["entry"]).resolve(),
                         cba.ADAPTER_SCRIPT.resolve())

        out_dir = self.tmp / "out_from_memory"
        result = run_adapter(
            desc, self._requirement("compact"), self._context(), out_dir,
            timeout_s=120,
            env={cba.CAPTURE_BACKEND_ENV: str(SIMULATOR),
                 "SCREENSHOT_CODEBLOCKS_SIM_MODE": "success"})
        self.assertIs(result["ok"], True, result.get("error"))
        self.assertTrue(any("ported" in w for w in result["warnings"]))
        self.assertIs(_read_json(out_dir / "verification.json")["ok"], True)
        self.assertEqual(_read_json(out_dir / "run.json")["adapter_status"],
                         "ported")

        # relative paths for the shipped builtin index
        builtin = cba.builtin_memory_entries()
        self.assertEqual(len(builtin), 2)
        for row in builtin:
            self.assertEqual(row["entry"], "screenshot_codeblocks_adapter.py")
            self.assertEqual(row["adapter_dir"], "../../core")
            self.assertEqual(row["status"], "ported")
            self.assertIs(row["verified"], False)
            fake_root = cba.ROOT / "screenshot_memory" / "builtin"
            resolved = resolve_adapter_descriptor(
                dict(row, _root=str(fake_root), source="builtin"))
            self.assertEqual(Path(resolved["entry"]).resolve(),
                             cba.ADAPTER_SCRIPT.resolve())
            self.assertEqual(Path(resolved["adapter_dir"]).resolve(),
                             cba.CORE_DIR.resolve())

    def test_unknown_style_is_rejected_and_scene_alias_is_accepted(self):
        with self.assertRaises(ValueError):
            cba.build_adapter_descriptor("not-a-style")
        with self.assertRaises(ValueError):
            cba.build_memory_entry("not-a-style")
        alias = cba.build_adapter_descriptor("console_overlap")
        self.assertEqual(alias["adapter_id"], "codeblocks17.console_overlap")

    def test_adapter_module_imports_no_cua_or_desktop_automation(self):
        source = Path(cba.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        forbidden = {"cua", "pyautogui", "pywinauto", "uiautomation",
                     "win32gui", "win32api", "win32con", "win_capture",
                     "comtypes", "PIL"}
        self.assertFalse(imported & forbidden,
                         "适配器不应 import CUA/桌面自动化：%s"
                         % sorted(imported & forbidden))
        # The regular path is a script adapter: subprocess + module reuse, no CUA.
        self.assertIn("argparse", imported)


class CodeBlocksParameterTests(_CodeBlocksTestBase):
    def _params(self, context, *, requirement=None, style="compact",
                out_name="params_out"):
        requirement = self._requirement(style) if requirement is None else requirement
        request = build_adapter_request(
            self._adapter(style), requirement, context, self.tmp / out_name)
        return cba.resolve_capture_parameters(request, style,
                                              self.tmp / out_name)

    def test_parameters_resolve_from_request_context_without_hardcoded_paths(self):
        params = self._params(self._context())
        self.assertEqual(params["style"], "compact")
        self.assertEqual(params["src_dir"], str(self.src.resolve()))
        self.assertEqual(params["names"], ["calc"])
        self.assertEqual(params["inputs"], {"calc": "3 5"})
        self.assertEqual(params["legacy_jobs"], ["calc=3 5"])
        self.assertEqual(params["jobs"],
                         [{"name": "calc", "input_text": "3 5",
                           "slot": "1."}])
        self.assertEqual(params["cb_dir"], str(self.cb.resolve()))
        self.assertEqual(params["mingw_dir"],
                         str((self.cb / "MinGW").resolve()))
        self.assertEqual(params["bin_dir"],
                         str((self.tmp / "params_out" / "legacy" / "bin"
                              ).resolve()))
        self.assertEqual(params["capture_dir"],
                         str((self.tmp / "params_out" / "legacy" / "shots"
                              ).resolve()))

        custom_bin = self.tmp / "user_bin"
        params2 = self._params(self._context(bin_dir=str(custom_bin)),
                               out_name="params_out2")
        self.assertEqual(params2["bin_dir"], str(custom_bin.resolve()))

        # requirement-level job / input_text / slot are read when context has
        # no source_files or job list (context values would win over these).
        req = self._requirement("compact", job="calc", input_text="req-level")
        context = {"src_dir": str(self.src), "cb_dir": str(self.cb),
                   "mingw_dir": str(self.cb / "MinGW")}
        params3 = self._params(context, requirement=req, out_name="params_out3")
        self.assertEqual(params3["names"], ["calc"])
        self.assertEqual(params3["inputs"], {"calc": "req-level"})
        self.assertEqual(params3["legacy_jobs"], ["calc=req-level"])
        self.assertEqual(params3["jobs"][0]["slot"], "1.")

        # multi-job input_text is ambiguous -> invalid request (not guessed)
        req_multi = self._requirement("compact", input_text="req-level")
        with self.assertRaises(cba.CodeBlocksAdapterError) as ctx:
            self._params(context, requirement=req_multi,
                         out_name="params_out4")
        self.assertEqual(ctx.exception.error_code,
                         "codeblocks_invalid_request")
        self.assertIn("歧义", str(ctx.exception))

    def test_jobs_strings_mapping_source_files_and_inputs_forms(self):
        # jobs as strings, NAME=INPUT (input may contain '=')
        params = self._params(self._context(
            jobs=["first", "second=alpha=beta 1"],
            source_files=[str(self.src / "first.cpp"),
                          str(self.src / "second.cpp")],
            input_text=None))
        self.assertEqual(params["names"], ["first", "second"])
        self.assertEqual(params["inputs"], {"second": "alpha=beta 1"})
        self.assertEqual(params["legacy_jobs"],
                         ["first", "second=alpha=beta 1"])
        self.assertEqual([j["slot"] for j in params["jobs"]], [None, None])

        # jobs as a mapping {name: input}
        params = self._params(self._context(
            jobs={"first": "3 5", "second": None},
            source_files=None, input_text=None), out_name="params_map")
        self.assertEqual(params["names"], ["first", "second"])
        self.assertEqual(params["inputs"], {"first": "3 5"})
        self.assertEqual(params["legacy_jobs"], ["first=3 5", "second"])

        # inputs mapping + slots mapping + multi-job requirement slot ignored
        params = self._params(self._context(
            jobs=["first", "second"], source_files=None, input_text=None,
            inputs={"second": "7=8"}, slots={"first": "1.", "second": 2}),
            out_name="params_inputs")
        self.assertEqual(params["inputs"], {"second": "7=8"})
        self.assertEqual(params["legacy_jobs"], ["first", "second=7=8"])
        self.assertEqual([j["slot"] for j in params["jobs"]], ["1.", "2."])

        # source_files derive job names when jobs/names are absent
        params = self._params(self._context(
            source_files=[str(self.src / "first.cpp"),
                          str(self.src / "second.cpp")],
            input_text=None), out_name="params_sf")
        self.assertEqual(params["names"], ["first", "second"])

        # with no jobs/names/source_files: every *.cpp in src_dir, sorted
        params = self._params(
            {"src_dir": str(self.src), "cb_dir": str(self.cb),
             "mingw_dir": str(self.cb / "MinGW")},
            out_name="params_all")
        self.assertEqual(params["names"], ["calc", "first", "second"])

    def test_invalid_request_parameters_are_structured_and_actionable(self):
        non_ascii = self.tmp / "源码"
        non_ascii.mkdir()
        (non_ascii / "calc.cpp").write_text("int main(){return 0;}\n",
                                             encoding="utf-8")
        cases = [
            ("missing_source", {"cb_dir": str(self.cb)}, "源码目录"),
            ("missing_src_dir", self._context(src_dir=str(self.tmp / "nope")),
             "不存在"),
            ("non_ascii_src", self._context(src_dir=str(non_ascii)), "ASCII"),
            ("missing_job_source", self._context(jobs=["missing"]), "找不到"),
            ("bad_job_name", self._context(jobs=["../evil"]), "不合法"),
            ("multiline_input", self._context(input_text="3\n5"), "不安全"),
            ("shell_metachar_input", self._context(input_text="3 & calc"),
             "不安全"),
            ("unknown_inputs_key", self._context(jobs=["first"],
                                                 input_text=None,
                                                 inputs={"calc": "3"}),
             "不在本次 jobs"),
            ("ambiguous_input_text", self._context(
                jobs=["first", "second"], input_text="3"), "歧义"),
            ("style_conflict", self._context(style="overlap"), "不一致"),
            ("bad_style", self._context(style="bogus"), "style"),
        ]
        for name, context, needle in cases:
            with self.subTest(case=name):
                request = self._raw_request(context=context)
                with self.assertRaises(cba.CodeBlocksAdapterError) as ctx:
                    cba.resolve_capture_parameters(
                        request, "compact", self.tmp / "invalid_out")
                error = ctx.exception
                self.assertEqual(error.error_code,
                                 "codeblocks_invalid_request")
                self.assertIn(needle, str(error))
                self.assertTrue(error.next_actions)
                for action in error.next_actions:
                    self.assertTrue(action.get("action"))
                    self.assertTrue(action.get("hint"))
                self.assertTrue(any("run_adapter" in a["action"]
                                    or "request" in a["action"]
                                    for a in error.next_actions))

        # requirement.layout must stay within the console evidence family
        request = self._raw_request(
            context=self._context(),
            requirement=self._requirement("compact", layout="ide_plus_gui"))
        with self.assertRaises(cba.CodeBlocksAdapterError) as ctx:
            cba.resolve_capture_parameters(request, "compact",
                                           self.tmp / "invalid_out")
        self.assertIn("ide_plus_gui", str(ctx.exception))
        self.assertEqual(ctx.exception.error_code, "codeblocks_invalid_request")

    def test_environment_check_is_structured_and_strict_for_explicit_paths(self):
        good = cba.check_codeblocks_environment(str(self.cb),
                                                str(self.cb / "MinGW"))
        self.assertIs(good["available"], True)
        self.assertEqual(good["missing"], [])
        self.assertEqual(good["cb_dir"], str(self.cb.resolve()))
        self.assertEqual(good["mingw_dir"], str((self.cb / "MinGW").resolve()))
        self.assertEqual(good["next_actions"], [])

        empty = self.tmp / "empty_cb"
        empty.mkdir()
        bad = cba.check_codeblocks_environment(str(empty), None)
        self.assertIs(bad["available"], False)
        self.assertTrue(bad["missing"])
        self.assertIn("Code::Blocks 17", bad["message"])
        self.assertEqual(json.loads(json.dumps(bad)), bad)
        self.assertTrue(bad["next_actions"])
        actions = {a["action"] for a in bad["next_actions"]}
        self.assertIn("install_codeblocks17", actions)
        self.assertIn("specify_cb_dir", actions)
        self.assertIn("revalidate_ported_adapter", actions)
        hints = "\n".join(a["hint"] for a in bad["next_actions"])
        for token in ("Code::Blocks 17", "cb_dir", "复验", "verified"):
            self.assertIn(token, hints)

        # explicit invalid MinGW must not silently fall back either
        bad_mingw = cba.check_codeblocks_environment(
            str(self.cb), str(self.tmp / "no_mingw"))
        self.assertIs(bad_mingw["available"], False)
        self.assertIn("MinGW", bad_mingw["missing"])

        missing_dir = cba.check_codeblocks_environment(
            str(self.tmp / "does_not_exist"), None)
        self.assertIs(missing_dir["available"], False)
        self.assertIn("Code::Blocks 17", missing_dir["message"])

    def test_default_backend_is_existing_core_codeblocks_and_bad_hook_is_rejected(self):
        import core.codeblocks as core_codeblocks

        self.assertIs(cba._legacy_codeblocks, core_codeblocks)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(cba.CAPTURE_BACKEND_ENV, None)
            backend, label = cba._load_capture_backend()
        self.assertIs(backend, core_codeblocks.compile_and_capture)
        self.assertEqual(label, "core.codeblocks.compile_and_capture")

        with mock.patch.dict(os.environ, {
                cba.CAPTURE_BACKEND_ENV: str(self.tmp / "no_such_backend.py")}):
            with self.assertRaises(cba.CodeBlocksAdapterError) as ctx:
                cba._load_capture_backend()
        self.assertEqual(ctx.exception.error_code,
                         "codeblocks_capture_backend_invalid")
        self.assertTrue(ctx.exception.next_actions)
        self.assertIn("SCREENSHOT_CODEBLOCKS_CAPTURE", str(ctx.exception))

    def test_default_probe_delegates_to_core_and_maps_unavailable(self):
        # real probe on this machine (structured either way; this checkout has
        # no real Code::Blocks 17 install, so it must not claim availability)
        real = cba.check_codeblocks_environment()
        self.assertIsInstance(real, dict)
        self.assertIsInstance(real["available"], bool)
        self.assertIn("next_actions", real)
        if not real["available"]:
            self.assertTrue(real["missing"])
            self.assertTrue(real["next_actions"])
            self.assertIn("Code::Blocks 17", real["message"])
            hints = "\n".join(a["hint"] for a in real["next_actions"])
            self.assertIn("cb_dir", hints)

        # no explicit cb_dir -> delegate to core.codeblocks.check_environment
        with mock.patch.object(
                cba._legacy_codeblocks, "check_environment",
                return_value={"available": False,
                              "missing": ["Code::Blocks 17"],
                              "message": "未找到 codeblocks17.exe 与 "
                                         "cb_console_runner.exe"}) as patched:
            unavailable = cba.check_codeblocks_environment()
        patched.assert_called_once_with(None, None)
        self.assertIs(unavailable["available"], False)
        self.assertIn("Code::Blocks 17", unavailable["missing"])
        self.assertIn("未找到 codeblocks17.exe", unavailable["message"])
        self.assertTrue(unavailable["next_actions"])

        # available result from core is normalised to absolute dirs
        with mock.patch.object(
                cba._legacy_codeblocks, "check_environment",
                return_value={"available": True, "cb_dir": str(self.cb),
                              "mingw_dir": str(self.cb / "MinGW")}):
            available = cba.check_codeblocks_environment()
        self.assertIs(available["available"], True)
        self.assertEqual(available["missing"], [])
        self.assertEqual(available["cb_dir"], str(self.cb.resolve()))
        self.assertEqual(available["mingw_dir"],
                         str((self.cb / "MinGW").resolve()))
        self.assertEqual(available["next_actions"], [])


class CodeBlocksUnifiedAdapterTests(_CodeBlocksTestBase):
    # ---- success paths ----------------------------------------------------
    def test_compact_success_through_unified_run_adapter_and_existing_verify(self):
        out_dir = self.tmp / "out_compact"
        source_before = _sha(self.src / "calc.cpp")
        outside_before = self._snapshot_outside(out_dir)

        result, out_dir = self._run_adapter("compact",
                                            out_name="out_compact")

        # ---- canonical ticket-01 result ----------------------------------
        self.assertIs(result["ok"], True, result.get("error"))
        self.assertEqual(result["status"], "success")
        self.assertIsNone(result["error"])
        self.assertIsNone(result["error_code"])
        self.assertEqual(result["next_actions"], [])
        self.assertEqual(result["adapter_id"], "codeblocks17.console_compact")
        self.assertEqual(result["adapter_kind"], "script")
        self.assertEqual(result["adapter_version"], "1.0.0-ported")
        self.assertEqual(result["software_id"], "codeblocks17")
        self.assertEqual(result["software_label"], cba.SOFTWARE_LABEL)
        self.assertEqual(result["scene"], "console_compact")
        self.assertEqual(result["layout"], "single_window")
        self.assertEqual(result["slot"], "1.")
        self.assertEqual(result["part_id"], "part_001")
        self.assertTrue(result["request_id"])
        self.assertEqual(result["request_path"], "_adapter_request.json")
        self.assertEqual(result["out_dir"], str(out_dir.resolve()))
        self.assertIn("ported", result["software_version"])
        self.assertIn("not revalidated", result["software_version"])
        self.assertTrue(result["os"])
        self.assertIsNone(result["dpi"])
        self.assertEqual(result["details"], {})

        # ported status must be explicit in the canonical result too
        self.assertTrue(any("ported" in w for w in result["warnings"]),
                        result["warnings"])
        self.assertTrue(any("复验" in w for w in result["warnings"]))
        _assert_no_verified_claim(self, result)

        # ---- timings ------------------------------------------------------
        timings = result["timings"]
        self.assertEqual(set(timings["stages"]),
                         {"prepare_ms", "adapter_ms", "verify_ms"})
        self.assertGreater(timings["stages"]["adapter_ms"], 0)
        self.assertGreater(timings["stages"]["verify_ms"], 0)
        adapter_timings = timings["adapter"]
        self.assertGreater(adapter_timings["total_ms"], 0)
        for stage in ("validate_ms", "environment_ms", "legacy_capture_ms",
                      "evidence_ms", "write_ms"):
            self.assertIn(stage, adapter_timings["stages"])
        self.assertGreater(adapter_timings["stages"]["legacy_capture_ms"], 0)

        # ---- evidence: existing verify gate + canonical figures -----------
        evidence = result["evidence"]
        self.assertEqual(evidence["run_json"], "run.json")
        self.assertEqual(evidence["verification"], "verification.json")
        self.assertEqual(len(evidence["figures"]), 1)
        figure = evidence["figures"][0]
        self.assertEqual(figure["slot"], "1.")
        self.assertEqual(figure["path"], "compact_calc.png")
        self.assertFalse(Path(figure["path"]).is_absolute())
        self.assertNotIn("..", Path(figure["path"]).parts)
        self.assertEqual(figure["sha256"], _sha(out_dir / "compact_calc.png"))
        self.assertEqual((figure["width"], figure["height"]), (960, 320))
        self.assertIs(figure["single_frame"], False)
        self.assertIs(figure["composite"], True)
        self.assertIs(figure["overlap_confirmed"], False)
        self.assertIsNone(figure["overlap"])
        self.assertEqual(figure["layout"], "single_window")
        self.assertEqual(figure["role"], "ide")
        self.assertEqual(figure["shot"], "calc")

        report = _read_json(out_dir / "verification.json")
        self.assertIs(report["ok"], True, report.get("errors"))
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])
        self.assertIs(report["checks"]["raw_captures_present"], True)
        self.assertIs(report["checks"]["exit_code_zero_and_observed"], True)
        self.assertIs(report["checks"]["cleanup_acknowledged"], True)
        self.assertEqual(report["summary"]["raw_ide"], 1)
        self.assertEqual(report["summary"]["composites"], 0)

        # existing verify.py also passes directly, with --require-review --strict
        direct = subprocess.run(
            [sys.executable, str(VERIFY_SCRIPT), "--manifest",
             str(out_dir / "run.json"), "--require-review", "--strict"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(direct.returncode, 0, direct.stderr)
        direct_report = json.loads(direct.stdout)
        self.assertIs(direct_report["ok"], True)
        self.assertEqual(direct_report["errors"], [])
        self.assertEqual(direct_report["warnings"], [])

        # ---- run.json: console evidence + explicit ported metadata --------
        run = _read_json(out_dir / "run.json")
        self.assertEqual(run["kind"], "console")
        self.assertEqual(run["layout"], "single_window")
        self.assertEqual(run["adapter_status"], "ported")
        self.assertIs(run["ported"], True)
        self.assertIs(run["verified"], False)
        self.assertEqual(run["lifecycle"]["status"], "ported")
        self.assertIs(run["lifecycle"]["verified"], False)
        self.assertEqual(run["adapter"]["adapter_status"], "ported")
        self.assertIs(run["adapter"]["verified"], False)
        self.assertEqual(run["adapter"]["adapter_version"], "1.0.0-ported")
        self.assertEqual(run["adapter"]["scene"], "console_compact")
        _assert_no_verified_claim(self, run)

        self.assertEqual(run["composites"], [])
        self.assertEqual(len(run["captures"]), 1)
        capture = run["captures"][0]
        self.assertEqual(capture["role"], "ide")
        self.assertEqual(capture["path"], "compact_calc.png")
        self.assertEqual(capture["sha256"], _sha(out_dir / "compact_calc.png"))
        self.assertIs(capture["single_frame"], False)
        self.assertIs(capture["composite"], True)
        self.assertIs(capture["overlap_confirmed"], False)
        self.assertEqual(capture["legacy_style"], "compact")
        self.assertEqual(capture["slot"], "1.")
        self.assertTrue(capture["method"])
        self.assertIn("legacy console evidence", capture["role_note"])

        self.assertEqual(run["run"]["exit_code"], 0)
        self.assertIs(run["run"]["exit_code_observed"], True)
        self.assertEqual(run["run"]["exit_codes"], {"calc": 0})
        self.assertIs(run["run"]["capture_only"], False)
        self.assertTrue(run["run"]["started_at"])
        self.assertTrue(run["run"]["finished_at"])
        self.assertIn("compile_codeblocks", run["run"]["exit_code_source"])

        self.assertEqual(run["cleanup"]["temp_files_removed"], True)
        self.assertEqual(run["cleanup"]["user_files_restored"], True)
        self.assertEqual(len(run["source_files"]), 1)
        self.assertEqual(run["source_files"][0]["path"], "sources/calc.cpp")
        self.assertEqual(run["source_files"][0]["sha256"], source_before)
        self.assertEqual((out_dir / "sources" / "calc.cpp").read_bytes(),
                         (self.src / "calc.cpp").read_bytes())
        self.assertEqual(len(run["interactions"]), 1)
        self.assertIs(run["interactions"][0]["pass"], True)
        self.assertEqual(run["interactions"][0]["evidence"],
                         "compact_calc.png")
        self.assertEqual(run["jobs"][0]["input_text"], "3 5")
        self.assertEqual(run["jobs"][0]["exit_code"], 0)

        legacy = run["legacy"]
        self.assertEqual(legacy["style"], "compact")
        self.assertEqual(legacy["origin"], "pdsu-lab-report")
        self.assertEqual(legacy["src_dir"], str(self.src.resolve()))
        self.assertEqual(legacy["bin_dir"],
                         str((out_dir / "legacy" / "bin").resolve()))
        self.assertEqual(legacy["capture_dir"],
                         str((out_dir / "legacy" / "shots").resolve()))
        self.assertIs(legacy["raw_capture_pair_available"], False)
        self.assertIn("raw_ide", legacy["evidence_form"])
        self.assertIn("simulated", legacy["capture_excerpt"])

        # ---- raw adapter result.json carries the ported lifecycle fields ---
        raw = _read_json(out_dir / "result.json")
        self.assertIs(raw["ok"], True)
        self.assertEqual(raw["adapter_status"], "ported")
        self.assertIs(raw["ported"], True)
        self.assertIs(raw["verified"], False)
        self.assertEqual(raw["lifecycle"]["status"], "ported")
        self.assertEqual(raw["adapter_version"], "1.0.0-ported")
        self.assertEqual(raw["request_id"], result["request_id"])
        self.assertEqual(raw["evidence"]["figures"][0]["path"],
                         "compact_calc.png")
        self.assertTrue(any("ported" in w for w in raw["warnings"]))
        self.assertEqual(raw["details"]["legacy_style"], "compact")
        self.assertIs(raw["details"]["real_environment_revalidated"], False)
        _assert_no_verified_claim(self, raw)

        # ---- parameter passing: what the capture backend really received --
        record = self._sim_record(out_dir)
        self.assertEqual(record["style"], "compact")
        self.assertEqual(record["mode"], "success")
        self.assertEqual(record["src_dir"], str(self.src.resolve()))
        self.assertEqual(record["bin_dir"],
                         str((out_dir / "legacy" / "bin").resolve()))
        self.assertEqual(record["out_dir"],
                         str((out_dir / "legacy" / "shots").resolve()))
        self.assertEqual(record["names"], ["calc"])
        self.assertEqual(record["inputs"], {"calc": "3 5"})
        self.assertEqual(record["jobs"], ["calc=3 5"])
        self.assertEqual(record["cb_dir"], str(self.cb.resolve()))
        self.assertEqual(record["mingw_dir"],
                         str((self.cb / "MinGW").resolve()))
        self.assertEqual(record["source_sha256"]["calc"], source_before)
        # the fake backend wrote these only because the adapter passed the
        # dirs/inputs through
        self.assertTrue((out_dir / "legacy" / "bin" / "calc.exe").is_file())
        self.assertTrue(
            (out_dir / "legacy" / "bin" / "calc_output.txt").is_file())
        self.assertEqual(
            (out_dir / "legacy" / "bin" / "input_calc.txt").read_text(
                encoding="ascii"), "3 5")

        # ---- no side effects outside out_dir, source untouched ------------
        self.assertEqual(_sha(self.src / "calc.cpp"), source_before)
        self.assertEqual(self._snapshot_outside(out_dir), outside_before)
        self.assertFalse((out_dir / "__pycache__").exists())
        self.assertFalse((out_dir / "environment.json").exists())
        self.assertTrue((out_dir / "_adapter_request.json").is_file())
        self.assertTrue((out_dir / "result.json").is_file())
        self.assertTrue((out_dir / "run.json").is_file())
        self.assertTrue((out_dir / "verification.json").is_file())

    def test_overlap_success_keeps_legacy_single_frame_candidate_metadata(self):
        out_dir = self.tmp / "out_overlap"
        result, out_dir = self._run_adapter("overlap",
                                            out_name="out_overlap")
        self.assertIs(result["ok"], True, result.get("error"))
        self.assertEqual(result["adapter_id"], "codeblocks17.console_overlap")
        self.assertEqual(result["scene"], "console_overlap")
        self.assertEqual(result["layout"], "single_window")
        self.assertTrue(any("ported" in w for w in result["warnings"]))
        _assert_no_verified_claim(self, result)

        figure = result["evidence"]["figures"][0]
        self.assertEqual(figure["path"], "overlap_calc.png")
        self.assertEqual(figure["sha256"], _sha(out_dir / "overlap_calc.png"))
        self.assertEqual((figure["width"], figure["height"]), (880, 560))
        self.assertIs(figure["single_frame"], True)
        self.assertIs(figure["composite"], False)
        # legacy overlap has no automatic geometry metadata -> not "confirmed"
        self.assertIs(figure["overlap_confirmed"], False)
        self.assertIsNone(figure["overlap"])
        self.assertEqual(figure["layout"], "single_window")

        run = _read_json(out_dir / "run.json")
        self.assertEqual(run["kind"], "console")
        self.assertEqual(run["legacy"]["style"], "overlap")
        capture = run["captures"][0]
        self.assertIs(capture["single_frame"], True)
        self.assertIs(capture["composite"], False)
        self.assertIs(capture["overlap_confirmed"], False)
        self.assertEqual(run["composites"], [])
        self.assertEqual(run["adapter_status"], "ported")
        self.assertEqual(run["adapter"]["scene"], "console_overlap")

        report = _read_json(out_dir / "verification.json")
        self.assertIs(report["ok"], True, report.get("errors"))
        self.assertEqual(report["errors"], [])

        record = self._sim_record(out_dir)
        self.assertEqual(record["style"], "overlap")
        self.assertTrue(record["screenshots"][0].endswith(
            "overlap_calc.png"))

    def test_multiple_jobs_inputs_and_slots_pass_through_in_order(self):
        context = self._context(
            jobs=[{"name": "first", "input": "alpha=beta=1", "slot": "1."},
                  {"name": "second", "slot": "2."}],
            source_files=[str(self.src / "first.cpp"),
                          str(self.src / "second.cpp")],
        )
        context.pop("input_text", None)
        result, out_dir = self._run_adapter(
            "compact", out_name="out_multi", context=context)
        self.assertIs(result["ok"], True, result.get("error"))

        record = self._sim_record(out_dir)
        self.assertEqual(record["names"], ["first", "second"])
        self.assertEqual(record["inputs"], {"first": "alpha=beta=1"})
        self.assertEqual(record["jobs"],
                         ["first=alpha=beta=1", "second"])
        self.assertEqual(record["style"], "compact")
        self.assertEqual(
            (out_dir / "legacy" / "bin" / "input_first.txt").read_text(
                encoding="ascii"), "alpha=beta=1")
        self.assertFalse(
            (out_dir / "legacy" / "bin" / "input_second.txt").exists())
        for name in ("first", "second"):
            self.assertTrue(
                (out_dir / "legacy" / "bin" / (name + ".exe")).is_file())
            self.assertTrue(
                (out_dir / "legacy" / "bin"
                 / (name + "_output.txt")).is_file())

        figures = result["evidence"]["figures"]
        self.assertEqual(len(figures), 2)
        self.assertEqual([f["slot"] for f in figures], ["1.", "2."])
        self.assertEqual([f["path"] for f in figures],
                         ["compact_first.png", "compact_second.png"])
        self.assertEqual([f["shot"] for f in figures], ["first", "second"])
        self.assertNotEqual(figures[0]["sha256"], figures[1]["sha256"])
        for figure in figures:
            self.assertEqual(figure["sha256"],
                             _sha(out_dir / figure["path"]))
            self.assertEqual(figure["layout"], "single_window")

        run = _read_json(out_dir / "run.json")
        self.assertEqual([j["name"] for j in run["jobs"]],
                         ["first", "second"])
        self.assertEqual([j["slot"] for j in run["jobs"]], ["1.", "2."])
        self.assertEqual(run["run"]["exit_codes"],
                         {"first": 0, "second": 0})
        self.assertEqual(len(run["interactions"]), 2)
        self.assertEqual(
            [s["path"] for s in run["source_files"]],
            ["sources/first.cpp", "sources/second.cpp"])
        self.assertEqual(run["adapter_status"], "ported")
        report = _read_json(out_dir / "verification.json")
        self.assertIs(report["ok"], True, report.get("errors"))
        self.assertEqual(report["summary"]["raw_ide"], 2)

    def test_inputs_mapping_and_slots_mapping_are_supported(self):
        context = self._context(
            jobs=["first", "second"],
            source_files=[str(self.src / "first.cpp"),
                          str(self.src / "second.cpp")],
            inputs={"second": "7 8=9"},
            slots={"first": "1.", "second": 2},
        )
        context.pop("input_text", None)
        result, out_dir = self._run_adapter(
            "compact", out_name="out_mapping", context=context)
        self.assertIs(result["ok"], True, result.get("error"))
        record = self._sim_record(out_dir)
        self.assertEqual(record["inputs"], {"second": "7 8=9"})
        self.assertEqual(record["jobs"], ["first", "second=7 8=9"])
        figures = result["evidence"]["figures"]
        self.assertEqual([f["slot"] for f in figures], ["1.", "2."])
        run = _read_json(out_dir / "run.json")
        self.assertEqual([j["slot"] for j in run["jobs"]], ["1.", "2."])
        self.assertEqual(run["adapter_status"], "ported")
        self.assertIs(_read_json(out_dir / "verification.json")["ok"], True)

    # ---- missing environment (real subprocess + explicit empty cb_dir) ----
    def test_missing_codeblocks_environment_fails_cleanly_with_next_actions(self):
        empty_cb = self.tmp / "no_codeblocks"
        empty_cb.mkdir()
        out_dir = self.tmp / "out_missing"
        context = self._context(cb_dir=str(empty_cb))
        context.pop("mingw_dir")
        outside_before = self._snapshot_outside(out_dir)

        result, out_dir = self._run_adapter(
            "compact", out_name="out_missing", context=context)

        self._assert_failure(result, "codeblocks_environment_unavailable")
        self.assertIn("Code::Blocks 17", result["error"])
        self.assertIn("cb_dir", result["error"])
        self.assertIn("ported", result["error"])
        action_names = [a["action"] for a in result["next_actions"]]
        self.assertIn("install_codeblocks17", action_names)
        self.assertIn("specify_cb_dir", action_names)
        self.assertIn("rerun_adapter", action_names)
        self.assertIn("revalidate_ported_adapter", action_names)
        hints = "\n".join(a["hint"] for a in result["next_actions"])
        for token in ("Code::Blocks 17", "cb_dir", "复验", "verified"):
            self.assertIn(token, hints)
        self.assertIn("Code::Blocks 17", result["error"])

        # structured details survive run_adapter's envelope
        details = result["details"]["adapter"]
        self.assertIs(details["environment"]["available"], False)
        self.assertTrue(details["missing"])
        self.assertEqual(details["cb_dir"], str(empty_cb.resolve()))
        self.assertEqual(details["legacy_style"], "compact")
        self.assertEqual(result["details"]["adapter_error_code"],
                         "codeblocks_environment_unavailable")

        # diagnostics + raw result written, but never evidence/success
        self.assertTrue((out_dir / "environment.json").is_file())
        environment = _read_json(out_dir / "environment.json")
        self.assertIs(environment["available"], False)
        self.assertTrue(environment["next_actions"])
        raw = _read_json(out_dir / "result.json")
        self.assertIs(raw["ok"], False)
        self.assertEqual(raw["error_code"],
                         "codeblocks_environment_unavailable")
        self.assertEqual(raw["adapter_status"], "ported")
        self.assertIs(raw["verified"], False)
        self.assertTrue(any("ported" in w for w in raw["warnings"]))
        self.assertEqual(raw["evidence"],
                         {"run_json": None, "figures": [],
                          "verification": None})
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "verification.json").exists())
        self.assertFalse((out_dir / "legacy").exists())
        self.assertEqual(list(out_dir.glob("*.png")), [])
        self.assertTrue((out_dir / "_adapter_request.json").is_file())
        # no compile/capture double was invoked, and no side effects
        self.assertEqual(self._snapshot_outside(out_dir), outside_before)

    def test_failed_rerun_in_reused_out_dir_leaves_no_stale_success_artifacts(self):
        first, out_dir = self._run_adapter("compact", out_name="out_reused")
        self.assertIs(first["ok"], True, first.get("error"))
        self.assertTrue((out_dir / "run.json").is_file())
        self.assertTrue((out_dir / "compact_calc.png").is_file())

        empty_cb = self.tmp / "no_cb_rerun"
        empty_cb.mkdir()
        context = self._context(cb_dir=str(empty_cb))
        context.pop("mingw_dir")
        second, out_dir = self._run_adapter(
            "compact", out_name="out_reused", context=context)
        self._assert_failure(second, "codeblocks_environment_unavailable")
        # old success-looking evidence must not survive the failed rerun
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "compact_calc.png").exists())
        self.assertFalse((out_dir / "legacy").exists())
        self.assertFalse((out_dir / "verification.json").exists())
        self.assertTrue((out_dir / "environment.json").is_file())
        raw = _read_json(out_dir / "result.json")
        self.assertIs(raw["ok"], False)
        self.assertEqual(raw["error_code"],
                         "codeblocks_environment_unavailable")
        self.assertEqual(raw["adapter_status"], "ported")

    # ---- legacy failure paths ---------------------------------------------
    def test_legacy_compile_or_capture_failure_is_structured_not_success(self):
        result, out_dir = self._run_adapter(
            "compact", out_name="out_compile_fail", mode="compile_fail")
        self._assert_failure(result, "codeblocks_legacy_pipeline_failed")
        self.assertIn("simulated C++ compile error", result["error"])
        self.assertIn("RuntimeError", result["error"])
        actions = [a["action"] for a in result["next_actions"]]
        self.assertIn("inspect_legacy_pipeline_output", actions)
        self.assertIn("rerun_adapter", actions)
        details = result["details"]["adapter"]
        self.assertEqual(details["legacy_style"], "compact")
        self.assertIn("simulated C++ compile error", details["message"])
        self.assertEqual(details["exception_type"], "RuntimeError")

        raw = _read_json(out_dir / "result.json")
        self.assertIs(raw["ok"], False)
        self.assertEqual(raw["error_code"],
                         "codeblocks_legacy_pipeline_failed")
        self.assertEqual(raw["adapter_status"], "ported")
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "verification.json").exists())
        self.assertEqual(list(out_dir.glob("*.png")), [])
        # diagnostics keep the legacy call record (the backend was called)
        record = self._sim_record(out_dir)
        self.assertEqual(record["mode"], "compile_fail")
        self.assertEqual(record["names"], ["calc"])

    def test_nonzero_program_exit_is_refused_even_when_legacy_png_exists(self):
        result, out_dir = self._run_adapter(
            "compact", out_name="out_rc3", mode="rc3")
        self._assert_failure(result, "codeblocks_program_exit_nonzero")
        self.assertIn("rc=3", result["error"])
        actions = [a["action"] for a in result["next_actions"]]
        self.assertIn("fix_program_and_rerun", actions)
        details = result["details"]["adapter"]
        self.assertEqual(details["exit_codes"], {"calc": 3})
        self.assertEqual(details["nonzero_jobs"], {"calc": 3})
        # the legacy double DID write a PNG; the adapter refuses to promote it
        self.assertTrue(
            (out_dir / "legacy" / "shots" / "compact_calc.png").is_file())
        self.assertFalse((out_dir / "compact_calc.png").exists())
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "verification.json").exists())
        raw = _read_json(out_dir / "result.json")
        self.assertIs(raw["ok"], False)
        self.assertEqual(raw["adapter_status"], "ported")
        self.assertTrue(any("Process returned 0" in a["hint"]
                            for a in result["next_actions"]))

    def test_unobserved_exit_code_is_refused(self):
        result, out_dir = self._run_adapter(
            "compact", out_name="out_no_rc", mode="no_rc")
        self._assert_failure(result, "codeblocks_exit_code_unobserved")
        self.assertIn("calc", result["error"])
        details = result["details"]["adapter"]
        self.assertEqual(details["unobserved_jobs"], ["calc"])
        self.assertEqual(details["observed_exit_codes"], {})
        actions = [a["action"] for a in result["next_actions"]]
        self.assertIn("check_legacy_compile_output", actions)
        self.assertTrue(
            (out_dir / "legacy" / "shots" / "compact_calc.png").is_file())
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "compact_calc.png").exists())

    def test_missing_screenshot_is_refused(self):
        result, out_dir = self._run_adapter(
            "compact", out_name="out_missing_shot", mode="missing_shot")
        self._assert_failure(result, "codeblocks_evidence_missing")
        details = result["details"]["adapter"]
        self.assertEqual(details["expected"], ["compact_calc.png"])
        self.assertEqual(details["available"], [])
        actions = [a["action"] for a in result["next_actions"]]
        self.assertIn("inspect_legacy_capture", actions)
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "verification.json").exists())
        self.assertEqual(list(out_dir.glob("*.png")), [])
        record = self._sim_record(out_dir)
        self.assertEqual(record["mode"], "missing_shot")
        self.assertEqual(record["screenshots"], [])

    def test_invalid_request_fails_before_environment_or_capture(self):
        out_dir = self.tmp / "out_invalid"
        context = self._context(src_dir=str(self.tmp / "no_such_src"))
        outside_before = self._snapshot_outside(out_dir)
        result, out_dir = self._run_adapter(
            "compact", out_name="out_invalid", context=context)
        self._assert_failure(result, "codeblocks_invalid_request")
        self.assertIn("不存在", result["error"])
        self.assertTrue(result["next_actions"])
        self.assertEqual(result["details"]["adapter_error_code"],
                         "codeblocks_invalid_request")
        self.assertFalse((out_dir / "environment.json").exists())
        self.assertFalse((out_dir / "legacy").exists())
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "verification.json").exists())
        self.assertEqual(self._snapshot_outside(out_dir), outside_before)
        raw = _read_json(out_dir / "result.json")
        self.assertIs(raw["ok"], False)
        self.assertEqual(raw["adapter_status"], "ported")

        # non-ASCII source path is rejected with a clear ASCII-path hint
        non_ascii = self.tmp / "源码"
        non_ascii.mkdir()
        (non_ascii / "calc.cpp").write_text("int main(){return 0;}\n",
                                             encoding="utf-8")
        result2, out2 = self._run_adapter(
            "compact", out_name="out_non_ascii",
            context=self._context(src_dir=str(non_ascii)))
        self._assert_failure(result2, "codeblocks_invalid_request")
        self.assertIn("ASCII", result2["error"])
        self.assertFalse((out2 / "legacy").exists())

    # ---- direct script entry / injectable capture seam --------------------
    def test_script_entry_emits_single_json_for_malformed_request(self):
        bad_request = self.tmp / "bad_request.json"
        bad_request.write_text('{"ok": true, "requirement": [', encoding="utf-8")
        out_dir = self.tmp / "out_bad_request"
        proc = subprocess.run(
            [sys.executable, str(cba.ADAPTER_SCRIPT),
             "--request", str(bad_request), "--out-dir", str(out_dir)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["error_code"], "codeblocks_invalid_request")
        self.assertTrue(payload["error"])
        self.assertTrue(payload["next_actions"])
        self.assertEqual(payload["adapter_status"], "ported")
        self.assertTrue(any("ported" in w for w in payload["warnings"]))
        self.assertEqual(_read_json(out_dir / "result.json"), payload)
        self.assertFalse((out_dir / "run.json").exists())

    def test_process_request_accepts_injected_fake_compile_and_capture(self):
        namespace = {"__name__": "_simulated_capture_fixture",
                     "__file__": str(SIMULATOR)}
        exec(compile(SIMULATOR.read_text(encoding="utf-8"), str(SIMULATOR),
                     "exec"), namespace)
        simulator = namespace["compile_and_capture"]
        calls = []

        def fake_capture(**kwargs):
            calls.append(dict(kwargs))
            return simulator(**kwargs)

        out_dir = self.tmp / "out_injected"
        request = build_adapter_request(
            self._adapter("compact"), self._requirement("compact"),
            self._context(), out_dir)
        result = cba.process_request(request, out_dir,
                                     capture_fn=fake_capture)
        self.assertIs(result["ok"], True, result.get("error"))
        self.assertEqual(len(calls), 1)
        call = calls[0]
        self.assertEqual(call["src_dir"], str(self.src.resolve()))
        self.assertEqual(call["names"], ["calc"])
        self.assertEqual(call["inputs"], {"calc": "3 5"})
        self.assertEqual(call["jobs"], ["calc=3 5"])
        self.assertEqual(call["style"], "compact")
        self.assertEqual(call["cb_dir"], str(self.cb.resolve()))
        self.assertEqual(call["mingw_dir"],
                         str((self.cb / "MinGW").resolve()))
        self.assertEqual(call["bin_dir"],
                         str((out_dir / "legacy" / "bin").resolve()))
        self.assertEqual(call["out_dir"],
                         str((out_dir / "legacy" / "shots").resolve()))
        self.assertEqual(result["adapter_status"], "ported")
        self.assertIs(result["verified"], False)
        self.assertTrue((out_dir / "run.json").is_file())
        self.assertFalse((out_dir / "result.json").exists(),
                         "process_request only returns; main writes result.json")
        self.assertIn("legacy_capture_ms", result["timings"]["stages"])
        self.assertAlmostEqual(result["timings"]["total_ms"],
                               sum(result["timings"]["stages"].values()),
                               delta=5000)

        # injected failure becomes a structured adapter error too
        def failing_capture(**kwargs):
            raise RuntimeError("simulated injected failure")

        out_dir2 = self.tmp / "out_injected_fail"
        request2 = build_adapter_request(
            self._adapter("compact"), self._requirement("compact"),
            self._context(), out_dir2)
        failed = cba.process_request(request2, out_dir2,
                                     capture_fn=failing_capture)
        self.assertIs(failed["ok"], False)
        self.assertEqual(failed["error_code"],
                         "codeblocks_legacy_pipeline_failed")
        self.assertIn("simulated injected failure", failed["error"])
        self.assertTrue(failed["next_actions"])
        self.assertTrue(any("ported" in w for w in failed["warnings"]))
        self.assertFalse((out_dir2 / "run.json").exists())


if __name__ == "__main__":
    unittest.main()
