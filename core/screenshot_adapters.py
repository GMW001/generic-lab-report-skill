# -*- coding: utf-8 -*-
"""统一截图适配器入口（Screenshot Adapter contract，ticket 01）。

一个截图适配器接收一次请求（``requirement`` + ``context`` + ``out_dir``），
负责自己的完整截图路径，并写出标准证据（``run.json`` + 图片 + 结果 JSON）。
本模块只做 *进程边界* 的事：校验请求、调用适配器、用现有
``integrations/ide-run-capture/scripts/verify.py`` 独立复核、核对证据路径与
SHA、汇总结构化结果和分阶段耗时。它不按 PyCharm / VS Code / Code::Blocks
等软件名分支，也不重新实现截图或校验逻辑。

公共 API::

    build_adapter_request(adapter, requirement, context, out_dir, *, request_id=None) -> dict
    run_adapter(adapter, requirement, context, out_dir, **options) -> dict
    register_adapter_runner(adapter_kind, runner)
    AdapterContractError

输入请求（写到 ``out_dir/_adapter_request.json``，路径通过 ``--request`` 传给
脚本适配器；所有值为报告/本次运行参数，不含软件分支）::

    {
      "schema_version": 1, "request_id": "...",
      "adapter_id": "fixture.ide_plus_gui_calc", "adapter_kind": "script",
      "requirement": {"software_id": "...", "scene": "...", "layout": "...",
                      "part_id": "...", "slot": "1.", "description": "..."},
      "context": {"project_dir": "...", "source_files": [...],
                  "output_dir": "<out_dir>", ...},
      "out_dir": "<absolute out_dir>"
    }

脚本适配器调用约定::

    python <entry-or-command> --request <out_dir/_adapter_request.json> --out-dir <out_dir>

``entry`` 是脚本路径（相对 ``adapter_dir`` 或绝对）；``command`` 是完整的
argv 前缀列表（如 ``[sys.executable, "adapter.py"]``），runner 在其后追加
``--request`` / ``--out-dir``。默认以 ``out_dir`` 为子进程 cwd，避免相对写入
落到 out_dir 之外；如适配器需要别的 cwd，可在描述符里显式给 ``cwd``。

适配器输出（stdout 的单个 JSON 对象，或 ``out_dir/result.json``）::

    {
      "ok": true, "status": "success", "error": null, "error_code": null,
      "next_actions": [],
      "adapter_id": "...", "software_id": "...", "scene": "...",
      "evidence": {
        "run_json": "run.json",
        "figures": [{"slot": "1.", "path": "fig_calc.png", "sha256": "...",
                     "single_frame": true, "composite": false,
                     "overlap_confirmed": true, "overlap": {...}}],
        "verification": "verification.json"
      },
      "timings": {"total_ms": 0, "stages": {...}}
    }

runner 返回的 *标准结果* 始终包含 ``ok / status / error / error_code /
next_actions / evidence / adapter_id / software_id / scene / timings``（以及
``adapter_kind / adapter_version / layout / out_dir / request_id / warnings /
details / software_version / os / dpi``）。失败时 ``ok=false``，带明确的
``error_code``、可读 ``error`` 与非空 ``next_actions``；任何异常都不会逃逸给
CLI。最外层的证据门禁仍是现有 ``verify.py``：默认带 ``--require-review``，
``strict`` 时再把 warning 视为失败。

脚本退出码非零、无输出、畸形 JSON、缺 ``run.json``/图片、SHA 不一致、路径越出
``out_dir``、verify 失败/超时都会返回失败，绝不误判成功。stale 防护：runner
删除旧的 ``result.json`` / ``verification.json``，并拒绝本次调用前后完全未变
的旧 ``run.json``（避免复用上次运行证据）。

错误码（结果里的 ``error_code``；可供调用方/测试分支）::

    invalid_adapter / invalid_request / requirement_mismatch /
    unsupported_adapter_kind / adapter_not_found / adapter_launch_failed /
    adapter_timeout / adapter_exit_nonzero / adapter_no_output /
    adapter_malformed_json / adapter_invalid_result / adapter_reported_failure /
    out_dir_error / evidence_missing / evidence_path_invalid /
    evidence_sha_mismatch / evidence_mismatch / run_json_invalid /
    stale_output / verification_failed / verification_error / internal_error

声明式适配器（ticket 02）可以通过 ``register_adapter_runner(kind, runner)``
接入同一个入口：runner 的签名是
``runner(*, adapter, request, request_path, out_dir, timeout_s,
python_executable, env) -> dict``，返回 ``{"result": <适配器结果 dict>,
"returncode": 0, ...}``；后续的 result 校验、verify、SHA 核对和错误映射与脚本
适配器完全共用。
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERIFY_SCRIPT = (ROOT / "integrations" / "ide-run-capture" / "scripts"
                 / "verify.py")
SCHEMA_VERSION = 1
REQUEST_FILENAME = "_adapter_request.json"
RESULT_FILENAME = "result.json"
VERIFICATION_FILENAME = "verification.json"
DEFAULT_TIMEOUT_S = 300.0
DEFAULT_VERIFY_TIMEOUT_S = 60.0
STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"

__all__ = [
    "AdapterContractError", "SCHEMA_VERSION", "REQUEST_FILENAME",
    "RESULT_FILENAME", "VERIFICATION_FILENAME", "VERIFY_SCRIPT",
    "DEFAULT_TIMEOUT_S", "DEFAULT_VERIFY_TIMEOUT_S", "STATUS_SUCCESS",
    "STATUS_FAILED", "build_adapter_request", "run_adapter",
    "register_adapter_runner", "registered_adapter_kinds",
]


def _act(action, hint):
    return {"action": action, "hint": hint}


# Every failure code has at least one concrete next action.  Keep these hints
# safe and actionable: never suggest bypassing verify / forging evidence.
_DEFAULT_ACTIONS = {
    "invalid_adapter": [_act(
        "fix_adapter_descriptor",
        "检查适配器描述符：adapter_id、adapter_kind 与 entry/command 必填；"
        "entry 相对 adapter_dir（或写绝对路径）解析，command 列表需包含解释器。")],
    "invalid_request": [_act(
        "fix_adapter_request",
        "传入非空 requirement（software_id/scene/layout，或由适配器声明）与 "
        "context，并给 out_dir 一个可写目录；timeout_s 必须是正数或 None。")],
    "requirement_mismatch": [_act(
        "select_matching_adapter",
        "requirement 的 software_id/scene/layout/adapter_id 必须与所选适配器一致；"
        "请按记忆/绑定选对 adapter_id 后重试，不要混用其它软件或场景的适配器。")],
    "unsupported_adapter_kind": [_act(
        "use_registered_adapter_kind",
        "当前只内置 script 适配器；declarative_recipe 等需先注册对应 kind 的 "
        "runner（见 register_adapter_runner），调用入口不变。")],
    "adapter_not_found": [_act(
        "fix_adapter_entry",
        "确认 entry 脚本存在（相对 adapter_dir 或绝对路径），或 command 的"
        "可执行文件/解释器存在；不要写死只在本机有效的软件路径。")],
    "adapter_launch_failed": [_act(
        "fix_adapter_launch",
        "查看 details.argv / stderr 与 out_dir 日志，确认脚本/解释器可执行、"
        "权限正常、cwd 可用后重试。")],
    "adapter_timeout": [_act(
        "retry_with_longer_timeout",
        "调大 timeout_s（真实 IDE 启动/编译可能更慢），或修复适配器卡死；"
        "先查看 out_dir 中已写出的日志/证据，再重跑。")],
    "popup_blocking": [_act(
        "ask_user_close_popup",
        "截图过程中出现了阻塞弹窗（如 Trust/登录/许可/权限/SDK 配置/更新/Start Failed）。"
        "请把弹窗标题与提示给用户看，由用户本人关闭或处理；不要用 CUA 在弹窗界面反复点击/等待。"
        "登录、许可、信任、权限、系统更新类提示只能用户处理。"),
        _act(
        "retry_after_popup_closed",
        "弹窗关闭后重新运行同一适配器/首次完整报告；如反复出现同一弹窗，请先修环境"
        "（例如 PyCharm 隔离 profile、VS Code 的 --disable-workspace-trust/--skip-welcome 等）；"
        "常规适配器应是程序化路径，不应由 Agent 手工逐步点弹窗。")],
    "adapter_exit_nonzero": [_act(
        "inspect_adapter_stderr",
        "适配器进程以非零退出码结束，绝不能当作成功。读取 details.stdout_excerpt / "
        "stderr_excerpt 和 out_dir 日志定位错误，修复后重跑。")],
    "adapter_no_output": [_act(
        "emit_adapter_result",
        "适配器必须向 stdout 输出单个 JSON 对象，或在 out_dir/result.json 写结果；"
        "成功路径不能静默退出。修复输出后重跑。")],
    "adapter_malformed_json": [_act(
        "fix_adapter_json_output",
        "stdout 或 out_dir/result.json 必须是单个合法 JSON 对象（日志请写 stderr）；"
        "修复输出格式后重跑，不要用正则截取半截 JSON。")],
    "adapter_invalid_result": [_act(
        "fix_adapter_result_contract",
        "按输出契约返回 ok(bool)、status/error/error_code/next_actions、"
        "evidence（run_json + 非空 figures）、timings；ok=true 时缺字段即失败。")],
    "adapter_reported_failure": [_act(
        "follow_adapter_next_actions",
        "适配器报告 ok=false；按它返回的 next_actions 修复后重跑，"
        "不要绕过失败继续写报告。")],
    "out_dir_error": [_act(
        "fix_out_dir",
        "out_dir 必须是可写目录，且其中的 result.json/verification.json 不是目录"
        "或占用文件；清理权限/占用后重试，不要写到 out_dir 之外。")],
    "evidence_missing": [_act(
        "regenerate_missing_evidence",
        "检查 out_dir 中 run.json、composites 图与 raw 截图是否齐全；"
        "result.evidence 与 run.json 必须指向真实存在、位于 out_dir 内的文件。")],
    "evidence_path_invalid": [_act(
        "keep_evidence_inside_out_dir",
        "所有 evidence 路径必须位于 out_dir 内（输出时统一相对 out_dir）；"
        "不要使用 ../ 或 out_dir 外的绝对路径。")],
    "evidence_sha_mismatch": [_act(
        "regenerate_consistent_evidence",
        "result.evidence、run.json records 与磁盘文件的 SHA-256 必须一致；"
        "重新生成证据后重跑，不要手改 SHA 或复用旧图。")],
    "evidence_mismatch": [_act(
        "align_evidence_with_run_json",
        "result.evidence.figures 必须与 run.json composites/captures 的 path、SHA、"
        "single_frame/composite/overlap_confirmed 等字段一一对应；不要漏报或多报图。")],
    "run_json_invalid": [_act(
        "fix_run_json_manifest",
        "run.json 必须是合法 JSON 对象；修复适配器写出的 manifest（优先复用现有 "
        "ide-run-capture 产物）后重跑。")],
    "stale_output": [_act(
        "use_fresh_out_dir",
        "out_dir 里的旧 run.json 在本次调用前后完全未变，疑似复用上次运行证据；"
        "改用新的 out_dir，或让适配器真实重写 run.json 后再重跑。")],
    "verification_failed": [_act(
        "fix_and_rerun_verification_gate",
        "读取 verification.json 的 errors 修复证据后重跑；不得绕过现有 verify.py / "
        "--require-review，也不得手改 run.json 冒充通过。")],
    "verification_error": [_act(
        "repair_verifier_invocation",
        "确认现有 integrations/ide-run-capture/scripts/verify.py 存在、解释器可用；"
        "查看 details.stderr 修复后重跑，不要另写第二套校验器。")],
    "internal_error": [_act(
        "inspect_runner_failure",
        "查看 details / stderr 后重跑；若可复现，请报告适配器或 runner 缺陷。")],
}


def _next_actions_for(error_code):
    items = _DEFAULT_ACTIONS.get(error_code) or _DEFAULT_ACTIONS["internal_error"]
    return [dict(item) for item in items]


def _dedupe_actions(items):
    out, seen = [], set()
    for item in items or []:
        if not isinstance(item, Mapping):
            continue
        key = (str(item.get("action")), str(item.get("hint")))
        if key in seen:
            continue
        seen.add(key)
        out.append(dict(item))
    return out


class AdapterContractError(ValueError):
    """Structured adapter-contract failure (never escapes ``run_adapter``)."""

    def __init__(self, error_code, message, next_actions=None, details=None):
        super().__init__(str(message))
        self.error_code = str(error_code or "internal_error")
        self.next_actions = list(next_actions or [])
        self.details = dict(details or {})


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


def _text(value):
    """Best-effort scalar text for the result envelope (always JSON-safe)."""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    return None


def _json_clone(value, default=None):
    """Deep-copy a JSON-serialisable value; return ``default`` otherwise."""
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError):
        return default


def _excerpt(text, limit=4000):
    text = "" if text is None else str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...[truncated %d chars]" % (len(text) - limit)


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _fingerprint(path):
    stat = path.stat()
    return {"size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns),
            "sha256": _sha256_file(path)}


def _elapsed_ms(start):
    return max(0, int(round((time.perf_counter() - start) * 1000)))


def _positive_timeout(value, name):
    if value is None:
        return None
    if isinstance(value, bool):
        raise AdapterContractError(
            "invalid_request", "%s 必须是正数秒或 None，当前：%r" % (name, value),
            next_actions=_next_actions_for("invalid_request"))
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise AdapterContractError(
            "invalid_request", "%s 必须是正数秒或 None，当前：%r" % (name, value),
            next_actions=_next_actions_for("invalid_request"))
    if not math.isfinite(number) or number <= 0:
        raise AdapterContractError(
            "invalid_request", "%s 必须是正数秒或 None，当前：%r" % (name, value),
            next_actions=_next_actions_for("invalid_request"))
    return number


def _normalize_next_actions(value):
    """Accept adapter-provided next_actions as list[str|dict] / str / dict."""
    if isinstance(value, str):
        value = [value]
    elif isinstance(value, Mapping):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value:
        if isinstance(item, Mapping):
            entry = {}
            for key, val in item.items():
                if isinstance(key, str):
                    entry[key] = val if _json_clone(val, None) is not None else str(val)
            action = entry.get("action")
            hint = entry.get("hint", entry.get("message", entry.get("description")))
            if not _nonempty_str(action) and not _nonempty_str(hint):
                continue
            entry["action"] = action if _nonempty_str(action) else "adapter_next_action"
            entry["hint"] = str(hint) if hint is not None else ""
            out.append(entry)
        elif _nonempty_str(item):
            out.append({"action": "adapter_next_action", "hint": item.strip()})
    return out


def _normalize_warnings(value):
    if _nonempty_str(value):
        return [value.strip()]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value:
        if item is None:
            continue
        text = str(item).strip()
        if text:
            out.append(text)
    return out


def _safe_error_code(value, default="adapter_reported_failure"):
    if isinstance(value, str) and re.match(r"^[A-Za-z][A-Za-z0-9_.:-]{0,79}$",
                                           value.strip()):
        return value.strip()
    return default


# ---------------------------------------------------------------------------
# request construction / validation (pure; no filesystem writes)
# ---------------------------------------------------------------------------

def _as_descriptor(adapter):
    """Return a validated, plain-dict adapter descriptor."""
    if isinstance(adapter, Mapping):
        data = dict(adapter)
    elif is_dataclass(adapter) and not isinstance(adapter, type):
        data = asdict(adapter)
    else:
        raise AdapterContractError(
            "invalid_adapter",
            "适配器描述符必须是 dict（ScreenshotAdapter 描述符），当前：%s"
            % type(adapter).__name__,
            next_actions=_next_actions_for("invalid_adapter"))
    for key in ("adapter_id", "adapter_kind"):
        value = data.get(key)
        if not _nonempty_str(value):
            raise AdapterContractError(
                "invalid_adapter",
                "适配器描述符缺少非空字符串 %s（当前 %r）" % (key, value),
                next_actions=_next_actions_for("invalid_adapter"))
        data[key] = value.strip()
    for key in ("software_id", "scene", "layout"):
        value = data.get(key)
        if value is None:
            continue
        if not _nonempty_str(value):
            raise AdapterContractError(
                "invalid_adapter",
                "适配器描述符 %s 必须是非空字符串（当前 %r）" % (key, value),
                next_actions=_next_actions_for("invalid_adapter"))
        data[key] = value.strip()
    for key in ("entry", "adapter_dir", "cwd"):
        value = data.get(key)
        if value is not None and not isinstance(value, (str, os.PathLike)):
            raise AdapterContractError(
                "invalid_adapter", "适配器描述符 %s 必须是路径字符串（当前 %r）"
                % (key, value), next_actions=_next_actions_for("invalid_adapter"))
        if isinstance(value, str) and not value.strip():
            raise AdapterContractError(
                "invalid_adapter", "适配器描述符 %s 不能为空字符串" % key,
                next_actions=_next_actions_for("invalid_adapter"))
    command = data.get("command")
    if command is not None:
        if isinstance(command, str):
            if not command.strip():
                raise AdapterContractError(
                    "invalid_adapter", "适配器描述符 command 不能为空字符串",
                    next_actions=_next_actions_for("invalid_adapter"))
        elif isinstance(command, (list, tuple)):
            if not command or not all(_nonempty_str(item) for item in command):
                raise AdapterContractError(
                    "invalid_adapter",
                    "适配器描述符 command 列表必须是非空字符串数组",
                    next_actions=_next_actions_for("invalid_adapter"))
            data["command"] = list(command)
        else:
            raise AdapterContractError(
                "invalid_adapter",
                "适配器描述符 command 必须是字符串或字符串数组",
                next_actions=_next_actions_for("invalid_adapter"))
    env_spec = data.get("env")
    if env_spec is not None and not isinstance(env_spec, Mapping):
        raise AdapterContractError(
            "invalid_adapter", "适配器描述符 env 必须是对象",
            next_actions=_next_actions_for("invalid_adapter"))
    return data


def _normalize_requirement(adapter, requirement):
    """Validate requirement and fill software_id/scene/layout from adapter if absent."""
    actions = _next_actions_for("invalid_request")
    if not isinstance(requirement, Mapping):
        raise AdapterContractError(
            "invalid_request",
            "requirement 必须是 JSON 对象，当前：%s" % type(requirement).__name__,
            next_actions=actions)
    try:
        req = copy.deepcopy(dict(requirement))
    except Exception as exc:
        raise AdapterContractError(
            "invalid_request", "requirement 无法复制：%s" % exc,
            next_actions=actions)
    if not req:
        raise AdapterContractError(
            "invalid_request",
            "requirement 不能为空：至少需要 software_id、scene、layout"
            "（或由适配器描述符声明）", next_actions=actions)
    for key in ("software_id", "scene", "layout"):
        value = req.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            fallback = adapter.get(key)
            if fallback is not None:
                req[key] = fallback
        elif not isinstance(value, str):
            raise AdapterContractError(
                "invalid_request",
                "requirement.%s 必须是非空字符串，当前 %r" % (key, value),
                next_actions=actions)
        else:
            req[key] = value.strip()
    missing = [key for key in ("software_id", "scene", "layout")
               if not _nonempty_str(req.get(key))]
    if missing:
        raise AdapterContractError(
            "invalid_request",
            "requirement 缺少必填字段：%s（需在 requirement 或适配器描述符中提供）"
            % "、".join(missing), next_actions=actions)
    for key in ("software_id", "scene", "layout"):
        declared = adapter.get(key)
        if _nonempty_str(declared) and req[key] != declared.strip():
            raise AdapterContractError(
                "requirement_mismatch",
                "requirement.%s=%r 与适配器声明的 %r 不一致；请选择匹配的 adapter"
                % (key, req[key], declared),
                next_actions=_next_actions_for("requirement_mismatch"))
    req_adapter = req.get("adapter_id")
    if req_adapter is not None:
        if not _nonempty_str(req_adapter):
            raise AdapterContractError(
                "invalid_request",
                "requirement.adapter_id 若提供必须是非空字符串（当前 %r）"
                % (req_adapter,), next_actions=actions)
        if req_adapter != adapter["adapter_id"]:
            raise AdapterContractError(
                "requirement_mismatch",
                "requirement.adapter_id=%r 与所选适配器 %r 不一致"
                % (req_adapter, adapter["adapter_id"]),
                next_actions=_next_actions_for("requirement_mismatch"))
    return req


def _resolve_out_dir(out_dir):
    if isinstance(out_dir, os.PathLike):
        raw = os.fspath(out_dir)
    elif isinstance(out_dir, str):
        raw = out_dir
    else:
        raise AdapterContractError(
            "invalid_request",
            "out_dir 必须是路径字符串或 Path，当前：%s" % type(out_dir).__name__,
            next_actions=_next_actions_for("invalid_request"))
    if not raw.strip():
        raise AdapterContractError(
            "invalid_request", "out_dir 不能为空",
            next_actions=_next_actions_for("invalid_request"))
    try:
        return Path(raw).expanduser().resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise AdapterContractError(
            "invalid_request", "out_dir 无法解析：%r（%s）" % (out_dir, exc),
            next_actions=_next_actions_for("invalid_request"))


def _normalize_context(context, out_dir):
    if context is None:
        ctx = {}
    elif isinstance(context, Mapping):
        try:
            ctx = copy.deepcopy(dict(context))
        except Exception as exc:
            raise AdapterContractError(
                "invalid_request", "context 无法复制：%s" % exc,
                next_actions=_next_actions_for("invalid_request"))
    else:
        raise AdapterContractError(
            "invalid_request",
            "context 必须是 JSON 对象或 None，当前：%s" % type(context).__name__,
            next_actions=_next_actions_for("invalid_request"))
    # out_dir is authoritative: never let a stale/foreign context.output_dir
    # make an adapter write somewhere else.
    ctx["output_dir"] = str(out_dir)
    return ctx


def _ensure_jsonable(value, label):
    try:
        json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise AdapterContractError(
            "invalid_request",
            "%s 必须可 JSON 序列化（不要传 Path/自定义对象）：%s" % (label, exc),
            next_actions=_next_actions_for("invalid_request"))


def build_adapter_request(adapter, requirement, context, out_dir, *,
                          request_id=None):
    """Build the JSON request dict for one adapter invocation (pure).

    Deep-copies requirement/context, fills missing identity fields from the
    adapter descriptor, and sets ``context["output_dir"] == out_dir`` plus the
    top-level ``out_dir``.  Does not create files/directories.  Raises
    :class:`AdapterContractError` (a ``ValueError``) on invalid input.
    """
    data = _as_descriptor(adapter)
    req = _normalize_requirement(data, requirement)
    out_path = _resolve_out_dir(out_dir)
    ctx = _normalize_context(context, out_path)
    if request_id is None:
        rid = uuid.uuid4().hex
    else:
        rid = str(request_id).strip()
    if not rid:
        raise AdapterContractError(
            "invalid_request", "request_id 不能为空",
            next_actions=_next_actions_for("invalid_request"))
    request = {
        "schema_version": SCHEMA_VERSION,
        "request_id": rid,
        "adapter_id": data["adapter_id"],
        "adapter_kind": data["adapter_kind"],
        "requirement": req,
        "context": ctx,
        "out_dir": str(out_path),
    }
    _ensure_jsonable(request, "request")
    return request


# ---------------------------------------------------------------------------
# child-process plumbing
# ---------------------------------------------------------------------------

def _adapter_base_dir(adapter):
    raw = adapter.get("adapter_dir")
    if raw is None:
        return Path.cwd().resolve()
    path = Path(os.fspath(raw)).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def _build_child_env(adapter, request, request_path, out_dir, extra_env=None):
    env = dict(os.environ)
    for source in (adapter.get("env") if adapter else None, extra_env):
        if isinstance(source, Mapping):
            for key, value in source.items():
                if isinstance(key, str) and value is not None:
                    env[key] = str(value)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    # Running an adapter must not drop __pycache__ next to the adapter script
    # or anywhere else outside out_dir.
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    if request is not None:
        env["SCREENSHOT_ADAPTER_ID"] = str(request.get("adapter_id") or "")
        env["SCREENSHOT_ADAPTER_REQUEST_ID"] = str(request.get("request_id") or "")
        env["SCREENSHOT_ADAPTER_OUT_DIR"] = str(out_dir or "")
    if request_path is not None:
        env["SCREENSHOT_ADAPTER_REQUEST"] = str(request_path)
    return env


def _kill_process_tree(proc):
    """Best-effort hard kill of a timed-out adapter and its children."""
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass


def _run_process(argv, *, cwd, env, timeout_s, what="适配器",
                 popup_guard=None):
    """Run one child process with a hard timeout; never raises TimeoutExpired."""
    kwargs = {}
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(
            argv, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=flags, **kwargs)
    except FileNotFoundError as exc:
        raise AdapterContractError(
            "adapter_not_found",
            "找不到%s入口或解释器：%r（%s）" % (what, argv[0], exc),
            next_actions=_next_actions_for("adapter_not_found"),
            details={"argv": list(argv)})
    except PermissionError as exc:
        raise AdapterContractError(
            "adapter_launch_failed",
            "无法启动%s（权限不足）：%r（%s）" % (what, argv[0], exc),
            next_actions=_next_actions_for("adapter_launch_failed"),
            details={"argv": list(argv)})
    except OSError as exc:
        raise AdapterContractError(
            "adapter_launch_failed",
            "无法启动%s：%r（%s）" % (what, argv[0], exc),
            next_actions=_next_actions_for("adapter_launch_failed"),
            details={"argv": list(argv)})
    popup_state = {"blocked": [], "handled": [], "error": None}
    watch = None
    if popup_guard:
        try:
            from .popup_guard import PopupWatch
            cfg = popup_guard if isinstance(popup_guard, dict) else {}

            def _on_popup_blocked(popups):
                update_popup_state["blocked"] = list(popups)
                try:
                    _kill_process_tree(proc)
                except Exception:
                    pass

            update_popup_state = popup_state
            watch = PopupWatch(root_pid=proc.pid, config=cfg,
                               on_blocked=_on_popup_blocked)
            watch.start()
        except Exception as exc:
            popup_state["error"] = str(exc)
            watch = None
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process_tree(proc)
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                out, err = proc.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                out, err = b"", b""
    finally:
        if watch is not None:
            try:
                watch.stop()
                if watch.handled:
                    popup_state["handled"] = list(watch.handled)
                if watch.blocked and not popup_state["blocked"]:
                    popup_state["blocked"] = list(watch.blocked)
                if watch.error and not popup_state["error"]:
                    popup_state["error"] = watch.error
            except Exception as exc:
                if not popup_state["error"]:
                    popup_state["error"] = str(exc)
    return {
        "returncode": proc.returncode,
        "timed_out": timed_out,
        "stdout": (out or b"").decode("utf-8-sig", errors="replace"),
        "stderr": (err or b"").decode("utf-8-sig", errors="replace"),
        "popup_blocked": bool(popup_state["blocked"]),
        "popups": list(popup_state["blocked"]),
        "popup_handled": list(popup_state["handled"]),
        "popup_guard_error": popup_state["error"],
    }


def _build_script_command(adapter, request_path, out_dir, python_executable):
    """Resolve entry/command into argv + cwd (raises AdapterContractError)."""
    py = os.fspath(python_executable) if python_executable else sys.executable
    base_dir = _adapter_base_dir(adapter)
    command = adapter.get("command")
    entry = adapter.get("entry")
    prefix = None
    if command is not None:
        if isinstance(command, str):
            candidate = command.strip()
            path = Path(candidate).expanduser()
            if path.suffix.lower() == ".py":
                if not path.is_absolute():
                    path = base_dir / path
                path = path.resolve()
                if not path.is_file():
                    raise AdapterContractError(
                        "adapter_not_found",
                        "适配器 command 指向的脚本不存在：%s" % path,
                        next_actions=_next_actions_for("adapter_not_found"),
                        details={"command": candidate, "resolved": str(path)})
                prefix = [py, str(path)]
            else:
                prefix = [candidate]
        else:
            prefix = [str(item) for item in command]
    elif entry is not None:
        raw_entry = entry.strip() if isinstance(entry, str) else os.fspath(entry)
        path = Path(raw_entry).expanduser()
        if not path.is_absolute():
            path = base_dir / path
        path = path.resolve()
        if not path.is_file():
            raise AdapterContractError(
                "adapter_not_found",
                "适配器入口脚本不存在：%s" % path,
                next_actions=_next_actions_for("adapter_not_found"),
                details={"entry": raw_entry, "resolved": str(path)})
        prefix = [py, str(path)]
    else:
        raise AdapterContractError(
            "invalid_adapter",
            "script 适配器必须提供 entry（脚本路径）或 command（argv 前缀列表）",
            next_actions=_next_actions_for("invalid_adapter"))
    argv = list(prefix) + ["--request", str(request_path),
                           "--out-dir", str(out_dir)]
    raw_cwd = adapter.get("cwd")
    if raw_cwd is not None:
        cwd = Path(os.fspath(raw_cwd)).expanduser()
        if not cwd.is_absolute():
            cwd = base_dir / cwd
        cwd = cwd.resolve()
        if not cwd.is_dir():
            raise AdapterContractError(
                "invalid_adapter",
                "适配器描述符 cwd 不存在或不是目录：%s" % cwd,
                next_actions=_next_actions_for("invalid_adapter"))
    else:
        # Isolate relative writes: default cwd is the evidence dir.  Adapters
        # needing their own working dir can set cwd explicitly.
        cwd = out_dir
    return argv, cwd


def _execute_script_adapter(*, adapter, request, request_path, out_dir,
                            timeout_s, python_executable=None, env=None):
    """Execute a script adapter per the process contract; return raw outcome."""
    argv, cwd = _build_script_command(adapter, request_path, out_dir,
                                      python_executable)
    child_env = _build_child_env(adapter, request, request_path, out_dir, env)
    popup_cfg = adapter.get("popup_guard", True)
    outcome = _run_process(argv, cwd=cwd, env=child_env, timeout_s=timeout_s,
                           what="适配器", popup_guard=popup_cfg)
    outcome.update({"argv": argv, "cwd": str(cwd)})
    return outcome


_ADAPTER_RUNNERS = {"script": _execute_script_adapter}


def register_adapter_runner(adapter_kind, runner):
    """Register a runner for an ``adapter_kind``; returns the previous one.

    Runner signature (all keyword arguments)::

        runner(*, adapter, request, request_path, out_dir, timeout_s,
               python_executable, env) -> dict

    Return a mapping with ``"result"`` (the adapter result JSON object),
    optional ``"returncode"`` (default 0), ``"stdout"``/``"stderr"``,
    ``"timed_out"`` and optional ``"error_code"``/``"error"``.  The runner may
    instead write ``out_dir/result.json``.  All result validation, verify,
    SHA cross-checks and error mapping are shared with the script runner.
    """
    if not _nonempty_str(adapter_kind) or not callable(runner):
        raise ValueError("adapter_kind 必须是非空字符串，runner 必须可调用")
    previous = _ADAPTER_RUNNERS.get(adapter_kind)
    _ADAPTER_RUNNERS[adapter_kind] = runner
    return previous


def registered_adapter_kinds():
    """Return the adapter kinds currently accepted by ``run_adapter``."""
    return tuple(sorted(_ADAPTER_RUNNERS))


# ---------------------------------------------------------------------------
# result parsing / evidence cross-checks
# ---------------------------------------------------------------------------

def _read_json_file(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig",
                                          errors="replace"))


def _read_json_object(path):
    try:
        if not Path(path).is_file():
            return None
        data = _read_json_file(path)
        return dict(data) if isinstance(data, Mapping) else None
    except (OSError, ValueError):
        return None


def _load_adapter_result(out_dir, outcome):
    """Read the adapter result (runner-provided mapping, result.json, stdout)."""
    stdout = outcome.get("stdout") or ""
    stderr = outcome.get("stderr") or ""
    if isinstance(outcome.get("result"), Mapping):
        return dict(outcome["result"]), "runner"
    if outcome.get("result") is not None:
        raise AdapterContractError(
            "adapter_invalid_result",
            "适配器 runner 返回的 result 不是 JSON 对象（实际 %s）"
            % type(outcome.get("result")).__name__,
            next_actions=_next_actions_for("adapter_invalid_result"))
    result_file = out_dir / RESULT_FILENAME
    if result_file.exists() or result_file.is_symlink():
        if not result_file.is_file():
            raise AdapterContractError(
                "out_dir_error", "out_dir/result.json 不是普通文件，无法读取适配器结果",
                next_actions=_next_actions_for("out_dir_error"))
        try:
            text = result_file.read_text(encoding="utf-8-sig",
                                         errors="replace")
        except OSError as exc:
            raise AdapterContractError(
                "out_dir_error", "无法读取 out_dir/result.json：%s" % exc,
                next_actions=_next_actions_for("out_dir_error"))
        if not text.strip():
            raise AdapterContractError(
                "adapter_malformed_json", "out_dir/result.json 为空，不是合法 JSON",
                next_actions=_next_actions_for("adapter_malformed_json"),
                details={"source": RESULT_FILENAME})
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise AdapterContractError(
                "adapter_malformed_json",
                "out_dir/result.json 不是合法 JSON：%s" % exc,
                next_actions=_next_actions_for("adapter_malformed_json"),
                details={"source": RESULT_FILENAME,
                         "result_json_excerpt": _excerpt(text),
                         "stderr_excerpt": _excerpt(stderr)})
        source = RESULT_FILENAME
    else:
        text = stdout.strip()
        if not text:
            raise AdapterContractError(
                "adapter_no_output",
                "适配器没有输出结果：stdout 为空且 out_dir/result.json 不存在",
                next_actions=_next_actions_for("adapter_no_output"),
                details={"stderr_excerpt": _excerpt(stderr),
                         "stdout_excerpt": ""})
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise AdapterContractError(
                "adapter_malformed_json",
                "适配器 stdout 不是合法 JSON：%s" % exc,
                next_actions=_next_actions_for("adapter_malformed_json"),
                details={"source": "stdout",
                         "stdout_excerpt": _excerpt(text),
                         "stderr_excerpt": _excerpt(stderr)})
        source = "stdout"
    if not isinstance(parsed, Mapping):
        raise AdapterContractError(
            "adapter_invalid_result",
            "适配器结果顶层必须是 JSON 对象，实际：%s"
            % type(parsed).__name__,
            next_actions=_next_actions_for("adapter_invalid_result"),
            details={"source": source})
    return dict(parsed), source


def _validate_result_identity(raw, adapter, requirement):
    expected = {
        "adapter_id": adapter["adapter_id"],
        "adapter_kind": adapter["adapter_kind"],
        "software_id": requirement["software_id"],
        "scene": requirement["scene"],
        "layout": requirement["layout"],
    }
    for key, want in expected.items():
        if key not in raw or raw.get(key) is None:
            continue
        got = raw.get(key)
        if not isinstance(got, str) or got != want:
            raise AdapterContractError(
                "adapter_invalid_result",
                "result.%s=%r 与本次请求不一致（期望 %r）" % (key, got, want),
                next_actions=_next_actions_for("adapter_invalid_result"),
                details={"field": key, "expected": want, "actual": got})


def _resolve_inside(out_dir, value, label):
    """Resolve an evidence path and guarantee it stays inside ``out_dir``."""
    if not _nonempty_str(value) and not isinstance(value, (str, os.PathLike)):
        raise AdapterContractError(
            "evidence_path_invalid", "%s 必须是非空路径字符串" % label,
            next_actions=_next_actions_for("evidence_path_invalid"),
            details={"field": label, "value": value})
    raw = os.fspath(value) if isinstance(value, os.PathLike) else value
    if not isinstance(raw, str) or not raw.strip():
        raise AdapterContractError(
            "evidence_path_invalid", "%s 必须是非空路径字符串" % label,
            next_actions=_next_actions_for("evidence_path_invalid"),
            details={"field": label, "value": value})
    try:
        path = Path(raw).expanduser()
        candidate = path if path.is_absolute() else (out_dir / path)
        candidate = candidate.resolve()
        candidate.relative_to(out_dir)
    except (ValueError, OSError, RuntimeError) as exc:
        raise AdapterContractError(
            "evidence_path_invalid",
            "%s 必须是 out_dir 内的路径（当前 %r）：%s" % (label, raw, exc),
            next_actions=_next_actions_for("evidence_path_invalid"),
            details={"field": label, "value": raw})
    return candidate


def _rel_inside(out_dir, path):
    try:
        return path.resolve().relative_to(out_dir).as_posix()
    except ValueError:
        raise AdapterContractError(
            "evidence_path_invalid",
            "evidence 路径越出 out_dir：%s" % path,
            next_actions=_next_actions_for("evidence_path_invalid"))


def _first_slot(*values):
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
    return None


def _clone_overlap(record):
    overlap = record.get("overlap")
    if isinstance(overlap, Mapping):
        return _json_clone(dict(overlap), None)
    return None


def _crosscheck_evidence(out_dir, run_path, manifest, raw_result,
                         requirement):
    """Independently cross-check result evidence against run.json + disk.

    Returns the canonical ``evidence.figures`` list (paths relative to out_dir,
    SHA-256 recomputed from disk).  Raises AdapterContractError on any gap.
    """
    evidence_in = raw_result.get("evidence")
    if not isinstance(evidence_in, Mapping):
        raise AdapterContractError(
            "adapter_invalid_result",
            "result.ok=true 但缺少 evidence 对象（需含 run_json 与 figures）",
            next_actions=_next_actions_for("adapter_invalid_result"),
            details={"field": "evidence"})
    run_json_value = evidence_in.get("run_json")
    if not _nonempty_str(run_json_value):
        raise AdapterContractError(
            "adapter_invalid_result",
            "result.evidence.run_json 必须是非空路径字符串",
            next_actions=_next_actions_for("adapter_invalid_result"),
            details={"field": "result.evidence.run_json"})
    result_figs = evidence_in.get("figures")
    if not isinstance(result_figs, list) or not result_figs:
        raise AdapterContractError(
            "adapter_invalid_result",
            "result.evidence.figures 必须是非空数组",
            next_actions=_next_actions_for("adapter_invalid_result"),
            details={"field": "result.evidence.figures"})
    for index, item in enumerate(result_figs):
        if not isinstance(item, Mapping) or not _nonempty_str(item.get("path")):
            raise AdapterContractError(
                "adapter_invalid_result",
                "result.evidence.figures[%d] 必须是含非空 path 的对象" % index,
                next_actions=_next_actions_for("adapter_invalid_result"),
                details={"field": "result.evidence.figures[%d]" % index})

    # ---- result.evidence.figures: files, relative paths, SHA ---------------
    entries = []
    seen_result_paths = set()
    for index, item in enumerate(result_figs):
        label = "result.evidence.figures[%d]" % index
        path = _resolve_inside(out_dir, item.get("path"), label + ".path")
        if not path.is_file():
            raise AdapterContractError(
                "evidence_missing",
                "%s 文件不存在：%r" % (label, item.get("path")),
                next_actions=_next_actions_for("evidence_missing"),
                details={"field": label + ".path", "path": item.get("path")})
        if path in seen_result_paths:
            raise AdapterContractError(
                "evidence_mismatch",
                "%s 与前面的 figure 指向同一文件：%s"
                % (label, _rel_inside(out_dir, path)),
                next_actions=_next_actions_for("evidence_mismatch"))
        seen_result_paths.add(path)
        sha = _sha256_file(path)
        given_sha = item.get("sha256")
        if given_sha is not None:
            if not isinstance(given_sha, str) or given_sha.lower() != sha:
                raise AdapterContractError(
                    "evidence_sha_mismatch",
                    "%s.sha256 与磁盘文件不一致：%s" % (label, item.get("path")),
                    next_actions=_next_actions_for("evidence_sha_mismatch"),
                    details={"field": label + ".sha256",
                             "expected": sha, "actual": given_sha})
        entries.append({"index": index, "item": item, "path": path,
                        "rel": _rel_inside(out_dir, path), "sha": sha,
                        "label": label})

    def manifest_record(record, label):
        if not isinstance(record, Mapping):
            raise AdapterContractError(
                "run_json_invalid", "run.json 中 %s 必须是对象" % label,
                next_actions=_next_actions_for("run_json_invalid"))
        raw_path = record.get("path")
        path = _resolve_inside(out_dir, raw_path, "run.json %s.path" % label)
        if not path.is_file():
            raise AdapterContractError(
                "evidence_missing",
                "run.json 中 %s 文件不存在：%r" % (label, raw_path),
                next_actions=_next_actions_for("evidence_missing"),
                details={"field": label + ".path", "path": raw_path})
        sha = _sha256_file(path)
        record_sha = record.get("sha256")
        if record_sha is not None:
            if not isinstance(record_sha, str) or record_sha.lower() != sha:
                raise AdapterContractError(
                    "evidence_sha_mismatch",
                    "run.json 中 %s.sha256 与磁盘文件不一致：%s"
                    % (label, raw_path),
                    next_actions=_next_actions_for("evidence_sha_mismatch"),
                    details={"field": label + ".sha256", "path": raw_path,
                             "expected": sha, "actual": record_sha})
        return {"rec": record, "path": path, "rel": _rel_inside(out_dir, path),
                "sha": sha, "label": label}

    composites = manifest.get("composites")
    if composites is None:
        composites = []
    captures = manifest.get("captures")
    if captures is None:
        captures = []
    if not isinstance(composites, list):
        raise AdapterContractError(
            "run_json_invalid", "run.json.composites 必须是数组",
            next_actions=_next_actions_for("run_json_invalid"))
    if not isinstance(captures, list):
        raise AdapterContractError(
            "run_json_invalid", "run.json.captures 必须是数组",
            next_actions=_next_actions_for("run_json_invalid"))

    capture_records = [manifest_record(rec, "captures[%d]" % index)
                       for index, rec in enumerate(captures)]

    if composites:
        records = [manifest_record(rec, "composites[%d]" % index)
                   for index, rec in enumerate(composites)]
        by_path = {}
        for record in records:
            if record["path"] in by_path:
                raise AdapterContractError(
                    "evidence_mismatch",
                    "run.json composites 重复指向同一文件：%s" % record["rel"],
                    next_actions=_next_actions_for("evidence_mismatch"))
            by_path[record["path"]] = record
        entry_by_path = {entry["path"]: entry for entry in entries}
        extras = [entry for entry in entries if entry["path"] not in by_path]
        if extras:
            entry = extras[0]
            raise AdapterContractError(
                "evidence_mismatch",
                "%s.path=%r 不在 run.json composites 中；result.evidence.figures "
                "必须对应 run.json 的 composites 记录"
                % (entry["label"], entry["item"].get("path")),
                next_actions=_next_actions_for("evidence_mismatch"),
                details={"figure": entry["item"].get("path"),
                         "composites": [rec["rel"] for rec in records]})
        missing = [rec for rec in records if rec["path"] not in entry_by_path]
        if missing:
            raise AdapterContractError(
                "evidence_mismatch",
                "result.evidence.figures 遗漏 run.json composites 图：%s"
                % ", ".join(rec["rel"] for rec in missing),
                next_actions=_next_actions_for("evidence_mismatch"),
                details={"missing": [rec["rel"] for rec in missing]})
        figures = []
        for index, record in enumerate(records):
            rec = record["rec"]
            entry = entry_by_path[record["path"]]
            item = entry["item"]
            rec_sha = rec.get("sha256")
            item_sha = item.get("sha256")
            if isinstance(rec_sha, str) and isinstance(item_sha, str) \
                    and rec_sha.lower() != item_sha.lower():
                raise AdapterContractError(
                    "evidence_sha_mismatch",
                    "%s.sha256 与 run.json composites[%d].sha256 不一致"
                    % (entry["label"], index),
                    next_actions=_next_actions_for("evidence_sha_mismatch"))
            for flag in ("single_frame", "composite", "overlap_confirmed",
                         "auto_verified"):
                if flag in item and flag in rec and item.get(flag) != rec.get(flag):
                    raise AdapterContractError(
                        "evidence_mismatch",
                        "%s.%s=%r 与 run.json composites[%d].%s=%r 不一致"
                        % (entry["label"], flag, item.get(flag), index,
                           flag, rec.get(flag)),
                        next_actions=_next_actions_for("evidence_mismatch"))
            source_frame_rel = None
            source_frame_sha = None
            if rec.get("source_frame") is not None:
                sf_path = _resolve_inside(
                    out_dir, rec.get("source_frame"),
                    "run.json composites[%d].source_frame" % index)
                if not sf_path.is_file():
                    raise AdapterContractError(
                        "evidence_missing",
                        "run.json composites[%d].source_frame 文件不存在：%r"
                        % (index, rec.get("source_frame")),
                        next_actions=_next_actions_for("evidence_missing"))
                sf_sha = _sha256_file(sf_path)
                sf_sha_field = rec.get("source_frame_sha256")
                if sf_sha_field is not None and (
                        not isinstance(sf_sha_field, str)
                        or sf_sha_field.lower() != sf_sha):
                    raise AdapterContractError(
                        "evidence_sha_mismatch",
                        "run.json composites[%d].source_frame_sha256 与文件不一致：%s"
                        % (index, rec.get("source_frame")),
                        next_actions=_next_actions_for("evidence_sha_mismatch"))
                if sf_sha != record["sha"]:
                    raise AdapterContractError(
                        "evidence_sha_mismatch",
                        "composites[%d] 图与 source_frame SHA 不一致（单帧图不得二次加工）：%s"
                        % (index, rec.get("source_frame")),
                        next_actions=_next_actions_for("evidence_sha_mismatch"))
                source_frame_rel = _rel_inside(out_dir, sf_path)
                source_frame_sha = sf_sha
                if _nonempty_str(item.get("source_frame")):
                    item_sf = _resolve_inside(
                        out_dir, item.get("source_frame"),
                        "%s.source_frame" % entry["label"])
                    if item_sf != sf_path:
                        raise AdapterContractError(
                            "evidence_mismatch",
                            "%s.source_frame 与 run.json 不一致" % entry["label"],
                            next_actions=_next_actions_for("evidence_mismatch"))
            slot = _first_slot(item.get("slot"), rec.get("slot"),
                               requirement.get("slot"))
            if slot is None and len(records) == 1:
                slot = "1."
            figure = {
                "slot": slot,
                "path": record["rel"],
                "sha256": record["sha"],
                "width": rec.get("width"),
                "height": rec.get("height"),
                "single_frame": rec.get("single_frame"),
                "composite": rec.get("composite"),
                "overlap_confirmed": rec.get("overlap_confirmed"),
                "overlap": _clone_overlap(rec),
                "auto_verified": rec.get("auto_verified"),
                "source_frame": source_frame_rel,
                "source_frame_sha256": source_frame_sha,
                "crop": _json_clone(rec.get("crop"), None),
                "layout": rec.get("layout") or manifest.get("layout")
                or requirement.get("layout"),
                "shot": rec.get("shot"),
            }
            figures.append(figure)
        return figures

    # ---- non-composite evidence (e.g. console / single_window captures) -----
    if not capture_records:
        raise AdapterContractError(
            "evidence_mismatch",
            "run.json 既没有 composites 也没有 captures，无法把 result.evidence.figures "
            "对应到任何记录",
            next_actions=_next_actions_for("evidence_mismatch"))
    by_path = {}
    for record in capture_records:
        by_path.setdefault(record["path"], record)
    figures = []
    for entry in entries:
        record = by_path.get(entry["path"])
        if record is None:
            raise AdapterContractError(
                "evidence_mismatch",
                "%s.path=%r 不在 run.json captures 中（run.json 无 composites 时，"
                "figure 必须对应一次 raw capture）"
                % (entry["label"], entry["item"].get("path")),
                next_actions=_next_actions_for("evidence_mismatch"))
        rec = record["rec"]
        item = entry["item"]
        for flag in ("single_frame", "composite", "overlap_confirmed"):
            if flag in item and flag in rec and item.get(flag) != rec.get(flag):
                raise AdapterContractError(
                    "evidence_mismatch",
                    "%s.%s=%r 与 run.json %s.%s=%r 不一致"
                    % (entry["label"], flag, item.get(flag), record["label"],
                       flag, rec.get(flag)),
                    next_actions=_next_actions_for("evidence_mismatch"))
        slot = _first_slot(item.get("slot"), rec.get("slot"),
                           requirement.get("slot"))
        if slot is None and len(entries) == 1:
            slot = "1."
        figures.append({
            "slot": slot,
            "path": record["rel"],
            "sha256": record["sha"],
            "width": rec.get("width"),
            "height": rec.get("height"),
            "single_frame": rec.get("single_frame"),
            "composite": rec.get("composite"),
            "overlap_confirmed": rec.get("overlap_confirmed"),
            "overlap": _clone_overlap(rec),
            "layout": rec.get("layout") or manifest.get("layout")
            or requirement.get("layout"),
            "role": rec.get("role"),
            "shot": rec.get("shot"),
        })
    return figures


def _prepare_out_dir(out_dir):
    """Create out_dir, clear runner-owned artifacts, snapshot old JSON files."""
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AdapterContractError(
            "out_dir_error", "无法创建 out_dir：%s（%s）" % (out_dir, exc),
            next_actions=_next_actions_for("out_dir_error"))
    if not out_dir.is_dir():
        raise AdapterContractError(
            "out_dir_error", "out_dir 不是目录：%s" % out_dir,
            next_actions=_next_actions_for("out_dir_error"))
    for name in (RESULT_FILENAME, VERIFICATION_FILENAME):
        stale = out_dir / name
        if stale.is_dir() and not stale.is_symlink():
            raise AdapterContractError(
                "out_dir_error",
                "out_dir 中存在同名目录，无法清理本次运行的 %s" % name,
                next_actions=_next_actions_for("out_dir_error"))
        if stale.exists() or stale.is_symlink():
            try:
                stale.unlink()
            except OSError as exc:
                raise AdapterContractError(
                    "out_dir_error", "无法清理旧的 %s：%s" % (name, exc),
                    next_actions=_next_actions_for("out_dir_error"))
    # Snapshot pre-existing top-level JSON (notably run.json) so an adapter
    # that silently reuses an old manifest cannot be reported as success.
    snapshot = {}
    try:
        children = list(out_dir.iterdir())
    except OSError as exc:
        raise AdapterContractError(
            "out_dir_error", "无法列出 out_dir：%s" % exc,
            next_actions=_next_actions_for("out_dir_error"))
    for child in children:
        if child.suffix.lower() == ".json" and child.is_file():
            try:
                snapshot[child.resolve()] = _fingerprint(child)
            except OSError:
                continue
    return snapshot


# ---------------------------------------------------------------------------
# public entry point
# ---------------------------------------------------------------------------

def run_adapter(adapter, requirement, context, out_dir, *,
                timeout_s=DEFAULT_TIMEOUT_S,
                verify_timeout_s=DEFAULT_VERIFY_TIMEOUT_S,
                require_review=True, strict=False,
                verifier_path=None, python_executable=None, env=None):
    """Run one screenshot adapter and return the canonical result dict.

    Never raises for adapter/contract/evidence failures: those are returned as
    ``ok=False`` with an explicit ``error_code``, ``error`` and non-empty
    ``next_actions``.  The existing ``verify.py`` is always invoked on success
    claims (``--require-review`` unless ``require_review=False``; ``--strict``
    when requested).
    """
    t0 = time.perf_counter()
    state = {
        "adapter": None, "requirement": None, "requirement_input": None,
        "out_dir": None, "request": None, "request_path": None,
        "adapter_timings": None, "adapter_meta": {}, "warnings": [],
    }
    clock = {"prepare_ms": None, "adapter_ms": 0, "verify_ms": 0}
    if isinstance(adapter, Mapping):
        try:
            state["adapter"] = dict(adapter)
        except Exception:
            pass
    if isinstance(requirement, Mapping):
        try:
            state["requirement_input"] = dict(requirement)
        except Exception:
            pass

    def elapsed():
        return _elapsed_ms(t0)

    def timings():
        total = elapsed()
        prep = clock["prepare_ms"] if clock["prepare_ms"] is not None else total
        return {
            "total_ms": total,
            "stages": {
                "prepare_ms": int(prep),
                "adapter_ms": int(clock["adapter_ms"] or 0),
                "verify_ms": int(clock["verify_ms"] or 0),
            },
            "adapter": state["adapter_timings"],
        }

    def base():
        data = state["adapter"] if isinstance(state["adapter"], Mapping) else {}
        req = state["requirement"] if isinstance(state["requirement"], Mapping) \
            else (state["requirement_input"]
                  if isinstance(state["requirement_input"], Mapping) else {})
        request = state["request"] if isinstance(state["request"], Mapping) else {}
        meta = state["adapter_meta"] if isinstance(state["adapter_meta"], Mapping) else {}
        out_dir_meta = state["out_dir"]
        return {
            "ok": False,
            "status": STATUS_FAILED,
            "adapter_id": _text(data.get("adapter_id")),
            "adapter_kind": _text(data.get("adapter_kind")),
            "adapter_version": _text(data.get("version")),
            "software_id": _text(req.get("software_id")),
            "software_label": _text(data.get("software_label")),
            "scene": _text(req.get("scene")),
            "layout": _text(req.get("layout")),
            "slot": _text(req.get("slot")),
            "part_id": _text(req.get("part_id")),
            "error": None,
            "error_code": None,
            "next_actions": [],
            "evidence": {"run_json": None, "figures": [],
                         "verification": None},
            "timings": timings(),
            "warnings": list(state["warnings"] or []),
            "details": {},
            "out_dir": str(out_dir_meta) if out_dir_meta else None,
            "request_id": request.get("request_id"),
            "request_path": (REQUEST_FILENAME if state["request_path"]
                             else None),
            "software_version": meta.get("software_version"),
            "os": meta.get("os"),
            "dpi": meta.get("dpi"),
        }

    def fail(error_code, message, *, actions=None, details=None, evidence=None):
        res = base()
        res["ok"] = False
        res["status"] = STATUS_FAILED
        res["error_code"] = error_code
        res["error"] = _excerpt(message or error_code, 4000)
        res["next_actions"] = list(actions) if actions \
            else _next_actions_for(error_code)
        if not res["next_actions"]:
            res["next_actions"] = _next_actions_for("internal_error")
        if details:
            res["details"] = _json_clone(details, {"detail": str(details)})
        if evidence is not None:
            res["evidence"] = evidence
        return res

    try:
        # ---- validate descriptor, options, requirement, context, out_dir ----
        adapter_data = _as_descriptor(adapter)
        state["adapter"] = adapter_data
        state["adapter_meta"] = {
            key: _json_clone(adapter_data.get(key), None)
            for key in ("software_version", "os", "dpi")
        }
        timeout = _positive_timeout(timeout_s, "timeout_s")
        verify_timeout = _positive_timeout(verify_timeout_s,
                                           "verify_timeout_s")
        require_review = bool(require_review)
        strict = bool(strict)
        req_data = _normalize_requirement(adapter_data, requirement)
        state["requirement"] = req_data
        out_path = _resolve_out_dir(out_dir)
        state["out_dir"] = out_path
        runner = _ADAPTER_RUNNERS.get(adapter_data["adapter_kind"])
        if runner is None:
            raise AdapterContractError(
                "unsupported_adapter_kind",
                "未注册 adapter_kind=%r 的执行器（已注册：%s）"
                % (adapter_data["adapter_kind"],
                   ", ".join(sorted(_ADAPTER_RUNNERS)) or "无"),
                next_actions=_next_actions_for("unsupported_adapter_kind"),
                details={"registered": sorted(_ADAPTER_RUNNERS)})
        request = build_adapter_request(adapter_data, req_data, context,
                                        out_path)
        state["request"] = request
        request_path = out_path / REQUEST_FILENAME
        state["request_path"] = str(request_path)

        # ---- prepare out_dir, write request --------------------------------
        before_run = _prepare_out_dir(out_path)
        try:
            request_path.write_text(
                json.dumps(request, ensure_ascii=False, indent=2,
                           allow_nan=False) + "\n", encoding="utf-8")
        except (OSError, TypeError, ValueError) as exc:
            raise AdapterContractError(
                "out_dir_error",
                "无法写入 request 文件 %s：%s" % (request_path, exc),
                next_actions=_next_actions_for("out_dir_error"))
        clock["prepare_ms"] = elapsed()

        # ---- invoke the adapter runner -------------------------------------
        t_adapter = time.perf_counter()
        try:
            outcome = runner(
                adapter=adapter_data, request=request,
                request_path=request_path, out_dir=out_path,
                timeout_s=timeout, python_executable=python_executable,
                env=env)
        finally:
            clock["adapter_ms"] = _elapsed_ms(t_adapter)
        if not isinstance(outcome, Mapping):
            raise AdapterContractError(
                "internal_error",
                "adapter runner 返回值必须是对象（实际 %s）"
                % type(outcome).__name__,
                next_actions=_next_actions_for("internal_error"))
        if outcome.get("popup_blocked"):
            popups = _json_clone(outcome.get("popups") or [], [])
            try:
                from .popup_guard import popup_error_message
                message = popup_error_message(popups)
            except Exception:
                message = "检测到阻塞弹窗，已中止适配器进程"
            raise AdapterContractError(
                "popup_blocking", message,
                next_actions=_next_actions_for("popup_blocking"),
                details={"popups": popups,
                         "stdout_excerpt": _excerpt(outcome.get("stdout")),
                         "stderr_excerpt": _excerpt(outcome.get("stderr"))})
        if outcome.get("timed_out"):
            raise AdapterContractError(
                "adapter_timeout",
                "适配器超时（%.3gs）被终止；若真实 IDE 启动/编译更慢，请调大 timeout_s"
                % (timeout if timeout is not None else 0.0),
                next_actions=_next_actions_for("adapter_timeout"),
                details={"timeout_s": timeout,
                         "stdout_excerpt": _excerpt(outcome.get("stdout")),
                         "stderr_excerpt": _excerpt(outcome.get("stderr"))})
        if outcome.get("error_code"):
            code = _safe_error_code(outcome.get("error_code"),
                                    "adapter_launch_failed")
            raise AdapterContractError(
                code, outcome.get("error") or "适配器执行器报告错误：%s" % code,
                next_actions=_normalize_next_actions(outcome.get("next_actions"))
                or _next_actions_for(code),
                details=_json_clone(outcome.get("details"), None))
        returncode = outcome.get("returncode")
        if returncode is None:
            returncode = 0
        try:
            returncode = int(returncode)
        except (TypeError, ValueError):
            returncode = 1
        if returncode != 0:
            raise AdapterContractError(
                "adapter_exit_nonzero",
                "适配器进程以非零退出码 %d 结束（非零退出一律不视为成功）：%s"
                % (returncode,
                   _excerpt(outcome.get("stderr"), 500)
                   or _excerpt(outcome.get("stdout"), 500)
                   or "无输出"),
                next_actions=_next_actions_for("adapter_exit_nonzero"),
                details={"returncode": returncode,
                         "stdout_excerpt": _excerpt(outcome.get("stdout")),
                         "stderr_excerpt": _excerpt(outcome.get("stderr"))})

        # ---- read + validate the adapter result ----------------------------
        raw, result_source = _load_adapter_result(out_path, outcome)
        state["warnings"] = _normalize_warnings(raw.get("warnings"))
        for item in outcome.get("popup_handled") or []:
            if isinstance(item, Mapping):
                if item.get("auto_answered"):
                    state["warnings"].append(
                        "已按默认按钮自动应答弹窗：%s（%s）"
                        % (item.get("title") or "无标题", item.get("process") or "?"))
                else:
                    state["warnings"].append(
                        "已自动关闭无害弹窗：%s（%s）"
                        % (item.get("title") or "无标题", item.get("process") or "?"))
        raw_timings = raw.get("timings")
        if isinstance(raw_timings, Mapping):
            state["adapter_timings"] = _json_clone(dict(raw_timings), None)
        for key in ("software_version", "os", "dpi"):
            if raw.get(key) is not None:
                cloned = _json_clone(raw.get(key), None)
                if cloned is not None:
                    state["adapter_meta"][key] = cloned
        ok_value = raw.get("ok")
        if not isinstance(ok_value, bool):
            raise AdapterContractError(
                "adapter_invalid_result",
                "适配器结果必须包含布尔字段 ok（实际 %r，来源 %s）"
                % (ok_value, result_source),
                next_actions=_next_actions_for("adapter_invalid_result"),
                details={"source": result_source})
        _validate_result_identity(raw, adapter_data, req_data)
        if ok_value is False:
            raw_code = raw.get("error_code")
            code = _safe_error_code(raw_code, "adapter_reported_failure")
            error_text = raw.get("error")
            if not _nonempty_str(error_text):
                error_text = "适配器报告失败（ok=false，未提供 error）"
            actions = _normalize_next_actions(raw.get("next_actions"))
            if not actions:
                actions = _next_actions_for("adapter_reported_failure")
            details = {"adapter_error_code": raw_code,
                       "adapter_status": raw.get("status")}
            if isinstance(raw.get("details"), Mapping):
                details["adapter"] = _json_clone(dict(raw["details"]), {})
            return fail(code, error_text, actions=actions, details=details)

        # ---- success claim: require evidence + run.json --------------------
        evidence_in = raw.get("evidence")
        if not isinstance(evidence_in, Mapping):
            raise AdapterContractError(
                "adapter_invalid_result",
                "result.ok=true 但缺少 evidence 对象（需含 run_json 与 figures）",
                next_actions=_next_actions_for("adapter_invalid_result"),
                details={"field": "evidence"})
        run_json_value = evidence_in.get("run_json")
        if not _nonempty_str(run_json_value):
            raise AdapterContractError(
                "adapter_invalid_result",
                "result.evidence.run_json 必须是非空路径字符串",
                next_actions=_next_actions_for("adapter_invalid_result"),
                details={"field": "result.evidence.run_json"})
        result_figs = evidence_in.get("figures")
        if not isinstance(result_figs, list) or not result_figs:
            raise AdapterContractError(
                "adapter_invalid_result",
                "result.evidence.figures 必须是非空数组",
                next_actions=_next_actions_for("adapter_invalid_result"),
                details={"field": "result.evidence.figures"})
        for index, item in enumerate(result_figs):
            if not isinstance(item, Mapping) or not _nonempty_str(item.get("path")):
                raise AdapterContractError(
                    "adapter_invalid_result",
                    "result.evidence.figures[%d] 必须是含非空 path 的对象" % index,
                    next_actions=_next_actions_for("adapter_invalid_result"),
                    details={"field": "result.evidence.figures[%d]" % index})
        run_path = _resolve_inside(out_path, run_json_value,
                                   "result.evidence.run_json")
        if not run_path.is_file():
            raise AdapterContractError(
                "evidence_missing",
                "result.evidence.run_json 指向的文件不存在：%r" % run_json_value,
                next_actions=_next_actions_for("evidence_missing"),
                details={"field": "result.evidence.run_json",
                         "path": run_json_value})
        run_rel = _rel_inside(out_path, run_path)
        old = before_run.get(run_path)
        if old is not None:
            try:
                current = _fingerprint(run_path)
            except OSError as exc:
                raise AdapterContractError(
                    "evidence_missing", "无法读取 run.json：%s" % exc,
                    next_actions=_next_actions_for("evidence_missing"))
            if current == old:
                raise AdapterContractError(
                    "stale_output",
                    "run.json 在本次调用前后完全未变（size/mtime/SHA 相同），"
                    "疑似复用上次运行的旧证据：%s；请使用新的 out_dir，或让适配器"
                    "真实重写 run.json 后重跑" % run_rel,
                    next_actions=_next_actions_for("stale_output"),
                    details={"run_json": run_rel})
        try:
            run_text = run_path.read_text(encoding="utf-8-sig",
                                          errors="replace")
        except OSError as exc:
            raise AdapterContractError(
                "evidence_missing", "无法读取 run.json：%s" % exc,
                next_actions=_next_actions_for("evidence_missing"))
        if not run_text.strip():
            raise AdapterContractError(
                "run_json_invalid", "run.json 为空：%s" % run_rel,
                next_actions=_next_actions_for("run_json_invalid"))
        try:
            manifest_loaded = json.loads(run_text)
        except ValueError as exc:
            raise AdapterContractError(
                "run_json_invalid",
                "run.json 不是合法 JSON：%s（%s）" % (exc, run_rel),
                next_actions=_next_actions_for("run_json_invalid"),
                details={"run_json": run_rel})
        if not isinstance(manifest_loaded, Mapping):
            raise AdapterContractError(
                "run_json_invalid", "run.json 顶层必须是 JSON 对象：%s" % run_rel,
                next_actions=_next_actions_for("run_json_invalid"))
        manifest = dict(manifest_loaded)

        # ---- run the existing verifier (never a second validator) -----------
        verifier = (Path(verifier_path).expanduser() if verifier_path is not None
                    else VERIFY_SCRIPT)
        try:
            verifier = verifier.resolve()
        except (OSError, RuntimeError) as exc:
            raise AdapterContractError(
                "verification_error", "verify.py 路径无法解析：%s" % exc,
                next_actions=_next_actions_for("verification_error"))
        if not verifier.is_file():
            raise AdapterContractError(
                "verification_error",
                "找不到现有的 ide-run-capture verify.py：%s" % verifier,
                next_actions=_next_actions_for("verification_error"),
                details={"verifier_path": str(verifier)})
        verification_path = out_path / VERIFICATION_FILENAME
        verify_python = (os.fspath(python_executable) if python_executable
                         else sys.executable)
        verify_argv = [verify_python, str(verifier), "--manifest",
                       str(run_path), "--out", str(verification_path)]
        if require_review:
            verify_argv.append("--require-review")
        if strict:
            verify_argv.append("--strict")
        t_verify = time.perf_counter()
        try:
            verify_outcome = _run_process(
                verify_argv, cwd=out_path, env=_build_child_env(None, None,
                                                                None, out_path),
                timeout_s=verify_timeout, what="verify.py")
        except AdapterContractError as exc:
            clock["verify_ms"] = _elapsed_ms(t_verify)
            raise AdapterContractError(
                "verification_error",
                "无法运行现有 verify.py：%s" % exc,
                next_actions=_next_actions_for("verification_error"),
                details={"verify_error_code": exc.error_code,
                         "argv": verify_argv})
        clock["verify_ms"] = _elapsed_ms(t_verify)
        if verify_outcome.get("timed_out"):
            raise AdapterContractError(
                "verification_error",
                "verify.py 运行超时（%s 秒）被终止" % verify_timeout,
                next_actions=_next_actions_for("verification_error"),
                details={"verify_returncode": verify_outcome.get("returncode")})
        verify_rc = verify_outcome.get("returncode")
        report = _read_json_object(verification_path)
        report_ok = isinstance(report, Mapping) and report.get("ok") is True
        if not (verify_rc == 0 and report_ok):
            if isinstance(report, Mapping):
                verify_errors = report.get("errors")
                if not isinstance(verify_errors, list):
                    verify_errors = []
                summary = "；".join(str(item) for item in verify_errors[:5]) \
                    or "（verification.json 未给出 errors）"
                verification_rel = (_rel_inside(out_path, verification_path)
                                    if verification_path.is_file() else None)
                if verify_rc == 0 or report.get("ok") is False:
                    actions = _dedupe_actions(
                        _next_actions_for("verification_failed")
                        + _normalize_next_actions(report.get("next_actions")))
                    return fail(
                        "verification_failed",
                        "现有 ide-run-capture verify.py 门禁未通过：%s" % summary,
                        actions=actions,
                        details={"verification": _json_clone(dict(report), {}),
                                 "verify_returncode": verify_rc,
                                 "stderr_excerpt": _excerpt(
                                     verify_outcome.get("stderr"))},
                        evidence={"run_json": run_rel, "figures": [],
                                  "verification": verification_rel})
                raise AdapterContractError(
                    "verification_error",
                    "verify.py 返回码 %r 与 verification.json ok=%r 不一致，无法判定成功"
                    % (verify_rc, report.get("ok")),
                    next_actions=_next_actions_for("verification_error"),
                    details={"verify_returncode": verify_rc})
            raise AdapterContractError(
                "verification_error",
                "verify.py 未写出可解析的 verification.json（returncode=%r）：%s"
                % (verify_rc,
                   _excerpt(verify_outcome.get("stderr"), 1200) or "无 stderr"),
                next_actions=_next_actions_for("verification_error"),
                details={"verify_returncode": verify_rc,
                         "stdout_excerpt": _excerpt(
                             verify_outcome.get("stdout")),
                         "stderr_excerpt": _excerpt(
                             verify_outcome.get("stderr"))})

        # ---- independent cross-check of result evidence vs run.json + disk --
        try:
            figures = _crosscheck_evidence(out_path, run_path, manifest, raw,
                                           req_data)
        except AdapterContractError:
            clock["verify_ms"] = _elapsed_ms(t_verify)
            raise
        clock["verify_ms"] = _elapsed_ms(t_verify)
        warnings = list(state["warnings"])
        for warning in _normalize_warnings(report.get("warnings")):
            if warning not in warnings:
                warnings.append(warning)
        state["warnings"] = warnings

        res = base()
        res.update({
            "ok": True,
            "status": STATUS_SUCCESS,
            "error": None,
            "error_code": None,
            "next_actions": [],
            "evidence": {
                "run_json": run_rel,
                "figures": figures,
                "verification": _rel_inside(out_path, verification_path),
            },
        })
        return res
    except AdapterContractError as exc:
        return fail(exc.error_code, str(exc),
                    actions=exc.next_actions or None,
                    details=exc.details or None)
    except Exception as exc:  # never leak adapter/runner exceptions to the CLI
        return fail(
            "internal_error",
            "适配器运行发生未预期错误：%s: %s" % (type(exc).__name__, exc),
            next_actions=_next_actions_for("internal_error"),
            details={"exception_type": type(exc).__name__})
