# -*- coding: utf-8 -*-
"""Code::Blocks 17 旧自动截图流程 → 统一截图适配器契约（ticket 10）。

状态：**ported**（历史行为已迁移，尚未在真实 Windows + Code::Blocks 17 环境
按新契约复验；不得当作 ``verified``）。

本模块把 ``pdsu-lab-report`` 的 Code::Blocks 自动截图能力（编译 → 运行 →
控制台结果 → 窗口布局/裁剪 → 截图，含标准输入回显与 compact / overlap 两种
版式）封装成 ticket 01 的 **script 适配器**：

* 编译、运行、窗口布局与抓图仍然由现有 :mod:`core.codeblocks` 的
  ``compile_and_capture`` / ``check_environment`` 完成（它们驱动
  ``core/compile_codeblocks.py`` 与 ``core/capture_results.py``）；本模块**不
  重写**编译或截图逻辑。
* 本模块只做适配器契约要求的事：读取一次 ``request``（``requirement`` +
  ``context``），把本次源码目录 / 程序名 / 标准输入 / ``cb_dir`` 等参数传下去，
  把旧流程产出的 ``compact_<name>.png`` / ``overlap_<name>.png`` 转成现有
  ``ide-run-capture`` 认可的标准证据（``run.json`` + PNG + 结果 JSON），再由
  ticket 01 的 ``run_adapter`` 调用**现有** ``verify.py`` 判定。
* 不依赖 Agent CUA / 虚拟桌面：旧流程本身就是纯程序化窗口操作与抓图。

脚本入口（与 ticket 01 约定一致）::

    python core/screenshot_codeblocks_adapter.py \
        --request <out_dir/_adapter_request.json> --out-dir <out_dir>

stdout 输出单个 JSON，并同时写 ``out_dir/result.json``。结构化失败
（缺环境 / 参数错误 / 旧流程失败 / 未观测到退出码 / 缺截图）以 ``ok=false``
的 JSON 结束（退出码 0，便于 ``run_adapter`` 保留 ``error_code`` /
``next_actions``）；只有无法写出结果时才非零退出。

适配器标识（记忆匹配键 ``software_id + scene``）::

    codeblocks17.console_compact   scene=console_compact   layout=single_window
    codeblocks17.console_overlap   scene=console_overlap   layout=single_window

请求参数（详见 ``build_adapter_descriptor()['parameters']``）::

    requirement: {"software_id": "codeblocks17", "scene": "console_compact" |
                  "console_overlap", "layout": "single_window",
                  "part_id": "...", "slot": "1.", "description": "..."}
    context:     {
      "src_dir" | "source_dir" | "project_dir": "C:/ascii/src",   # 必填
      "source_files": ["C:/ascii/src/calc.cpp"],                  # 可选；无 jobs 时用于推导
      "jobs": [{"name": "calc", "input": "3 5", "slot": "1."}, ...],
      "job": "calc=3 5",            # 或 jobs 列表；缺省取 source_files / *.cpp
      "inputs": {"calc": "3 5"},    # NAME → 单行标准输入
      "input_text": "3 5",          # 仅单 job 时使用
      "cb_dir": "C:/.../codeblocks17", "mingw_dir": "C:/.../MinGW",
      "bin_dir": "C:/.../bin",      # 可选；缺省 out_dir/legacy/bin
      "style": "compact" | "overlap"  # 通常由 adapter_id/scene 决定；仅作一致性校验
    }

关于证据形态（重要）：旧 ``capture_results.py`` 只保存**最终 PNG**（compact
为左右并排合成图，overlap 为旧版单帧整屏抓取），不保存独立的 raw_ide /
raw_app 原始窗口截图，也没有新版的自动 overlap 几何元数据。因此本适配器产出
``kind=console`` / ``layout=single_window`` 的控制台类标准证据，通过现有
``verify.py``；它**不是** ``ide_plus_gui`` 单帧重叠 GUI 证据，也不会伪装成
GUI 门禁通过。``bundle_evidence.py`` 目前硬性要求 raw_ide + raw_app，故旧
Code::Blocks 产物还不能直接进入报告级 evidence index（见
``build_adapter_descriptor()['known_limitations']``）。

测试/仿真钩子：环境变量 ``SCREENSHOT_CODEBLOCKS_CAPTURE`` 可指向一个与
``core.codeblocks.compile_and_capture`` 同签名的可调用对象（``path/to/file.py``
或 ``module:function``），仅用于自动测试 / 仿真注入；常规运行不设置。缺省
始终调用真实 ``core.codeblocks.compile_and_capture``。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import sys
import time
import uuid
from collections.abc import Mapping
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core import codeblocks as _legacy_codeblocks  # noqa: E402


# ---------------------------------------------------------------------------
# public constants
# ---------------------------------------------------------------------------

ROOT = _ROOT
CORE_DIR = Path(__file__).resolve().parent
ADAPTER_SCRIPT = Path(__file__).resolve()
VERIFY_SCRIPT = (ROOT / "integrations" / "ide-run-capture" / "scripts"
                 / "verify.py")

ADAPTER_KIND = "script"
ADAPTER_STATUS = "ported"
LAYOUT = "single_window"
SOFTWARE_ID = "codeblocks17"
SOFTWARE_LABEL = "Code::Blocks 17（C/C++ 控制台）"
SOFTWARE_VERSION_LABEL = "17 (legacy baseline; ported, not revalidated)"
ADAPTER_VERSION = "1.0.0-ported"

#: Only a test/authoring seam; unset in normal runs.
CAPTURE_BACKEND_ENV = "SCREENSHOT_CODEBLOCKS_CAPTURE"

#: Human/explicit marker carried in the adapter result, run.json and memory card.
PORTED_WARNING = (
    "adapter_status=ported：Code::Blocks 旧自动截图流程已迁移到统一适配器契约，"
    "但尚未在真实 Windows + Code::Blocks 17 环境按新契约复验；"
    "不得把本次结果或该适配器当作 verified 证据。"
)

_OUTPUT_CONSOLE_WARNING = (
    "证据类型为 kind=console / layout=single_window 的控制台类证据；"
    "不是 ide_plus_gui 单帧重叠 GUI 证据，不满足 GUI 报告门禁。"
)

_STYLE_DATA = {
    "compact": {
        "scene": "console_compact",
        "adapter_id": "codeblocks17.console_compact",
        "label": "紧凑并排（旧版默认）",
        "scene_label": "左代码编辑器 + 右 cb_console_runner 控制台输出，紧凑并排",
        "legacy_style": "compact",
        "legacy_command": "core/capture_results.py --style compact",
        "legacy_output": "compact_<name>.png",
        "legacy_method": "legacy-codeblocks-compact-composite",
        "single_frame": False,
        "composite": True,
        "what_it_does": (
            "用 Code::Blocks 17 自带 MinGW 编译源码并运行每个程序；按旧 "
            "capture_results.py --style compact 生成「左代码编辑器 + 右 "
            "cb_console_runner 运行结果」的紧凑并排 PNG（按源码/输出行数裁剪），"
            "并由本适配器转换为 console/single_window 标准证据。"
        ),
        "description": (
            "Code::Blocks 17 旧自动截图（compact）：编译 → 运行 → 左代码右控制台"
            "紧凑并排；ported，未在新契约下复验。"
        ),
        "warnings": [
            "legacy compact 版式是旧版左右并排合成图（single_frame=false, "
            "composite=true），不是单帧重叠图；需要旧 overlap 候选请使用 "
            "codeblocks17.console_overlap。",
        ],
    },
    "overlap": {
        "scene": "console_overlap",
        "adapter_id": "codeblocks17.console_overlap",
        "label": "完整 Code::Blocks 窗口 + 控制台浮层（旧版 overlap 候选）",
        "scene_label": (
            "完整 Code::Blocks 窗口 880×560 + cb_console_runner 控制台浮于右侧偏上"
            "（单帧整屏抓取）"
        ),
        "legacy_style": "overlap",
        "legacy_command": "core/capture_results.py --style overlap",
        "legacy_output": "overlap_<name>.png",
        "legacy_method": "legacy-codeblocks-overlap-single-frame",
        "single_frame": True,
        "composite": False,
        "what_it_does": (
            "用 Code::Blocks 17 自带 MinGW 编译源码并运行每个程序；按旧 "
            "capture_results.py --style overlap 生成完整 Code::Blocks 窗口 + "
            "cb_console_runner 浮于右侧的单帧整屏截图（面板显隐、置顶带、"
            "深色标题栏、遮挡压后、像素自检），并由本适配器转换为 "
            "console/single_window 标准证据。"
        ),
        "description": (
            "Code::Blocks 17 旧自动截图（overlap）：完整 CB 窗口 + 控制台浮于"
            "右侧的单帧；ported，未在新契约下复验。"
        ),
        "warnings": [
            "legacy overlap 版式是旧版单帧整屏抓取（single_frame=true, "
            "composite=false），但旧流程不保存独立 raw_ide/raw_app 与自动 "
            "overlap 几何元数据（overlap_confirmed=false）；不能当作 "
            "ide_plus_gui 门禁通过。",
        ],
    },
}

STYLES = tuple(_STYLE_DATA)
SCENE_TO_STYLE = {_STYLE_DATA[k]["scene"]: k for k in STYLES}
ADAPTER_ID_TO_STYLE = {_STYLE_DATA[k]["adapter_id"]: k for k in STYLES}

#: Legacy baseline kept in tests/docs: capabilities migrated vs not revalidated.
LEGACY_BASELINE = {
    "origin": "pdsu-lab-report 1.3.42（Code::Blocks 自动截图自 1.3.31 引入）",
    "migrated": [
        "编译：core/codeblocks.py compile_and_capture 调用 core/compile_codeblocks.py；"
        "MinGW g++ 直接编译，失败自动降级 cc1plus→as→ld；产出 <name>.exe 与 "
        "<name>_output.txt。",
        "运行/输入：每个 job 通过旧 capture_results.py 的 --job NAME[=INPUT] 运行，"
        "标准输入回显“输入：…”保留。",
        "compact：左代码编辑器（PrintWindow 抓取、按源码行数裁高）+ 右 "
        "cb_console_runner 控制台（按输出行数裁高），紧凑并排，产出 "
        "compact_<name>.png。",
        "overlap：完整 Code::Blocks 窗口 880×560 + cb_console_runner 浮于右侧"
        "（442×445，348,72 起）；含 Management/Logs 面板显隐、深色标题栏、"
        "置顶带 z-order、无关置顶窗压后、像素自检与重试；产出 overlap_<name>.png。",
        "进程管理：只结束本适配器启动的 Code::Blocks 与控制台进程，"
        "不 taskkill /IM 误杀用户已打开的窗口；恢复面板与置顶窗状态。",
        "环境判断：Windows + codeblocks17.exe + cb_console_runner.exe + "
        "MinGW/bin/g++.exe；cb_dir / mingw_dir 来自请求、CODEBLOCKS_DIR / "
        "CODEBLOCKS_MINGW_DIR 环境变量或自动发现。",
        "核心模块复用：直接调用 core.codeblocks.compile_and_capture / "
        "check_environment，不重写编译或截图逻辑；旧 pdsu-lab-report 仓库与 "
        "domains/pdsu-data-structures 脚本保持原样可用。",
    ],
    "not_migrated_or_not_revalidated": [
        "未在真实 Windows + Code::Blocks 17 环境按新契约（run_adapter → verify.py）"
        "复验；状态保持 ported，不标 verified。",
        "旧 capture_results 只保存最终 PNG，不保存独立 raw_ide/raw_app，也没有自动 "
        "overlap 几何元数据；不满足 ide_plus_gui 单帧重叠 GUI 门禁，也不能直接喂给 "
        "bundle_evidence.py（它硬性要求 raw_ide + raw_app）。",
        "未复验真实 DPI 缩放、多显示器、管理员置顶窗/遮挡等环境差异；当前只在 "
        "fixture/仿真环境测试参数传递、证据转换与失败路径。",
        "未迁移（也不需要）任何 Agent CUA / 虚拟桌面定位步骤；旧自动截图本身是"
        "程序化流程。非 Windows、非 Code::Blocks 17 版本不支持。",
        "旧 capture_results 把控制台文本 “Process returned 0 ...” 写死；本适配器"
        "改用 compile_codeblocks 输出里的真实进程 rc 校验：非 0 或未观测到即失败，"
        "不复刻该不可靠显示。",
    ],
}

_KNOWN_LIMITATIONS = [
    "ported：仅在 fixture/仿真环境验证；未在真实 Code::Blocks 17 环境按新契约运行，"
    "不能当作 verified，也不作为首版验收必须通过的项。",
    "只支持 Windows + Code::Blocks 17（codeblocks17.exe、cb_console_runner.exe、"
    "MinGW/bin/g++.exe）；其他系统/版本会返回结构化环境不可用。",
    "旧流程要求 src_dir 为纯 ASCII 路径（Code::Blocks GUI 在中文路径下打不开文件）；"
    "本适配器沿用该限制并提前给出清晰错误。",
    "旧流程只保存最终 PNG（compact 合成图 / overlap 单帧图），没有独立 raw_ide、"
    "raw_app 与自动 overlap 几何元数据；产出 kind=console / layout=single_window "
    "证据，只通过现有 verify.py 的控制台类门禁，不等于 ide_plus_gui，也不能直接"
    "通过 bundle_evidence.py（要求 raw_ide+raw_app）。",
    "compact 是左右并排合成图（single_frame=false, composite=true），不是单帧重叠；"
    "overlap 是单帧抓取但 overlap_confirmed=false（旧流程无自动几何校验元数据）。",
    "旧脚本把 Process returned 0 文本写死；本适配器以 compile_codeblocks 输出的"
    "真实进程 rc 为 exit_code 来源，非 0/未观测到即失败，不产出成功证据。",
    "job 名只允许 [A-Za-z0-9][A-Za-z0-9_.-]*，标准输入必须单行且不含旧 cmd 回显"
    "不安全字符（& | < > ^ \" % ! 与控制字符）；否则给出参数错误，避免命令注入。",
    "只支持旧 capture_results 的 compact / overlap 两种版式；其他版式/模板需重新适配。",
]

_PARAMETERS = {
    "source": {
        "required": True,
        "accepts": [
            "context.src_dir", "context.source_dir", "context.project_dir",
            "requirement.src_dir", "requirement.source_dir",
            "requirement.project_dir",
        ],
        "description": (
            "源码目录：含 <job>.cpp；必须为纯 ASCII 路径。未给 src_dir 时，"
            "source_files 若同目录可推导；缺省 project_dir 当源码目录。"
        ),
    },
    "jobs": {
        "required": False,
        "accepts": [
            "context.jobs", "context.job", "requirement.jobs",
            "requirement.job", "context.names", "requirement.names",
            "context.source_files", "requirement.source_files",
        ],
        "description": (
            "要运行/截图的程序：字符串 'name' 或 'name=输入'、对象 "
            "{name, input, slot}、或 {name: 输入} 映射；也接受 names 列表。"
            "缺省取 source_files 里的 .cpp 名，再缺省取 src_dir 下全部 *.cpp。"
        ),
    },
    "inputs": {
        "required": False,
        "accepts": [
            "context.inputs", "requirement.inputs", "context.input_text",
            "requirement.input_text",
        ],
        "description": (
            "标准输入：inputs 为 {程序名: 单行文本}；input_text 仅适用于单个 "
            "job。旧流程通过 compile_codeblocks --input 与 capture_results "
            "--job NAME=INPUT 传递并回显。"
        ),
    },
    "slots": {
        "required": False,
        "accepts": ["context.jobs[].slot", "context.slots", "requirement.slot"],
        "description": (
            "图位：单 job 用 requirement.slot；多 job 用 jobs[].slot 或 "
            "context.slots 映射（缺省不猜图位）。"
        ),
    },
    "cb_dir": {
        "required": False,
        "accepts": ["context.cb_dir", "requirement.cb_dir", "CODEBLOCKS_DIR"],
        "description": (
            "Code::Blocks 17 安装目录（需 codeblocks17.exe、cb_console_runner.exe）。"
            "显式给出但无效时直接报环境不可用，不回退自动发现；缺省按环境变量/"
            "Program Files 自动发现。"
        ),
    },
    "mingw_dir": {
        "required": False,
        "accepts": [
            "context.mingw_dir", "requirement.mingw_dir",
            "CODEBLOCKS_MINGW_DIR",
        ],
        "description": "MinGW 目录（需 bin/g++.exe）；缺省 cb_dir/MinGW。",
    },
    "bin_dir": {
        "required": False,
        "accepts": ["context.bin_dir", "requirement.bin_dir"],
        "description": (
            "旧 compile_codeblocks 的 <bin-dir>（exe、_output.txt、obj）；缺省 "
            "out_dir/legacy/bin，全部留在证据目录内。"
        ),
    },
    "style": {
        "required": False,
        "accepts": ["adapter_id", "requirement.scene", "context.style"],
        "description": (
            "版式 compact / overlap，由 adapter_id（codeblocks17.console_compact / "
            "codeblocks17.console_overlap）或 requirement.scene 决定；显式 style "
            "仅用于一致性校验，冲突即参数错误。"
        ),
    },
}

_LIFECYCLE_PROMOTION_REQUIREMENTS = [
    "真实 Windows + Code::Blocks 17 环境按新契约运行（run_adapter → 现有 verify.py 通过）并保留 run.json / verification.json。",
    "记录软件版本、OS、DPI、证据与样张（旧仓库历史样张未随包分发，当前 reference_samples=[]）。",
    "按 ticket 06 生命周期：真实运行 + 证据门禁 + 首次完整报告经用户确认后，才可由 ported 升级为 verified。",
]

_REVALIDATION_STEPS = [
    "在 Windows 机器安装或指定 Code::Blocks 17（codeblocks17.exe、cb_console_runner.exe、MinGW/bin/g++.exe）。",
    "以真实 src_dir/jobs/inputs 通过统一 run_adapter 运行 console_compact 与 console_overlap；确认现有 verify.py 通过并保存 run.json/verification.json。",
    "按 ticket 06 生命周期记录软件版本/OS/DPI/证据并升级为 verified；升级前始终保持 ported。",
]

_JOB_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_RUN_LINE_RE = re.compile(
    r"^=== RUN (?P<name>.+) \(rc=(?P<rc>-?\d+)\) ===\s*$", re.MULTILINE)
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Characters that are unsafe when the legacy capture_results.py interpolates the
# input text into a ``cmd.exe /K ... echo 输入：<text>`` command line.
_UNSAFE_INPUT_CHARS = frozenset('&|<>^"%!')
_SAFE_ERROR_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,79}$")

__all__ = [
    "ADAPTER_ID_TO_STYLE", "ADAPTER_KIND", "ADAPTER_SCRIPT", "ADAPTER_STATUS",
    "ADAPTER_VERSION", "CAPTURE_BACKEND_ENV", "CodeBlocksAdapterError",
    "LAYOUT", "LEGACY_BASELINE", "PORTED_WARNING", "SCENE_TO_STYLE",
    "SOFTWARE_ID", "SOFTWARE_LABEL", "SOFTWARE_VERSION_LABEL", "STYLES",
    "adapter_descriptors", "build_adapter_descriptor", "build_memory_entry",
    "builtin_memory_entries", "check_codeblocks_environment",
    "list_memory_entries", "main",
    "memory_entries", "process_request", "resolve_capture_parameters",
    "run_codeblocks_request", "write_adapter_descriptor", "write_memory_entry",
    "resolve_request_style",
]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _act(action, hint):
    return {"action": action, "hint": hint}


def _normalize_style(style):
    if style is None:
        return None
    text = str(style).strip().lower()
    if text in _STYLE_DATA:
        return text
    if text in SCENE_TO_STYLE:
        return SCENE_TO_STYLE[text]
    return None


def _style_or_raise(style):
    normalized = _normalize_style(style)
    if normalized is None:
        raise ValueError(
            "未知的 Code::Blocks 截图版式：%r（可选：%s）"
            % (style, " / ".join(STYLES)))
    return normalized


def _style_meta(style):
    return _STYLE_DATA[_style_or_raise(style)]


def _now():
    import datetime
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _ms_since(start):
    return max(0, int(round((time.perf_counter() - start) * 1000)))


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _excerpt(text, limit=2000):
    text = "" if text is None else str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...[truncated %d chars]" % (len(text) - limit)


def _os_label():
    system = platform.system() or os.name
    release = platform.release() or ""
    return ("%s %s" % (system, release)).strip()


def _write_json_atomic(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-%s" % uuid.uuid4().hex[:8])
    text = json.dumps(payload, ensure_ascii=False, indent=2,
                      allow_nan=False) + "\n"
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _png_info(path):
    """Return {width, height, bytes}; raise ValueError for non-PNG files."""
    with open(path, "rb") as handle:
        head = handle.read(24)
    if len(head) < 24 or head[:8] != _PNG_SIGNATURE or head[12:16] != b"IHDR":
        raise ValueError("不是有效 PNG（缺 PNG 签名或 IHDR）：%s" % path)
    width, height = struct.unpack(">II", head[16:24])
    return {"width": int(width), "height": int(height),
            "bytes": int(Path(path).stat().st_size)}


# ---------------------------------------------------------------------------
# structured error
# ---------------------------------------------------------------------------

class CodeBlocksAdapterError(Exception):
    """Structured adapter failure (never escapes ``process_request``)."""

    def __init__(self, error_code, message, *, next_actions=None, details=None):
        super().__init__(str(message))
        code = str(error_code or "codeblocks_internal_error")
        self.error_code = (code if _SAFE_ERROR_CODE_RE.match(code)
                           else "codeblocks_internal_error")
        self.next_actions = [dict(item) for item in (next_actions or [])
                             if isinstance(item, Mapping)]
        self.details = dict(details or {})


def _invalid(message, *, hint=None, details=None, next_actions=None):
    actions = []
    if hint:
        actions.append(_act("fix_request_parameters", hint))
    actions.extend([
        _act("check_descriptor_parameters",
             "requirement.software_id 必须是 codeblocks17、layout 必须是 "
             "single_window、scene 必须是 console_compact（compact 版式）或 "
             "console_overlap（overlap 版式）；context 参数说明见适配器描述符 "
             "parameters。"),
        _act("rerun_adapter",
             "修正请求后按同一 run_adapter 入口重跑；参数错误不会产出任何截图或证据，"
             "不会回退成旧命令或 CUA 操作。"),
    ])
    if next_actions:
        actions = list(next_actions) + actions
    return CodeBlocksAdapterError(
        "codeblocks_invalid_request", message, next_actions=actions,
        details=details)


def _environment_actions():
    return [
        _act("install_codeblocks17",
             "在 Windows 安装 Code::Blocks 17：安装目录需含 codeblocks17.exe、"
             "cb_console_runner.exe 与 MinGW/bin/g++.exe。"),
        _act("specify_cb_dir",
             "在请求 context 中传 cb_dir（及可选 mingw_dir），或设置 "
             "CODEBLOCKS_DIR / CODEBLOCKS_MINGW_DIR；Lead 的 CLI 可暴露为 "
             "--cb-dir / --mingw-dir。指定后按新契约复验，不要写死本机路径。"),
        _act("rerun_adapter",
             "安装 Code::Blocks 17 或指定 --cb-dir / context.cb_dir 后，用同一 "
             "requirement/context 按新契约复验：重跑 run_adapter"
             "（--request/--out-dir 不变），由现有 verify.py 判定。"),
        _act("revalidate_ported_adapter",
             "在真实 Code::Blocks 17 环境按新契约复验、跑通并留证据后，再按 "
             "ticket 06 生命周期（真实运行 + 证据门禁 + 首次完整报告用户确认）"
             "把状态从 ported 升级为 verified；升级前不得声称 verified。"),
    ]


def _pipeline_actions():
    return [
        _act("inspect_legacy_pipeline_output",
             "查看 details.message（旧 compile_codeblocks.py / capture_results.py "
             "的最后输出）与 out_dir/legacy 下的产物；修复源码或 Code::Blocks/"
             "MinGW 环境后重跑。"),
        _act("verify_environment",
             "确认 cb_dir 内有 codeblocks17.exe、cb_console_runner.exe，"
             "MinGW/bin/g++.exe 可执行；src_dir 必须是纯 ASCII 路径。"),
        _act("rerun_adapter",
             "修复后按同一契约重跑 run_adapter；不要绕过失败继续写报告，"
             "也不要手改 run.json / 复用旧 PNG。"),
    ]


def _program_exit_actions():
    return [
        _act("fix_program_and_rerun",
             "compile_codeblocks 实测进程退出码非 0（见 details.exit_codes）；"
             "先修程序逻辑或输入再重跑。不要把非 0 退出码的截图当作成功证据"
             "（旧 capture_results 把 “Process returned 0” 文本写死，本适配器不沿用）。"),
        _act("check_inputs",
             "若程序读 stdin，确认 context.jobs[].input / context.inputs 的"
             "单行文本与旧 --job NAME=INPUT 一致。"),
        _act("rerun_adapter", "修复后按同一契约重跑 run_adapter。"),
    ]


def _exit_unobserved_actions():
    return [
        _act("check_legacy_compile_output",
             "未能从 compile_codeblocks 输出解析到每个 job 的 "
             "'=== RUN <name> (rc=N) ==='；确认 core/codeblocks.py 的 "
             "compile_and_capture 完整执行、compile 输出未被替换/截断后重跑。"),
        _act("rerun_adapter",
             "未观测到真实进程退出码时不会标成功，也不会用旧截图冒充本次运行。"),
    ]


def _evidence_actions():
    return [
        _act("inspect_legacy_capture",
             "旧截图流程没有产出预期的 <style>_<name>.png，或截图不是合法 PNG；"
             "查看 details.expected / details.available 与 out_dir/legacy 下的"
             "capture 输出。"),
        _act("rerun_adapter",
             "修复窗口/源码路径/Code::Blocks 环境后重跑；不要手改 run.json "
             "或复用旧 PNG。"),
    ]


def _backend_actions():
    return [
        _act("unset_or_fix_capture_backend",
             "环境变量 %s 仅用于测试/仿真注入；正常运行时请取消该变量，"
             "仿真时修正为存在的 .py 路径或可导入的 module:function。" % CAPTURE_BACKEND_ENV),
        _act("rerun_adapter", "修正后按同一契约重跑 run_adapter。"),
    ]


def _internal_actions():
    return [
        _act("inspect_adapter_failure",
             "适配器发生未预期异常；查看 details.exception_type / message 与 "
             "out_dir 产物后重跑；若可复现请反馈适配器缺陷。"),
    ]


def _fallback_actions(error_code):
    return {
        "codeblocks_environment_unavailable": _environment_actions(),
        "codeblocks_legacy_pipeline_failed": _pipeline_actions(),
        "codeblocks_program_exit_nonzero": _program_exit_actions(),
        "codeblocks_exit_code_unobserved": _exit_unobserved_actions(),
        "codeblocks_evidence_missing": _evidence_actions(),
        "codeblocks_evidence_invalid": _evidence_actions(),
        "codeblocks_capture_backend_invalid": _backend_actions(),
        "codeblocks_internal_error": _internal_actions(),
    }.get(error_code, _internal_actions())


# ---------------------------------------------------------------------------
# descriptors / memory entries (status=ported)
# ---------------------------------------------------------------------------

def _lifecycle():
    return {
        "status": ADAPTER_STATUS,
        "ported": True,
        "verified": False,
        "verified_on": None,
        "verified_at": None,
        "revalidation_required": True,
        "promotion_requires": list(_LIFECYCLE_PROMOTION_REQUIREMENTS),
    }


def _provenance():
    return {
        "source": "builtin",
        "origin": "pdsu-lab-report",
        "legacy_version": "1.3.42",
        "legacy_feature_introduced": "1.3.31（Code::Blocks 自动截图，2026-12-25）",
        "legacy_scripts": [
            "scripts/compile_codeblocks.py",
            "scripts/capture_results.py",
            "scripts/win_capture.py",
            "scripts/codeblocks.py（旧仓库/本仓库 core/codeblocks.py）",
        ],
        "reused_modules": [
            "core/codeblocks.py",
            "core/compile_codeblocks.py",
            "core/capture_results.py",
            "core/win_capture.py",
        ],
        "migrated_into": "lab-report-skill/core/screenshot_codeblocks_adapter.py",
        "migrated_at": "2026-12-27",
        "ticket": "screenshot-memory/10",
        "author": "lab-report-skill Code::Blocks migration (ticket 10)",
        "legacy_repo_path_note": (
            "旧 pdsu-lab-report 仓库与 domains/pdsu-data-structures 下的同名脚本"
            "保持原样可用，未修改。"
        ),
    }


def _revalidation():
    return {
        "required": True,
        "status": "pending",
        "verified": False,
        "verified_on": None,
        "reason": (
            "旧流程仅作为历史基线迁移；尚未在真实 Windows + Code::Blocks 17 "
            "环境按新契约（run_adapter → verify.py）复验。"
        ),
        "steps": list(_REVALIDATION_STEPS),
    }


def _verification_meta():
    return {
        "status": ADAPTER_STATUS,
        "ported": True,
        "verified": False,
        "verified_on": None,
        "verified_at": None,
        "revalidated_under_new_contract": False,
        "real_run_under_new_contract": False,
        "legacy_environment_claimed": (
            "旧 pdsu-lab-report CHANGELOG 1.3.31 记录曾在 Windows + "
            "Code::Blocks 17（TDM-GCC 5.1.0）实机冒烟；属于历史记录，"
            "本仓库当前未复核，不能当作新契约下的 verified。"
        ),
        "evidence": None,
        "note": (
            "状态必须是 ported：不得仅凭历史记录或 fixture 成功就升级。"
            "真实环境跑通 + 现有证据门禁 + 用户确认（ticket 05/06）后才可 verified。"
        ),
    }


def _entry_paths(entry=None, adapter_dir=None):
    """Resolve entry/adapter_dir; absolute by default, relative kept as given.

    A relative pair is for memory entries shipped inside the builtin store
    (``screenshot_memory/builtin/index.json``): ``screenshot_memory.
    resolve_adapter_descriptor`` resolves it against the memory root.  Direct
    ``run_adapter`` callers should use the default absolute paths.
    """
    if entry is None:
        entry_value = str(ADAPTER_SCRIPT)
    else:
        raw = Path(entry).expanduser()
        entry_value = str(raw.resolve()) if raw.is_absolute() else str(entry)
    if adapter_dir is None:
        adapter_dir_value = str(CORE_DIR)
    else:
        raw = Path(adapter_dir).expanduser()
        adapter_dir_value = (str(raw.resolve()) if raw.is_absolute()
                             else str(adapter_dir))
    return entry_value, adapter_dir_value


def build_adapter_descriptor(style="compact", *, entry=None, adapter_dir=None):
    """Return the ticket-01 script adapter descriptor for one legacy style.

    The returned dict is JSON-serialisable and can be passed straight to
    ``core.screenshot_adapters.run_adapter`` (or written to a descriptor file
    for ``screenshot-adapter-run``).  ``status`` is always ``"ported"`` and
    ``verified`` is always ``False`` in this ticket.

    ``entry`` / ``adapter_dir`` are absolute by default.  For a builtin memory
    index (under ``screenshot_memory/builtin/``) use
    :func:`builtin_memory_entries`, which passes
    ``entry="screenshot_codeblocks_adapter.py"`` and
    ``adapter_dir="../../core"`` so ``screenshot_memory.resolve_adapter_descriptor``
    can resolve them relative to the memory root.
    """
    normalized = _style_or_raise(style)
    meta = _STYLE_DATA[normalized]
    entry_path, adapter_dir_path = _entry_paths(entry, adapter_dir)
    return {
        "adapter_id": meta["adapter_id"],
        "adapter_kind": ADAPTER_KIND,
        "entry": entry_path,
        "adapter_dir": adapter_dir_path,
        "description": meta["description"],
        "software_id": SOFTWARE_ID,
        "software_label": SOFTWARE_LABEL,
        "scene": meta["scene"],
        "scene_label": meta["scene_label"],
        "layout": LAYOUT,
        "version": ADAPTER_VERSION,
        "status": ADAPTER_STATUS,
        "ported": True,
        "verified": False,
        "verified_on": None,
        "verified_at": None,
        "verification_date": None,
        "revalidation_required": True,
        "lifecycle": _lifecycle(),
        "verification": _verification_meta(),
        "revalidation": _revalidation(),
        "provenance": _provenance(),
        "software_version": SOFTWARE_VERSION_LABEL,
        "os": "Windows",
        "dpi": None,
        "style": normalized,
        "style_label": meta["label"],
        "capabilities": [
            "compile_and_run_cpp",
            "capture_console_output",
            "stdin_input_echo",
            "window_layout_and_crop",
            "reuse_core_codeblocks_compile_and_capture",
            "legacy_style:" + normalized,
            "programmatic_capture_no_cua",
        ],
        "parameters": json.loads(json.dumps(_PARAMETERS, ensure_ascii=False)),
        "defaults": {
            "style": normalized,
            "layout": LAYOUT,
            "bin_dir": "<out_dir>/legacy/bin",
            "capture_dir": "<out_dir>/legacy/shots",
            "recommended_embed_width_pt": 440,
        },
        "legacy_baseline": json.loads(json.dumps(LEGACY_BASELINE,
                                                 ensure_ascii=False)),
        "known_limitations": list(_KNOWN_LIMITATIONS),
        "reference_samples": [],
        "memory_source": "builtin",
        "tags": ["codeblocks", "codeblocks17", "console", normalized, "ported"],
        "notes": [
            "legacy Code::Blocks 17 自动截图（ported）；未在真实环境按新契约复验。",
            "证据形态：kind=console / layout=single_window；不是 ide_plus_gui。",
            "复用 core/codeblocks.py 的 compile_and_capture / check_environment，"
            "不重写编译/截图逻辑，也不依赖 CUA。",
            "status 是生命周期状态（ported），不是 run_adapter 结果的 "
            "status=success/failed 字段。",
        ],
    }


def adapter_descriptors():
    """Return both legacy-style descriptors (compact first)."""
    return [build_adapter_descriptor(style) for style in STYLES]


def _memory_summary_lines(style):
    meta = _STYLE_DATA[style]
    return [
        "软件：%s" % SOFTWARE_LABEL,
        "场景：%s — %s" % (meta["scene"], meta["scene_label"]),
        "状态：ported（旧行为已迁移；尚未在真实 Code::Blocks 17 环境按新契约复验，"
        "不得当作 verified）",
        "来源：builtin · 迁移自 pdsu-lab-report 1.3.42 "
        "（compile_codeblocks.py / capture_results.py / win_capture.py）",
        "验证日期：无（待真实环境复验）；verified_on=null",
        "参考样张：无内置样张（旧仓库历史样张未随包分发，reference_samples=[]）",
        "入口：core/screenshot_codeblocks_adapter.py（adapter_kind=script，"
        "--request/--out-dir）",
        "参数：context.src_dir（或 project_dir / source_files）、context.jobs / "
        "names、context.inputs / input_text、context.cb_dir / mingw_dir、"
        "可选 context.bin_dir；requirement.scene 必须匹配。",
        "迁移能力：编译 → 运行 → 控制台结果 → 窗口布局/裁剪 → 截图（%s）→ "
        "标准输入回显；复用 core/codeblocks.py。" % style,
        "已知限制：仅 Windows；src_dir 纯 ASCII；旧流程只保存最终 PNG，无独立 "
        "raw_ide/raw_app，不满足 ide_plus_gui；bundle_evidence.py 还不能直接消费；"
        "详见 known_limitations。",
        "复验：真实 Code::Blocks 17 跑通新契约 + verify 门禁后，按 ticket 06 "
        "由用户确认升级为 verified。",
    ]


def build_memory_entry(style="compact", *, entry=None, adapter_dir=None):
    """Return a ScreenshotMemoryEntry-shaped dict plus human-readable card.

    Top-level ``entry`` / ``adapter_dir`` / ``adapter_kind`` / ... make the
    entry directly consumable by ``core.screenshot_memory.match_memory`` +
    ``resolve_adapter_descriptor`` (and by ``screenshot-memory-register`` for
    local candidates).  ``status``, ``ported``, ``verified``,
    ``verified_on`` and ``verification_date`` are explicit; a ``ported`` entry
    is never presented as verified.

    The default paths are absolute (runnable on this checkout).  Use
    :func:`builtin_memory_entries` for a relocatable builtin index under
    ``screenshot_memory/builtin/``.
    """
    normalized = _style_or_raise(style)
    meta = _STYLE_DATA[normalized]
    descriptor = build_adapter_descriptor(normalized, entry=entry,
                                           adapter_dir=adapter_dir)
    return {
        "adapter_id": descriptor["adapter_id"],
        "adapter_kind": ADAPTER_KIND,
        "entry": descriptor["entry"],
        "adapter_dir": descriptor["adapter_dir"],
        "software_id": SOFTWARE_ID,
        "software_label": SOFTWARE_LABEL,
        "scene": meta["scene"],
        "scene_label": meta["scene_label"],
        "layout": LAYOUT,
        "source": "builtin",
        "memory_source": "builtin",
        "status": ADAPTER_STATUS,
        "ported": True,
        "verified": False,
        "verified_on": None,
        "verified_at": None,
        "verification_date": None,
        "version": ADAPTER_VERSION,
        "style": normalized,
        "style_label": meta["label"],
        "description": meta["description"],
        "what_it_does": meta["what_it_does"],
        "parameters": descriptor["parameters"],
        "defaults": descriptor["defaults"],
        "known_limitations": list(_KNOWN_LIMITATIONS),
        "provenance": descriptor["provenance"],
        "reference_samples": [],
        "legacy_baseline": descriptor["legacy_baseline"],
        "lifecycle": descriptor["lifecycle"],
        "verification": descriptor["verification"],
        "revalidation": descriptor["revalidation"],
        "requires_revalidation": True,
        "revalidation_required": True,
        "adapter": descriptor,
        "memory_card": {
            "title": "Code::Blocks 17 · %s（ported）" % meta["label"],
            "software": SOFTWARE_LABEL,
            "scene": meta["scene"],
            "scene_label": meta["scene_label"],
            "status": ADAPTER_STATUS,
            "source": "builtin",
            "version": ADAPTER_VERSION,
            "verification_date": None,
            "verified_on": None,
            "reference_sample": None,
            "description": meta["description"],
            "what_it_does": meta["what_it_does"],
            "parameters": descriptor["parameters"],
            "known_limitations": list(_KNOWN_LIMITATIONS),
            "provenance": descriptor["provenance"],
            "requires_revalidation": True,
            "summary_lines": _memory_summary_lines(normalized),
        },
    }


def memory_entries():
    """Return both memory entries (compact first), absolute entry paths."""
    return [build_memory_entry(style) for style in STYLES]


def list_memory_entries():
    return memory_entries()


def builtin_memory_entries():
    """Return both entries with paths relative to ``screenshot_memory/builtin``.

    Use these for the shipped builtin index::

        {"schema_version": 1, "entries": builtin_memory_entries()}

    ``screenshot_memory.resolve_adapter_descriptor`` resolves
    ``entry="screenshot_codeblocks_adapter.py"`` and
    ``adapter_dir="../../core"`` against the memory root
    (``<repo>/screenshot_memory/builtin/`` → ``<repo>/core/``).
    """
    return [build_memory_entry(style,
                               entry="screenshot_codeblocks_adapter.py",
                               adapter_dir="../../core")
            for style in STYLES]


def write_adapter_descriptor(path, style="compact", *, entry=None,
                             adapter_dir=None):
    """Write one JSON adapter descriptor (for ``screenshot-adapter-run``)."""
    target = Path(path)
    _write_json_atomic(target, build_adapter_descriptor(
        style, entry=entry, adapter_dir=adapter_dir))
    return target


def write_memory_entry(path, style="compact", *, entry=None,
                       adapter_dir=None):
    """Write one JSON memory entry (descriptor + readable card)."""
    target = Path(path)
    _write_json_atomic(target, build_memory_entry(
        style, entry=entry, adapter_dir=adapter_dir))
    return target


# ---------------------------------------------------------------------------
# request identity / style / parameter resolution
# ---------------------------------------------------------------------------

def _identity(request, style=None):
    req = request.get("requirement") \
        if isinstance(request, Mapping) and isinstance(
            request.get("requirement"), Mapping) else {}
    data = request if isinstance(request, Mapping) else {}
    adapter_id = data.get("adapter_id")
    return {
        "adapter_id": adapter_id if isinstance(adapter_id, str) else None,
        "adapter_kind": (data.get("adapter_kind")
                         if isinstance(data.get("adapter_kind"), str)
                         else ADAPTER_KIND),
        "software_id": req.get("software_id")
        if isinstance(req.get("software_id"), str) else None,
        "scene": req.get("scene") if isinstance(req.get("scene"), str) else None,
        "layout": req.get("layout") if isinstance(req.get("layout"), str)
        else None,
        "slot": req.get("slot")
        if isinstance(req.get("slot"), (str, int))
        and not isinstance(req.get("slot"), bool) else None,
        "part_id": req.get("part_id")
        if isinstance(req.get("part_id"), str) else None,
        "request_id": data.get("request_id")
        if isinstance(data.get("request_id"), str) else None,
        "style": style,
    }


def _validate_request_envelope(request):
    if not isinstance(request, Mapping):
        raise _invalid(
            "request 顶层必须是 JSON 对象（当前 %s）。" % type(request).__name__,
            hint="按 ticket 01 契约传 {adapter_id, adapter_kind:'script', "
                 "requirement, context, out_dir}。")
    data = dict(request)
    adapter_id = data.get("adapter_id")
    if not isinstance(adapter_id, str) or not adapter_id.strip():
        raise _invalid("request.adapter_id 必须是非空字符串（当前 %r）。"
                       % (adapter_id,),
                       hint="使用 build_adapter_descriptor() 生成的 adapter_id。")
    data["adapter_id"] = adapter_id.strip()
    kind = data.get("adapter_kind")
    if kind is not None and kind != ADAPTER_KIND:
        raise _invalid("本适配器只实现 adapter_kind=script（当前 %r）。"
                       % (kind,), hint="adapter_kind 应为 'script'。")
    req = data.get("requirement")
    if req is None:
        req = {}
    if not isinstance(req, Mapping):
        raise _invalid("request.requirement 必须是 JSON 对象（当前 %s）。"
                       % type(req).__name__)
    ctx = data.get("context")
    if ctx is None:
        ctx = {}
    if not isinstance(ctx, Mapping):
        raise _invalid("request.context 必须是 JSON 对象（当前 %s）。"
                       % type(ctx).__name__)
    data["requirement"] = dict(req)
    data["context"] = dict(ctx)
    return data


def resolve_request_style(request):
    """Resolve compact/overlap from adapter_id / scene / explicit style.

    Raises ``CodeBlocksAdapterError(codeblocks_invalid_request)`` on conflicts.
    """
    if not isinstance(request, Mapping):
        raise _invalid("request 顶层必须是 JSON 对象。")
    adapter_id = request.get("adapter_id")
    adapter_id = adapter_id.strip() if isinstance(adapter_id, str) else None
    req = request.get("requirement") if isinstance(
        request.get("requirement"), Mapping) else {}
    ctx = request.get("context") if isinstance(
        request.get("context"), Mapping) else {}

    explicit_raw = None
    for bag in (ctx, req):
        if bag.get("style") is not None:
            explicit_raw = bag.get("style")
            break
    explicit = None
    if explicit_raw is not None:
        explicit = _normalize_style(explicit_raw)
        if explicit is None:
            raise _invalid(
                "未知的 style=%r；只支持 compact / overlap。" % (explicit_raw,),
                hint="style 通常可省略：由 adapter_id 或 requirement.scene 决定。")

    scene = req.get("scene") if isinstance(req.get("scene"), str) else None
    scene_style = SCENE_TO_STYLE.get(scene) if scene else None
    if scene is not None and scene_style is None:
        raise _invalid(
            "requirement.scene=%r 不是本适配器支持的场景（console_compact / "
            "console_overlap）。" % (scene,),
            hint="requirement.scene 必须与所选适配器描述符的 scene 一致。")

    style = ADAPTER_ID_TO_STYLE.get(adapter_id)
    if style is None:
        if explicit is not None:
            style = explicit
        elif scene_style is not None:
            style = scene_style
        elif isinstance(adapter_id, str) and adapter_id.endswith("_overlap"):
            style = "overlap"
        else:
            style = "compact"
    if explicit is not None and explicit != style:
        raise _invalid(
            "style=%r 与适配器/场景推断出的版式 %r 不一致。" % (explicit, style),
            hint="去掉显式 style，或使用匹配的 adapter_id / scene。")
    if scene_style is not None and scene_style != style:
        raise _invalid(
            "requirement.scene=%r（%s 版式）与 adapter_id=%r（%s 版式）不一致。"
            % (scene, scene_style, adapter_id, style),
            hint="选择匹配的 adapter_id 与 requirement.scene。")
    return style


def _validate_requirement_identity(req, style):
    sw = req.get("software_id")
    if sw is not None and sw != SOFTWARE_ID:
        raise _invalid(
            "requirement.software_id=%r 与本适配器声明的 %r 不一致。"
            % (sw, SOFTWARE_ID),
            hint="Code::Blocks 17 适配器的 software_id 是 codeblocks17。")
    layout = req.get("layout")
    if layout is not None and layout != LAYOUT:
        raise _invalid(
            "requirement.layout=%r 与本适配器布局 %r 不一致：Code::Blocks 旧截图"
            "只产出控制台/单窗口类证据，不能冒充 ide_plus_gui。"
            % (layout, LAYOUT),
            hint="requirement.layout 应为 single_window（与适配器描述符一致）。")


def _resolve_path_value(value, field):
    if isinstance(value, os.PathLike):
        raw = os.fspath(value)
    elif isinstance(value, str):
        raw = value
    else:
        raise _invalid("%s 必须是路径字符串（当前 %s）。"
                       % (field, type(value).__name__))
    if not raw.strip():
        raise _invalid("%s 不能为空字符串。" % field)
    try:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise _invalid("%s 无法解析为路径：%r（%s）。" % (field, raw, exc))


def _job_from_item(item):
    if isinstance(item, str):
        text = item.strip()
        name, sep, rest = text.partition("=")
        return {"name": name.strip(),
                "input_text": rest if (sep and rest != "") else None,
                "slot": None}
    if isinstance(item, Mapping):
        name = item.get("name", item.get("program", item.get("file")))
        inp = item.get("input", item.get("input_text", item.get("stdin")))
        return {"name": name, "input_text": inp, "slot": item.get("slot")}
    raise _invalid(
        "jobs 项必须是字符串 'name[=input]' 或 {name, input, slot} 对象"
        "（当前 %s）。" % type(item).__name__)


def _raw_jobs_to_items(raw):
    if isinstance(raw, str):
        return [_job_from_item(raw)]
    if isinstance(raw, Mapping):
        if any(key in raw for key in ("name", "program", "file")):
            return [_job_from_item(raw)]
        items = []
        for name, inp in raw.items():
            if not isinstance(name, str):
                raise _invalid("jobs 映射的键必须是程序名字符串。")
            items.append({"name": name, "input_text": inp, "slot": None})
        return items
    if isinstance(raw, (list, tuple)):
        return [_job_from_item(item) for item in raw]
    raise _invalid(
        "jobs 必须是字符串、对象或数组（当前 %s）。" % type(raw).__name__)


def _normalize_slot(value, label="slot"):
    if value is None:
        return None
    if isinstance(value, bool):
        raise _invalid("%s 不能是布尔值。" % label)
    if isinstance(value, int):
        return "%d." % value
    if not isinstance(value, str):
        raise _invalid("%s 必须是字符串或整数（当前 %s）。"
                       % (label, type(value).__name__))
    text = value.strip()
    return text or None


def _validate_input_text(value, label):
    if value is None:
        return None
    if isinstance(value, bool):
        raise _invalid("%s 不能是布尔值。" % label)
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        raise _invalid("%s 必须是字符串（当前 %s）。"
                       % (label, type(value).__name__))
    if value == "":
        return None
    for char in value:
        if char in _UNSAFE_INPUT_CHARS or ord(char) < 32 or ord(char) == 127:
            raise _invalid(
                "%s 含旧 capture_results 的 cmd 回显不安全字符 %r：旧流程把输入"
                "拼进 cmd.exe 命令行并 echo，可能破坏命令或造成命令注入。"
                "请改为单行纯文本，避免 & | < > ^ \" %% ! 与控制字符。"
                % (label, char),
                hint="把该 job 的输入改成单行文本（如 'data structure and "
                     "algorithm'），再重跑。")
    return value


def resolve_capture_parameters(request, style, out_dir):
    """Resolve legacy compile/capture parameters from one adapter request.

    Pure (no filesystem writes; reads only to validate the source directory and
    ``<name>.cpp`` existence).  Raises :class:`CodeBlocksAdapterError`
    (``codeblocks_invalid_request``) with actionable messages.
    """
    style = _style_or_raise(style)
    out_path = Path(out_dir).expanduser().resolve()
    req = request.get("requirement") if isinstance(
        request.get("requirement"), Mapping) else {}
    ctx = request.get("context") if isinstance(
        request.get("context"), Mapping) else {}

    def first(keys):
        # context wins over requirement, then earlier keys win.
        for bag in (ctx, req):
            for key in keys:
                if key in bag and bag[key] is not None:
                    value = bag[key]
                    if isinstance(value, str) and not value.strip():
                        continue
                    return value
        return None

    # ---- style consistency ------------------------------------------------
    explicit_style = first(("style",))
    if explicit_style is not None:
        normalized = _normalize_style(explicit_style)
        if normalized != style:
            raise _invalid(
                "style=%r 与请求/适配器推断出的版式 %r 不一致。"
                % (explicit_style, style),
                hint="去掉显式 style，或使用匹配的 adapter_id / scene。")
    _validate_requirement_identity(req, style)

    # ---- source directory --------------------------------------------------
    source_files_raw = first(("source_files",))
    if source_files_raw is not None and not isinstance(
            source_files_raw, (list, tuple)):
        raise _invalid("context.source_files 必须是路径字符串数组。")
    src_value = first(("src_dir", "source_dir", "project_dir"))
    if src_value is None and source_files_raw:
        parents = set()
        for item in source_files_raw:
            if isinstance(item, str) and item.strip():
                candidate = Path(item).expanduser()
                if candidate.suffix.lower() == ".cpp":
                    parents.add(candidate.parent)
        if len(parents) == 1:
            src_value = str(next(iter(parents)))
    if src_value is None:
        raise _invalid(
            "未指定源码目录：请在 context 传 src_dir（或 source_dir / "
            "project_dir，或同目录的 source_files）。",
            hint="context.src_dir 必须指向包含 <job>.cpp 的纯 ASCII 目录。")
    src_dir = _resolve_path_value(src_value, "src_dir")
    if not src_dir.is_dir():
        raise _invalid(
            "源码目录不存在或不是目录：%s。" % src_dir,
            hint="检查 context.src_dir / context.project_dir 是否指向本次源码目录。")
    if not str(src_dir).isascii():
        raise _invalid(
            "源码目录必须是纯 ASCII 路径（旧 Code::Blocks GUI 在中文路径下打不开"
            "文件）：%s。" % src_dir,
            hint="把源码复制到纯 ASCII 路径（如 C:/lab/src）后把 context.src_dir "
                 "指向该目录再重跑。")

    # ---- jobs / names ------------------------------------------------------
    raw_jobs = first(("jobs", "job"))
    raw_names = first(("names",))
    sf_names = []
    if source_files_raw:
        for item in source_files_raw:
            if isinstance(item, str) and item.strip():
                if Path(item).suffix.lower() == ".cpp":
                    sf_names.append(Path(item).stem)
    if raw_jobs is not None:
        job_items = _raw_jobs_to_items(raw_jobs)
    elif raw_names is not None:
        if isinstance(raw_names, str):
            raw_names = [raw_names]
        if not isinstance(raw_names, (list, tuple)):
            raise _invalid("names 必须是程序名数组。")
        job_items = [_job_from_item(str(name)) for name in raw_names]
    elif sf_names:
        job_items = [_job_from_item(name) for name in sf_names]
    else:
        job_items = [_job_from_item(path.stem)
                     for path in sorted(src_dir.glob("*.cpp"))]
    if not job_items:
        raise _invalid(
            "没有可运行/截图的程序：%s 下没有 .cpp，且未提供 context.jobs / "
            "names / source_files。" % src_dir,
            hint="传 context.jobs=['exam3-1']（或 jobs 数组）指定要编译并截图的"
                 "<name>.cpp。")

    names = []
    job_inputs = {}
    job_slots = {}
    for item in job_items:
        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise _invalid("每个 job 必须有非空字符串 name。")
        name = raw_name.strip()
        if not _JOB_NAME_RE.match(name):
            raise _invalid(
                "job 名 %r 不合法：只允许 ASCII 字母/数字开头，后接字母、数字、"
                "下划线、点或连字符（最长 100 字符）。旧流程把名字用在窗口标题、"
                "文件名与 --job 参数里，不能含空格、路径分隔符或元字符。" % name,
                hint="把源码命名为 ASCII 程序名（如 exam3-1.cpp），job 名与之一致。")
        if name in names:
            raise _invalid("job 名重复：%s。" % name)
        source_path = src_dir / (name + ".cpp")
        if not source_path.is_file():
            raise _invalid(
                "找不到 job 对应的源码：%s。" % source_path,
                hint="src_dir 下需有 <job 名>.cpp；检查 context.jobs 与 src_dir。")
        names.append(name)
        job_inputs[name] = _validate_input_text(
            item.get("input_text"), "job %r 的 input" % name)
        job_slots[name] = _normalize_slot(item.get("slot"),
                                          "job %r 的 slot" % name)

    # ---- inputs / input_text ----------------------------------------------
    raw_inputs = first(("inputs",))
    inputs_map = {}
    if raw_inputs is not None:
        if not isinstance(raw_inputs, Mapping):
            raise _invalid(
                "context.inputs 必须是 {程序名: 单行输入文本} 对象。")
        for key, value in raw_inputs.items():
            if not isinstance(key, str) or not key.strip():
                raise _invalid("context.inputs 的键必须是程序名字符串。")
            if key not in names:
                raise _invalid(
                    "context.inputs 指定了不在本次 jobs 中的程序名 %r"
                    "（jobs: %s）。" % (key, ", ".join(names)),
                    hint="inputs 的键必须与 jobs 的程序名一致。")
            inputs_map[key] = _validate_input_text(
                value, "inputs[%r]" % key)
    global_input = first(("input_text",))
    if global_input is not None:
        global_input = _validate_input_text(global_input, "input_text")
        if len(names) > 1:
            unresolved = [name for name in names
                          if job_inputs.get(name) is None
                          and inputs_map.get(name) is None]
            if unresolved:
                raise _invalid(
                    "有多个 jobs（%s）时 context.input_text 有歧义；%s 没有单独"
                    "输入。请用 context.inputs={name: text} 或 jobs[].input。"
                    % (", ".join(names), ", ".join(unresolved)),
                    hint="多程序请逐个给输入（jobs[].input 或 context.inputs "
                         "映射）；只有单个 job 时才能用 input_text。")

    resolved_jobs = []
    for name in names:
        input_text = job_inputs.get(name)
        if input_text is None:
            input_text = inputs_map.get(name)
        if input_text is None and len(names) == 1:
            input_text = global_input
        resolved_jobs.append({"name": name, "input_text": input_text,
                              "slot": job_slots.get(name)})

    slots_raw = first(("slots",))
    slots_map = {}
    if slots_raw is not None:
        if not isinstance(slots_raw, Mapping):
            raise _invalid("context.slots 必须是 {程序名: 图位} 对象。")
        for key, value in slots_raw.items():
            if not isinstance(key, str) or key not in names:
                raise _invalid(
                    "context.slots 指定了不在本次 jobs 中的程序名 %r。"
                    % (key,))
            slots_map[key] = _normalize_slot(value, "slots[%r]" % key)
    req_slot = _normalize_slot(req.get("slot"), "requirement.slot")
    for job in resolved_jobs:
        slot = job["slot"]
        if slot is None:
            slot = slots_map.get(job["name"])
        if slot is None and len(resolved_jobs) == 1:
            slot = req_slot
        job["slot"] = slot

    # ---- dirs / env inputs -------------------------------------------------
    bin_value = first(("bin_dir",))
    bin_dir = (_resolve_path_value(bin_value, "bin_dir") if bin_value is not None
               else out_path / "legacy" / "bin")
    capture_dir = out_path / "legacy" / "shots"
    cb_value = first(("cb_dir",))
    cb_dir = (str(_resolve_path_value(cb_value, "cb_dir"))
              if cb_value is not None else None)
    mingw_value = first(("mingw_dir",))
    mingw_dir = (str(_resolve_path_value(mingw_value, "mingw_dir"))
                 if mingw_value is not None else None)
    project_value = first(("project_dir",))
    project_dir = (str(_resolve_path_value(project_value, "project_dir"))
                   if project_value is not None else str(src_dir))

    compiled_inputs = {job["name"]: job["input_text"]
                       for job in resolved_jobs
                       if job["input_text"] is not None}
    legacy_jobs = []
    for job in resolved_jobs:
        text = job["input_text"]
        legacy_jobs.append(job["name"] if text is None
                           else "%s=%s" % (job["name"], text))

    return {
        "style": style,
        "src_dir": str(src_dir),
        "bin_dir": str(bin_dir),
        "capture_dir": str(capture_dir),
        "project_dir": project_dir,
        "jobs": resolved_jobs,
        "names": names,
        "inputs": compiled_inputs,
        "legacy_jobs": legacy_jobs,
        "cb_dir": cb_dir,
        "mingw_dir": mingw_dir,
    }


# ---------------------------------------------------------------------------
# environment check
# ---------------------------------------------------------------------------

def _env_next_actions():
    return _environment_actions()


def _unavailable_env(message, *, missing, cb_dir=None, mingw_dir=None,
                     requested_cb_dir=None, requested_mingw_dir=None):
    return {
        "available": False,
        "missing": list(missing or []),
        "message": message,
        "cb_dir": cb_dir,
        "mingw_dir": mingw_dir,
        "requested_cb_dir": requested_cb_dir,
        "requested_mingw_dir": requested_mingw_dir,
        "platform": platform.system() or os.name,
        "platform_supported": os.name == "nt",
        "next_actions": _env_next_actions(),
        "notes": [
            "状态保持 ported；缺环境时不会产出截图、run.json 或成功结果。",
            "不伪造 Code::Blocks 17 运行结果，也不回退到 CUA/虚拟桌面。",
        ],
    }


def check_codeblocks_environment(cb_dir=None, mingw_dir=None):
    """Structured availability check for the legacy Code::Blocks 17 flow.

    Delegates to :func:`core.codeblocks.check_environment` (the existing
    detector) but:

    * validates an **explicit** ``cb_dir`` / ``mingw_dir`` strictly — an
      invalid explicit path fails instead of silently falling back to another
      installation (deterministic and avoids capturing with the wrong IDE);
    * adds structured ``next_actions`` (install / specify cb_dir / rerun /
      revalidate) that callers can act on;
    * never raises for a missing environment.
    """
    requested_cb = None
    requested_mingw = None
    if cb_dir is not None:
        try:
            requested_cb = str(Path(str(cb_dir)).expanduser().resolve())
        except (OSError, ValueError, RuntimeError):
            requested_cb = str(cb_dir)
        candidate = Path(str(cb_dir)).expanduser()
        missing = []
        if not candidate.is_dir():
            missing.append("Code::Blocks 17（cb_dir 不存在）")
        else:
            for exe in ("codeblocks17.exe", "cb_console_runner.exe"):
                if not (candidate / exe).is_file():
                    missing.append(exe)
        if missing:
            return _unavailable_env(
                "显式指定的 cb_dir 不是可用的 Code::Blocks 17 安装目录："
                "缺少 %s（cb_dir=%s）。不会回退到自动发现，避免用错安装。"
                % ("、".join(missing), candidate),
                missing=missing, cb_dir=requested_cb,
                requested_cb_dir=requested_cb,
                requested_mingw_dir=requested_mingw)
    if mingw_dir is not None:
        try:
            requested_mingw = str(Path(str(mingw_dir)).expanduser().resolve())
        except (OSError, ValueError, RuntimeError):
            requested_mingw = str(mingw_dir)
        candidate = Path(str(mingw_dir)).expanduser()
        if not (candidate / "bin" / "g++.exe").is_file():
            return _unavailable_env(
                "显式指定的 mingw_dir 缺少 bin/g++.exe：%s。" % candidate,
                missing=["MinGW"], mingw_dir=requested_mingw,
                requested_cb_dir=requested_cb,
                requested_mingw_dir=requested_mingw)
    try:
        core_result = _legacy_codeblocks.check_environment(cb_dir, mingw_dir)
    except Exception as exc:  # detection must never escape as a crash
        return _unavailable_env(
            "Code::Blocks 环境检查失败：%s: %s" % (type(exc).__name__, exc),
            missing=["Code::Blocks 17"], cb_dir=requested_cb,
            mingw_dir=requested_mingw, requested_cb_dir=requested_cb,
            requested_mingw_dir=requested_mingw)
    if not isinstance(core_result, Mapping) or not core_result.get("available"):
        core_result = core_result if isinstance(core_result, Mapping) else {}
        missing = list(core_result.get("missing") or ["Code::Blocks 17"])
        message = core_result.get("message") or "Code::Blocks 17 自动截图环境不可用"
        return _unavailable_env(
            "%s（缺失：%s）。需要 Windows + codeblocks17.exe + "
            "cb_console_runner.exe + MinGW/bin/g++.exe。"
            % (message, "、".join(str(item) for item in missing)),
            missing=missing,
            cb_dir=(str(Path(core_result["cb_dir"]).resolve())
                    if core_result.get("cb_dir") else requested_cb),
            mingw_dir=(str(Path(core_result["mingw_dir"]).resolve())
                       if core_result.get("mingw_dir") else requested_mingw),
            requested_cb_dir=requested_cb,
            requested_mingw_dir=requested_mingw)
    cb_out = str(Path(core_result["cb_dir"]).expanduser().resolve())
    mingw_out = str(Path(core_result["mingw_dir"]).expanduser().resolve())
    return {
        "available": True,
        "missing": [],
        "message": "Code::Blocks 17 环境可用（ported 适配器；尚未在新契约下复验）。",
        "cb_dir": cb_out,
        "mingw_dir": mingw_out,
        "requested_cb_dir": requested_cb,
        "requested_mingw_dir": requested_mingw,
        "platform": platform.system() or os.name,
        "platform_supported": os.name == "nt",
        "next_actions": [],
        "notes": [
            "环境探测成功不等于适配器 verified：真实复验仍待执行（ticket 06）。",
        ],
    }


# ---------------------------------------------------------------------------
# capture backend loading / result parsing
# ---------------------------------------------------------------------------

def _load_capture_backend():
    """Return (callable, label). Default = core.codeblocks.compile_and_capture."""
    spec = (os.environ.get(CAPTURE_BACKEND_ENV) or "").strip()
    default = getattr(_legacy_codeblocks, "compile_and_capture", None)
    if not spec:
        if not callable(default):
            raise CodeBlocksAdapterError(
                "codeblocks_internal_error",
                "core.codeblocks.compile_and_capture 不存在或不可调用。",
                next_actions=_internal_actions())
        return default, "core.codeblocks.compile_and_capture"

    import importlib
    import importlib.util

    candidate = Path(spec).expanduser()
    try:
        if candidate.is_file():
            resolved = candidate.resolve()
            module_spec = importlib.util.spec_from_file_location(
                "_screenshot_codeblocks_capture_backend", resolved)
            if module_spec is None or module_spec.loader is None:
                raise ImportError("无法从 %s 加载 Python 模块" % resolved)
            module = importlib.util.module_from_spec(module_spec)
            module_spec.loader.exec_module(module)
            fn = getattr(module, "compile_and_capture", None)
            label = str(resolved)
        elif ":" in spec:
            module_name, _, attr = spec.partition(":")
            module = importlib.import_module(module_name.strip())
            fn = getattr(module, attr.strip(), None)
            label = spec
        else:
            raise FileNotFoundError("找不到 %s 指向的脚本或模块" % spec)
    except Exception as exc:
        raise CodeBlocksAdapterError(
            "codeblocks_capture_backend_invalid",
            "无法加载测试/仿真捕获后端（%s=%r）：%s: %s"
            % (CAPTURE_BACKEND_ENV, spec, type(exc).__name__, exc),
            next_actions=_backend_actions(),
            details={"env": CAPTURE_BACKEND_ENV, "value": spec,
                     "exception_type": type(exc).__name__})
    if not callable(fn):
        raise CodeBlocksAdapterError(
            "codeblocks_capture_backend_invalid",
            "测试/仿真捕获后端不可调用（%s=%r）：需提供与 "
            "core.codeblocks.compile_and_capture 同签名的 compile_and_capture。"
            % (CAPTURE_BACKEND_ENV, spec),
            next_actions=_backend_actions(),
            details={"env": CAPTURE_BACKEND_ENV, "value": spec})
    return fn, label


def _parse_run_exit_codes(compile_stdout):
    """Parse real per-job exit codes printed by legacy compile_codeblocks.py."""
    codes = {}
    for match in _RUN_LINE_RE.finditer(compile_stdout or ""):
        codes[match.group("name")] = int(match.group("rc"))
    return codes


def _as_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _clean_owned_dir(path):
    """Remove a directory this adapter owns inside its out_dir (if present)."""
    path = Path(path)
    if path.is_symlink() or path.is_file():
        path.unlink()
        return
    if path.is_dir():
        shutil.rmtree(path)


# ---------------------------------------------------------------------------
# evidence bundle assembly
# ---------------------------------------------------------------------------

def _collect_evidence(*, params, style, outcome, out_dir, request, started_at):
    """Validate legacy outcome and turn it into standard console evidence.

    Returns ``(manifest, figures, job_records)``.  Raises structured errors.
    """
    meta = _STYLE_DATA[style]
    out_path = Path(out_dir)
    if not isinstance(outcome, Mapping):
        raise CodeBlocksAdapterError(
            "codeblocks_evidence_invalid",
            "旧编译/截图流程返回值必须是对象（当前 %s）。"
            % type(outcome).__name__,
            next_actions=_evidence_actions())
    screenshots_raw = outcome.get("screenshots")
    if not isinstance(screenshots_raw, (list, tuple)):
        raise CodeBlocksAdapterError(
            "codeblocks_evidence_invalid",
            "旧编译/截图流程返回值缺少 screenshots 列表（当前 %r）。"
            % (type(screenshots_raw).__name__,),
            next_actions=_evidence_actions())
    compile_stdout = _as_text(outcome.get("compile"))
    capture_stdout = _as_text(outcome.get("capture"))

    names = [job["name"] for job in params["jobs"]]
    exit_codes = _parse_run_exit_codes(compile_stdout)
    unobserved = [name for name in names if name not in exit_codes]
    if unobserved:
        raise CodeBlocksAdapterError(
            "codeblocks_exit_code_unobserved",
            "未能从 legacy compile_codeblocks 输出观测到以下程序的真实退出码：%s。"
            "不会用旧截图或写死的 “Process returned 0” 文本标成功。"
            % "、".join(unobserved),
            next_actions=_exit_unobserved_actions(),
            details={
                "unobserved_jobs": unobserved,
                "observed_exit_codes": exit_codes,
                "compile_excerpt": _excerpt(compile_stdout, 1500),
                "legacy_style": style,
            })
    nonzero = {name: exit_codes[name] for name in names
               if exit_codes[name] != 0}
    if nonzero:
        raise CodeBlocksAdapterError(
            "codeblocks_program_exit_nonzero",
            "程序真实退出码非 0：%s。旧 capture_results 会把 “Process returned 0” "
            "写死并仍截图；本适配器拒绝把非 0 退出码当作成功证据。"
            % "，".join("%s rc=%d" % (name, rc)
                       for name, rc in nonzero.items()),
            next_actions=_program_exit_actions(),
            details={
                "exit_codes": exit_codes,
                "nonzero_jobs": nonzero,
                "compile_excerpt": _excerpt(compile_stdout, 1500),
                "legacy_style": style,
            })

    capture_dir = Path(params["capture_dir"])
    sources_dir = out_path / "sources"
    sources_dir.mkdir(parents=True, exist_ok=True)
    captures = []
    figures = []
    source_files = []
    interactions = []
    job_records = []
    for job in params["jobs"]:
        name = job["name"]
        slot = job.get("slot")
        src_path = Path(params["src_dir"]) / (name + ".cpp")
        try:
            source_bytes = src_path.read_bytes()
        except OSError as exc:
            raise _invalid("无法读取源码文件 %s：%s" % (src_path, exc))
        src_sha = _sha256_bytes(source_bytes)
        source_rel = "sources/%s.cpp" % name
        source_dest = out_path / source_rel
        source_dest.write_bytes(source_bytes)
        source_files.append({"path": source_rel, "sha256": src_sha})

        expected = "%s_%s.png" % (style, name)
        shot_src = capture_dir / expected
        if not shot_src.is_file():
            available = sorted(p.name for p in capture_dir.glob("*.png"))
            raise CodeBlocksAdapterError(
                "codeblocks_evidence_missing",
                "旧截图流程没有产出预期的 %s（capture_dir=%s；实际 PNG：%s）。"
                % (expected, capture_dir,
                   ", ".join(available) if available else "无"),
                next_actions=_evidence_actions(),
                details={"expected": [expected], "available": available,
                         "capture_dir": str(capture_dir),
                         "legacy_style": style,
                         "screenshots_returned": [str(item)
                                                  for item in screenshots_raw],
                         "capture_excerpt": _excerpt(capture_stdout, 1500)})
        try:
            info = _png_info(shot_src)
        except (OSError, ValueError) as exc:
            raise CodeBlocksAdapterError(
                "codeblocks_evidence_invalid",
                "旧截图流程产出的 %s 不是有效 PNG：%s" % (expected, exc),
                next_actions=_evidence_actions(),
                details={"path": str(shot_src), "legacy_style": style,
                         "capture_excerpt": _excerpt(capture_stdout, 1500)})
        dest = out_path / expected
        shutil.copyfile(shot_src, dest)
        shot_sha = _sha256_file(dest)

        capture = {
            "role": "ide",
            "path": expected,
            "sha256": shot_sha,
            "width": info["width"],
            "height": info["height"],
            "bytes": info["bytes"],
            "method": meta["legacy_method"],
            "shot": name,
            "layout": LAYOUT,
            "legacy_style": style,
            "single_frame": meta["single_frame"],
            "composite": meta["composite"],
            "overlap_confirmed": False,
            "role_note": (
                "legacy console evidence：这是旧 Code::Blocks 自动截图流程的最终 "
                "PNG（%s），不是 GUI 应用窗口的独立 raw_app；旧流程不保存 "
                "raw_ide/raw_app 对。" % meta["legacy_output"]),
        }
        if slot is not None:
            capture["slot"] = slot
        captures.append(capture)

        figure = {
            "slot": slot,
            "path": expected,
            "sha256": shot_sha,
            "width": info["width"],
            "height": info["height"],
            "single_frame": meta["single_frame"],
            "composite": meta["composite"],
            "overlap_confirmed": False,
            "layout": LAYOUT,
            "shot": name,
            "role": "ide",
        }
        figures.append(figure)

        actual = ("compile_codeblocks 实测进程 rc=%d（见 run.exit_codes）；"
                  "最终截图为 %s" % (exit_codes[name], expected))
        interactions.append({
            "step": "编译并运行 %s（旧 Code::Blocks 自动流程）" % name,
            "expected": "进程退出码 0，生成 <name>.exe、<name>_output.txt 与截图",
            "actual": actual,
            "pass": True,
            "evidence": expected,
        })
        job_records.append({
            "name": name,
            "slot": slot,
            "input_text": job["input_text"],
            "exit_code": exit_codes[name],
            "source": source_rel,
            "screenshot": expected,
            "legacy_style": style,
        })

    recorded_at = _now()
    request_id = request.get("request_id") \
        if isinstance(request.get("request_id"), str) else ""
    run_id = "codeblocks-" + (request_id[:12] or uuid.uuid4().hex[:12])
    warnings = _ported_warnings(style)
    manifest = {
        "schema_version": 1,
        "tool": "lab-report-skill/core/screenshot_codeblocks_adapter.py",
        "kind": "console",
        "layout": LAYOUT,
        "run_id": run_id,
        "shot_name": (names[0] if len(names) == 1 else "codeblocks"),
        "recorded_at": recorded_at,
        "adapter_id": request.get("adapter_id"),
        "adapter": {
            "adapter_id": request.get("adapter_id"),
            "adapter_version": ADAPTER_VERSION,
            "adapter_kind": ADAPTER_KIND,
            "adapter_status": ADAPTER_STATUS,
            "status": ADAPTER_STATUS,
            "ported": True,
            "verified": False,
            "software_id": SOFTWARE_ID,
            "software_label": SOFTWARE_LABEL,
            "scene": meta["scene"],
            "layout": LAYOUT,
            "revalidation_required": True,
        },
        "adapter_status": ADAPTER_STATUS,
        "ported": True,
        "verified": False,
        "lifecycle": _lifecycle(),
        "revalidation": _revalidation(),
        "legacy": {
            "origin": "pdsu-lab-report",
            "style": style,
            "output": meta["legacy_output"],
            "command": meta["legacy_command"],
            "scripts": [
                "core/compile_codeblocks.py",
                "core/capture_results.py",
                "core/win_capture.py",
                "core/codeblocks.py",
            ],
            "src_dir": params["src_dir"],
            "bin_dir": params["bin_dir"],
            "capture_dir": params["capture_dir"],
            "raw_capture_pair_available": False,
            "evidence_form": (
                "legacy_final_png_only: 无独立 raw_ide/raw_app，无自动 overlap "
                "几何元数据；kind=console / layout=single_window"),
            "compile_excerpt": _excerpt(compile_stdout, 2000),
            "capture_excerpt": _excerpt(capture_stdout, 2000),
            "process_management": (
                "旧 capture_results 只结束自己启动的 Code::Blocks/控制台进程，"
                "不 taskkill /IM；本适配器不改动用户源码。"),
            "recommended_embed_width_pt": 440,
        },
        "project": params.get("project_dir") or params["src_dir"],
        "jobs": job_records,
        "run": {
            "started_at": started_at,
            "finished_at": recorded_at,
            "capture_only": False,
            "exit_code": 0,
            "exit_code_observed": True,
            "exit_code_source": (
                "compile_codeblocks stdout '=== RUN <name> (rc=N) ===' "
                "(actual process return code; not OCR, not hard-coded text)"),
            "hotkey": [],
            "exit_codes": {job["name"]: exit_codes[job["name"]]
                           for job in params["jobs"]},
        },
        "captures": captures,
        "composites": [],
        "source_files": source_files,
        "interactions": interactions,
        "cleanup": {
            "temp_files_removed": True,
            "user_files_restored": True,
            "notes": (
                "未创建系统临时文件：所有中间产物集中在 out_dir/legacy（保留供"
                "审计）；源码只读并复制到 out_dir/sources；不修改用户源码；"
                "只结束旧流程自己启动的 Code::Blocks/控制台进程，不 taskkill /IM。"
                "若显式提供 context.bin_dir，编译产物保留在该目录（用户指定）。"),
        },
        "warnings": list(warnings),
        "final_verification_required": True,
    }
    return manifest, figures, job_records


def _ported_warnings(style=None):
    warnings = [PORTED_WARNING]
    meta = _STYLE_DATA.get(style) if style else None
    if meta:
        warnings.extend(meta["warnings"])
    warnings.append(_OUTPUT_CONSOLE_WARNING)
    return warnings


# ---------------------------------------------------------------------------
# request processing
# ---------------------------------------------------------------------------

def _failure_result(identity, exc, timings):
    style = identity.get("style")
    details = dict(exc.details or {})
    details.setdefault("adapter_error_code", exc.error_code)
    return {
        "ok": False,
        "status": "failed",
        "adapter_id": identity.get("adapter_id"),
        "adapter_kind": identity.get("adapter_kind") or ADAPTER_KIND,
        "adapter_version": ADAPTER_VERSION,
        "adapter_status": ADAPTER_STATUS,
        "ported": True,
        "verified": False,
        "lifecycle": _lifecycle(),
        "software_id": identity.get("software_id") or SOFTWARE_ID,
        "software_label": SOFTWARE_LABEL,
        "scene": identity.get("scene"),
        "layout": identity.get("layout") or LAYOUT,
        "slot": identity.get("slot"),
        "part_id": identity.get("part_id"),
        "error": str(exc) or exc.error_code,
        "error_code": exc.error_code,
        "next_actions": (exc.next_actions if exc.next_actions
                         else _fallback_actions(exc.error_code)),
        "evidence": {"run_json": None, "figures": [],
                     "verification": None},
        "timings": timings,
        "warnings": _ported_warnings(style),
        "details": details,
        "request_id": identity.get("request_id"),
        "software_version": SOFTWARE_VERSION_LABEL,
        "os": _os_label(),
        "dpi": None,
    }


def _request_load_failure(message, request_path, out_dir):
    error = CodeBlocksAdapterError(
        "codeblocks_invalid_request",
        "无法读取 --request 文件或它不是合法 JSON 对象：%s" % message,
        next_actions=[
            _act("fix_request_file",
                 "确认 --request 指向 run_adapter 写出的 _adapter_request.json"
                 "（顶层 JSON 对象），或改用统一 run_adapter 入口重新生成请求。"),
            _act("rerun_adapter", "修正请求文件后重跑；不会产出任何截图或证据。"),
        ],
        details={"request_path": str(request_path),
                 "out_dir": str(out_dir)})
    identity = {"adapter_id": None, "adapter_kind": ADAPTER_KIND,
                "request_id": None}
    return _failure_result(identity, error,
                           {"total_ms": 0, "stages": {}})


def process_request(request, out_dir, *, capture_fn=None):
    """Process one adapter request and return the JSON-safe raw result.

    The caller (``main``) writes ``result.json`` / stdout.  This function writes
    evidence under ``out_dir`` and never raises for expected failures.
    """
    started = time.perf_counter()
    clock = {"validate_ms": 0, "environment_ms": 0, "legacy_capture_ms": 0,
             "evidence_ms": 0, "write_ms": 0}
    out_path = Path(out_dir).expanduser().resolve()
    identity = _identity(request if isinstance(request, Mapping) else {})

    def timings():
        return {"total_ms": _ms_since(started),
                "stages": {key: int(value) for key, value in clock.items()}}

    try:
        data = _validate_request_envelope(request)
        style = resolve_request_style(data)
        identity = _identity(data, style)

        t = time.perf_counter()
        params = resolve_capture_parameters(data, style, out_path)
        clock["validate_ms"] = _ms_since(t)

        # ---- drop stale adapter-owned artifacts from a previous run --------
        # A reused out_dir must never keep an old success-looking run.json /
        # PNG next to a new failure result.  Only files this adapter itself
        # owns are touched; the ticket-01 runner has already snapshotted the
        # old run.json for its stale-output guard.
        for stale_name in ("run.json", "environment.json"):
            stale = out_path / stale_name
            if stale.is_file() or stale.is_symlink():
                stale.unlink()
        for job in params["jobs"]:
            for stale_style in STYLES:
                stale_png = out_path / ("%s_%s.png" % (stale_style,
                                                      job["name"]))
                if stale_png.is_file() or stale_png.is_symlink():
                    stale_png.unlink()
        _clean_owned_dir(out_path / "legacy")
        _clean_owned_dir(out_path / "sources")

        t = time.perf_counter()
        env_info = check_codeblocks_environment(params.get("cb_dir"),
                                                params.get("mingw_dir"))
        clock["environment_ms"] = _ms_since(t)
        if not env_info.get("available"):
            try:
                out_path.mkdir(parents=True, exist_ok=True)
                _write_json_atomic(out_path / "environment.json", env_info)
            except OSError:
                pass
            raise CodeBlocksAdapterError(
                "codeblocks_environment_unavailable",
                "Code::Blocks 17 自动截图环境不可用：%s "
                "状态保持 ported，未产出任何截图或成功证据。"
                % env_info.get("message", "未知原因"),
                next_actions=list(env_info.get("next_actions")
                                  or _environment_actions()),
                details={
                    "environment": env_info,
                    "missing": list(env_info.get("missing") or []),
                    "cb_dir": env_info.get("requested_cb_dir"),
                    "mingw_dir": env_info.get("requested_mingw_dir"),
                    "legacy_style": style,
                })

        # ---- prepare adapter-owned directories -----------------------------
        out_path.mkdir(parents=True, exist_ok=True)
        legacy_dir = out_path / "legacy"
        capture_dir = Path(params["capture_dir"])
        capture_dir.mkdir(parents=True, exist_ok=True)
        bin_dir = Path(params["bin_dir"])
        bin_dir.mkdir(parents=True, exist_ok=True)

        backend = capture_fn if capture_fn is not None else _load_capture_backend()[0]

        started_at = _now()
        t = time.perf_counter()
        try:
            outcome = backend(
                src_dir=params["src_dir"],
                bin_dir=str(bin_dir),
                out_dir=str(capture_dir),
                names=list(params["names"]),
                inputs=dict(params["inputs"]),
                jobs=list(params["legacy_jobs"]),
                cb_dir=env_info.get("cb_dir"),
                mingw_dir=env_info.get("mingw_dir"),
                style=style,
            )
        except CodeBlocksAdapterError:
            raise
        except Exception as exc:
            clock["legacy_capture_ms"] = _ms_since(t)
            message = _excerpt(str(exc), 3000)
            raise CodeBlocksAdapterError(
                "codeblocks_legacy_pipeline_failed",
                "Code::Blocks 旧编译/截图流程失败（%s）：%s"
                % (type(exc).__name__, message or "无输出"),
                next_actions=_pipeline_actions(),
                details={
                    "legacy_style": style,
                    "exception_type": type(exc).__name__,
                    "message": message,
                    "src_dir": params["src_dir"],
                    "bin_dir": str(bin_dir),
                    "capture_dir": str(capture_dir),
                    "legacy_dir": str(legacy_dir),
                    "cb_dir": env_info.get("cb_dir"),
                    "mingw_dir": env_info.get("mingw_dir"),
                }) from None
        clock["legacy_capture_ms"] = _ms_since(t)

        t = time.perf_counter()
        manifest, figures, job_records = _collect_evidence(
            params=params, style=style, outcome=outcome, out_dir=out_path,
            request=data, started_at=started_at)
        clock["evidence_ms"] = _ms_since(t)

        t = time.perf_counter()
        _write_json_atomic(out_path / "run.json", manifest)
        clock["write_ms"] = _ms_since(t)

        requirement = data.get("requirement") or {}
        result = {
            "ok": True,
            "status": "success",
            "adapter_id": data.get("adapter_id"),
            "adapter_kind": ADAPTER_KIND,
            "adapter_version": ADAPTER_VERSION,
            "adapter_status": ADAPTER_STATUS,
            "ported": True,
            "verified": False,
            "lifecycle": _lifecycle(),
            "software_id": requirement.get("software_id") or SOFTWARE_ID,
            "software_label": SOFTWARE_LABEL,
            "scene": requirement.get("scene") or _STYLE_DATA[style]["scene"],
            "layout": requirement.get("layout") or LAYOUT,
            "slot": requirement.get("slot"),
            "part_id": requirement.get("part_id"),
            "error": None,
            "error_code": None,
            "next_actions": [],
            "evidence": {
                "run_json": "run.json",
                "figures": figures,
                "verification": "verification.json",
            },
            "timings": None,
            "warnings": _ported_warnings(style),
            "details": {
                "legacy_style": style,
                "legacy_output": _STYLE_DATA[style]["legacy_output"],
                "jobs": job_records,
                "legacy_work_dir": str(legacy_dir),
                "run_json": "run.json",
                "evidence_kind": "console",
                "layout": LAYOUT,
                "revalidation_required": True,
                "real_environment_revalidated": False,
            },
            "request_id": data.get("request_id"),
            "software_version": SOFTWARE_VERSION_LABEL,
            "os": _os_label(),
            "dpi": None,
        }
        result["timings"] = timings()
        return result
    except CodeBlocksAdapterError as exc:
        return _failure_result(identity, exc, timings())
    except Exception as exc:  # never leak an unexpected exception to the runner
        error = CodeBlocksAdapterError(
            "codeblocks_internal_error",
            "Code::Blocks 适配器发生未预期错误：%s: %s"
            % (type(exc).__name__, exc),
            next_actions=_internal_actions(),
            details={"exception_type": type(exc).__name__,
                     "message": _excerpt(str(exc), 1500)})
        return _failure_result(identity, error, timings())


#: Alias kept for callers that prefer an explicit "run in-process" name.
run_codeblocks_request = process_request


# ---------------------------------------------------------------------------
# CLI entry point (ticket 01 script-adapter convention)
# ---------------------------------------------------------------------------

def _configure_stdio():
    """Emit UTF-8 JSON even when the script is invoked directly on Windows."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def main(argv=None):
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Code::Blocks 17 ported screenshot adapter (ticket 10).")
    parser.add_argument("--request", required=True,
                        help="ticket 01 adapter request JSON")
    parser.add_argument("--out-dir", required=True,
                        help="evidence output directory")
    args = parser.parse_args(argv)

    out_path = Path(args.out_dir).expanduser()
    try:
        out_path = out_path.resolve()
        out_path.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError, RuntimeError) as exc:
        sys.stderr.write(
            "screenshot_codeblocks_adapter: cannot create --out-dir: %s\n" % exc)
        return 1

    request_path = Path(args.request).expanduser()
    try:
        request = json.loads(request_path.read_text(encoding="utf-8-sig"))
        if not isinstance(request, dict):
            raise ValueError("request 顶层必须是 JSON 对象")
    except Exception as exc:
        result = _request_load_failure(
            "%s: %s" % (type(exc).__name__, exc), request_path, out_path)
    else:
        result = process_request(request, out_path)

    try:
        _write_json_atomic(out_path / "result.json", result)
    except (OSError, TypeError, ValueError) as exc:
        sys.stderr.write(
            "screenshot_codeblocks_adapter: cannot write result.json: %s\n" % exc)
        try:
            sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2)
                             + "\n")
            sys.stdout.flush()
        except Exception:
            pass
        return 1
    sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
