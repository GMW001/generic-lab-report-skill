# -*- coding: utf-8 -*-
"""One-call report pipeline: optional audit + deai → render → verify → manifest."""
import datetime
import json
from pathlib import Path

from .content_audit import audit_content
from .deai import clean_content
from .figure_policy import has_policy, policy_items
from .renderer import render_document
from .validators import verify_render


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _pending_assets(parts, selected):
    """Return figure-slot parts whose assets/evidence are still to be delivered."""
    by_id = {p["id"]: p for p in parts}
    pending = []
    for pid in selected:
        part = by_id.get(pid)
        if not part or not has_policy(part):
            continue
        policy = part.get("figure_policy") or {}
        if not policy.get("required", True):
            continue
        pending.append({
            "part_id": pid,
            "kind": policy.get("kind", "screenshots"),
            "layout": policy.get("layout", "ide_plus_gui"),
            "slots": [x["slot"] for x in policy_items(policy)],
            "next": "用内置 integrations/ide-run-capture 采集 raw_ide+raw_app+composite/"
                    "evidence 后 embed-figures，再运行 completion-check --evidence",
        })
    return pending


def _non_asset_errors(verification):
    """Errors that are not merely 'assets/evidence still outstanding'."""
    tokens = ("evidence", "figure_policy", "figure_slots", "figures[", "raw_ide",
              "raw_app", "composite", "visual_review", "interactions", "cleanup",
              "exit_code", "source_files", "附录源码")
    return [e for e in (verification.get("errors") or [])
            if not any(tok in str(e) for tok in tokens)]


def generate_report(template_path, contract, content, out_path, selected_ids=None,
                    typography=None, deai=False, audit=False,
                    allow_audit_errors=False, manifest_path=None, numbering=None,
                    settings=None, allow_append=False, allow_readonly=False,
                    strict=False):
    """Run the report-writing pipeline and always write a JSON manifest on return.

    If audit=True and the audit has errors, the DOCX is not written unless
    allow_audit_errors=True (status becomes blocked_audit).
    """
    template_path = Path(template_path)
    out_path = Path(out_path)
    parts = contract.get("parts", [])
    if selected_ids is None:
        selected = [p["id"] for p in parts if p.get("fillable", True)]
    else:
        selected = list(selected_ids)
    if manifest_path is None:
        manifest_path = out_path.with_name(out_path.stem + ".manifest.json")
    manifest_path = Path(manifest_path)
    report = {
        "schema_version": 1,
        "created_at": _now(),
        "status": "running",
        "ok": False,
        "template": str(template_path),
        "output": str(out_path),
        "manifest": str(manifest_path),
        "selected_part_ids": selected,
    }

    def _write_manifest():
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")

    if audit:
        audit_report = audit_content(content, parts, required_ids=selected)
        report["content_audit"] = audit_report
        if not audit_report["ok"] and not allow_audit_errors:
            report["status"] = "blocked_audit"
            report["ok"] = False
            _write_manifest()
            return report

    if deai:
        cleaned = clean_content(content, parts)
        content = cleaned["content"]
        report["deai"] = {k: v for k, v in cleaned.items() if k != "content"}

    render_result = render_document(template_path, out_path, contract, parts, content,
                                    selected_ids=selected, typography=typography,
                                    numbering=numbering,
                                    allow_append=allow_append,
                                    allow_readonly=allow_readonly)
    report["render"] = render_result
    verification = verify_render(template_path, out_path, contract,
                                 selected_ids=selected, settings=settings,
                                 content=content, allow_append=allow_append,
                                 allow_readonly=allow_readonly, strict=strict)
    report["verify"] = verification
    pending = _pending_assets(parts, selected)
    report["pending_assets"] = pending
    if pending and not _non_asset_errors(verification):
        # Text/labels are rendered, but screenshot/figure evidence is still
        # outstanding.  Never report "passed" at this stage.
        report["ok"] = False
        report["complete"] = False
        report["status"] = "needs_assets"
    elif pending:
        # There are real text/structure errors in addition to pending assets.
        report["ok"] = False
        report["complete"] = False
        report["status"] = "verify_failed"
    else:
        report["ok"] = verification["ok"]
        report["complete"] = bool(verification["ok"])
        report["status"] = "passed" if verification["ok"] else "verify_failed"
    _write_manifest()
    return report
