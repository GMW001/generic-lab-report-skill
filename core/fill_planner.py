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


def resolve_fill_scope_request(request, parts):
    """Resolve a fill-scope answer into (fill_ids, not_fill_ids).

    Accepts the same positive forms as resolve_fill_request ("全部", "只填第
    4、6 部分", part names), plus explicit negative forms used by first-use
    onboarding ("除第 5 部分外全部", "不填第 5、7 部分").
    """
    text = str(request or "").strip()
    fillable = [p for p in parts if p.get("fillable", True)]
    if not text or text.lower() in ("all", "全部", "全部填充", "全填", "默认"):
        return [p["id"] for p in fillable], []
    negative = (text.startswith("除") or "不填" in text or "不要填" in text
                or "无需填" in text or "不用填" in text or "排除" in text)
    if not negative:
        selected = set(resolve_fill_request(text, parts))
        return ([p["id"] for p in fillable if p["id"] in selected],
                [p["id"] for p in fillable if p["id"] not in selected])
    numbers = {int(x) for x in re.findall(r"\d+", text)}
    excluded = set()
    for p in fillable:
        if int(p.get("display_no", 0)) in numbers:
            excluded.add(p["id"])
            continue
        names = [p.get("label", "")] + list(p.get("aliases", []))
        if any(name and name in text for name in names):
            excluded.add(p["id"])
    if not excluded:
        allowed = "、".join("%s=%s" % (p.get("display_no"), p.get("label"))
                            for p in fillable)
        raise ValueError("没有匹配到不填的部分。已确认的编号为：%s" % allowed)
    selected = [p["id"] for p in fillable if p["id"] not in excluded]
    not_filled = [p["id"] for p in fillable if p["id"] in excluded]
    return selected, not_filled
