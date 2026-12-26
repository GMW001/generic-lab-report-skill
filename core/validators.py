# -*- coding: utf-8 -*-
"""Post-render checks for the generic DOCX prototype."""
import json
from pathlib import Path
import re
from zipfile import ZipFile

from .ooxml import W, read_document
from .structure_guard import PLACEHOLDER_RE as _PLACEHOLDER_RE
from .template_parser import inspect_template

# A numbered item marker at the start of a line or after sentence punctuation.
# Decimal numbers such as 1.5 are excluded by the (?!\d) lookahead.
_ITEM_MARKER_RE = re.compile(
    r"(?:^|(?<=[\s。；;！？!?]))(?:\(|（)?(\d{1,2})(?:\)|）|[.．、])\s*(?!\d)",
    re.MULTILINE,
)
def _locator_key(locator):
    return json.dumps(locator, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _region_by_locator(contract):
    return {_locator_key(r["locator"]): r for r in contract.get("regions", [])}


def _zip_difference(template_path, out_path, allowed_changed=None,
                    allow_numbering=False, allow_media=False):
    allowed = set(allowed_changed or [])
    if allow_numbering:
        allowed.update({"word/numbering.xml", "word/_rels/document.xml.rels",
                        "[Content_Types].xml"})
    if allow_media:
        allowed.update({"word/_rels/document.xml.rels", "[Content_Types].xml"})
    with ZipFile(template_path) as za, ZipFile(out_path) as zb:
        names_a, names_b = set(za.namelist()), set(zb.namelist())
        problems = ["zip 部件缺失：%s" % x for x in sorted(names_a - names_b)]
        problems.extend("zip 部件新增：%s" % x for x in sorted(names_b - names_a)
                        if x not in allowed
                        and not (allow_media and x.startswith("word/media/")))
        for name in sorted(names_a & names_b):
            if name == "word/document.xml" or name in allowed:
                continue
            if za.read(name) != zb.read(name):
                problems.append("非 document.xml 部件被改动：%s" % name)
    return problems


def _inline_number_issue(text):
    """Return markers when one paragraph contains two or more numbered items."""
    for line in text.splitlines():
        markers = _ITEM_MARKER_RE.findall(line)
        if len(markers) >= 2:
            return markers, line
    return None


def _verify_render_base(template_path, out_path, contract, selected_ids=None, parts=None):
    """Verify that a rendered docx changed only what it was allowed to change.

    Returns a JSON-serializable report. Only fatal findings set ok=False;
    warnings are kept separate for the Skill to decide what to show the user.
    """
    template_path, out_path = Path(template_path), Path(out_path)
    parts = parts if parts is not None else contract.get("parts", [])
    by_id = {p["id"]: p for p in parts}
    selected = list(selected_ids) if selected_ids is not None else [
        p["id"] for p in parts if p.get("fillable", True)
    ]
    unknown = [pid for pid in selected if pid not in by_id]
    if unknown:
        raise ValueError("本次验证包含未知部分：%s" % "、".join(unknown))
    errors, warnings = [], []
    if out_path.resolve() == template_path.resolve():
        raise ValueError("输出不能与模板相同")
    if not out_path.is_file():
        raise FileNotFoundError("待验证文档不存在：%s" % out_path)

    before = inspect_template(template_path)
    after = inspect_template(out_path)
    before_map, after_map = _region_by_locator(before), _region_by_locator(after)
    selected_locators = {_locator_key(by_id[pid].get("locator", {})) for pid in selected}

    # 1. All direct OOXML parts other than document.xml stay byte-identical.
    allowed_changed = set()
    for pid in selected:
        loc = by_id[pid].get("locator", {})
        if loc.get("kind") == "header_footer_paragraph" and loc.get("part"):
            allowed_changed.add(loc["part"])
    output_root = read_document(out_path)
    allow_numbering = any(True for _ in output_root.iter(W + "numPr"))
    allow_media = any(True for _ in output_root.iter(W + "drawing"))
    zip_problems = _zip_difference(template_path, out_path,
                                   allowed_changed=allowed_changed,
                                   allow_numbering=allow_numbering,
                                   allow_media=allow_media)
    errors.extend(zip_problems)

    # 2. Every region that is not the selected region keeps its original text.
    unchanged = True
    for key, old in before_map.items():
        if key in selected_locators:
            continue
        new = after_map.get(key)
        if new is None:
            errors.append("未选中区域消失：%s" % old["id"])
            unchanged = False
        elif new.get("text", "") != old.get("text", ""):
            errors.append("未选中区域被修改：%s" % old["id"])
            unchanged = False

    # 3. Selected regions exist and pass the hard structural rules.
    number_lines = []
    placeholders = []
    for pid in selected:
        key = _locator_key(by_id[pid].get("locator", {}))
        region = after_map.get(key)
        if region is None:
            errors.append("选中区域在输出中不存在：%s (%s)" % (pid, key))
            continue
        text = region.get("text", "")
        issue = _inline_number_issue(text)
        if issue:
            markers, line = issue
            number_lines.append({"part_id": pid, "markers": markers,
                                 "paragraph": line[:120]})
        if _PLACEHOLDER_RE.search(text):
            placeholders.append(pid)

    if number_lines:
        errors.append("有编号条目挤在同一段（必须每条独立成段）：%s" %
                      "、".join(x["part_id"] for x in number_lines))
    if placeholders:
        errors.append("选中区域仍有 {{...}} 占位符：%s" % "、".join(placeholders))

    # Check that selected parts actually got content (when contract has parts).
    empty_selected = []
    for pid in selected:
        region = after_map.get(_locator_key(by_id[pid].get("locator", {})))
        if region is not None and not region.get("text", "").strip():
            empty_selected.append(pid)
    if empty_selected:
        errors.append("选中区域内容为空：%s" % "、".join(empty_selected))

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": {
            "other_package_parts_identical": not zip_problems,
            "unselected_regions_unchanged": unchanged,
            "numbered_items_own_paragraph": not number_lines,
            "no_placeholder_in_selected": not placeholders,
            "selected_regions_nonempty": not empty_selected,
        },
        "selected_part_ids": selected,
        "numbering_issues": number_lines,
    }


def verify_render(template_path, out_path, contract, selected_ids=None, parts=None,
                  settings=None, content=None, allow_append=False,
                  allow_readonly=False, strict=False, evidence=None):
    """Legacy OOXML/text checks + generic completion gates.

    Without ``settings``/``content`` this is backward compatible with the old
    verify_render.  Provide ``settings`` (draft/artifacts) to require real
    embedded screenshot/flowchart assets, and ``content`` to verify sections
    placement.  ``strict=True`` treats warnings (e.g. filled template-supplied
    sections) as a failed gate.
    """
    base = _verify_render_base(template_path, out_path, contract,
                               selected_ids=selected_ids, parts=parts)
    from .completion_checks import apply_completion_guards
    return apply_completion_guards(
        base, template_path, out_path, contract,
        selected_ids=selected_ids, parts=parts, settings=settings,
        content=content, allow_append=allow_append,
        allow_readonly=allow_readonly, strict=strict, evidence=evidence)
