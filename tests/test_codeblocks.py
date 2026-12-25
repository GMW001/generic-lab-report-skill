# -*- coding: utf-8 -*-
import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.codeblocks import (  # noqa: E402
    check_environment,
    compile_and_capture,
    find_codeblocks_dir,
    find_mingw_dir,
)


class CodeBlocksAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_codeblocks_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fake_env(self):
        cb = self.tmp / "cb"
        (cb / "MinGW" / "bin").mkdir(parents=True)
        (cb / "codeblocks17.exe").write_bytes(b"")
        (cb / "cb_console_runner.exe").write_bytes(b"")
        (cb / "MinGW" / "bin" / "g++.exe").write_bytes(b"")
        return cb

    def test_explicit_environment_detection_requires_files(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assertIsNone(find_codeblocks_dir(str(empty)))
        self.assertIsNone(find_mingw_dir(empty, str(empty)))
        cb = self._fake_env()
        self.assertEqual(find_codeblocks_dir(str(cb)), cb)
        self.assertEqual(find_mingw_dir(cb, None), cb / "MinGW")
        result = check_environment(str(cb), str(cb / "MinGW"))
        self.assertTrue(result["available"])
        self.assertEqual(result["cb_dir"], str(cb))
        self.assertFalse(check_environment(str(empty), None)["available"])

    def test_non_ascii_src_dir_rejected_before_calling_scripts(self):
        cb = self._fake_env()
        src = self.tmp / "源码"
        src.mkdir()
        fake_env = {"available": True, "cb_dir": str(cb), "mingw_dir": str(cb / "MinGW")}
        with patch("core.codeblocks.check_environment", return_value=fake_env):
            with self.assertRaises(ValueError):
                compile_and_capture(src, self.tmp / "bin", self.tmp / "shots",
                                    cb_dir=str(cb), mingw_dir=str(cb / "MinGW"))

    def test_unavailable_environment_raises_before_compile(self):
        src = self.tmp / "src"
        src.mkdir()
        fake_env = {"available": False, "missing": ["Code::Blocks 17"], "message": "not installed"}
        with patch("core.codeblocks.check_environment", return_value=fake_env):
            with self.assertRaises(RuntimeError):
                compile_and_capture(src, self.tmp / "bin", self.tmp / "shots")


if __name__ == "__main__":
    unittest.main()
