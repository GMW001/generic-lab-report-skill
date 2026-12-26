# -*- coding: utf-8 -*-
"""Helpers to turn user-selected inspection regions into a first parts draft."""
import re

from .structure_guard import analyze_region_structure


def _label_for(region):
    first = next((line.strip() for line in region.get("text", "").splitlines() if line.strip()), "")
    if not first:
        return "未命名部分 %s" % region["id"]
    return first[:40] + ("…" if len(first) > 40 else "")


def extract_prompt_aspects(text):
    """Extract guidance dimensions such as （包括收获、心得体会、建议等）."""
    for match in re.finditer(r"[（(]([^（）()]{1,400})[）)]", text or ""):
        inner = match.group(1).strip()
        if "包括" in inner:
            inner = inner.split("包括", 1)[1].strip()
        elif not ("等" in inner and any(sep in inner for sep in ("、", "，", ","))):
            continue
        inner = inner.rstrip("。；; ")
        items = [re.sub(r"[等。\s]+$", "", x).strip()
                 for x in re.split(r"[、，,;；]", inner)]
        items = [x for x in items if x]
        if items:
            return items
    return []


def make_parts(contract, region_ids=None, labels=None, write_modes=None):
    """Build editable parts from regions. The caller still asks the user to confirm."""
    regions = {r["id"]: r for r in contract.get("regions", [])}
    if region_ids is None:
        region_ids = [r["id"] for r in contract.get("regions", []) if r.get("text", "").strip()]
    labels = labels or {}
    write_modes = write_modes or {}
    parts = []
    for n, rid in enumerate(region_ids, 1):
        if rid not in regions:
            raise ValueError("区域不存在：%s" % rid)
        region = regions[rid]
        hints = region.get("structure_hints") or analyze_region_structure(region)
        default_mode = hints.get("suggested_write_mode") or "replace"
        parts.append({
            "id": "part_%03d" % n,
            "display_no": n,
            "label": labels.get(rid) or _label_for(region),
            "aliases": [],
            "role": None,
            "locator": region["locator"],
            "source_region_id": rid,
            "prompt_aspects": extract_prompt_aspects(region.get("text", "")),
            "fillable": True,
            "write_mode": write_modes.get(rid, default_mode),
            "structure_hints": hints,
            "content_kind": "prose",
        })
    return parts
