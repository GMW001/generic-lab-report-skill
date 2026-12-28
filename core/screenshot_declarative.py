# -*- coding: utf-8 -*-
"""声明式 recipe 截图适配器（ticket 02）——接入 ticket 01 的统一契约。

调用方只使用 ``core.screenshot_adapters.run_adapter``；本模块通过
``register_adapter_runner("declarative_recipe", ...)`` 把声明式 recipe 注册成
同一个入口的另一种 ``adapter_kind``。成功/失败的请求、结果、证据与门禁
（``integrations/ide-run-capture/scripts/verify.py``）完全复用 ticket 01：

    from core.screenshot_adapters import run_adapter
    from core.screenshot_declarative import register_declarative_recipe_runner

    register_declarative_recipe_runner()      # 进程内注册一次（幂等）
    result = run_adapter(adapter, requirement, context, out_dir)

**注册不在 import 时自动发生**：是否接受 ``declarative_recipe`` 由调用方显式
开启（CLI 由 Lead 在启动处调用 ``register_declarative_recipe_runner()``），
这样没有注册的下游仍会得到 ``unsupported_adapter_kind``，不会静默执行 recipe。

当前能力边界
------------
* 旧配方支持 ``layout="single_window"``：``recipe.windows`` 必须正好 1 个窗口，
  ``recipe.launch`` / ``recipe.actions`` / 窗口定位 / ``crop`` / DPI 自动回退
  全部沿用 :func:`core.screenshots.capture_recipe`（不复制抓图逻辑）。
* 新 ``recipe.workflow`` 路径使用受跟踪的 Windows 进程退出码、实际交互证据和共享重叠抓图。
* 只报告既有 ``verify.py`` 能验收的证据：``run.json``（``kind="console"``、
  ``layout="single_window"``）+ 最终 fig PNG + 本次请求文件；最终标准结果由
  ``run_adapter`` 返回（不在 out_dir 写一个“门禁前”的 result.json，避免
  ``verification_failed`` 时旁边还躺着 ``ok=true`` 的旧声明）。
  单窗口抓图在 manifest 的 ``captures`` 里记为 ``role="ide"``（``verify.py``
  的 console 证据只认 ide/app 两个 raw 桶，``single_window`` 的 raw_ide 即
  这一张同窗实拍；它不是 PyCharm/IDE 专用字段，也没有 overlap 声明）。

适配器描述符（adapter dict）
----------------------------
除 ticket 01 的公共字段外，声明式适配器可声明::

    {
      "adapter_id": "tk_demo.single_window",
      "adapter_kind": "declarative_recipe",
      "software_id": "tk_demo", "software_label": "Tk Demo",
      "scene": "tk_calc_single_window", "layout": "single_window",
      "version": "1.0.0",
      "adapter_dir": "<可选：recipe/资源相对目录；省略为 cwd>",
      "recipe_path": "recipes/tk_single_window.json",   # 或 "recipe": {...}
      "params": { ... },          # 本次 request -> recipe 的显式参数映射（见下）
      "evidence": { ... }         # 证据输出 / 运行退出码观察方式（见下）
    }

``recipe`` 与 ``recipe_path`` 二选一；``recipe`` 可以是内联对象，也可以是
（相对 ``adapter_dir`` 的）JSON 路径。recipe 就是 ``capture_recipe`` 的输入：
``windows``（``title_contains`` / ``hwnd`` / ``crop`` / ``method``）、``launch``、
``actions``、``gap_px`` 等；窗口必须正好 1 个。``recipe.out`` 被忽略（输出路径
由 ``evidence.figure`` 决定，永远落在 out_dir 内）。共享 recipe 不应写死用户
路径或标题，应使用下面的占位符。

模板变量 / 参数映射语法
-----------------------
**直接占位符**（任意 recipe / params / evidence 字符串值里）::

    {{requirement.slot}}          本次需求字段（software_id/scene/layout/slot/...）
    {{context.project_dir}}       本次运行上下文（project_dir/source_files/...）
    {{request.out_dir}}           本次 out_dir（= context.output_dir）
    {{request.request_id}}        本次请求 id
    {{adapter.adapter_id}}        适配器描述符字段
    {{runtime.python_executable}} 运行本 runner 的 Python（launch 命令常用）
    {{runtime.adapter_dir}}       解析后的 adapter_dir（资源/脚本所在目录）
    {{runtime.out_dir}}           同 request.out_dir
    {{params.<name>}}             经下面 params 映射解析后的本次参数

* 整个字符串就是一个占位符时，返回 **原生类型**（list/dict/int/bool/None），
  例如 ``"crop": "{{params.crop}}"`` 可得到 ``[0, 0, 320, 200]`` 或 ``None``。
* 占位符混在文本里时做字符串插值（``None -> ""``，bool -> ``true/false``，
  list/dict -> JSON）；例如 ``"{{params.window_title}} - Lab"``。
* 路径用点号，列表下标用 ``[0]`` 或 ``.0``：``{{context.source_files[0]}}``。
* 占位符只替换一次：从 context 取出的文本即使长得像 ``{{...}}`` 也不会再展开
  （防模板注入）；dict 的 key 不参与模板；不存在的变量是
  ``recipe_template_error``（不会静默变成空串）。
* 可选值优先在 ``params`` 里给 ``default``，而不是在 recipe 里写内联默认。

**显式 params 映射**（adapter ``params`` 对象；先于 recipe 渲染）::

    "params": {
      "window_title": "{{context.window_title}}",          # 字面模板
      "app_path": "{{context.app_path}}",
      "input_text": {"from": "context.input_text", "default": ""},
      "crop": {"from": "context.crop", "default": null},
      "python": "{{runtime.python_executable}}"
    }

* 值为字符串/对象/数组时按模板渲染（可写常量，如 ``"figure": "fig_calc.png"``）。
* 值为 ``{"from": "<点号路径>", "default": <任意 JSON>}`` 时：从
  ``requirement/context/request/adapter/runtime`` 取本次值；缺失时用
  ``default``（default 字符串可含模板；不写 default 则报 ``recipe_template_error``）。
* 解析结果在 recipe/evidence 中以 ``{{params.<name>}}`` 引用。params 不能互相
  引用（同时解析）。

证据输出（adapter ``evidence``；支持占位符）
--------------------------------------------
::

    "evidence": {
      "kind": "console",               # 固定 console（single_window 的 verify 门禁）
      "shot": "calc",                  # 短名；默认取 requirement.slot
      "figure": "fig_calc.png",        # 默认 "fig_<shot>.png"；相对 out_dir，.png
      "run_json": "run.json",          # 必须在 out_dir 顶层
      "run_result": {                  # 方式 A：被启动程序写出的真实退出结果文件
        "file": "run_result.json",     # 相对 out_dir；每次运行前会清掉旧文件
        "signal_file": "_capture_done",# 截完图后 runner 写它；程序见它后自行退出
        "timeout_s": 15
      },
      "exit_code": 0,                  # 方式 C：调用方/作者已观察到的退出码 + observed
      "exit_code_observed": true,
      "exit_code_source": "…",
      "cleanup": {"notes": "…"},      # 可覆盖备注；布尔项只能收紧，不能放宽
      "source_files": ["…"]            # 可选：覆盖 context.source_files
    }

``verify.py`` 要求 ``run.exit_code == 0`` 且 ``run.exit_code_observed == true``；
声明式 runner **不会自己编造**这两个字段，按以下优先级取值：

1. ``evidence.run_result``：截图完成后 runner 写 ``signal_file``，等待被启动的
   程序写 ``file``（JSON: ``{"exit_code": 0, "exit_code_observed": true,
   "exit_code_source": "..."}``；``observed`` 可作别名）。文件缺失 →
   ``run_result_missing``；非零退出 → ``run_exit_nonzero``；未观察 →
   ``run_result_unobserved``；格式错 → ``run_result_invalid``。
2. recipe 里存在 ``{"launch": [..., {"wait": true, ...}]}`` 的条目：capture_recipe
   已等待该命令结束并要求 rc=0，因此记 ``exit_code=0/observed=true``，来源为
   ``recipe.launch[<i>].wait``（真正观察到 0 才放行）。
3. ``evidence.exit_code`` + ``evidence.exit_code_observed`` 显式声明（一般来自
   ``{{context.exit_code}}`` 等本次请求字段）；observed 非 true 或非零直接结构化
   失败。
4. 都没有 → 提前返回 ``run_result_unavailable``，并在 next_actions 说明如何声明；
   不运行、不出证据、不误报成功。

推荐方式 A：真实程序在截图完成后优雅退出并写出自己的退出码（fixture Tk 应用
即如此）。``run_result.signal_file`` 命名需与 ``launch`` 命令收到的路径一致
（可用 ``{{request.out_dir}}/run_result.json`` 这类占位符）。

超时：``run_adapter(timeout_s=...)`` 的预算会被合作式地施加到 recipe 的
``wait_timeout_s`` / ``sleep`` / ``wait_window`` / ``wait_file`` 与 run_result
等待上；超预算返回 ``adapter_timeout``（不会在超时后仍宣称成功）。

失败错误码（``error_code``；都带非空 ``next_actions``）
-------------------------------------------------------
``invalid_adapter`` / ``invalid_request`` / ``recipe_not_found`` /
``recipe_invalid`` / ``recipe_template_error`` / ``unsupported_layout`` /
``window_not_found`` / ``window_ambiguous`` / ``launch_failed`` /
``action_failed`` / ``capture_failed`` / ``run_result_unavailable`` /
``run_result_missing`` / ``run_result_invalid`` / ``run_result_unobserved`` /
``run_exit_nonzero`` / ``adapter_timeout`` / ``out_dir_error`` /
``internal_error``。证据门禁失败仍由统一入口的 ``verification_failed`` 等
标准错误返回（例如裁剪后图太小、DPI 黑边未回退、run/cleanup 字段不过门禁）。

Runner 签名与 ticket 01 一致::

    execute_declarative_recipe(*, adapter, request, request_path, out_dir,
                               timeout_s, python_executable, env) -> dict

返回 ``{"result": <标准适配器结果 dict>, "returncode": 0}``；随后由
``run_adapter`` 统一做结果校验、SHA/路径核对、verify.py 门禁与错误映射。
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Mapping
from pathlib import Path

from .image_embed import png_size
from .screenshot_adapters import register_adapter_runner
from .screenshots import capture_recipe

ADAPTER_KIND = "declarative_recipe"
SUPPORTED_LAYOUTS = ("single_window",)
DEFAULT_RUN_RESULT_FILE = "run_result.json"
DEFAULT_CAPTURE_SIGNAL = "_capture_done"
DEFAULT_RUN_RESULT_TIMEOUT_S = 20.0
_RESERVED_OUTPUT_RELS = ("result.json", "verification.json",
                         "_adapter_request.json")

__all__ = [
    "ADAPTER_KIND", "SUPPORTED_LAYOUTS", "DeclarativeRecipeError",
    "compile_declarative_recipe", "execute_declarative_recipe",
    "register_declarative_recipe_runner", "render_recipe_template",
]


# ---------------------------------------------------------------------------
# structured errors + next_actions
# ---------------------------------------------------------------------------

def _act(action, hint):
    return {"action": action, "hint": hint}


def _next_actions(error_code):
    """Concrete, actionable hints per declarative error code (never bypass gates)."""
    table = {
        "invalid_adapter": [
            _act("fix_adapter_descriptor",
                 "检查声明式适配器描述符：recipe/recipe_path 二选一、params 是对象、"
                 "evidence 是对象；adapter_dir 指向 recipe/资源所在目录。"),
        ],
        "invalid_request": [
            _act("fix_adapter_request",
                 "按统一请求契约传 requirement/context/out_dir；context.source_files "
                 "若提供必须是路径数组；本次参数用占位符或 params 映射传入。"),
        ],
        "recipe_not_found": [
            _act("fix_recipe_path",
                 "确认 recipe_path 指向存在的 JSON 文件（相对 adapter_dir 或绝对路径），"
                 "或直接把 recipe 对象内联进描述符。"),
        ],
        "recipe_invalid": [
            _act("fix_recipe",
                 "按 core.screenshots.capture_recipe 的 recipe 结构修复：windows 非空且"
                 "single_window 正好 1 个窗口（title_contains 或 hwnd）；launch/actions/"
                 "crop/method 类型合法；recipe 顶层必须是 JSON 对象。"),
        ],
        "recipe_template_error": [
            _act("fix_placeholder_or_params",
                 "检查 {{...}} 路径拼写与 params 映射：可用根为 request/requirement/"
                 "context/adapter/runtime/params；可选值在 params 里写 default，"
                 "或确认 context 已传入该字段。"),
        ],
        "unsupported_layout": [
            _act("use_single_window_declarative",
                 "声明式 recipe 适配器只支持 layout=single_window（到截单窗 + 可选 crop）；"
                 "请把 requirement.layout 改为 single_window 或换用支持该 layout 的适配器。"),
            _act("use_script_adapter_for_gui",
                 "ide_plus_gui 必须是带自动几何校验的单帧重叠证据（single_frame=true、"
                 "composite=false、overlap_confirmed=true、自动 overlap 元数据）；"
                 "请改用脚本适配器 / integrations/ide-run-capture/scripts/gui-workflow.py，"
                 "不要用声明式 recipe 伪造重叠字段。"),
        ],
        "window_not_found": [
            _act("check_window_title",
                 "确认目标窗口已打开/已由 launch 启动且标题包含 recipe.windows[].title_contains；"
                 "可用 screenshot-list 查看当前可见窗口标题。"),
            _act("open_or_launch_window",
                 "给 recipe 加 launch（含 wait_for 标题片段、wait_timeout_s）或先打开目标"
                 "软件窗口；窗口最小化/标题变化/多显示器都可能导致找不到。"),
        ],
        "window_ambiguous": [
            _act("use_hwnd",
                 "同一标题片段匹配到多个可见窗口：把 windows[0] 改成 hwnd（可来自本次"
                 "context 参数），或把 title_contains 写得更精确。"),
        ],
        "launch_failed": [
            _act("fix_launch_command",
                 "recipe.launch 的命令/解释器不存在、等待窗口超时或退出码非零；检查命令"
                 "（可用 {{runtime.python_executable}}/{{params.*}}）、wait_for 标题和 "
                 "wait_timeout_s，先手动运行该命令定位。"),
        ],
        "action_failed": [
            _act("fix_recipe_action",
                 "recipe.actions 某一步失败（focus/hotkey/type_text/wait_window/wait_file/"
                 "sleep）；核对目标窗口标题、文件路径与等待超时。"),
        ],
        "capture_failed": [
            _act("fix_capture_recipe",
                 "抓图失败：检查 windows[].title_contains/hwnd、crop 是否越出窗口、method "
                 "是否为 auto/print/screen、launch/actions 是否抛错；看 details 里的异常。"),
        ],
        "run_result_unavailable": [
            _act("observe_real_exit_code",
                 "verify.py 要求 run.exit_code=0 且 run.exit_code_observed=true。请三选一："
                 "(A) 在 evidence.run_result 声明被启动程序写出的退出结果文件（截图后 runner "
                 "写 signal_file，程序见信号退出并写 {exit_code, exit_code_observed}）；"
                 "(B) 给 recipe 加一条 wait=true 的真实命令 launch 并由 capture_recipe 等它 rc=0；"
                 "(C) 在 evidence.exit_code/exit_code_observed（可来自 context）给出已观察值。"),
            _act("use_script_adapter_if_needed",
                 "若该场景确实无法观察到运行退出码（纯截已开窗口），不要在 recipe 里编造 0；"
                 "改用会记录真实退出结果的脚本/gui-workflow 适配器。"),
        ],
        "run_result_missing": [
            _act("ensure_run_result_written",
                 "截图后等待 run_result JSON 超时：确认被启动程序收到 signal_file 路径且会写 "
                 "evidence.run_result.file（含 exit_code/exit_code_observed），路径与 launch "
                 "命令一致；必要时调大 evidence.run_result.timeout_s 或 run_adapter(timeout_s=...)。"),
        ],
        "run_result_invalid": [
            _act("fix_run_result_json",
                 "evidence.run_result.file 必须是 JSON 对象，含整数 exit_code 与布尔 "
                 "exit_code_observed（可选 exit_code_source）；修复程序输出后重跑。"),
        ],
        "run_result_unobserved": [
            _act("observe_exit_code_for_real",
                 "退出码尚未被真实观察到（exit_code_observed 非 true）：等程序真正结束/读取"
                 "真实 Run 结果后再写观察值；不要用默认值或猜测。"),
        ],
        "run_exit_nonzero": [
            _act("fix_program_run",
                 "本次真实运行的退出码非 0：查看程序输出/日志修复后再截图；非零退出不能作为"
                 "成功证据，也不要手改为 0。"),
        ],
        "adapter_timeout": [
            _act("retry_with_longer_timeout",
                 "声明式适配器在 timeout_s 内未完成：调大 timeout_s（首次启动/编译可能更慢），"
                 "或检查 recipe 的 wait_for/wait_timeout_s/run_result.timeout_s 是否卡住；"
                 "先看 out_dir 里已写出的部分证据，再重跑。"),
        ],
        "out_dir_error": [
            _act("fix_out_dir",
                 "out_dir 必须可写；检查 evidence.figure/run_json/run_result 的相对路径是否"
                 "与已有目录冲突、旧文件是否被占用，清理后重试。"),
        ],
        "internal_error": [
            _act("inspect_runner_failure",
                 "查看 details 的 stage/exception_type/message 后重跑；若可复现，请报告声明式 "
                 "runner 缺陷，不要绕过 verify 门禁。"),
        ],
    }
    items = table.get(error_code) or table["internal_error"]
    return [dict(item) for item in items]


class DeclarativeRecipeError(ValueError):
    """Structured declarative-recipe failure (never escapes the runner)."""

    def __init__(self, error_code, message, next_actions=None, details=None):
        super().__init__(str(message))
        self.error_code = str(error_code or "internal_error")
        if next_actions:
            self.next_actions = [dict(item) for item in next_actions]
        else:
            self.next_actions = _next_actions(self.error_code)
        self.details = _json_safe(details or {})


def _raise(error_code, message, *, actions=None, details=None):
    raise DeclarativeRecipeError(error_code, message, next_actions=actions,
                                 details=details)


def _json_safe(value):
    """Recursively coerce an arbitrary value to something safe for result JSON."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _json_safe(val) for key, val in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(val) for val in value]
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    return str(value)


# ---------------------------------------------------------------------------
# template placeholders + params mapping
# ---------------------------------------------------------------------------

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_FULL_PLACEHOLDER_RE = re.compile(r"^\{\{\s*([^{}]+?)\s*\}\}$")
_MISSING = object()


def _path_tokens(path):
    if not isinstance(path, str) or not path.strip():
        _raise("recipe_template_error", "模板变量路径必须是非空字符串：%r" % (path,),
               details={"path": path})
    normalized = re.sub(r"\[(\d+)\]", r".\1", path.strip())
    tokens = normalized.split(".")
    if any(not token for token in tokens):
        _raise("recipe_template_error", "模板变量路径格式不合法：%r" % (path,),
               details={"path": path})
    return tokens


def _lookup_tokens(scope, tokens):
    current = scope
    for token in tokens:
        if isinstance(current, Mapping):
            if token not in current:
                return _MISSING
            current = current[token]
        elif isinstance(current, (list, tuple)):
            if not token.isdigit():
                return _MISSING
            index = int(token)
            if index < 0 or index >= len(current):
                return _MISSING
            current = current[index]
        else:
            return _MISSING
    return current


def _lookup_in_scope(scope, path):
    tokens = _path_tokens(path)
    if tokens[0] not in scope:
        _raise("recipe_template_error",
               "未知模板变量根：%r（路径 %s）；可用根：%s"
               % (tokens[0], path, ", ".join(sorted(scope))),
               details={"path": path, "root": tokens[0],
                        "available_roots": sorted(scope)})
    return _lookup_tokens(scope, tokens)


def _stringify_template_value(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return str(value)


def _resolve_placeholder(scope, path):
    value = _lookup_in_scope(scope, path)
    if value is _MISSING:
        _raise("recipe_template_error",
               "模板变量不存在：%s（可用根：%s）"
               % (path, ", ".join(sorted(scope))),
               details={"path": path})
    return value


def render_recipe_template(value, scope):
    """Render ``{{path.to.value}}`` placeholders in a JSON-ish value.

    * A string that is exactly one placeholder returns the native value (list,
      dict, int, bool, None) — no string coercion.
    * A string containing placeholder(s) plus other text is interpolated.
    * Mappings/lists are traversed recursively; mapping keys are left untouched.
    * Rendered values are never re-scanned (no recursive template expansion).
    * Unknown roots / missing paths / malformed ``{{`` raise
      :class:`DeclarativeRecipeError` with ``error_code="recipe_template_error"``.
    """
    if isinstance(value, str):
        stripped = value.strip()
        whole = _FULL_PLACEHOLDER_RE.match(stripped)
        if whole:
            return copy.deepcopy(_resolve_placeholder(scope, whole.group(1).strip()))
        if "{{" not in value and "}}" not in value:
            return value

        def _replace(match):
            path = match.group(1).strip()
            return _stringify_template_value(_resolve_placeholder(scope, path))

        rendered = _PLACEHOLDER_RE.sub(_replace, value)
        leftover = _PLACEHOLDER_RE.sub("", value)
        if "{{" in leftover or "}}" in leftover:
            _raise("recipe_template_error",
                   "模板字符串里的 {{...}} 占位符格式不合法：%r" % (value,),
                   details={"template": value})
        return rendered
    if isinstance(value, Mapping):
        return {key: render_recipe_template(item, scope)
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [render_recipe_template(item, scope) for item in value]
    return value


def _resolve_params(adapter, base_scope):
    raw = adapter.get("params")
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        _raise("invalid_adapter", "adapter.params 必须是对象（参数名 -> 模板/from 映射），"
               "当前：%s" % type(raw).__name__, details={"field": "params"})
    resolved = {}
    for name, spec in raw.items():
        if not isinstance(name, str) or not name.strip():
            _raise("invalid_adapter", "adapter.params 的键必须是非空字符串：%r" % (name,),
                   details={"field": "params"})
        if isinstance(spec, Mapping) and "from" in spec:
            source = spec.get("from")
            if not isinstance(source, str) or not source.strip():
                _raise("recipe_template_error",
                       "adapter.params.%s.from 必须是非空点号路径" % name,
                       details={"param": name, "from": source})
            tokens = _path_tokens(source)
            if tokens[0] not in base_scope:
                _raise("recipe_template_error",
                       "adapter.params.%s.from 使用了未知根 %r（路径 %s）；可用根：%s"
                       % (name, tokens[0], source, ", ".join(sorted(base_scope))),
                       details={"param": name, "from": source})
            value = _lookup_tokens(base_scope, tokens)
            if value is _MISSING:
                if "default" in spec:
                    default = spec.get("default")
                    if isinstance(default, str) and ("{{" in default or "}}" in default):
                        default = render_recipe_template(default, base_scope)
                    value = copy.deepcopy(default)
                else:
                    _raise("recipe_template_error",
                           "adapter.params.%s 的来源不存在：%s（且没有 default）"
                           % (name, source),
                           details={"param": name, "from": source})
            else:
                value = copy.deepcopy(value)
            resolved[name] = value
        else:
            resolved[name] = render_recipe_template(spec, base_scope)
    return resolved


# ---------------------------------------------------------------------------
# descriptor loading helpers
# ---------------------------------------------------------------------------

def _adapter_base_dir(adapter):
    """Resolve adapter_dir the same way ticket 01 resolves script entries."""
    raw = adapter.get("adapter_dir")
    if raw is None:
        return Path.cwd().resolve()
    path = Path(os.fspath(raw)).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def _now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _slug(value, limit=40):
    text = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "")).strip("_")
    return text[:limit].strip("_")


def _positive_number(value, label, default=None):
    if value is None:
        return default
    if isinstance(value, bool):
        _raise("invalid_adapter", "%s 必须是正数，当前：%r" % (label, value),
               details={"field": label})
    try:
        number = float(value)
    except (TypeError, ValueError):
        _raise("invalid_adapter", "%s 必须是正数，当前：%r" % (label, value),
               details={"field": label})
    if number != number or number <= 0 or number == float("inf"):
        _raise("invalid_adapter", "%s 必须是有限正数，当前：%r" % (label, value),
               details={"field": label})
    return number


def _safe_rel_path(out_dir, raw, label, suffix=None, top_level=False):
    """Validate an output path relative to out_dir; return (posix_rel, abs_path)."""
    if not isinstance(raw, str) or not raw.strip():
        _raise("invalid_adapter", "%s 必须是非空相对路径字符串（当前 %r）" % (label, raw),
               details={"field": label, "value": raw})
    raw = raw.strip()
    candidate = Path(raw)
    if candidate.is_absolute() or candidate.drive:
        _raise("invalid_adapter", "%s 必须是 out_dir 内的相对路径，不能是绝对路径：%r"
               % (label, raw), details={"field": label, "value": raw})
    if any(part == ".." for part in candidate.parts):
        _raise("invalid_adapter", "%s 不能包含 ..：%r" % (label, raw),
               details={"field": label, "value": raw})
    if raw.endswith(("/", "\\")) or candidate.name in ("", "."):
        _raise("invalid_adapter", "%s 必须指向一个文件名：%r" % (label, raw),
               details={"field": label, "value": raw})
    try:
        resolved = (out_dir / candidate).resolve()
        rel = resolved.relative_to(out_dir)
    except (ValueError, OSError, RuntimeError) as exc:
        _raise("invalid_adapter", "%s 越出 out_dir：%r（%s）" % (label, raw, exc),
               details={"field": label, "value": raw})
    if not rel.parts:
        _raise("invalid_adapter", "%s 不能是 out_dir 本身" % label,
               details={"field": label, "value": raw})
    rel_posix = rel.as_posix()
    if top_level and len(rel.parts) != 1:
        _raise("invalid_adapter", "%s 必须位于 out_dir 顶层（verify/证据路径相对 out_dir）：%r"
               % (label, raw), details={"field": label, "value": raw})
    if suffix and not rel_posix.lower().endswith(suffix):
        _raise("invalid_adapter", "%s 必须以 %s 结尾：%r" % (label, suffix, raw),
               details={"field": label, "value": raw})
    return rel_posix, resolved


def _load_recipe_file(raw, base_dir):
    path = Path(os.fspath(raw)).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    try:
        path = path.resolve()
    except (OSError, RuntimeError) as exc:
        _raise("recipe_not_found", "recipe 路径无法解析：%r（%s）" % (raw, exc),
               details={"recipe_path": str(raw)})
    if not path.is_file():
        _raise("recipe_not_found", "找不到 recipe JSON 文件：%s" % path,
               details={"recipe_path": str(path)})
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        _raise("recipe_not_found", "无法读取 recipe 文件 %s：%s" % (path, exc),
               details={"recipe_path": str(path)})
    try:
        data = json.loads(text)
    except ValueError as exc:
        _raise("recipe_invalid", "recipe JSON 解析失败：%s（%s）" % (exc, path),
               details={"recipe_path": str(path)})
    if not isinstance(data, dict):
        _raise("recipe_invalid", "recipe 顶层必须是 JSON 对象：%s（实际 %s）"
               % (path, type(data).__name__), details={"recipe_path": str(path)})
    return data, str(path)


def _load_recipe_source(adapter, base_dir):
    """Return (raw_recipe_dict, recipe_path_or_None)."""
    has_recipe = adapter.get("recipe") is not None
    has_path = adapter.get("recipe_path") is not None
    if has_recipe and has_path:
        _raise("invalid_adapter",
               "adapter.recipe 与 adapter.recipe_path 只能二选一（当前都提供了）",
               details={"field": "recipe"})
    if not has_recipe and not has_path:
        _raise("invalid_adapter",
               "声明式适配器必须提供 recipe（内联 JSON 对象）或 recipe_path（JSON 路径）",
               details={"field": "recipe"})
    if has_path:
        raw = adapter.get("recipe_path")
        if not isinstance(raw, (str, os.PathLike)) or not str(os.fspath(raw)).strip():
            _raise("invalid_adapter", "adapter.recipe_path 必须是非空路径字符串：%r" % (raw,),
                   details={"field": "recipe_path"})
        return _load_recipe_file(raw, base_dir)
    raw = adapter.get("recipe")
    if isinstance(raw, Mapping):
        return copy.deepcopy(dict(raw)), None
    if isinstance(raw, (str, os.PathLike)):
        if not str(os.fspath(raw)).strip():
            _raise("invalid_adapter", "adapter.recipe 不能是空路径字符串",
                   details={"field": "recipe"})
        return _load_recipe_file(raw, base_dir)
    _raise("recipe_invalid",
           "adapter.recipe 必须是 JSON 对象或 recipe JSON 路径（当前 %s）"
           % type(raw).__name__, details={"field": "recipe"})


# ---------------------------------------------------------------------------
# recipe validation (static, before touching any window)
# ---------------------------------------------------------------------------

_WINDOW_METHODS = ("auto", "print", "screen")
_ACTION_KINDS = {
    "sleep", "focus", "window", "hotkey", "type_text", "paste_text", "paste",
    "type", "input_text", "wait_window", "wait_file",
}


def _validate_crop(crop):
    if isinstance(crop, Mapping):
        for key in ("x", "y", "w", "h"):
            if key in crop:
                value = crop[key]
                if isinstance(value, bool) or not isinstance(value, int):
                    _raise("recipe_invalid", "window.crop.%s 必须是整数（当前 %r）"
                           % (key, value), details={"field": "crop"})
        if int(crop.get("x", 0)) < 0 or int(crop.get("y", 0)) < 0:
            _raise("recipe_invalid", "window.crop 的 x/y 必须 >= 0：%r" % (crop,),
                   details={"field": "crop"})
        if "w" in crop and int(crop["w"]) <= 0:
            _raise("recipe_invalid", "window.crop.w 必须 > 0：%r" % (crop,),
                   details={"field": "crop"})
        if "h" in crop and int(crop["h"]) <= 0:
            _raise("recipe_invalid", "window.crop.h 必须 > 0：%r" % (crop,),
                   details={"field": "crop"})
        return
    if isinstance(crop, (list, tuple)):
        if len(crop) != 4 or any(isinstance(v, bool) or not isinstance(v, int)
                                 for v in crop):
            _raise("recipe_invalid",
                   "window.crop 数组必须是 [x, y, w, h] 四个整数：%r" % (crop,),
                   details={"field": "crop"})
        x, y, w, h = crop
        if x < 0 or y < 0 or w <= 0 or h <= 0:
            _raise("recipe_invalid",
                   "window.crop 要求 x/y>=0、w/h>0：%r" % (crop,),
                   details={"field": "crop"})
        return
    _raise("recipe_invalid",
           "window.crop 必须是 [x, y, w, h] 或 {x, y, w, h}：%r" % (crop,),
           details={"field": "crop"})


def _window_window_spec_present(spec):
    """True when a focus/hotkey-ish spec names a window (hwnd or title)."""
    if not isinstance(spec, Mapping):
        return False
    if spec.get("hwnd") is not None:
        return True
    title = spec.get("title_contains")
    return isinstance(title, str) and bool(title.strip())


def _validate_window_spec(spec, index):
    label = "recipe.windows[%d]" % index
    if not isinstance(spec, Mapping):
        _raise("recipe_invalid", "%s 必须是对象：%r" % (label, spec),
               details={"field": label})
    if not _window_window_spec_present(spec):
        _raise("recipe_invalid",
               "%s 需要 hwnd 或非空 title_contains（本次由模板解析后的值）" % label,
               details={"field": label})
    hwnd = spec.get("hwnd")
    if hwnd is not None:
        if isinstance(hwnd, bool):
            _raise("recipe_invalid", "%s.hwnd 必须是正整数：%r" % (label, hwnd),
                   details={"field": label + ".hwnd"})
        try:
            hwnd_int = int(hwnd)
        except (TypeError, ValueError):
            _raise("recipe_invalid", "%s.hwnd 必须是正整数：%r" % (label, hwnd),
                   details={"field": label + ".hwnd"})
        if hwnd_int <= 0:
            _raise("recipe_invalid", "%s.hwnd 必须是正整数：%r" % (label, hwnd),
                   details={"field": label + ".hwnd"})
    title = spec.get("title_contains")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        _raise("recipe_invalid",
               "%s.title_contains 必须是非空字符串：%r" % (label, title),
               details={"field": label + ".title_contains"})
    if spec.get("crop") is not None:
        _validate_crop(spec["crop"])
    method = spec.get("method")
    if method is not None:
        if not isinstance(method, str) or method.strip().lower() not in _WINDOW_METHODS:
            _raise("recipe_invalid",
                   "%s.method 只能是 auto/print/screen：%r" % (label, method),
                   details={"field": label + ".method"})
    if "require_unique" in spec and not isinstance(spec["require_unique"], bool):
        _raise("recipe_invalid",
               "%s.require_unique 必须是布尔值：%r" % (label, spec["require_unique"]),
               details={"field": label + ".require_unique"})


def _validate_launch(recipe):
    launch = recipe.get("launch")
    if launch is None:
        return
    if not isinstance(launch, list):
        _raise("recipe_invalid", "recipe.launch 必须是数组", details={"field": "launch"})
    for index, item in enumerate(launch):
        label = "recipe.launch[%d]" % index
        if isinstance(item, str):
            if not item.strip():
                _raise("recipe_invalid", "%s command 不能为空字符串" % label,
                       details={"field": label})
            continue
        if isinstance(item, (list, tuple)):
            if not item or not all(isinstance(arg, str) for arg in item) \
                    or not item[0].strip():
                _raise("recipe_invalid",
                       "%s 命令数组必须是非空字符串数组（首项不能为空）：%r"
                       % (label, item),
                       details={"field": label})
            continue
        if not isinstance(item, Mapping):
            _raise("recipe_invalid", "%s 必须是对象/字符串/字符串数组" % label,
                   details={"field": label})
        command = item.get("command")
        if isinstance(command, str):
            if not command.strip():
                _raise("recipe_invalid", "%s.command 不能为空字符串" % label,
                       details={"field": label + ".command"})
        elif isinstance(command, (list, tuple)):
            if not command or not all(isinstance(arg, str) for arg in command) \
                    or not command[0].strip():
                _raise("recipe_invalid",
                       "%s.command 必须是非空字符串数组（首项不能为空）：%r"
                       % (label, command),
                       details={"field": label + ".command"})
        else:
            _raise("recipe_invalid", "%s 缺少 command（字符串或字符串数组）" % label,
                   details={"field": label + ".command"})
        for key in ("wait_timeout_s", "sleep_s"):
            if item.get(key) is not None:
                value = item[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) \
                        or float(value) < 0:
                    _raise("recipe_invalid", "%s.%s 必须是非负数：%r"
                           % (label, key, value), details={"field": label + "." + key})
        if "wait" in item and not isinstance(item["wait"], bool):
            _raise("recipe_invalid", "%s.wait 必须是布尔值：%r" % (label, item["wait"]),
                   details={"field": label + ".wait"})
        if "terminate" in item and not isinstance(item["terminate"], bool):
            _raise("recipe_invalid", "%s.terminate 必须是布尔值：%r"
                   % (label, item["terminate"]), details={"field": label + ".terminate"})


def _validate_actions(recipe):
    actions = recipe.get("actions")
    if actions is None:
        return
    if not isinstance(actions, list):
        _raise("recipe_invalid", "recipe.actions 必须是数组", details={"field": "actions"})
    for index, action in enumerate(actions):
        label = "recipe.actions[%d]" % index
        if not isinstance(action, Mapping):
            _raise("recipe_invalid", "%s 必须是对象：%r" % (label, action),
                   details={"field": label})
        kind = str(action.get("type") or action.get("action") or "").strip().lower()
        if kind not in _ACTION_KINDS:
            _raise("recipe_invalid", "%s 类型不支持：%r（支持：%s）"
                   % (label, kind, " / ".join(sorted(_ACTION_KINDS))),
                   details={"field": label + ".type"})
        if kind == "sleep":
            value = action.get("seconds", action.get("sleep_s", 0.5))
            try:
                seconds = float(value)
            except (TypeError, ValueError):
                _raise("recipe_invalid", "%s.seconds 必须是数字：%r" % (label, value),
                       details={"field": label + ".seconds"})
            if seconds < 0:
                _raise("recipe_invalid", "%s.seconds 必须 >= 0：%r" % (label, value),
                       details={"field": label + ".seconds"})
        elif kind == "wait_file":
            if not isinstance(action.get("path"), str) or not action["path"].strip():
                _raise("recipe_invalid", "%s 缺少非空 path" % label,
                       details={"field": label + ".path"})
        elif kind == "wait_window":
            if not isinstance(action.get("title_contains"), str) \
                    or not action["title_contains"].strip():
                _raise("recipe_invalid", "%s 缺少非空 title_contains" % label,
                       details={"field": label + ".title_contains"})
        elif kind in ("focus", "window"):
            if not _window_window_spec_present(action):
                _raise("recipe_invalid", "%s 需要 hwnd 或 title_contains" % label,
                       details={"field": label})
        elif kind == "hotkey":
            keys = action.get("keys", action.get("combo"))
            if not keys:
                _raise("recipe_invalid", "%s 缺少 keys/combo" % label,
                       details={"field": label + ".keys"})
            window_spec = action.get("window")
            if window_spec is not None and not _window_window_spec_present(window_spec):
                _raise("recipe_invalid", "%s.window 需要 hwnd 或 title_contains" % label,
                       details={"field": label + ".window"})
        for key in ("timeout_s", "after_sleep_s"):
            value = action.get(key)
            if value is not None and (isinstance(value, bool)
                                      or not isinstance(value, (int, float))
                                      or float(value) < 0):
                _raise("recipe_invalid", "%s.%s 必须是非负数：%r" % (label, key, value),
                       details={"field": label + "." + key})


def _validate_recipe(recipe):
    """Static validation; raises recipe_invalid before any window is touched."""
    if not isinstance(recipe, Mapping):
        _raise("recipe_invalid", "recipe 必须是 JSON 对象", details={"field": "recipe"})
    windows = recipe.get("windows")
    if not isinstance(windows, list) or not windows:
        _raise("recipe_invalid",
               "recipe.windows 必须是非空数组（single_window 需要正好 1 个窗口）",
               details={"field": "windows"})
    if len(windows) != 1:
        _raise("recipe_invalid",
               "single_window 声明式适配器的 recipe.windows 必须正好 1 个窗口（当前 %d 个）；"
               "多窗拼接 / overlay 不属于 single_window，ide_plus_gui 请用脚本适配器/"
               "gui-workflow（自动单帧重叠）" % len(windows),
               details={"field": "windows", "count": len(windows)})
    for index, spec in enumerate(windows):
        _validate_window_spec(spec, index)
    _validate_launch(recipe)
    _validate_actions(recipe)


# ---------------------------------------------------------------------------
# compile: descriptor + request -> concrete plan (pure apart from reading recipe)
# ---------------------------------------------------------------------------

def _cleanup_overrides(evidence):
    raw = evidence.get("cleanup")
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        _raise("invalid_adapter", "adapter.evidence.cleanup 必须是对象",
               details={"field": "evidence.cleanup"})
    out = {}
    for key in ("temp_files_removed", "user_files_restored"):
        if key in raw:
            if not isinstance(raw[key], bool):
                _raise("invalid_adapter",
                       "adapter.evidence.cleanup.%s 必须是布尔值：%r"
                       % (key, raw[key]),
                       details={"field": "evidence.cleanup." + key})
            out[key] = raw[key]
    if "notes" in raw:
        if not isinstance(raw["notes"], str):
            _raise("invalid_adapter",
                   "adapter.evidence.cleanup.notes 必须是非空字符串：%r" % (raw["notes"],),
                   details={"field": "evidence.cleanup.notes"})
        out["notes"] = raw["notes"]
    return out


def _resolve_run_observation(recipe, evidence):
    """Decide how this run's real exit code is observed (never invented)."""
    rr = evidence.get("run_result")
    if rr is not None:
        if not isinstance(rr, Mapping):
            _raise("invalid_adapter", "adapter.evidence.run_result 必须是对象",
                   details={"field": "evidence.run_result"})
        return {"method": "run_result", "config": rr}

    launch = recipe.get("launch") or []
    for index, item in enumerate(launch):
        if isinstance(item, Mapping) and item.get("wait"):
            return {"method": "launch_wait", "launch_index": index}

    has_code = "exit_code" in evidence
    has_observed = "exit_code_observed" in evidence
    if has_code or has_observed:
        if not (has_code and has_observed):
            _raise("invalid_adapter",
                   "adapter.evidence.exit_code 与 exit_code_observed 必须成对提供",
                   details={"field": "evidence.exit_code"})
        code = evidence.get("exit_code")
        observed = evidence.get("exit_code_observed")
        if isinstance(code, bool) or not isinstance(code, int):
            _raise("invalid_adapter",
                   "adapter.evidence.exit_code 必须是整数：%r" % (code,),
                   details={"field": "evidence.exit_code"})
        if not isinstance(observed, bool):
            _raise("invalid_adapter",
                   "adapter.evidence.exit_code_observed 必须是布尔值：%r" % (observed,),
                   details={"field": "evidence.exit_code_observed"})
        source = evidence.get("exit_code_source")
        if source is not None and (not isinstance(source, str) or not source.strip()):
            _raise("invalid_adapter",
                   "adapter.evidence.exit_code_source 必须是非空字符串",
                   details={"field": "evidence.exit_code_source"})
        if observed is not True:
            _raise("run_result_unobserved",
                   "evidence.exit_code_observed=false：退出码尚未被真实观察到，"
                   "不能作为成功证据；等程序真正结束后再给出已观察值。",
                   details={"exit_code": code})
        if code != 0:
            _raise("run_exit_nonzero",
                   "本次运行退出码为 %d（非 0）：非零退出不能作为成功证据。" % code,
                   details={"exit_code": code})
        return {"method": "declared", "exit_code": code,
                "exit_code_source": source or "adapter.evidence.exit_code_observed"}

    _raise("run_result_unavailable",
           "声明式 recipe 没有声明可验证的运行退出码观察方式（verify.py 要求 "
           "run.exit_code=0 且 run.exit_code_observed=true）：需要 evidence.run_result、"
           "wait=true 的 launch 或 evidence.exit_code/exit_code_observed 之一。",
           details={"required_checks": [
               "verify.py: run.exit_code == 0",
               "verify.py: run.exit_code_observed is truthy",
           ]})


def compile_declarative_recipe(adapter, request, *, python_executable=None):
    """Compile descriptor + request into a concrete declarative execution plan.

    Pure apart from reading ``recipe_path`` (no window is touched, no file is
    written).  Returns a plan dict consumed by :func:`execute_declarative_recipe`:
    ``recipe`` (rendered ``capture_recipe`` input), ``params``, ``evidence``,
    ``layout``, ``shot``, ``figure_rel``/``figure_path``,
    ``run_json_rel``/``run_json_path``, ``run_observation`` (method
    ``run_result`` / ``launch_wait`` / ``declared``), ``cleanup_overrides`` and
    ``source_files_override``.  Raises :class:`DeclarativeRecipeError` for
    descriptor / recipe / template / layout / run-observation problems.
    """
    if not isinstance(adapter, Mapping):
        _raise("invalid_adapter", "适配器描述符必须是对象")
    if not isinstance(request, Mapping):
        _raise("invalid_request", "request 必须是对象")
    requirement = request.get("requirement")
    context = request.get("context")
    raw_out_dir = request.get("out_dir")
    if not isinstance(requirement, Mapping) or not requirement:
        _raise("invalid_request", "request.requirement 必须是非空对象")
    if not isinstance(context, Mapping):
        _raise("invalid_request", "request.context 必须是对象")
    if not isinstance(raw_out_dir, str) or not raw_out_dir.strip():
        _raise("invalid_request", "request.out_dir 必须是非空绝对路径字符串")
    try:
        out_dir = Path(raw_out_dir).expanduser().resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        _raise("invalid_request", "request.out_dir 无法解析：%r（%s）" % (raw_out_dir, exc))

    layout = adapter.get("layout") or requirement.get("layout")
    if not isinstance(layout, str) or not layout.strip():
        _raise("invalid_request", "缺少 layout（adapter.layout 或 requirement.layout）")
    layout = layout.strip()
    supported = (*SUPPORTED_LAYOUTS, "overlay", "side_by_side", "ide_plus_gui")
    if layout not in supported:
        _raise("unsupported_layout",
               "声明式 recipe 不支持 layout=%r；允许 %s。"
               "多窗必须使用 recipe.workflow 取得实际证据。"
               % (layout, " / ".join(supported)),
               details={"layout": layout, "supported": list(supported)})

    base_dir = _adapter_base_dir(adapter)
    python = (os.fspath(python_executable) if python_executable
              else sys.executable)
    runtime = {
        "python_executable": str(python),
        "adapter_dir": str(base_dir),
        "out_dir": str(out_dir),
    }
    base_scope = {
        "request": request,
        "requirement": requirement,
        "context": context,
        "adapter": adapter,
        "runtime": runtime,
    }

    params = _resolve_params(adapter, base_scope)
    full_scope = dict(base_scope)
    full_scope["params"] = params

    raw_recipe, recipe_path = _load_recipe_source(adapter, base_dir)
    recipe = render_recipe_template(raw_recipe, full_scope)
    if not isinstance(recipe, dict):
        _raise("recipe_invalid", "recipe 渲染后必须是 JSON 对象",
               details={"field": "recipe"})
    if "workflow" in recipe:
        from .screenshot_workflow import validate_workflow
        try:
            validate_workflow(recipe, layout)
        except ValueError as exc:
            _raise("recipe_invalid", str(exc))
        if adapter.get("evidence"):
            _raise("recipe_invalid", "workflow 自动生成证据，不接受 adapter.evidence 覆盖")
        return {"workflow_recipe": recipe, "layout": layout, "out_dir": str(out_dir)}
    if layout not in SUPPORTED_LAYOUTS:
        _raise("unsupported_layout", "多窗证据需要 recipe.workflow；旧配方仅支持 single_window",
               details={"supported": list(SUPPORTED_LAYOUTS), "layout": layout})
    _validate_recipe(recipe)

    raw_evidence = adapter.get("evidence")
    if raw_evidence is None:
        evidence = {}
    elif isinstance(raw_evidence, Mapping):
        evidence = render_recipe_template(dict(raw_evidence), full_scope)
        if not isinstance(evidence, Mapping):
            _raise("invalid_adapter", "adapter.evidence 渲染后必须是对象",
                   details={"field": "evidence"})
    else:
        _raise("invalid_adapter", "adapter.evidence 必须是对象（当前 %s）"
               % type(raw_evidence).__name__, details={"field": "evidence"})

    kind = evidence.get("kind", "console")
    if kind != "console":
        if kind == "gui":
            _raise("unsupported_layout",
                   "single_window 声明式 recipe 只能产出 console 证据（verify.py 的 "
                   "kind=console）；kind=gui 的 ide_plus_gui 单帧重叠请用脚本适配器 / "
                   "gui-workflow，不要用声明式 recipe 伪造重叠元数据。",
                   details={"field": "evidence.kind", "kind": kind})
        _raise("invalid_adapter",
               "adapter.evidence.kind 只能是 console（当前 %r）" % (kind,),
               details={"field": "evidence.kind"})

    slot = requirement.get("slot")
    shot_raw = evidence.get("shot")
    if shot_raw is None:
        shot = _slug(slot) or "shot"
    elif isinstance(shot_raw, str) and shot_raw.strip():
        shot = shot_raw.strip()
    else:
        _raise("invalid_adapter", "adapter.evidence.shot 必须是非空字符串：%r"
               % (shot_raw,), details={"field": "evidence.shot"})

    figure_raw = evidence.get("figure")
    if figure_raw is None:
        figure_raw = "fig_%s.png" % (_slug(shot) or "shot")
    figure_rel, figure_path = _safe_rel_path(
        out_dir, figure_raw, "adapter.evidence.figure", suffix=".png")

    run_json_raw = evidence.get("run_json", "run.json")
    if run_json_raw is None:
        run_json_raw = "run.json"
    run_json_rel, run_json_path = _safe_rel_path(
        out_dir, run_json_raw, "adapter.evidence.run_json", suffix=".json",
        top_level=True)
    if run_json_rel.lower() in _RESERVED_OUTPUT_RELS:
        _raise("invalid_adapter",
               "adapter.evidence.run_json 不能占用保留文件名：%r" % (run_json_rel,),
               details={"field": "evidence.run_json"})

    run_obs = _resolve_run_observation(recipe, evidence)

    used_paths = {figure_rel.lower(), run_json_rel.lower()}
    if run_obs["method"] == "run_result":
        rr = run_obs.pop("config")
        rr_file_raw = rr.get("file", DEFAULT_RUN_RESULT_FILE)
        if rr_file_raw is None:
            rr_file_raw = DEFAULT_RUN_RESULT_FILE
        rr_rel, rr_path = _safe_rel_path(
            out_dir, rr_file_raw, "adapter.evidence.run_result.file",
            suffix=".json")
        if rr_rel.lower() in used_paths:
            _raise("invalid_adapter",
                   "evidence.run_result.file 与 figure/run_json 路径冲突：%r" % rr_rel,
                   details={"field": "evidence.run_result.file"})
        used_paths.add(rr_rel.lower())
        signal_raw = rr.get("signal_file", DEFAULT_CAPTURE_SIGNAL)
        if signal_raw is None:
            signal_raw = DEFAULT_CAPTURE_SIGNAL
        signal_rel, signal_path = _safe_rel_path(
            out_dir, signal_raw, "adapter.evidence.run_result.signal_file")
        if signal_rel.lower() in used_paths:
            _raise("invalid_adapter",
                   "evidence.run_result.signal_file 与其它证据文件路径冲突：%r"
                   % signal_rel,
                   details={"field": "evidence.run_result.signal_file"})
        used_paths.add(signal_rel.lower())
        timeout = _positive_number(rr.get("timeout_s"),
                                   "adapter.evidence.run_result.timeout_s",
                                   DEFAULT_RUN_RESULT_TIMEOUT_S)
        run_obs.update({
            "file": rr_rel,
            "file_path": str(rr_path),
            "signal_file": signal_rel,
            "signal_path": str(signal_path),
            "timeout_s": float(timeout),
        })

    overrides = _cleanup_overrides(evidence)
    source_override = None
    if "source_files" in evidence:
        source_override = evidence.get("source_files")
        if source_override is not None and not isinstance(source_override, list):
            _raise("invalid_adapter",
                   "adapter.evidence.source_files 必须是路径数组或 null",
                   details={"field": "evidence.source_files"})

    return {
        "adapter_dir": str(base_dir),
        "out_dir": str(out_dir),
        "recipe": recipe,
        "recipe_path": recipe_path,
        "params": params,
        "evidence": evidence,
        "layout": layout,
        "shot": shot,
        "figure_rel": figure_rel,
        "figure_path": str(figure_path),
        "run_json_rel": run_json_rel,
        "run_json_path": str(run_json_path),
        "run_observation": run_obs,
        "cleanup_overrides": overrides,
        "source_files_override": source_override,
    }


# ---------------------------------------------------------------------------
# failure result envelopes
# ---------------------------------------------------------------------------

def _base_failure(adapter, request, error_code, message, *, actions=None,
                  details=None, timings=None, warnings=None):
    requirement = request.get("requirement") if isinstance(request, Mapping) else {}
    if not isinstance(requirement, Mapping):
        requirement = {}
    adapter_data = adapter if isinstance(adapter, Mapping) else {}
    return {
        "ok": False,
        "status": "failed",
        "adapter_id": adapter_data.get("adapter_id"),
        "adapter_kind": ADAPTER_KIND,
        "software_id": requirement.get("software_id"),
        "scene": requirement.get("scene"),
        "layout": requirement.get("layout") or adapter_data.get("layout"),
        "slot": requirement.get("slot"),
        "part_id": requirement.get("part_id"),
        "error": str(message or error_code),
        "error_code": error_code,
        "next_actions": [dict(item) for item in (actions or _next_actions(error_code))],
        "evidence": {"run_json": None, "figures": [], "verification": None},
        "timings": timings or {"total_ms": 0, "stages": {}},
        "warnings": list(warnings or []),
        "details": _json_safe(details or {}),
        "request_id": request.get("request_id") if isinstance(request, Mapping) else None,
    }


# ---------------------------------------------------------------------------
# helpers used while executing the plan
# ---------------------------------------------------------------------------

def _elapsed_ms(start):
    return max(0, int(round((time.perf_counter() - start) * 1000)))


def _stage_timings(start, stages):
    return {
        "total_ms": _elapsed_ms(start),
        "stages": {key: int(value) for key, value in stages.items()},
    }


def _classify_capture_error(exc):
    """Map exceptions raised by capture_recipe to structured error codes."""
    message = str(exc)
    if isinstance(exc, LookupError):
        return "window_not_found", message
    if isinstance(exc, ValueError) and "窗口有多个" in message:
        return "window_ambiguous", message
    if isinstance(exc, (FileNotFoundError, PermissionError)):
        return "launch_failed", message
    if isinstance(exc, RuntimeError):
        if message.startswith("launch[") or "launch[" in message[:40]:
            return "launch_failed", message
        if message.startswith("actions[") or "actions[" in message[:40]:
            return "action_failed", message
        return "capture_failed", message
    if isinstance(exc, ValueError):
        return "capture_failed", message
    return "capture_failed", "%s: %s" % (type(exc).__name__, message)


def _window_label(spec):
    """Human-readable window locator summary for diagnostics / manifest."""
    if not isinstance(spec, Mapping):
        return {"spec": _json_safe(spec)}
    summary = {}
    for key in ("name", "hwnd", "title_contains", "require_unique", "method",
                "crop"):
        if key in spec and spec[key] is not None:
            summary[key] = _json_safe(spec[key])
    return summary


def _budget_recipe(recipe, remaining_s):
    """Return a copy of recipe whose declared waits fit in ``remaining_s``."""
    budgeted = copy.deepcopy(recipe)
    cap = max(0.01, float(remaining_s))

    def _cap_timeout(container, key, default):
        raw = container.get(key, default)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = float(default)
        container[key] = max(0.01, min(value, cap))

    for item in budgeted.get("launch") or []:
        if not isinstance(item, Mapping):
            continue
        if item.get("wait") or item.get("wait_for"):
            _cap_timeout(item, "wait_timeout_s", 60.0 if item.get("wait") else 20.0)
        if item.get("sleep_s") is not None:
            try:
                item["sleep_s"] = max(0.0, min(float(item["sleep_s"]), cap))
            except (TypeError, ValueError):
                pass
    for action in budgeted.get("actions") or []:
        if not isinstance(action, Mapping):
            continue
        kind = str(action.get("type") or action.get("action") or "").lower()
        if kind == "sleep":
            raw = action.get("seconds", action.get("sleep_s", 0.5))
            try:
                action["seconds"] = max(0.0, min(float(raw), cap))
            except (TypeError, ValueError):
                pass
        elif kind in ("wait_window", "wait_file"):
            _cap_timeout(action, "timeout_s", 20.0)
        if action.get("after_sleep_s") is not None:
            try:
                action["after_sleep_s"] = max(
                    0.0, min(float(action["after_sleep_s"]), cap))
            except (TypeError, ValueError):
                pass
    return budgeted


def _overlay_environment(adapter, env):
    """Env vars to expose to recipe-launched child processes (restored after)."""
    overlay = {"PYTHONDONTWRITEBYTECODE": "1"}
    for source in (adapter.get("env") if isinstance(adapter, Mapping) else None,
                   env):
        if isinstance(source, Mapping):
            for key, value in source.items():
                if isinstance(key, str) and key and value is not None:
                    overlay[key] = str(value)
    return overlay


class _EnvironmentOverlay:
    """Temporarily apply env vars so capture_recipe's child processes see them."""

    def __init__(self, overlay):
        self.overlay = overlay
        self.saved = {}

    def __enter__(self):
        for key, value in self.overlay.items():
            self.saved[key] = os.environ.get(key, _MISSING)
            os.environ[key] = value
        return self

    def __exit__(self, exc_type, exc, tb):
        for key, value in self.saved.items():
            if value is _MISSING:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        return False


def _resolve_source_entries(raw_entries, context):
    """Validate context/evidence source_files entries; return absolute path strs."""
    if raw_entries is None:
        return []
    if not isinstance(raw_entries, (list, tuple)):
        _raise("invalid_request",
               "source_files 必须是路径数组（字符串或 {path: ...} 对象）",
               details={"field": "source_files"})
    project_dir = context.get("project_dir")
    entries = []
    for index, item in enumerate(raw_entries):
        raw_path = item.get("path") if isinstance(item, Mapping) else item
        if not isinstance(raw_path, (str, os.PathLike)) or not str(
                os.fspath(raw_path)).strip():
            _raise("invalid_request",
                   "source_files[%d] 必须是非空路径字符串或 {path: ...}" % index,
                   details={"field": "source_files[%d]" % index})
        path = Path(os.fspath(raw_path)).expanduser()
        if not path.is_absolute() and isinstance(project_dir, str) \
                and project_dir.strip():
            path = Path(project_dir).expanduser() / path
        entries.append(path)
    return entries


def _snapshot_hashes(paths):
    snapshot = {}
    for path in paths:
        try:
            if path.is_file():
                snapshot[str(path.resolve())] = _sha256_file(path)
        except OSError:
            continue
    return snapshot


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------

def execute_declarative_recipe(*, adapter, request, request_path=None,
                               out_dir=None, timeout_s=None,
                               python_executable=None, env=None):
    """Runner for ``adapter_kind="declarative_recipe"`` (ticket 01 signature).

    Compiles the declarative recipe against the request, executes it through
    :func:`core.screenshots.capture_recipe`, observes a real exit code, writes
    ``run.json`` + the figure PNG, and returns ``{"result": <standard result
    dict>, "returncode": 0}``.  The caller (``run_adapter``) then runs the
    existing verify.py gate and evidence cross-checks.  Never raises for
    recipe/window/capture/run-observation failures: those are returned as an
    ``ok=false`` result with ``error_code``, ``error`` and non-empty
    ``next_actions``.  It never fabricates ``run.exit_code`` / evidence.
    """
    t0 = time.perf_counter()
    mono0 = time.monotonic()
    stages = {}
    warnings = []
    state = {
        "adapter": adapter if isinstance(adapter, Mapping) else {},
        "request": request if isinstance(request, Mapping) else {},
        "stage": "compile",
    }
    started_iso = _now_iso()
    out_path = None
    if out_dir is not None:
        try:
            out_path = Path(out_dir).expanduser().resolve()
        except (OSError, ValueError, RuntimeError):
            out_path = None

    def _timings():
        return _stage_timings(t0, stages)

    def _fail(error_code, message, *, actions=None, details=None):
        return {"result": _base_failure(
            state["adapter"], state["request"], error_code, message,
            actions=actions, details=details, timings=_timings(),
            warnings=warnings), "returncode": 0}

    def _deadline():
        if timeout_s is None:
            return None
        try:
            return mono0 + float(timeout_s)
        except (TypeError, ValueError):
            return None

    def _budget_left(deadline):
        return None if deadline is None else deadline - time.monotonic()

    def _timeout_failure(message, details=None):
        details = dict(details or {})
        details.setdefault("timeout_s", timeout_s)
        details.setdefault("elapsed_ms", _elapsed_ms(t0))
        return _fail(
            "adapter_timeout",
            message + "（timeout_s=%s）" % (timeout_s,),
            details=details)

    deadline = _deadline()
    try:
        # ---- compile ------------------------------------------------------
        t_compile = time.perf_counter()
        try:
            plan = compile_declarative_recipe(
                adapter, request, python_executable=python_executable)
        finally:
            stages["compile_ms"] = int(round((time.perf_counter() - t_compile) * 1000))
        if "workflow_recipe" in plan:
            from .screenshot_workflow import execute_workflow
            overlay = _EnvironmentOverlay(_overlay_environment(adapter, env))
            with overlay:
                return execute_workflow(adapter, request, plan, deadline)
        stages.setdefault("capture_ms", 0)
        stages.setdefault("run_result_ms", 0)
        stages.setdefault("evidence_ms", 0)

        if out_path is None:
            out_path = Path(plan["out_dir"] if "out_dir" in plan
                            else request.get("out_dir")).expanduser().resolve()
        figure_path = Path(plan["figure_path"])
        run_json_path = Path(plan["run_json_path"])
        run_obs = dict(plan["run_observation"])
        recipe = plan["recipe"]
        requirement = request.get("requirement") or {}
        context = request.get("context") or {}
        actions = recipe.get("actions") or []

        # ---- preflight: budget + clean stale runner-owned artifacts --------
        left = _budget_left(deadline)
        if left is not None and left <= 0:
            return _timeout_failure("声明式适配器在编译后已耗尽 timeout_s 预算，未开始抓图")
        stale_paths = [figure_path, run_json_path]
        if run_obs["method"] == "run_result":
            stale_paths.extend([Path(run_obs["file_path"]),
                                Path(run_obs["signal_path"])])
        for stale in stale_paths:
            try:
                if stale.exists() or stale.is_symlink():
                    if stale.is_dir() and not stale.is_symlink():
                        _raise("out_dir_error",
                               "证据输出路径被目录占用：%s" % stale,
                               details={"path": str(stale)})
                    stale.unlink()
            except DeclarativeRecipeError:
                raise
            except OSError as exc:
                return _fail("out_dir_error",
                             "无法清理旧证据/信号文件 %s：%s" % (stale, exc),
                             details={"path": str(stale)})
        try:
            figure_path.parent.mkdir(parents=True, exist_ok=True)
            run_json_path.parent.mkdir(parents=True, exist_ok=True)
            if run_obs["method"] == "run_result":
                Path(run_obs["file_path"]).parent.mkdir(parents=True, exist_ok=True)
                Path(run_obs["signal_path"]).parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return _fail("out_dir_error", "无法创建 out_dir 子目录：%s" % exc,
                         details={"out_dir": str(out_path)})

        # ---- source files snapshot (for cleanup.user_files_restored) -------
        raw_sources = plan["source_files_override"]
        if raw_sources is None:
            raw_sources = context.get("source_files")
        source_paths = _resolve_source_entries(raw_sources, context)
        before_hashes = _snapshot_hashes(source_paths)

        # ---- execute recipe via capture_recipe (launch/actions/windows/crop) -
        state["stage"] = "capture"
        exec_recipe = recipe
        left = _budget_left(deadline)
        if left is not None:
            if left <= 0:
                return _timeout_failure("声明式适配器在抓图前已耗尽 timeout_s 预算")
            exec_recipe = _budget_recipe(recipe, left)
        started_iso = _now_iso()
        t_capture = time.perf_counter()
        overlay = _EnvironmentOverlay(_overlay_environment(adapter, env))
        try:
            with overlay:
                capture = capture_recipe(exec_recipe, figure_path)
        except DeclarativeRecipeError:
            raise
        except Exception as exc:  # classified below; never leaks
            stages["capture_ms"] = int(round(
                (time.perf_counter() - t_capture) * 1000))
            elapsed = time.monotonic() - mono0
            if timeout_s is not None and elapsed >= float(timeout_s) - 0.05:
                return _timeout_failure(
                    "声明式 recipe 在 timeout_s 内未完成：%s" % exc,
                    details={"last_error": str(exc),
                             "exception_type": type(exc).__name__})
            code, message = _classify_capture_error(exc)
            window_specs = [_window_label(spec)
                            for spec in (recipe.get("windows") or [])]
            details = {"exception_type": type(exc).__name__,
                       "windows": window_specs,
                       "recipe_path": plan.get("recipe_path")}
            if code == "window_not_found":
                code = "window_not_found"
                message = ("找不到 recipe.windows 指定的可见窗口：%s" % message)
            return _fail(code, message, details=details)
        stages["capture_ms"] = int(round(
            (time.perf_counter() - t_capture) * 1000))

        elapsed = time.monotonic() - mono0
        if timeout_s is not None and elapsed > float(timeout_s):
            return _timeout_failure(
                "声明式 recipe 抓图完成时已超过 timeout_s 预算，不宣称成功",
                details={"stage": "capture"})

        # ---- observe the real run exit code -------------------------------
        state["stage"] = "run_result"
        run = {
            "started_at": started_iso,
            "capture_only": False,
            "exit_code": None,
            "exit_code_observed": False,
        }
        if run_obs["method"] == "run_result":
            t_rr = time.perf_counter()
            rr_path = Path(run_obs["file_path"])
            signal_path = Path(run_obs["signal_path"])
            signal_written = False
            try:
                signal_path.write_text("capture_complete\n", encoding="utf-8")
                signal_written = True
            except OSError as exc:
                stages["run_result_ms"] = int(round(
                    (time.perf_counter() - t_rr) * 1000))
                return _fail("out_dir_error",
                             "无法写 run_result 信号文件 %s：%s" % (signal_path, exc),
                             details={"signal_file": run_obs["signal_file"]})
            wait_budget = float(run_obs["timeout_s"])
            left = _budget_left(deadline)
            overall_limited = False
            if left is not None:
                if left <= 0:
                    _safe_unlink(signal_path)
                    return _timeout_failure("抓图后已无剩余 timeout_s 预算等待运行结果")
                if left < wait_budget:
                    wait_budget = left
                    overall_limited = True
            wait_until = time.monotonic() + max(0.0, wait_budget)
            payload = None
            parse_error = None
            while True:
                if rr_path.is_file():
                    try:
                        text = rr_path.read_text(encoding="utf-8-sig")
                        data = json.loads(text)
                    except (OSError, ValueError) as exc:
                        parse_error = str(exc)
                    else:
                        if isinstance(data, Mapping):
                            payload = dict(data)
                            break
                        parse_error = "顶层不是 JSON 对象（%s）" % type(data).__name__
                if time.monotonic() >= wait_until:
                    break
                time.sleep(0.05)
            if payload is None and parse_error is not None:
                # The program wrote the file but it is not a valid object.
                stages["run_result_ms"] = int(round(
                    (time.perf_counter() - t_rr) * 1000))
                _safe_unlink(signal_path)
                if overall_limited:
                    return _timeout_failure(
                        "等待运行结果超时（最后一次读取：%s）" % parse_error,
                        details={"stage": "run_result"})
                return _fail("run_result_invalid",
                             "evidence.run_result.file 不是合法 JSON 对象：%s"
                             % parse_error,
                             details={"result_file": run_obs["file"],
                                      "error": parse_error})
            if payload is None:
                stages["run_result_ms"] = int(round(
                    (time.perf_counter() - t_rr) * 1000))
                if overall_limited:
                    return _timeout_failure(
                        "等待被启动程序写出运行结果超时（stage=run_result）",
                        details={"stage": "run_result"})
                # Leave the signal in place so the launched program can still
                # observe it and exit cleanly; this run is reported as failed.
                return _fail(
                    "run_result_missing",
                    "截图完成后 %.1fs 内没有等到运行结果文件 %s；无法确认真实退出码，"
                    "不宣称成功。" % (wait_budget, run_obs["file"]),
                    details={"result_file": run_obs["file"],
                             "signal_file": run_obs["signal_file"],
                             "timeout_s": wait_budget,
                             "window_specs": [
                                 _window_label(spec)
                                 for spec in (recipe.get("windows") or [])]})
            # Fresh result came from this run; remove the handshake file.
            signal_removed = _safe_unlink(signal_path)
            stages["run_result_ms"] = int(round(
                (time.perf_counter() - t_rr) * 1000))
            exit_code = payload.get("exit_code")
            observed = payload.get("exit_code_observed", payload.get("observed"))
            source = payload.get("exit_code_source")
            if isinstance(exit_code, bool) or not isinstance(exit_code, int):
                return _fail("run_result_invalid",
                             "run_result.exit_code 必须是整数（当前 %r）" % (exit_code,),
                             details={"result_file": run_obs["file"]})
            if not isinstance(observed, bool):
                return _fail("run_result_invalid",
                             "run_result.exit_code_observed 必须是布尔值（当前 %r）"
                             % (observed,),
                             details={"result_file": run_obs["file"]})
            if observed is not True:
                return _fail("run_result_unobserved",
                             "run_result.exit_code_observed=false：退出码没有被真实观察到，"
                             "不能作为成功证据。",
                             details={"exit_code": exit_code,
                                      "result_file": run_obs["file"]})
            if exit_code != 0:
                return _fail("run_exit_nonzero",
                             "被启动程序报告退出码 %d（非 0）：非零退出不能作为成功证据。"
                             % exit_code,
                             details={"exit_code": exit_code,
                                      "result_file": run_obs["file"]})
            run.update({
                "exit_code": 0,
                "exit_code_observed": True,
                "exit_code_source": (source if isinstance(source, str)
                                     and source.strip()
                                     else "run_result:%s" % run_obs["file"]),
                "result_file": run_obs["file"],
            })
            try:
                run["result_file_sha256"] = _sha256_file(rr_path)
            except OSError:
                run["result_file_sha256"] = None
            run_result_meta = {"file": run_obs["file"], "signal_removed": signal_removed}
        elif run_obs["method"] == "launch_wait":
            index = int(run_obs["launch_index"])
            run.update({
                "exit_code": 0,
                "exit_code_observed": True,
                "exit_code_source": "recipe.launch[%d].wait" % index,
            })
        else:  # declared (validated in compile: observed true, exit 0)
            run.update({
                "exit_code": 0,
                "exit_code_observed": True,
                "exit_code_source": run_obs.get("exit_code_source")
                or "adapter.evidence.exit_code_observed",
            })
        run["finished_at"] = _now_iso()
        run["hotkey"] = [
            action.get("keys", action.get("combo"))
            for action in actions
            if isinstance(action, Mapping)
            and str(action.get("type") or action.get("action") or "").lower() == "hotkey"
        ]

        # ---- build + write standard evidence manifest ----------------------
        state["stage"] = "evidence"
        t_evidence = time.perf_counter()
        try:
            fig_width, fig_height = png_size(figure_path)
        except (OSError, ValueError) as exc:
            return _fail("capture_failed",
                         "抓图输出不是有效 PNG：%s（%s）" % (figure_path, exc),
                         details={"figure": plan["figure_rel"]})
        try:
            fig_bytes = figure_path.stat().st_size
            fig_sha = _sha256_file(figure_path)
        except OSError as exc:
            return _fail("out_dir_error", "无法读取抓图输出 %s：%s" % (figure_path, exc),
                         details={"figure": plan["figure_rel"]})
        capture_windows = capture.get("windows") if isinstance(capture, Mapping) else None
        if not isinstance(capture_windows, list) or not capture_windows:
            return _fail("capture_failed", "capture_recipe 未返回任何窗口抓图信息",
                         details={"capture_keys": sorted(capture.keys())
                                  if isinstance(capture, Mapping) else None})
        window = capture_windows[0]
        spec_window = (recipe.get("windows") or [{}])[0]
        crop = spec_window.get("crop") if isinstance(spec_window, Mapping) else None
        coverage = window.get("content_coverage")
        method_used = window.get("method_used") or "auto"
        capture_warning = window.get("capture_warning")
        capture_warnings = capture.get("warnings") if isinstance(capture, Mapping) else None
        for item in (capture_warnings or []):
            if isinstance(item, str) and item.strip() and item not in warnings:
                warnings.append(item.strip())
        if isinstance(capture_warning, str) and capture_warning.strip() \
                and capture_warning not in warnings:
            warnings.append(capture_warning.strip())

        capture_record = {
            "role": "ide",
            "path": plan["figure_rel"],
            "sha256": fig_sha,
            "width": fig_width,
            "height": fig_height,
            "bytes": fig_bytes,
            "method": method_used,
            "content_coverage": coverage,
            "fallback_reason": window.get("fallback_reason"),
            "single_frame": True,
            "composite": False,
            "overlap_confirmed": False,
            "layout": "single_window",
            "shot": plan["shot"],
            "slot": requirement.get("slot") or "1.",
            "crop": _json_safe(crop) if crop is not None else None,
            "window": {
                "name": window.get("name"),
                "hwnd": window.get("hwnd"),
                "title_contains": spec_window.get("title_contains"),
                "require_unique": spec_window.get("require_unique", True),
            },
            "label": "单窗口实拍（同一窗口内的源码/运行结果）",
        }
        if capture_warning:
            capture_record["capture_warning"] = capture_warning

        # source files: hash the real files; report missing ones honestly
        source_records = []
        missing_sources = []
        for path in source_paths:
            resolved = str(path.resolve())
            if not path.is_file():
                missing_sources.append(resolved)
                warning = "source_files 文件不存在：%s" % resolved
                if warning not in warnings:
                    warnings.append(warning)
                continue
            try:
                sha = _sha256_file(path)
            except OSError as exc:
                missing_sources.append(resolved)
                warnings.append("source_files 无法读取：%s（%s）" % (resolved, exc))
                continue
            source_records.append({"path": resolved, "sha256": sha})
        after_hashes = _snapshot_hashes(source_paths)
        user_files_ok = bool(before_hashes == after_hashes)
        if not user_files_ok:
            warnings.append("source_files 在本次运行前后发生变化（可能被 recipe 的 "
                            "actions/launch 修改）：cleanup.user_files_restored=false")
        temp_files_ok = True
        if run_obs["method"] == "run_result":
            temp_files_ok = bool(run_result_meta.get("signal_removed", False))
        overrides = plan.get("cleanup_overrides") or {}
        if "temp_files_removed" in overrides:
            temp_files_ok = temp_files_ok and overrides["temp_files_removed"] is True
        if "user_files_restored" in overrides:
            user_files_ok = user_files_ok and overrides["user_files_restored"] is True
        notes = overrides.get("notes")
        if not notes:
            pieces = ["声明式 runner 只写 out_dir"]
            if run_obs["method"] == "run_result":
                pieces.append("截图后已清理 run_result 信号文件，被启动程序自行退出并写出退出码")
            if source_records:
                pieces.append("source_files 在运行前后 SHA-256 %s"
                              % ("一致" if before_hashes == after_hashes else "不一致"))
            else:
                pieces.append("未提供 source_files 可供哈希核对")
            notes = "；".join(pieces) + "。"
        cleanup = {
            "temp_files_removed": bool(temp_files_ok),
            "user_files_restored": bool(user_files_ok),
            "notes": notes,
        }
        if missing_sources:
            cleanup["missing_source_files"] = list(missing_sources)

        run_id = "decl-" + (str(request.get("request_id") or "run")[:12])
        recorded_at = _now_iso()
        manifest = {
            "schema_version": 1,
            "tool": "lab-report-skill/core/screenshot_declarative.py",
            "kind": "console",
            "layout": "single_window",
            "run_id": run_id,
            "shot_name": plan["shot"],
            "adapter_id": adapter.get("adapter_id"),
            "adapter_kind": ADAPTER_KIND,
            "adapter_version": adapter.get("version"),
            "software_id": requirement.get("software_id"),
            "scene": requirement.get("scene"),
            "slot": requirement.get("slot"),
            "part_id": requirement.get("part_id"),
            "description": requirement.get("description"),
            "request_id": request.get("request_id"),
            "recipe": {
                "name": recipe.get("name"),
                "path": plan.get("recipe_path"),
                "layout": "single_window",
                "actions": _json_safe(actions),
                "windows": [_window_label(spec)
                            for spec in (recipe.get("windows") or [])],
            },
            "params": _json_safe(plan["params"]),
            "requirement": _json_safe(requirement),
            "context": _json_safe(context),
            "project": context.get("project_dir"),
            "started_at": started_iso,
            "recorded_at": recorded_at,
            "captures": [capture_record],
            "composites": [],
            "windows": [{
                "name": window.get("name"),
                "hwnd": window.get("hwnd"),
                "title_contains": spec_window.get("title_contains"),
                "method": method_used,
                "content_coverage": coverage,
                "fallback_reason": window.get("fallback_reason"),
                "crop": _json_safe(crop) if crop is not None else None,
                "width": fig_width,
                "height": fig_height,
            }],
            "source_files": source_records,
            "run": run,
            "interactions": [],
            "cleanup": cleanup,
            "capture_ok": True,
            "final_verification_required": True,
        }
        try:
            text = json.dumps(manifest, ensure_ascii=False, indent=2,
                              allow_nan=False, default=str) + "\n"
            run_json_path.write_text(text, encoding="utf-8")
        except (OSError, TypeError, ValueError) as exc:
            return _fail("out_dir_error", "无法写出 run.json：%s" % exc,
                         details={"run_json": plan["run_json_rel"]})
        stages["evidence_ms"] = int(round(
            (time.perf_counter() - t_evidence) * 1000))
        timings = _timings()

        figure_item = {
            "slot": requirement.get("slot") or "1.",
            "path": plan["figure_rel"],
            "sha256": fig_sha,
            "width": fig_width,
            "height": fig_height,
            "single_frame": True,
            "composite": False,
            "overlap_confirmed": False,
            "layout": "single_window",
            "role": "ide",
            "shot": plan["shot"],
            "crop": _json_safe(crop) if crop is not None else None,
        }
        result = {
            "ok": True,
            "status": "success",
            "adapter_id": adapter.get("adapter_id"),
            "adapter_kind": ADAPTER_KIND,
            "software_id": requirement.get("software_id"),
            "scene": requirement.get("scene"),
            "layout": requirement.get("layout") or plan["layout"],
            "slot": requirement.get("slot"),
            "part_id": requirement.get("part_id"),
            "error": None,
            "error_code": None,
            "next_actions": [],
            "evidence": {
                "run_json": plan["run_json_rel"],
                "figures": [figure_item],
                "verification": "verification.json",
            },
            "timings": timings,
            "warnings": list(warnings),
            "request_id": request.get("request_id"),
            "details": {
                "recipe_path": plan.get("recipe_path"),
                "run_observation": run_obs["method"],
                "crop": _json_safe(crop) if crop is not None else None,
                "source_files": len(source_records),
            },
        }
        for key in ("software_version", "os", "dpi"):
            if adapter.get(key) is not None:
                result[key] = _json_safe(adapter.get(key))
        return {"result": result, "returncode": 0}

    except DeclarativeRecipeError as exc:
        return _fail(exc.error_code, str(exc), actions=exc.next_actions or None,
                     details=exc.details or None)
    except Exception as exc:  # never leak runner exceptions to the caller
        return _fail("internal_error",
                     "声明式适配器运行发生未预期错误：%s: %s"
                     % (type(exc).__name__, exc),
                     details={"stage": state.get("stage"),
                              "exception_type": type(exc).__name__,
                              "message": str(exc)})


def _safe_unlink(path):
    """Best-effort unlink used for handshake files; returns True if gone."""
    try:
        Path(path).unlink()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


# ---------------------------------------------------------------------------
# registration (explicit; import has no side effects on the adapter registry)
# ---------------------------------------------------------------------------

def register_declarative_recipe_runner():
    """Register the declarative runner for ``adapter_kind="declarative_recipe"``.

    Call once per process before using ``run_adapter`` with a declarative
    descriptor (e.g. at CLI startup).  Idempotent; returns the previous runner
    for this kind (``None`` when it was unregistered), mirroring
    ``register_adapter_runner``.  Importing this module does **not** register
    automatically, so callers that never opt in still see
    ``unsupported_adapter_kind``.
    """
    return register_adapter_runner(ADAPTER_KIND, execute_declarative_recipe)
