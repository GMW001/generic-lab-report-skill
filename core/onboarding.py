# -*- coding: utf-8 -*-
"""First-use onboarding draft/accept/finalize helpers (prototype).

The conversational UI is driven by the Skill; these functions make the state
changes and profile writes explicit, testable, and hard to do by accident.
"""
import copy
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from . import __version__
from .contract_tools import extract_prompt_aspects, make_parts
from .fill_planner import resolve_fill_request, resolve_fill_scope_request
from .parameter_report import resolve_typography_hints
from .figure_policy import (audit_figure_content, has_policy, normalize_slot,
                            policy_items)
from .structure_guard import WRITE_MODES, analyze_region_structure
from .numbering import (display_for as numbering_display,
                        normalize_mode as normalize_numbering_mode)
from .profile_store import ProfileStore, default_profiles_root
from .screenshot_memory import (
    find_adapter,
    mark_memory_stale,
    match_memory,
    memory_card,
    memory_compatibility,
)
from .settings_resolver import resolve_defaults
from .template_parser import inspect_template

DRAFT_SCHEMA_VERSION = 1


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    os.close(fd)
    try:
        Path(tmp).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _safe_user(user):
    value = re.sub(r'[\\/:*?"<>|]+', "_", (user or "default").strip())
    return value or "default"


def pending_confirmations(draft):
    return [q for q in draft.get("needs_confirmation", [])
            if q.get("status", "pending") == "pending"]


def build_summary_lines(draft):
    """Rebuild summary from current parts, settings and confirmation state."""
    base = draft.get("base_summary_lines") or []
    template = draft.get("template", {})
    if base:
        header, footer = base[0], base[-1]
    else:
        header = "模板：%s（结构指纹 %s）" % (
            template.get("template_name", "未命名模板"),
            template.get("structure_fingerprint", "?"),
        )
        footer = "无需确认，将按以上设置生成样品。如需调整，请直接回复编号。"
    lines = [header, "候选可填部分（编号待确认）："]
    parts = draft.get("contract", {}).get("parts", [])
    if parts:
        lines.extend("%s.%s" % (p.get("display_no"), p.get("label")) for p in parts)
    else:
        lines.append("（尚未选择候选区域）")
    lines.extend(["", "将按以下设置处理："])
    for i, (key, setting) in enumerate(draft.get("settings", {}).items(), 1):
        display = (setting.get("display", setting.get("value", ""))
                   if key != "typography" else
                   (_typography_display_for_draft(draft, setting)
                    or setting.get("display", setting.get("value", ""))))
        lines.append("%d. %s：%s" % (
            i, setting.get("label", key),
            display,
        ))
    sectioned = [p for p in parts if p.get("write_mode") == "sections"]
    if sectioned:
        lines.append("")
        lines.append("按小标题分层填充（write_mode=sections）：" +
                     "、".join("%s %s" % (p.get("display_no"), p.get("label"))
                              for p in sectioned))
    template_supplied = [
        p for p in parts
        if (p.get("structure_hints") or {}).get("template_supplied_candidate")]
    if template_supplied:
        lines.append("")
        lines.append("注意：以下区域没有空白占位，模板可能已给全内容；如无需填写请先 "
                     "part-set --fillable false，不要追加同义复述：")
        lines.append("、".join("%s %s" % (p.get("display_no"), p.get("label"))
                              for p in template_supplied))
    figure_parts = [p for p in parts if has_policy(p)]
    if figure_parts:
        lines.append("")
        lines.append("图形型部分（题号 + 真实截图，不写描述文字；截图须按 figure_policy 契约提供证据）：")
        for p in figure_parts:
            policy = p.get("figure_policy") or {}
            lines.append("%s %s（图位：%s；布局：%s）" % (
                p.get("display_no"), p.get("label"),
                "、".join(x["slot"] for x in policy_items(policy)),
                policy.get("layout", "ide_plus_gui")))
    pending = pending_confirmations(draft)
    if pending:
        lines.extend(["", "需你确认 %d 项：" % len(pending)])
        for q in pending:
            lines.append("%s：%s" % (q.get("id", "?").upper(), q.get("question", "")))
            lines.append("推荐：%s" % q.get("recommendation", ""))
        lines.extend(["", "请先回复以上待确认项；如需调整其他设置，可回复编号。"])
    else:
        lines.extend(["", footer])
    return lines


def get_setting_items(draft):
    """Return numbered settings for “按编号修改” responses."""
    items = []
    for i, (key, setting) in enumerate(draft.get("settings", {}).items(), 1):
        display = (setting.get("display", setting.get("value", ""))
                   if key != "typography" else
                   (_typography_display_for_draft(draft, setting)
                    or setting.get("display", setting.get("value", ""))))
        items.append({
            "index": i,
            "key": key,
            "label": setting.get("label", key),
            "value": copy.deepcopy(setting.get("value")),
            "display": display,
            "confidence": setting.get("confidence"),
            "status": setting.get("status"),
        })
    return items


def _fill_scope_display(draft, ids):
    parts = draft.get("contract", {}).get("parts", [])
    fillable = [p for p in parts if p.get("fillable", True)]
    if set(ids) == {p["id"] for p in fillable}:
        return "全部可填区域（个人信息格默认留空）"
    by_id = {p["id"]: p for p in parts}
    nums = [by_id[pid].get("display_no") for pid in ids if pid in by_id]
    if nums and len(nums) == len(ids):
        return "只填第 " + "、".join(str(x) for x in nums) + " 部分"
    return "只填 " + "、".join(by_id[pid].get("label", pid) for pid in ids if pid in by_id)


def _invalidate_first_report(draft, reason):
    """Keep old evidence, but invalidate its confirmation after a change."""
    report = draft.get("first_report")
    if report and report.get("status") in ("pending_confirmation", "confirmed"):
        report.update(status="stale", stale_at=_now(), stale_reason=reason)
        draft["accepted_at"] = None
        draft["status"] = "draft"


def _invalidate_previews(draft, reason):
    _invalidate_first_report(draft, reason)
    sample = draft.get("sample")
    if sample and sample.get("status") in ("pending", "approved"):
        sample["status"] = "stale"
        sample["approved_at"] = None
        sample["stale_at"] = _now()
        sample["stale_reason"] = reason


def _normalize_asset_value(value):
    if isinstance(value, bool):
        return "auto" if value else "off"
    text = str(value).strip().lower()
    if (text in ("off", "none", "false", "no", "0", "不生成", "关闭", "不需要", "无")
            or "不生成" in text or "不需要" in text or "不用" in text or "不要" in text
            or "关闭" in text or "取消" in text):
        return "off"
    if (text in ("auto", "on", "true", "yes", "1", "自动", "自动生成", "开启", "需要", "生成")
            or "自动" in text or "需要" in text or "开启" in text or "生成" in text):
        return "auto"
    raise ValueError("无法识别的选项：%r（请用 auto/off 或 自动生成/不生成）" % value)


_SCREENSHOT_MODE_ALIASES = {
    "ide_plus_gui": "ide_plus_gui", "ide-plus-gui": "ide_plus_gui",
    "gui_evidence": "ide_plus_gui", "ide_gui": "ide_plus_gui",
    "代码+GUI": "ide_plus_gui", "代码与GUI": "ide_plus_gui",
    "IDE+GUI": "ide_plus_gui", "IDE代码+GUI窗口": "ide_plus_gui",
    "gui复合截图": "ide_plus_gui", "GUI实拍": "ide_plus_gui",
    "overlay": "overlay", "overlap": "overlay", "overlay_result": "overlay",
    "叠窗": "overlay", "叠窗截图": "overlay", "浮窗": "overlay",
    "浮窗截图": "overlay", "结果浮窗": "overlay", "覆盖": "overlay",
    "结果覆盖": "overlay", "运行结果在程序界面上面": "overlay",
    "程序界面上面": "overlay", "结果在上面": "overlay",
    "single_window": "single_window", "single": "single_window",
    "同软件": "single_window", "同软件运行": "single_window",
    "同软件运行截图": "single_window", "软件内运行": "single_window",
    "IDE内运行": "single_window", "ide内运行": "single_window",
    "in_app": "single_window", "in_app_run": "single_window",
    "inapp": "single_window",
    "单窗": "single_window", "单窗口": "single_window", "单窗截图": "single_window",
    "同一个窗口": "single_window", "同窗": "single_window",
    "side_by_side": "side_by_side", "side-by-side": "side_by_side",
    "并排": "side_by_side", "并排截图": "side_by_side", "两窗口": "side_by_side",
    "双窗": "side_by_side", "拼接": "side_by_side",
    "full_screen": "full_screen", "full": "full_screen",
    "全屏": "full_screen", "整屏": "full_screen", "整屏截图": "full_screen",
    "existing_file": "existing_file", "existing": "existing_file",
    "已有": "existing_file", "已有截图": "existing_file",
    "已有截图直接插入": "existing_file", "直接插入": "existing_file",
    "unset": "unset", "auto": "unset", "待选择": "unset",
}
_SCREENSHOT_MODE_DISPLAY = {
    "ide_plus_gui": "GUI 单帧重叠（程序窗口直接叠在 IDE 上，同一张图看到代码/Run 面板与真实 GUI；自动置顶与重叠校验，不做横向拼接）",
    "overlay": "叠窗截图（运行结果窗口覆盖在程序界面上面，不拼接）",
    "single_window": "同软件运行截图（在编程软件内运行，代码 + 软件自己的 Run 输出同窗）",
    "side_by_side": "并排截图（编辑器 + 控制台两窗口拼接）",
    "full_screen": "整屏截图",
    "existing_file": "已有截图直接插入",
    "unset": "待选择（同软件运行截图 / GUI 实拍合成 / 叠窗截图 / 并排截图 / 整屏截图 / 已有截图直接插入）",
}


def _normalize_screenshot_mode(value):
    key = str(value).strip()
    if key in _SCREENSHOT_MODE_ALIASES:
        return _SCREENSHOT_MODE_ALIASES[key]
    if key.lower() in _SCREENSHOT_MODE_ALIASES:
        return _SCREENSHOT_MODE_ALIASES[key.lower()]
    raise ValueError("未知截图方式：%r（overlay/single_window/ide_plus_gui/side_by_side/full_screen/existing_file）" % value)


def _preferred_screenshot_mode(draft):
    """Recommend GUI composite when template/code mentions Tkinter/turtle/GUI."""
    text = " ".join(str(r.get("text", ""))
                    for r in draft.get("contract", {}).get("regions", []))
    text += " " + " ".join(str(p.get("label", ""))
                           for p in draft.get("contract", {}).get("parts", []))
    low = text.lower()
    if any(k in low for k in ("tkinter", "turtle", "gui", "图形界面", "窗口",
                              "画布", "canvas", "计算器窗口")):
        return "ide_plus_gui"
    return "single_window"


def describe_template_format(draft):
    """Describe the template's detected typography in a readable, stable shape."""
    hints = (draft.get("contract") or {}).get("typography_hints") or {}
    path = (draft.get("template") or {}).get("path")
    resolved = resolve_typography_hints(hints, path)
    values = (resolved.get("font_text"), resolved.get("size_text"),
              resolved.get("line_spacing_text"))
    display = None
    if not all(not v or v == "未读取到" for v in values):
        display = "沿用模板：字体：%s；字号：%s；行距：%s" % values
    return {
        "font_text": values[0], "size_text": values[1],
        "line_spacing_text": values[2], "display": display,
        "source": "template_typography_hints",
        "hints": hints,
    }


def _typography_inherit_display(draft):
    """Human-readable template typography (宋体、小四、固定值 20 磅…)."""
    return describe_template_format(draft).get("display")


def _typography_display_for_draft(draft, setting):
    value = (setting or {}).get("value")
    if isinstance(value, dict):
        return (setting or {}).get("display") or "自定义字体行距"
    human = _typography_inherit_display(draft)
    return human or (setting or {}).get("display")


def set_setting(draft, key, value, display=None, note=None):
    """Apply a user-requested change and rebuild the summary.

    fill_scope accepts "all"/"全部" or any request understood by fill_planner
    ("只填第 4、6 部分" etc.) or a list of part ids. screenshot/flowchart accept
    auto|off with common synonyms. Other keys record the supplied value.
    """
    settings = draft.setdefault("settings", {})
    if key not in settings:
        raise KeyError("未知设置：%s（可用的有：%s）" % (key, "、".join(settings)))
    old = settings[key]
    old_value = copy.deepcopy(old.get("value"))
    old_display = old.get("display")
    if key == "fill_scope":
        parts = draft.get("contract", {}).get("parts", [])
        fillable = [p["id"] for p in parts if p.get("fillable", True)]
        if isinstance(value, str) and value.strip().lower() in (
                "all", "全部", "全部填充", "全填", "默认"):
            ids = fillable
        elif isinstance(value, (list, tuple)):
            ids = list(value)
            missing = [pid for pid in ids if pid not in {p["id"] for p in parts}]
            if missing or not ids:
                raise ValueError("fill_scope 的 part id 无效或为空：%r" % list(ids))
            if any(not p.get("fillable", True) and p["id"] in ids for p in parts):
                raise ValueError("fill_scope 不能包含不可填部分")
        else:
            ids, _not_filled = resolve_fill_scope_request(str(value), parts)
        new_value = "all" if set(ids) == set(fillable) else ids
        new_display = display or _fill_scope_display(draft, fillable if new_value == "all" else ids)
    elif key in ("screenshot", "flowchart"):
        new_value = _normalize_asset_value(value)
        new_display = display or ("自动生成" if new_value == "auto" else "不生成")
    elif key == "numbering":
        new_value = normalize_numbering_mode(value)
        new_display = display or numbering_display(new_value)
    elif key == "screenshot_mode":
        new_value = _normalize_screenshot_mode(value)
        new_display = display or _SCREENSHOT_MODE_DISPLAY[new_value]
    elif key == "typography":
        if isinstance(value, str) and (
                value.strip() in ("inherit_template", "沿用模板", "沿用")
                or "沿用" in value or "按模板" in value or "模板默认" in value):
            new_value = "inherit_template"
            new_display = (display or _typography_inherit_display(draft)
                           or old.get("display") or "沿用模板字体行距")
        elif isinstance(value, dict):
            from .renderer import _normalize_typography
            _normalize_typography(value)
            new_value = value
            new_display = display or "自定义字体行距"
        else:
            raise ValueError("typography 需要 inherit_template 或 dict（body/heading 规格）")
    else:
        new_value = value
        new_display = display if display is not None else str(value)
    new_entry = dict(old)
    new_entry.update({
        "value": new_value,
        "display": new_display,
        "source": "user",
        "confidence": "high",
        "status": "user_confirmed",
        "updated_at": _now(),
    })
    changed = (new_value != old_value) or (new_display != old_display)
    settings[key] = new_entry
    if changed:
        draft.setdefault("setting_changes", []).append({
            "at": _now(), "key": key,
            "old_value": old_value, "new_value": new_value,
            "old_display": old_display, "new_display": new_display,
            "note": note,
        })
        _invalidate_previews(draft, "setting:%s" % key)
    draft["summary_lines"] = build_summary_lines(draft)
    return new_entry


def set_setting_by_index(draft, index, value, display=None, note=None):
    items = get_setting_items(draft)
    try:
        item = next(x for x in items if x["index"] == int(index))
    except (ValueError, StopIteration):
        raise ValueError("设置编号不存在：%r（1～%d）" % (index, len(items)))
    return set_setting(draft, item["key"], value, display=display, note=note)


def get_part_items(draft):
    """List current confirmed parts (id, display_no, label, aliases, fillable...)."""
    return [
        dict(copy.deepcopy(p), index=i)
        for i, p in enumerate(draft.get("contract", {}).get("parts", []), 1)
    ]


def _coerce_bool(value):
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "y", "可填", "是"):
        return True
    if text in ("false", "0", "no", "n", "不可填", "否"):
        return False
    raise ValueError("无法识别的布尔值：%r" % value)


def _normalise_aliases(value):
    if value is None:
        return []
    if isinstance(value, str):
        raw = re.split(r"[,，;；]", value)
    else:
        raw = list(value)
    out = []
    for item in raw:
        text = str(item).strip()
        if text and text not in out:
            out.append(text)
    return out


def _find_part(draft, part_id):
    for p in draft.get("contract", {}).get("parts", []):
        if p.get("id") == part_id:
            return p
    raise KeyError("part_id 不存在：%s" % part_id)


def _validate_display_no(draft, display_no, exclude_id=None):
    try:
        number = int(display_no)
    except (TypeError, ValueError):
        raise ValueError("display_no 必须是正整数：%r" % display_no)
    if number <= 0:
        raise ValueError("display_no 必须是正整数：%r" % display_no)
    for p in draft.get("contract", {}).get("parts", []):
        if p.get("id") == exclude_id:
            continue
        try:
            existing = int(p.get("display_no"))
        except (TypeError, ValueError):
            continue
        if existing == number:
            raise ValueError("display_no 已被其他部分使用：%s" % number)
    return number


def _reconcile_fill_scope_with_parts(draft):
    """Drop removed/non-fillable ids from a selected fill scope; fallback all."""
    setting = draft.get("settings", {}).get("fill_scope")
    if not setting or not isinstance(setting.get("value"), list):
        return
    parts = draft.get("contract", {}).get("parts", [])
    allowed = {p["id"] for p in parts if p.get("fillable", True)}
    ids = [pid for pid in setting["value"] if pid in allowed]
    if not ids:
        new_value = "all"
        new_display = _fill_scope_display(draft, sorted(allowed))
    else:
        new_value = ids
        new_display = _fill_scope_display(draft, ids)
    setting["value"] = new_value
    setting["display"] = new_display
    setting["updated_at"] = _now()


def _normalize_figure_policy(policy):
    if not isinstance(policy, dict):
        raise ValueError("figure_policy 必须是对象")
    items = policy_items(policy)
    if not items:
        raise ValueError("figure_policy 至少需要一个 item/slot（如 1.,2.,3.,4.）")
    seen = set()
    for item in items:
        key = normalize_slot(item["slot"])
        if not key or key in seen:
            raise ValueError("figure_policy.slot 不能为空或重复：%r" % item["slot"])
        seen.add(key)
    out = copy.deepcopy(policy)
    out["items"] = [{"slot": x["slot"], "caption": x["caption"]}
                    for x in items]
    out.setdefault("required", True)
    out.setdefault("allow_prose", False)
    if isinstance(out.get("required"), str):
        out["required"] = _coerce_bool(out["required"])
    if isinstance(out.get("allow_prose"), str):
        out["allow_prose"] = _coerce_bool(out["allow_prose"])
    out.setdefault("layout", "ide_plus_gui")
    if out["layout"] not in ("ide_plus_gui", "single_window", "overlay",
                             "side_by_side", "existing_file"):
        raise ValueError("figure_policy.layout 不支持：%r" % out["layout"])
    if not isinstance(out.get("source_part_ids", []), list):
        raise ValueError("figure_policy.source_part_ids 必须是数组")
    return out


def _validate_sample_figures(draft, content):
    """Reject prose-shaped sample content for figure-only parts."""
    if not isinstance(content, dict):
        return
    by_id = {p["id"]: p for p in draft.get("contract", {}).get("parts", [])}
    for pid, value in (content or {}).items():
        part = by_id.get(pid)
        if part and has_policy(part):
            audit = audit_figure_content(part, value)
            if not audit["ok"]:
                raise ValueError("样品形态不符合 figure_policy（%s）：%s" %
                                 (pid, "；".join(audit["errors"])))


def set_part(draft, part_id, **changes):
    """Edit a confirmed part. Accepts label/display_no/aliases/fillable/role/write_mode."""
    allowed_fields = {"label", "display_no", "aliases", "fillable", "role",
                      "write_mode", "content_kind", "figure_policy"}
    unknown = set(changes) - allowed_fields
    if unknown:
        raise ValueError("不能修改的 part 字段：%s" % "、".join(sorted(unknown)))
    parts = draft.get("contract", {}).get("parts", [])
    target = _find_part(draft, part_id)
    old = copy.deepcopy(target)
    if "label" in changes:
        if not str(changes["label"]).strip():
            raise ValueError("label 不能为空")
        target["label"] = str(changes["label"]).strip()
    if "display_no" in changes:
        target["display_no"] = _validate_display_no(draft, changes["display_no"], exclude_id=part_id)
    if "aliases" in changes:
        target["aliases"] = _normalise_aliases(changes["aliases"])
    if "fillable" in changes:
        target["fillable"] = _coerce_bool(changes["fillable"])
    if "role" in changes:
        target["role"] = changes["role"]
    if "write_mode" in changes:
        if changes["write_mode"] not in WRITE_MODES:
            raise ValueError("write_mode 只能是 %s" % " / ".join(WRITE_MODES))
        target["write_mode"] = changes["write_mode"]
    if "content_kind" in changes:
        kind = changes["content_kind"]
        if kind not in ("prose", "figure_slots"):
            raise ValueError("content_kind 只能是 prose / figure_slots")
        target["content_kind"] = kind
        if kind == "prose":
            target.pop("figure_policy", None)
    if "figure_policy" in changes:
        if changes["figure_policy"] is None:
            target.pop("figure_policy", None)
            target["content_kind"] = "prose"
        else:
            policy = _normalize_figure_policy(changes["figure_policy"])
            target["figure_policy"] = policy
            target["content_kind"] = "figure_slots"
    if target == old:
        return target
    draft.setdefault("part_changes", []).append({
        "at": _now(), "part_id": part_id, "old": old, "new": copy.deepcopy(target),
    })
    _reconcile_fill_scope_with_parts(draft)
    _invalidate_previews(draft, "part:%s" % part_id)
    draft["summary_lines"] = build_summary_lines(draft)
    return target


def add_part(draft, region_id, label=None, display_no=None, fillable=True,
             role=None, aliases=None, write_mode=None):
    """Add a part from an inspected region that is not already a part."""
    contract = draft.setdefault("contract", {})
    regions = {r["id"]: r for r in contract.get("regions", [])}
    if region_id not in regions:
        raise KeyError("region_id 不存在：%s" % region_id)
    region = regions[region_id]
    parts = contract.setdefault("parts", [])
    for p in parts:
        if p.get("locator") == region.get("locator"):
            raise ValueError("该区域已经是现有 part：%s" % p.get("id"))
    used_ids = {p.get("id") for p in parts}
    n = 1
    while "part_%03d" % n in used_ids:
        n += 1
    pid = "part_%03d" % n
    if display_no is None:
        numbers = []
        for p in parts:
            try:
                numbers.append(int(p.get("display_no")))
            except (TypeError, ValueError):
                pass
        display_no = max(numbers, default=0) + 1
    display_no = _validate_display_no(draft, display_no)
    if label is None or not str(label).strip():
        first = next((line.strip() for line in region.get("text", "").splitlines()
                      if line.strip()), "")
        label = first[:40] if first else "未命名部分 %s" % region_id
    hints = region.get("structure_hints") or analyze_region_structure(region)
    if write_mode is None:
        write_mode = hints.get("suggested_write_mode") or "replace"
    if write_mode not in WRITE_MODES:
        raise ValueError("write_mode 只能是 %s" % " / ".join(WRITE_MODES))
    part = {
        "id": pid,
        "display_no": display_no,
        "label": str(label).strip(),
        "aliases": _normalise_aliases(aliases),
        "role": role,
        "locator": copy.deepcopy(region["locator"]),
        "source_region_id": region_id,
        "prompt_aspects": extract_prompt_aspects(region.get("text", "")),
        "fillable": _coerce_bool(fillable),
        "write_mode": write_mode,
        "structure_hints": hints,
        "content_kind": "prose",
    }
    parts.append(part)
    draft.setdefault("part_changes", []).append({
        "at": _now(), "part_id": pid, "old": None, "new": copy.deepcopy(part),
    })
    _reconcile_fill_scope_with_parts(draft)
    _invalidate_previews(draft, "part_added:%s" % pid)
    draft["summary_lines"] = build_summary_lines(draft)
    return part


def remove_part(draft, part_id):
    """Remove a part. A selected fill scope is adjusted to remaining fillable ids."""
    parts = draft.get("contract", {}).get("parts", [])
    target = _find_part(draft, part_id)
    parts.remove(target)
    draft.setdefault("part_changes", []).append({
        "at": _now(), "part_id": part_id, "old": copy.deepcopy(target), "new": None,
    })
    _reconcile_fill_scope_with_parts(draft)
    _invalidate_previews(draft, "part_removed:%s" % part_id)
    draft["summary_lines"] = build_summary_lines(draft)
    return target


def add_confirmation(draft, question, recommendation, target=None, impact=None,
                     source="llm_inferred", confidence="low", setting_value=None):
    """Add a pending low-confidence item and return its qN id.

    This mutates the draft (it is a state helper). The Skill must show the
    recommendation to the user and call answer_confirmation / accept with
    use_recommendations before accept/finalize.
    """
    if not str(question).strip() or not str(recommendation).strip():
        raise ValueError("待确认问题与推荐答案都不能为空")
    items = draft.setdefault("needs_confirmation", [])
    used = {q.get("id") for q in items}
    n = 1
    while "q%d" % n in used:
        n += 1
    qid = "q%d" % n
    items.append({
        "id": qid,
        "question": question,
        "recommendation": recommendation,
        "target": target,
        "setting_value": setting_value,
        "impact": impact,
        "source": source,
        "confidence": confidence,
        "status": "pending",
        "answer": None,
        "created_at": _now(),
        "answered_at": None,
        "resolution": None,
    })
    draft["summary_lines"] = build_summary_lines(draft)
    return qid


def ensure_screenshot_mode_question(draft):
    """Add a screenshot_mode question whenever screenshots are enabled but mode is unset.

    Returns existing/new question id, or None if not needed.
    """
    settings = draft.get("settings", {})
    if settings.get("screenshot", {}).get("value") != "auto":
        return None
    if settings.get("screenshot_mode", {}).get("value") not in (None, "", "unset", "auto"):
        return None
    for q in draft.get("needs_confirmation", []):
        if q.get("target") == "screenshot_mode" and q.get("status", "pending") == "pending":
            return q.get("id")
    return add_confirmation(
        draft,
        "模板或样例提到了运行截图。请选择截图方式：同软件运行截图（控制台程序：在编程软件内运行，代码 + Run 输出同窗）/ GUI 实拍合成（Tkinter 等 GUI：PyCharm 代码窗口 + 真实 GUI 窗口同画面，带标注）/ 叠窗截图（仅程序界面+外部控制台）/ 并排截图 / 整屏截图 / 已有截图直接插入。"
        "GUI 程序不能使用 single_window 或 overlay 冒充。",
        ("GUI 实拍合成（PyCharm 代码+Run 面板与真实 GUI 窗口同画面，带“实拍/合成”标注）"
         if _preferred_screenshot_mode(draft) == "ide_plus_gui"
         else "同软件运行截图（在编程软件内运行代码，截同一窗口的代码 + 软件自己的 Run 输出）"),
        target="screenshot_mode",
        impact="运行截图方式",
        setting_value=_preferred_screenshot_mode(draft),
    )


def ensure_typography_question(draft):
    """Ask the user to confirm the font / size / line-spacing choice.

    Typography defaults come from template hints; they are high-confidence
    guesses, not user decisions. The Skill must show this question before
    accepting the draft.
    """
    settings = draft.get("settings", {})
    if "typography" not in settings:
        return None
    for q in draft.get("needs_confirmation", []):
        if q.get("target") == "typography":
            return q.get("id") if q.get("status", "pending") == "pending" else None
    display = (_typography_display_for_draft(draft, settings.get("typography", {}))
               or "沿用模板字体、字号和行间距")
    if display.startswith("沿用模板："):
        display = display[len("沿用模板："):]
    return add_confirmation(
        draft,
        "请确认字体、字号和行间距：%s。是否沿用模板？如需调整，请告诉我想用的字体、字号和行间距。" % display,
        "沿用模板字体、字号和行间距",
        target="typography",
        impact="生成内容的字体、字号与行间距",
        setting_value="inherit_template",
    )


def ensure_fill_scope_question(draft):
    """Ask explicitly which parts to fill and which to leave untouched."""
    settings = draft.get("settings", {})
    if "fill_scope" not in settings:
        return None
    for q in draft.get("needs_confirmation", []):
        if q.get("target") == "fill_scope":
            return q.get("id") if q.get("status", "pending") == "pending" else None
    parts = (draft.get("contract") or {}).get("parts", [])
    fillable = [p for p in parts if p.get("fillable", True)]
    if not fillable:
        return None
    listing = "；".join("%s %s" % (p.get("display_no", "?"), p.get("label", p.get("id")))
                       for p in fillable)
    return add_confirmation(
        draft,
        "本次需要填充哪些部分？请告诉我“全部填充”，或只填哪些编号/部分名"
        "（未选中的部分保持模板原样，不填）。可填部分：%s。" % listing,
        "全部填充",
        target="fill_scope",
        impact="报告生成时只修改用户选中的部分；未选中的部分保持原样",
        setting_value="all",
    )


_SCREENSHOT_DECISION_SYNONYMS = {
    "reuse": "reuse", "沿用": "reuse", "使用": "reuse", "use": "reuse",
    "adapt": "adapt", "修改": "adapt", "基于它修改": "adapt",
    "基于旧记忆修改": "adapt", "基于": "adapt",
    "new": "new", "重新适配": "new", "重新": "new", "新适配": "new",
    "从零适配": "new",
}


def _normalize_screenshot_decision(value):
    text = str(value or "").strip()
    key = text.lower()
    if text in _SCREENSHOT_DECISION_SYNONYMS:
        return _SCREENSHOT_DECISION_SYNONYMS[text]
    return _SCREENSHOT_DECISION_SYNONYMS.get(key)


def _selected_fill_part_ids_for_screenshots(draft):
    """Return the part ids the user selected to fill (fill_scope)."""
    parts = (draft.get("contract") or {}).get("parts", [])
    fillable = [p["id"] for p in parts if p.get("fillable", True)]
    scope = (draft.get("settings") or {}).get("fill_scope", {}).get("value", "all")
    if scope == "all":
        return fillable
    if isinstance(scope, list):
        valid = {p["id"] for p in parts}
        return [pid for pid in scope if pid in valid and pid in fillable]
    return []


def _find_screenshot_requirement(draft, requirement_id):
    for req in draft.get("screenshot_requirements", []):
        if req.get("requirement_id") == requirement_id:
            return req
    return None


def add_screenshot_requirement(draft, part_id, slot, software_id, scene,
                               layout="single_window", software_label=None,
                               description="", reference_samples=None,
                               params=None):
    """Record one screenshot requirement for a user-selected part/slot."""
    if any(q.get("target") == "fill_scope" and q.get("status", "pending") == "pending"
           for q in draft.get("needs_confirmation", [])):
        raise ValueError("请先确认填充范围（fill_scope），再登记截图需求")
    parts = (draft.get("contract") or {}).get("parts", [])
    part = next((p for p in parts if p.get("id") == part_id), None)
    if part is None:
        raise ValueError("截图需求属于不存在的部分：%r" % (part_id,))
    selected = _selected_fill_part_ids_for_screenshots(draft)
    if part_id not in selected:
        raise ValueError("只能为已选填充的部分登记截图需求：%s（当前已选：%s）"
                         % (part_id, "、".join(selected) or "无"))
    software_id = str(software_id or "").strip()
    scene = str(scene or "").strip()
    layout = str(layout or "single_window").strip()
    if not software_id or not scene:
        raise ValueError("截图需求必须包含 software_id 与 scene")
    if not layout:
        raise ValueError("截图需求的 layout 不能为空")
    samples = reference_samples
    if isinstance(samples, str):
        samples = [samples]
    samples = [str(x) for x in (samples or []) if str(x).strip()]
    if params is not None and not isinstance(params, dict):
        raise ValueError("截图需求 params 必须是对象")
    used = {r.get("requirement_id") for r in draft.get("screenshot_requirements", [])}
    n = 1
    while "sr_%03d" % n in used:
        n += 1
    requirement = {
        "requirement_id": "sr_%03d" % n,
        "part_id": part_id,
        "part_label": part.get("label"),
        "slot": str(slot or "").strip(),
        "software_id": software_id,
        "software_label": str(software_label or software_id).strip(),
        "scene": scene,
        "layout": layout,
        "description": str(description or "").strip(),
        "reference_samples": samples,
        "params": copy.deepcopy(params or {}),
        "status": "draft",
        "memory_decision": None,
        "decision_source": None,
        "adapter_id": None,
        "adapter_version": None,
        "base_adapter_id": None,
        "selected_memory": None,
        "candidates": [],
        "candidate_adapter_ids": [],
        "question_id": None,
        "created_at": _now(),
        "decided_at": None,
        "decision_note": None,
    }
    draft.setdefault("screenshot_requirements", []).append(requirement)
    _invalidate_first_report(draft, "screenshot_requirement_added")
    return requirement


def list_screenshot_requirements(draft):
    return copy.deepcopy(draft.get("screenshot_requirements", []))


def _screenshot_memory_question_text(requirement, cards):
    lines = []
    for i, card in enumerate(cards, 1):
        lines.append("[%d] %s｜%s｜适配器：%s｜来源：%s｜版本：%s｜状态：%s｜验证：%s"
                     % (i, card.get("software_label") or card.get("software_id"),
                        card.get("scene_label") or card.get("scene"),
                        card.get("adapter_id"),
                        card.get("source_label"), card.get("version") or "未标注",
                        card.get("status_label"), card.get("verified_at") or "未记录"))
        if card.get("reference_samples"):
            lines.append("    样张：%s" % "；".join(card["reference_samples"]))
        if card.get("known_limitations"):
            lines.append("    已知限制：%s" % "；".join(str(x) for x in card["known_limitations"]))
        if card.get("needs_revalidation"):
            reasons = (card.get("compatibility") or {}).get("reasons") or []
            lines.append("    ⚠ 需复验/重新适配：%s"
                         % "；".join(r.get("message", "") for r in reasons if r.get("message")))
    what = "；".join(x for x in (requirement.get("slot"), requirement.get("description")) if x)
    return ("截图需求「%s」（%s）匹配到以下截图记忆：\n%s\n请选择：沿用哪一份、基于它修改，或重新适配。"
            % (requirement.get("requirement_id"), what or requirement.get("software_id"),
               "\n".join(lines)))


def resolve_screenshot_requirements(draft, roots=None):
    """Match memories for every undecided screenshot requirement and ask the user.

    A requirement with no memory match enters first adaptation directly
    (``memory_decision='new'``) with no empty "reuse?" question.
    """
    requirements = draft.setdefault("screenshot_requirements", [])
    for req in requirements:
        if req.get("memory_decision") in ("reuse", "adapt", "new"):
            continue
        candidates = match_memory(req.get("software_id"), req.get("scene"), roots=roots)
        cards = []
        for entry in candidates:
            context = req.get("params") or {}
            compat = memory_compatibility(entry, context)
            if compat.get("needs_revalidation") and entry.get("source") == "local":
                updated = mark_memory_stale(
                    entry.get("adapter_id"), version=entry.get("version"),
                    reasons=compat.get("reasons"), memory_roots=roots)
                if updated is not None:
                    entry = updated
            card = memory_card(entry)
            card["compatibility"] = compat
            card["needs_revalidation"] = bool(compat.get("needs_revalidation"))
            cards.append(card)
        cards.sort(key=lambda c: 1 if c.get("needs_revalidation") else 0)
        usable = [c for c in cards
                  if not c.get("needs_revalidation")
                  and c.get("status") in ("verified", "candidate")]
        recommended = usable[0] if usable else None
        if recommended:
            recommendation = "沿用 %s（%s）" % (
                recommended.get("adapter_id"), recommended.get("version") or "未标注")
        else:
            recommendation = "重新适配（旧记忆已失效，需复验后再沿用）"
        req["candidates"] = cards
        req["candidate_adapter_ids"] = [c["adapter_id"] for c in cards]
        if not cards:
            req["memory_decision"] = "new"
            req["status"] = "needs_adaptation"
            req["decision_source"] = "no_memory"
            req["decided_at"] = _now()
            req["question_id"] = None
            continue
        existing = next((q for q in draft.get("needs_confirmation", [])
                         if q.get("target") == "screenshot_memory"
                         and q.get("requirement_id") == req["requirement_id"]
                         and q.get("status", "pending") == "pending"), None)
        if existing is None:
            # Do not duplicate a question that was already answered for this
            # requirement; a contradiction here is resolved by the caller's
            # explicit decide_screenshot_memory call.
            qid = add_confirmation(
                draft,
                _screenshot_memory_question_text(req, cards),
                recommendation,
                target="screenshot_memory",
                impact="该题号/图位的截图由哪份已验证记忆或首次适配完成",
                source="screenshot_memory",
                confidence="medium",
            )
            existing = next(q for q in draft.get("needs_confirmation", [])
                            if q.get("id") == qid)
            existing.update({
                "requirement_id": req["requirement_id"],
                "candidate_adapter_ids": list(req["candidate_adapter_ids"]),
                "recommended_adapter_id": (recommended or {}).get("adapter_id"),
                "candidates": copy.deepcopy(cards),
            })
        else:
            existing.update({
                "candidate_adapter_ids": list(req["candidate_adapter_ids"]),
                "recommended_adapter_id": (recommended or {}).get("adapter_id"),
                "candidates": copy.deepcopy(cards),
            })
            existing["question"] = _screenshot_memory_question_text(req, cards)
            existing["recommendation"] = recommendation
        req["question_id"] = existing.get("id")
        req["recommended_adapter_id"] = (recommended or {}).get("adapter_id")
        req["needs_revalidation"] = bool(cards) and recommended is None
        req["status"] = "pending_decision"
    draft["summary_lines"] = build_summary_lines(draft)
    return {
        "requirements": copy.deepcopy(requirements),
        "pending_questions": [
            q for q in draft.get("needs_confirmation", [])
            if q.get("target") == "screenshot_memory"
            and q.get("status", "pending") == "pending"],
    }


def decide_screenshot_memory(draft, requirement_id, decision, adapter_id=None,
                             note=None):
    """Record the user's screenshot-memory decision for one requirement."""
    req = _find_screenshot_requirement(draft, requirement_id)
    if req is None:
        raise KeyError("截图需求不存在：%s" % requirement_id)
    decision = _normalize_screenshot_decision(decision)
    if decision not in ("reuse", "adapt", "new"):
        raise ValueError("未知的截图记忆选择：%r（可用：reuse/adapt/new）" % decision)
    ids = list(req.get("candidate_adapter_ids") or [])
    adapter_id = str(adapter_id).strip() if adapter_id else None
    cards = req.get("candidates") or []
    chosen = next((c for c in cards if c.get("adapter_id") == adapter_id), None)
    if decision == "reuse":
        if adapter_id is None:
            if len(ids) == 1:
                adapter_id = ids[0]
                chosen = cards[0] if cards else None
            else:
                raise ValueError("有 %d 个候选记忆，请用 --adapter-id 指定要沿用的适配器" % len(ids))
        if adapter_id not in ids:
            raise ValueError("要沿用的适配器不在本次候选记忆中：%s" % adapter_id)
        if chosen and (chosen.get("status") == "stale"
                       or chosen.get("needs_revalidation")
                       or (chosen.get("compatibility") or {}).get("needs_revalidation")):
            reasons = ((chosen.get("compatibility") or {}).get("reasons") or [])
            raise ValueError(
                "该截图记忆已失效，需先复验（screenshot-memory-revalidate）或重新适配，"
                "不能直接沿用：%s"
                % "；".join(r.get("message", "") for r in reasons if r.get("message")))
        req["adapter_id"] = adapter_id
        req["adapter_version"] = (chosen or {}).get("version")
        req["selected_memory"] = copy.deepcopy(chosen)
        req["base_adapter_id"] = None
        req["status"] = "adapter_selected"
    elif decision == "adapt":
        if adapter_id and adapter_id not in ids:
            raise ValueError("作为修改基础的适配器不在本次候选记忆中：%s" % adapter_id)
        base = adapter_id
        if base is None and ids:
            base = req.get("recommended_adapter_id") or (ids[0] if len(ids) == 1 else None)
        if base is not None:
            chosen = next((c for c in cards if c.get("adapter_id") == base), None)
            req["base_adapter_id"] = base
            req["selected_memory"] = copy.deepcopy(chosen)
        else:
            req["base_adapter_id"] = None
            req["selected_memory"] = None
        req["adapter_id"] = None
        req["adapter_version"] = None
        req["status"] = "needs_adaptation"
    else:  # new
        req["adapter_id"] = None
        req["adapter_version"] = None
        req["base_adapter_id"] = None
        req["selected_memory"] = None
        req["status"] = "needs_adaptation"
    _invalidate_first_report(draft, "screenshot_memory_decision:%s" % requirement_id)
    req["memory_decision"] = decision
    req["decision_source"] = "user"
    req["decided_at"] = _now()
    req["decision_note"] = (str(note).strip() if note else None)
    answer_text = {
        "reuse": "沿用 %s" % req.get("adapter_id"),
        "adapt": "基于 %s 修改" % (req.get("base_adapter_id") or "旧记忆"),
        "new": "重新适配",
    }[decision]
    for q in draft.get("needs_confirmation", []):
        if (q.get("target") == "screenshot_memory"
                and q.get("requirement_id") == requirement_id):
            q["status"] = "confirmed"
            if not q.get("answered_at"):
                q["answered_at"] = _now()
            if q.get("answer") is None:
                q["answer"] = answer_text
            q["resolution"] = "screenshot_memory_decision"
            q["setting_applied"] = True
            q["decision"] = decision
            q["adapter_id"] = req.get("adapter_id") or req.get("base_adapter_id")
    draft["summary_lines"] = build_summary_lines(draft)
    return copy.deepcopy(req)


def _apply_screenshot_memory_answer(draft, q, answer):
    """Apply a generic answer_confirmation reply to a screenshot-memory question."""
    req_id = q.get("requirement_id")
    req = _find_screenshot_requirement(draft, req_id)
    if req is None:
        return False
    text = "" if answer is None else str(answer).strip()
    ids = list(q.get("candidate_adapter_ids") or [])
    recommended = q.get("recommended_adapter_id")
    matched = next((cid for cid in ids if cid and cid in text), None)
    if (answer is None or not text or text == q.get("recommendation")) and not recommended:
        decide_screenshot_memory(draft, req_id, "new", note=text or None)
        q["setting_applied"] = True
        return True
    if (answer is None or not text or text == q.get("recommendation")
            or "沿用" in text or text.lower() in ("reuse", "use", "yes", "是", "可以")):
        adapter = matched or recommended
        if adapter is None:
            q["setting_applied"] = False
            q["setting_note"] = "没有可沿用的候选适配器；请改用 screenshot-memory-decide 选择修改或重新适配"
            return False
        decide_screenshot_memory(draft, req_id, "reuse", adapter_id=adapter,
                                 note=text or None)
        q["setting_applied"] = True
        return True
    if "重新" in text or "新适配" in text or text.lower() in ("new", "重新适配"):
        decide_screenshot_memory(draft, req_id, "new", note=text)
        q["setting_applied"] = True
        return True
    if "修改" in text or "基于" in text or text.lower() in ("adapt", "modify"):
        decide_screenshot_memory(draft, req_id, "adapt",
                                 adapter_id=matched or recommended, note=text)
        q["setting_applied"] = True
        return True
    if matched:
        decide_screenshot_memory(draft, req_id, "reuse", adapter_id=matched,
                                 note=text)
        q["setting_applied"] = True
        return True
    q["setting_applied"] = False
    q["setting_note"] = ("无法识别这条记忆选择；请使用 screenshot-memory-decide "
                         "--decision reuse|adapt|new [--adapter-id ...] 明确选择")
    return False


def bind_adapted_adapter(draft, requirement_id, adapter_id, adapter_version=None,
                         memory_roots=None, note=None):
    """Bind a newly authored candidate adapter to an adapt/new requirement."""
    req = _find_screenshot_requirement(draft, requirement_id)
    if req is None:
        raise KeyError("截图需求不存在：%s" % requirement_id)
    if req.get("memory_decision") not in ("adapt", "new"):
        raise ValueError("只有 adapt/new 的截图需求可以绑定新候选适配器；当前选择：%r"
                         % req.get("memory_decision"))
    entry = find_adapter(adapter_id, version=adapter_version, roots=memory_roots)
    if entry is None:
        raise ValueError("本地记忆中找不到候选适配器：%s@%s"
                         % (adapter_id, adapter_version or "任意版本"))
    if entry.get("status") != "candidate":
        raise ValueError("只能绑定 candidate 适配器；当前状态：%r" % entry.get("status"))
    for key, req_key in (("software_id", "software_id"), ("scene", "scene"),
                         ("layout", "layout")):
        if entry.get(key) and req.get(req_key) and entry.get(key) != req.get(req_key):
            raise ValueError("候选适配器的 %s 与截图需求不一致：%r != %r"
                             % (key, entry.get(key), req.get(req_key)))
    req["adapter_id"] = entry.get("adapter_id")
    req["adapter_version"] = entry.get("version")
    _invalidate_first_report(draft, "screenshot_memory_binding:%s" % requirement_id)
    req["status"] = "candidate_bound"
    req["bound_at"] = _now()
    req["selected_memory"] = memory_card(entry)
    if note:
        req["decision_note"] = str(note).strip()
    draft["summary_lines"] = build_summary_lines(draft)
    return copy.deepcopy(req)


def _unresolved_screenshot_requirements(draft):
    pending = []
    for req in draft.get("screenshot_requirements", []):
        if req.get("memory_decision") not in ("reuse", "adapt", "new"):
            pending.append(req)
        elif req.get("memory_decision") == "reuse" and not req.get("adapter_id"):
            pending.append(req)
    return pending


def _first_run_gate_required(draft):
    return bool(draft.get("first_run_required") or draft.get("first_report"))


def _first_run_gate_confirmed(draft):
    report = draft.get("first_report")
    return isinstance(report, dict) and report.get("status") == "confirmed"


def _screenshot_bindings_payload(draft):
    requirements = copy.deepcopy(draft.get("screenshot_requirements", []))
    bindings = []
    for req in requirements:
        bindings.append({
            "requirement_id": req.get("requirement_id"),
            "part_id": req.get("part_id"),
            "slot": req.get("slot"),
            "software_id": req.get("software_id"),
            "scene": req.get("scene"),
            "layout": req.get("layout"),
            "decision": req.get("memory_decision"),
            "adapter_id": req.get("adapter_id"),
            "adapter_version": req.get("adapter_version"),
            "base_adapter_id": req.get("base_adapter_id"),
            "decided_at": req.get("decided_at"),
        })
    return {
        "schema_version": 1,
        "requirements": requirements,
        "bindings": bindings,
        "all_decided": not _unresolved_screenshot_requirements(
            {"screenshot_requirements": requirements}),
    }


def accept_typography_recommendation(draft):
    """Answer the pending typography question with "沿用模板..."."""
    for q in draft.get("needs_confirmation", []):
        if q.get("target") == "typography" and q.get("status", "pending") == "pending":
            return answer_confirmation(draft, q["id"])
    return None


def _apply_confirmation_setting(draft, q, answer):
    target = q.get("target")
    if target == "screenshot_memory":
        return _apply_screenshot_memory_answer(draft, q, answer)
    if target not in draft.get("settings", {}):
        return False
    # setting_value lets the recommendation read naturally while storing the
    # exact value understood by set_setting (e.g. "不需要截图" -> "off").
    if answer is None:
        value = q.get("setting_value")
        if value is None:
            value = q.get("recommendation")
    elif q.get("setting_value") is not None and answer == q.get("recommendation"):
        value = q.get("setting_value")
    else:
        value = answer
    try:
        setting = set_setting(draft, target, value, note="confirmation:%s" % q.get("id"))
    except ValueError:
        if target == "typography":
            q["setting_applied"] = False
            q["setting_note"] = ("回答不是可自动识别的 typography 规格；请用 "
                                 "set-setting --key typography --value '<JSON>' 写入自定义字体后继续")
            return False
        raise
    q["setting_applied"] = True
    q["applied_value"] = copy.deepcopy(setting.get("value"))
    return True


def answer_confirmation(draft, qid, answer=None):
    """Record a user's answer; omit answer to accept the recommendation.

    This records the decision. If the answer differs from the current setting,
    the Skill must also update the corresponding draft setting before accept.
    """
    for q in draft.get("needs_confirmation", []):
        if q.get("id") == qid:
            q["answer"] = q.get("recommendation") if answer is None else answer
            q["status"] = "confirmed"
            q["resolution"] = ("accepted_recommendation" if answer is None
                               else "user_answer")
            q["answered_at"] = _now()
            _apply_confirmation_setting(draft, q, answer)
            draft["summary_lines"] = build_summary_lines(draft)
            return q
    raise KeyError("确认事项不存在：%s" % qid)


def accept_all_recommendations(draft):
    """Mark every pending question confirmed with its recommended answer."""
    for q in list(pending_confirmations(draft)):
        answer_confirmation(draft, q["id"], None)
    draft["summary_lines"] = build_summary_lines(draft)
    return draft


def submit_sample(draft, content, note=None):
    """Record the generated sample awaiting user review. Mutates ``draft``."""
    _validate_sample_figures(draft, content)
    if draft.get("status") == "accepted":
        raise ValueError("草稿已经 accepted；不能再提交新样品")
    previous = draft.get("sample")
    if previous:
        if previous.get("status") == "pending":
            raise ValueError("上一版样品尚未确认；请先 approve_sample 或 request_sample_revision")
        if previous.get("status") == "approved":
            raise ValueError("样品已经确认；如需再改请先调用 request_sample_revision")
    revision = (previous.get("revision", 0) + 1) if previous else 1
    feedback = list(previous.get("feedback", [])) if previous else []
    sample = {
        "revision": revision,
        "status": "pending",
        "content": copy.deepcopy(content),
        "note": note,
        "submitted_at": _now(),
        "approved_at": None,
        "feedback": feedback,
    }
    draft["sample"] = sample
    return sample


def request_sample_revision(draft, feedback):
    """Record “not like this / change this” feedback for the current sample."""
    sample = draft.get("sample")
    if not sample:
        raise ValueError("还没有可评审的样品")
    text = (feedback or "").strip()
    if not text:
        raise ValueError("修改意见不能为空")
    sample.setdefault("feedback", []).append({
        "at": _now(), "revision": sample.get("revision"), "text": text,
    })
    sample["status"] = "revision_requested"
    sample["approved_at"] = None
    return sample


def approve_sample(draft):
    """Record explicit user approval of the current sample. Mutates ``draft``."""
    sample = draft.get("sample")
    if not sample or sample.get("status") != "pending":
        raise ValueError("当前没有待确认的样品（需先 submit_sample）")
    sample["status"] = "approved"
    sample["approved_at"] = _now()
    return sample


def render_sample_preview(draft, out_path):
    """Render draft["sample"]["content"] (part_id -> text/lines/sections) through the template.

    The content must be a mapping of part ids; a plain snippet without part ids
    cannot be placed into the DOCX by the generic renderer.  Parts configured
    with write_mode=sections take {anchor_heading: text_or_lines}.
    """
    sample = draft.get("sample")
    if not sample:
        raise ValueError("还没有样品；请先 submit_sample")
    content = sample.get("content")
    if not isinstance(content, dict) or not content:
        raise ValueError("样品 content 必须是非空的 {part_id: 文本或行数组} 映射，才能套模板预览")
    _validate_sample_figures(draft, content)
    parts = draft.get("contract", {}).get("parts", [])
    known = {p["id"] for p in parts}
    unknown = [pid for pid in content if pid not in known]
    if unknown:
        raise ValueError("样品 content 含未知 part id：%s" % "、".join(unknown))
    template_path = Path(draft.get("template", {}).get("path", ""))
    if not template_path.is_file():
        raise FileNotFoundError("模板文件不存在：%s" % template_path)
    from .renderer import render_document
    typography = draft.get("settings", {}).get("typography", {}).get("value")
    numbering = draft.get("settings", {}).get("numbering", {}).get("value")
    result = render_document(template_path, out_path, draft.get("contract", {}),
                             parts, content, selected_ids=list(content.keys()),
                             typography=typography, numbering=numbering)
    sample["preview_path"] = str(Path(out_path).resolve())
    sample["preview_rendered_at"] = _now()
    return result


def lookup_profiles(template_path, profile_root=None, course=None, report_type=None):
    """Check existing profiles using the template structural fingerprint."""
    c = inspect_template(template_path)
    store = ProfileStore(profile_root or default_profiles_root())
    matches = store.find(fingerprint=c["structure_fingerprint"],
                         course=course, report_type=report_type)
    return {
        "structure_fingerprint": c["structure_fingerprint"],
        "style_fingerprint": c.get("style_fingerprint"),
        "matches": matches,
    }


def create_draft(template_path, course, report_type, user="default",
                 region_ids=None, labels=None, write_modes=None,
                 first_learning=False):
    """Build a draft after template inspection; nothing is saved as a profile yet."""
    template_path = Path(template_path).resolve()
    contract = inspect_template(template_path)
    contract = dict(contract)
    contract["parts"] = make_parts(contract, region_ids=region_ids,
                                   labels=labels, write_modes=write_modes)
    resolved = resolve_defaults(contract)
    automatic_selection = region_ids is None
    draft = {
        "schema_version": DRAFT_SCHEMA_VERSION,
        "status": "draft",
        "created_at": _now(),
        "user": user,
        "template": {
            "path": str(template_path),
            "template_name": contract.get("template_name"),
            "structure_fingerprint": contract.get("structure_fingerprint"),
            "style_fingerprint": contract.get("style_fingerprint"),
            "course": course,
            "report_type": report_type,
        },
        "contract": contract,
        "settings": resolved["settings"],
        "needs_confirmation": resolved["needs_confirmation"],
        "base_summary_lines": resolved["summary_lines"],
        "summary_lines": [],
        "accepted_at": None,
    }
    if first_learning:
        draft["first_run_required"] = True
    draft["summary_lines"] = build_summary_lines(draft)
    if draft["settings"].get("screenshot", {}).get("value") == "auto":
        ensure_screenshot_mode_question(draft)
    ensure_typography_question(draft)
    if automatic_selection:
        add_confirmation(
            draft,
            "模板中自动识别出 %d 个非空区域作为候选可填部分（按当前顺序编号 1～%d）。是否全部按当前列表采用？" % (
                len(contract["parts"]), len(contract["parts"])),
            "全部按当前列表采用；个人信息格默认留空",
            target="parts",
            impact="可填部分与编号",
        )
        ensure_fill_scope_question(draft)
    return draft


def save_draft(draft, path):
    _write_json_atomic(path, draft)
    return Path(path)


def load_draft(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def accept_draft(draft, use_recommendations=False):
    """Mark the summary/settings as accepted by the user (caller records consent).

    Pending low-confidence confirmations block acceptance unless the user
    explicitly accepted all recommendations (use_recommendations=True).
    """
    pending = pending_confirmations(draft)
    if pending and not use_recommendations:
        raise ValueError("仍有 %d 个待确认事项；请先回答，或用户明确接受全部推荐后传 use_recommendations=True" % len(pending))
    if _first_run_gate_required(draft) and not _first_run_gate_confirmed(draft):
        raise ValueError("首次完整报告尚未经用户明确确认（first-report-confirm）；"
                         "sample-preview 不能替代首次完整报告确认")
    sample = draft.get("sample") or {}
    if not _first_run_gate_confirmed(draft) and sample.get("status") != "approved":
        raise ValueError("样品尚未得到用户确认（需先 submit_sample 并 approve_sample）")
    accepted = copy.deepcopy(draft)
    if pending:
        accept_all_recommendations(accepted)
        if _first_run_gate_required(accepted) and not _first_run_gate_confirmed(accepted):
            raise ValueError("采纳推荐后首次完整报告确认已失效；请重新生成并确认")
        if (not _first_run_gate_confirmed(accepted)
                and (accepted.get("sample") or {}).get("status") != "approved"):
            raise ValueError("采纳推荐后设置发生变化，原样品已失效；请重新提交并确认新样品后再 accept")
    unresolved = _unresolved_screenshot_requirements(accepted)
    if unresolved:
        raise ValueError("仍有 %d 个截图需求未确认记忆选择（reuse/adapt/new）；"
                         "请先调用 decide_screenshot_memory 或回答对应的记忆卡确认"
                         % len(unresolved))
    accepted["status"] = "accepted"
    accepted["accepted_at"] = _now()
    return accepted


def finalize_draft(draft, profile_root=None):
    """Persist accepted settings, template copy, contract and index entry.

    A draft with status != accepted is refused: unconfirmed low-confidence
    settings must not silently become permanent profile data.
    """
    if draft.get("status") != "accepted":
        raise ValueError("草稿尚未 accepted；用户确认前不能写入正式档案")
    if not draft.get("accepted_at"):
        raise ValueError("草稿缺少 accepted_at")
    if pending_confirmations(draft):
        raise ValueError("仍有待确认事项，未确认前不能写入正式档案")
    if _first_run_gate_required(draft) and not _first_run_gate_confirmed(draft):
        raise ValueError("首次完整报告尚未经用户明确确认，不能写入正式档案")
    if not _first_run_gate_confirmed(draft) and (draft.get("sample") or {}).get("status") != "approved":
        raise ValueError("没有用户确认的样品，不能写入正式档案")
    template_info = draft.get("template", {})
    template_path = Path(template_info.get("path", ""))
    if not template_path.is_file():
        raise FileNotFoundError("模板文件不存在：%s" % template_path)
    contract = draft.get("contract", {})
    settings = draft.get("settings", {})
    parts = contract.get("parts", [])
    root = Path(profile_root or default_profiles_root())
    fingerprint = template_info.get("structure_fingerprint")
    profile_id = "%s/%s" % (_safe_user(draft.get("user")), fingerprint)

    fillable = [p["id"] for p in parts if p.get("fillable", True)]
    scope_value = settings.get("fill_scope", {}).get("value", "all")
    if scope_value == "all":
        scope_mode, scope_ids = "all", fillable
    elif isinstance(scope_value, list):
        valid_ids = {p["id"] for p in parts}
        if not scope_value or any(pid not in valid_ids for pid in scope_value):
            raise ValueError("fill_scope 的 part id 无效或为空：%r" % scope_value)
        scope_mode, scope_ids = "selected", list(scope_value)
    else:
        raise ValueError("fill_scope 设置值无效：%r" % scope_value)
    not_filled = [pid for pid in fillable if pid not in set(scope_ids)]
    artifacts = {
        "template_contract": contract,
        "fill_scope": {
            "mode": scope_mode,
            "part_ids": scope_ids,
            "not_filled_part_ids": not_filled,
            "source": settings.get("fill_scope", {}).get("source", "default"),
            "status": "accepted",
        },
        "typography": {
            "mode": ("custom" if isinstance(settings.get("typography", {}).get("value"), dict)
                     else "inherit_template"),
            "overrides": (settings.get("typography", {}).get("value")
                          if isinstance(settings.get("typography", {}).get("value"), dict) else None),
            "hints": contract.get("typography_hints", {}),
            "source": settings.get("typography", {}).get("source", "template"),
            "status": settings.get("typography", {}).get("status", "default"),
        },
        "assets_options": {
            "screenshot": settings.get("screenshot", {}),
            "screenshot_mode": settings.get("screenshot_mode", {}),
            "flowchart": settings.get("flowchart", {}),
        },
        "formal_preferences": {
            "mode": "academic_fixed",
            "weak_preferences": {},
        },
        "settings": settings,
        "change_log": draft.get("setting_changes", []),
        "screenshot_bindings": _screenshot_bindings_payload(draft),
    }
    if draft.get("first_report"):
        artifacts["first_run_confirmation"] = copy.deepcopy(draft["first_report"])
    manifest = {
        "schema_version": DRAFT_SCHEMA_VERSION,
        "course": template_info.get("course"),
        "report_type": template_info.get("report_type"),
        "template_name": template_info.get("template_name"),
        "structure_fingerprint": fingerprint,
        "style_fingerprint": template_info.get("style_fingerprint"),
        "learned_at": draft.get("created_at"),
        "accepted_at": draft.get("accepted_at"),
        "profile_version": int(draft.get("profile_version") or 1),
        "status": "accepted",
        "source_template": "template.docx",
        "skill_version": __version__,
    }
    store = ProfileStore(root)
    if (store.root / profile_id / "manifest.json").is_file():
        store.backup_profile(profile_id)
    folder = store.save_profile(profile_id, manifest, artifacts)
    target_template = folder / "template.docx"
    if template_path.resolve() != target_template.resolve():
        shutil.copy2(template_path, target_template)
    (folder / "style_card.md").write_text(
        "# 学术写作风格\n\n固定采用学术实验报告体；个人偏好只作弱化保留。\n",
        encoding="utf-8",
    )
    feedback = (draft.get("sample") or {}).get("feedback", [])
    (folder / "feedback.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in feedback),
        encoding="utf-8",
    )
    return {"profile_id": profile_id, "profile_dir": str(folder), "manifest": manifest}


def reopen_profile(profile_id, profile_root=None):
    """Load an existing profile into an editable draft.

    The old profile is untouched until the edited draft passes sample/accept
    and is finalized again (same profile id is then overwritten).
    """
    root = Path(profile_root or default_profiles_root())
    store = ProfileStore(root)
    entry = store.get_entry(profile_id)
    if entry is None:
        raise KeyError("档案不存在：%s" % profile_id)
    profile = store.load_profile(profile_id)
    contract = profile.get("template_contract")
    if not contract:
        raise ValueError("档案缺少 template_contract.json：%s" % profile_id)
    template_path = root / profile_id / "template.docx"
    if not template_path.is_file():
        raise FileNotFoundError("档案模板副本不存在：%s" % template_path)
    user = profile_id.split("/", 1)[0] if "/" in profile_id else "default"
    old_version = int(entry.get("profile_version") or 1)
    draft = {
        "schema_version": DRAFT_SCHEMA_VERSION,
        "status": "draft",
        "created_at": _now(),
        "updated_at": _now(),
        "user": user,
        "template": {
            "path": str(template_path),
            "template_name": entry.get("template_name") or contract.get("template_name"),
            "structure_fingerprint": entry.get("structure_fingerprint") or contract.get("structure_fingerprint"),
            "style_fingerprint": entry.get("style_fingerprint"),
            "course": entry.get("course"),
            "report_type": entry.get("report_type"),
        },
        "contract": contract,
        "settings": profile.get("settings", {}),
        "needs_confirmation": [],
        "base_summary_lines": [],
        "summary_lines": [],
        "accepted_at": None,
        "sample": None,
        "profile_version": old_version + 1,
        "reopened_from": profile_id,
        "screenshot_requirements": copy.deepcopy(
            (profile.get("screenshot_bindings") or {}).get("requirements", [])),
    }
    draft["summary_lines"] = build_summary_lines(draft)
    return draft
