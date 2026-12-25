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


def _summary_with_parts(default_summary, parts):
    lines = list(default_summary)
    part_lines = ["候选可填部分（编号待确认）："]
    if parts:
        part_lines.extend("%s.%s" % (p.get("display_no"), p.get("label")) for p in parts)
    else:
        part_lines.append("（尚未选择候选区域）")
    return [lines[0]] + part_lines + [""] + lines[1:]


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
    summary = _summary_with_parts(resolved["summary_lines"], contract["parts"])
    return {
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
        "summary_lines": summary,
        "accepted_at": None,
    }


def save_draft(draft, path):
    _write_json_atomic(path, draft)
    return Path(path)


def load_draft(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def accept_draft(draft):
    """Mark the summary/settings as accepted by the user (caller records consent)."""
    accepted = copy.deepcopy(draft)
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
