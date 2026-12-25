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


def _summary_with_parts(default_summary, parts, confirmations=None):
    lines = list(default_summary)
    part_lines = ["候选可填部分（编号待确认）："]
    if parts:
        part_lines.extend("%s.%s" % (p.get("display_no"), p.get("label")) for p in parts)
    else:
        part_lines.append("（尚未选择候选区域）")
    summary = [lines[0]] + part_lines + [""]
    pending = [q for q in (confirmations or []) if q.get("status", "pending") == "pending"]
    if pending:
        summary.append("需你确认 %d 项：" % len(pending))
        for q in pending:
            summary.append("%s：%s" % (q.get("id", "?").upper(), q.get("question", "")))
            summary.append("推荐：%s" % q.get("recommendation", ""))
        summary.append("")
    summary.extend(lines[1:])
    return summary


def pending_confirmations(draft):
    return [q for q in draft.get("needs_confirmation", [])
            if q.get("status", "pending") == "pending"]


def build_summary_lines(draft):
    """Rebuild summary from base summary + current parts + confirmation state."""
    base = draft.get("base_summary_lines") or []
    if not base:
        return list(draft.get("summary_lines", []))
    return _summary_with_parts(base, draft.get("contract", {}).get("parts", []),
                               draft.get("needs_confirmation", []))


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
    artifacts = {
        "template_contract": contract,
        "fill_scope": {
            "mode": "all",
            "part_ids": fillable,
            "source": "default",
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
    (folder / "feedback.jsonl").write_text("", encoding="utf-8")
    return {"profile_id": profile_id, "profile_dir": str(folder), "manifest": manifest}
