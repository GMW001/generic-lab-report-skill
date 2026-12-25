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
from .contract_tools import make_parts
from .fill_planner import resolve_fill_request
from .profile_store import ProfileStore, default_profiles_root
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
        lines.append("%d. %s：%s" % (
            i, setting.get("label", key),
            setting.get("display", setting.get("value", "")),
        ))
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
    return [
        {
            "index": i,
            "key": key,
            "label": setting.get("label", key),
            "value": copy.deepcopy(setting.get("value")),
            "display": setting.get("display", setting.get("value", "")),
            "confidence": setting.get("confidence"),
            "status": setting.get("status"),
        }
        for i, (key, setting) in enumerate(draft.get("settings", {}).items(), 1)
    ]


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


def _normalize_asset_value(value):
    if isinstance(value, bool):
        return "auto" if value else "off"
    text = str(value).strip().lower()
    if text in ("auto", "on", "true", "yes", "1", "自动", "自动生成", "开启", "需要", "生成"):
        return "auto"
    if text in ("off", "none", "false", "no", "0", "不生成", "关闭", "不需要", "无"):
        return "off"
    raise ValueError("无法识别的选项：%r（请用 auto/off 或 自动生成/不生成）" % value)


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
            ids = resolve_fill_request(str(value), parts)
        new_value = "all" if set(ids) == set(fillable) else ids
        new_display = display or _fill_scope_display(draft, fillable if new_value == "all" else ids)
    elif key in ("screenshot", "flowchart"):
        new_value = _normalize_asset_value(value)
        new_display = display or ("自动生成" if new_value == "auto" else "不生成")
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
    settings[key] = new_entry
    draft.setdefault("setting_changes", []).append({
        "at": _now(), "key": key,
        "old_value": old_value, "new_value": new_value,
        "old_display": old_display, "new_display": new_display,
        "note": note,
    })
    draft["summary_lines"] = build_summary_lines(draft)
    return new_entry


def set_setting_by_index(draft, index, value, display=None, note=None):
    items = get_setting_items(draft)
    try:
        item = next(x for x in items if x["index"] == int(index))
    except (ValueError, StopIteration):
        raise ValueError("设置编号不存在：%r（1～%d）" % (index, len(items)))
    return set_setting(draft, item["key"], value, display=display, note=note)


def add_confirmation(draft, question, recommendation, target=None, impact=None,
                     source="llm_inferred", confidence="low"):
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
            draft["summary_lines"] = build_summary_lines(draft)
            return q
    raise KeyError("确认事项不存在：%s" % qid)


def accept_all_recommendations(draft):
    """Mark every pending question confirmed with its recommended answer."""
    for q in pending_confirmations(draft):
        q["answer"] = q.get("recommendation")
        q["status"] = "confirmed"
        q["resolution"] = "accepted_recommendation"
        q["answered_at"] = _now()
    draft["summary_lines"] = build_summary_lines(draft)
    return draft


def submit_sample(draft, content, note=None):
    """Record the generated sample awaiting user review. Mutates ``draft``."""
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


def lookup_profiles(template_path, profile_root=None, course=None, report_type=None):
    """Check existing profiles using the template structural fingerprint."""
    c = inspect_template(template_path)
    store = ProfileStore(profile_root or default_profiles_root())
    matches = store.find(fingerprint=c["structure_fingerprint"],
                         course=course, report_type=report_type)
    return {"structure_fingerprint": c["structure_fingerprint"], "matches": matches}


def create_draft(template_path, course, report_type, user="default",
                 region_ids=None, labels=None, write_modes=None):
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
    draft["summary_lines"] = build_summary_lines(draft)
    if automatic_selection:
        add_confirmation(
            draft,
            "模板中自动识别出 %d 个非空区域作为候选可填部分（按当前顺序编号 1～%d）。是否全部按当前列表采用？" % (
                len(contract["parts"]), len(contract["parts"])),
            "全部按当前列表采用；个人信息格默认留空",
            target="parts",
            impact="可填部分与编号",
        )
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
    sample = draft.get("sample") or {}
    if sample.get("status") != "approved":
        raise ValueError("样品尚未得到用户确认（需先 submit_sample 并 approve_sample）")
    accepted = copy.deepcopy(draft)
    if pending:
        accept_all_recommendations(accepted)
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
    if (draft.get("sample") or {}).get("status") != "approved":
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
    artifacts = {
        "template_contract": contract,
        "fill_scope": {
            "mode": scope_mode,
            "part_ids": scope_ids,
            "source": settings.get("fill_scope", {}).get("source", "default"),
            "status": "accepted",
        },
        "typography": {
            "mode": settings.get("typography", {}).get("value", "inherit_template"),
            "hints": contract.get("typography_hints", {}),
            "source": "template",
        },
        "assets_options": {
            "screenshot": settings.get("screenshot", {}),
            "flowchart": settings.get("flowchart", {}),
        },
        "formal_preferences": {
            "mode": "academic_fixed",
            "weak_preferences": {},
        },
        "settings": settings,
        "change_log": draft.get("setting_changes", []),
    }
    manifest = {
        "schema_version": DRAFT_SCHEMA_VERSION,
        "course": template_info.get("course"),
        "report_type": template_info.get("report_type"),
        "template_name": template_info.get("template_name"),
        "structure_fingerprint": fingerprint,
        "learned_at": draft.get("created_at"),
        "accepted_at": draft.get("accepted_at"),
        "profile_version": 1,
        "status": "accepted",
        "source_template": "template.docx",
        "skill_version": __version__,
    }
    store = ProfileStore(root)
    folder = store.save_profile(profile_id, manifest, artifacts)
    shutil.copy2(template_path, folder / "template.docx")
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
