# -*- coding: utf-8 -*-
"""Resolve user-confirmed part numbers/names into a FillPlan."""
import re


def resolve_fill_request(request, parts):
    """Return a list of part ids selected from ``parts``.

    ``parts`` is the user-confirmed list, each item having at least id,
    display_no, label, aliases, fillable. No hard-coded 1..7 mapping exists.
    """
    request = (request or "").strip()
    fillable = [p for p in parts if p.get("fillable", True)]
    if request in ("", "全部", "全填", "全部填充", "默认"):
        return [p["id"] for p in fillable]

    chosen = set()
    numbers = {int(x) for x in re.findall(r"\d+", request)}
    for p in fillable:
        if int(p.get("display_no", 0)) in numbers:
            chosen.add(p["id"])
            continue
        names = [p.get("label", "")] + list(p.get("aliases", []))
        if any(name and name in request for name in names):
            chosen.add(p["id"])
    if not chosen:
        allowed = "、".join("%s=%s" % (p.get("display_no"), p.get("label")) for p in fillable)
        raise ValueError("没有匹配到可填部分。已确认的编号为：%s" % allowed)
    return [p["id"] for p in fillable if p["id"] in chosen]
