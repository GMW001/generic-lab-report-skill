# -*- coding: utf-8 -*-
"""Helpers to turn user-selected inspection regions into a first parts draft."""
import re


def _label_for(region):
    first = next((line.strip() for line in region.get("text", "").splitlines() if line.strip()), "")
    if not first:
        return "未命名部分 %s" % region["id"]
    return first[:40] + ("…" if len(first) > 40 else "")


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
        parts.append({
            "id": "part_%03d" % n,
            "display_no": n,
            "label": labels.get(rid) or _label_for(region),
            "aliases": [],
            "role": None,
            "locator": region["locator"],
            "source_region_id": rid,
            "fillable": True,
            "write_mode": write_modes.get(rid, "replace"),
        })
    return parts
