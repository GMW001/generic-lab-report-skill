# -*- coding: utf-8 -*-
"""Screenshot memory store, matching and memory cards (ticket 04).

The store has three roots:

* ``builtin`` — adapters shipped with the skill distribution;
* ``shared``  — verified adapters contributed to the shared skill library;
* ``local``   — user-machine adapters/candidates (never in the skill install dir).

Each root is a directory with an ``index.json``::

    {"schema_version": 1, "entries": [<ScreenshotAdapter memory entry>, ...]}

An entry stores *how* to capture for one software + scene + flow (parameters are
passed at run time), plus verification/provenance/sample metadata.  It never
stores report-specific source paths or exercise data in a shared entry.
"""
from __future__ import annotations

import copy
import datetime
import json
import os
from pathlib import Path
import re
import tempfile

from .profile_store import default_profiles_root

SCHEMA_VERSION = 1
ROOT = Path(__file__).resolve().parent.parent
SOURCE_ORDER = ("builtin", "shared", "local")
SOURCE_LABELS = {"builtin": "内置共享库", "shared": "共享库", "local": "本地记忆"}
STATUS_ORDER = {"verified": 0, "candidate": 1, "ported": 2, "stale": 3}
STATUS_LABELS = {
    "verified": "已验证", "candidate": "候选（未验证）",
    "ported": "已迁移（未在新契约复验）", "stale": "已失效，需复验",
}


def default_memory_roots():
    """Return the default (source, path) roots for this installation."""
    override = os.environ.get("LAB_REPORT_SCREENSHOT_MEMORY_ROOT")
    local = (Path(override).expanduser() if override
             else default_profiles_root().parent / "screenshot-memory")
    return [
        {"source": "builtin", "path": ROOT / "screenshot_memory" / "builtin"},
        {"source": "shared", "path": ROOT / "screenshot_memory" / "shared"},
        {"source": "local", "path": local},
    ]


def normalize_roots(roots=None):
    """Accept None, dicts, (source, path) pairs or bare paths."""
    if roots is None:
        return default_memory_roots()
    out = []
    for item in roots:
        if isinstance(item, dict):
            source = str(item.get("source") or "local").strip().lower()
            raw_path = item.get("path")
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            source = str(item[0] or "local").strip().lower()
            raw_path = item[1]
        else:
            source, raw_path = "local", item
        if source not in SOURCE_ORDER:
            raise ValueError("未知的截图记忆来源：%s（可用：%s）"
                             % (source, "、".join(SOURCE_ORDER)))
        if raw_path is None:
            continue
        out.append({"source": source, "path": Path(raw_path).expanduser().resolve()})
    return out


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _read_root_entries(root_path, source):
    root_path = Path(root_path)
    index_path = root_path / "index.json"
    if not index_path.is_file():
        return []
    try:
        payload = _read_json(index_path)
    except (OSError, ValueError):
        return []
    raw_entries = payload.get("entries", []) if isinstance(payload, dict) else payload
    if not isinstance(raw_entries, list):
        return []
    result = []
    for raw in raw_entries:
        if not isinstance(raw, dict) or not str(raw.get("adapter_id") or "").strip():
            continue
        entry = copy.deepcopy(raw)
        entry["source"] = source
        entry["_root"] = str(root_path)
        entry.setdefault("status", "candidate")
        result.append(entry)
    return result


def load_entries(roots=None):
    """Load all entries from the configured roots, preserving source provenance."""
    out = []
    for root in normalize_roots(roots):
        out.extend(_read_root_entries(root["path"], root["source"]))
    return out


def _norm_key(value):
    return str(value or "").strip().lower()


def _source_rank(entry, roots):
    order = [r["source"] for r in normalize_roots(roots)]
    try:
        return order.index(entry.get("source", "local"))
    except ValueError:
        return len(order)


def match_memory(software_id, scene, *, roots=None):
    """Return candidates matching software_id + scene (all sources and states).

    Entries are sorted verified -> candidate -> ported -> stale, then by source
    order, adapter_id and version.  Nothing is auto-selected here; callers show
    the cards and the user decides.
    """
    sw, sc = _norm_key(software_id), _norm_key(scene)
    entries = [e for e in load_entries(roots)
               if _norm_key(e.get("software_id")) == sw
               and _norm_key(e.get("scene")) == sc]
    return sorted(entries, key=lambda e: (
        STATUS_ORDER.get(str(e.get("status", "candidate")).lower(), 9),
        _source_rank(e, roots),
        str(e.get("adapter_id", "")),
        str(e.get("version", "")),
    ))


def find_adapter(adapter_id, *, version=None, roots=None):
    """Find one entry by adapter_id; optional version pins a specific revision."""
    wanted = str(adapter_id or "").strip()
    matches = [e for e in load_entries(roots)
               if str(e.get("adapter_id", "")).strip() == wanted]
    if version is not None:
        matches = [e for e in matches
                   if str(e.get("version", "")).strip() == str(version).strip()]
    matches.sort(key=lambda e: (
        STATUS_ORDER.get(str(e.get("status", "candidate")).lower(), 9),
        SOURCE_ORDER.index(e["source"]) if e.get("source") in SOURCE_ORDER else 9,
        str(e.get("version", "")),
    ))
    for entry in matches:
        return entry
    return None


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def local_memory_root(memory_roots=None):
    """Return the local (user-machine) memory root for writes."""
    roots = normalize_roots(memory_roots)
    for root in roots:
        if root["source"] == "local":
            return root["path"]
    return normalize_roots(None)[-1]["path"]


def _read_index_payload(root):
    path = Path(root) / "index.json"
    if not path.is_file():
        return {"schema_version": SCHEMA_VERSION, "entries": []}
    payload = _read_json(path)
    if isinstance(payload, list):
        payload = {"schema_version": SCHEMA_VERSION, "entries": payload}
    if not isinstance(payload, dict):
        raise ValueError("记忆索引不是 JSON 对象：%s" % path)
    if not isinstance(payload.get("entries"), list):
        payload["entries"] = []
    return payload


def _write_index_payload(root, payload):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "index.json"
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(root))
    os.close(fd)
    try:
        Path(tmp).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _entry_for_write(entry):
    data = copy.deepcopy(entry)
    for key in ("_root", "source"):
        data.pop(key, None)
    return data


def list_adapter_versions(adapter_id, *, roots=None):
    """Return all stored versions/entries for one adapter_id (newest first)."""
    wanted = str(adapter_id or "").strip()
    rows = [e for e in load_entries(roots)
            if str(e.get("adapter_id", "")).strip() == wanted]
    rows.sort(key=lambda e: (str(e.get("version") or ""),
                             STATUS_ORDER.get(str(e.get("status")), 9)),
              reverse=True)
    return rows


def register_candidate(entry, *, root=None, memory_roots=None):
    """Write a new candidate adapter entry to the local memory index.

    A candidate never overwrites an existing verified entry.  Callers supply
    a unique adapter_id (or use derive_candidate for adapt/new).
    """
    target = Path(root) if root else local_memory_root(memory_roots)
    data = _entry_for_write(entry if isinstance(entry, dict) else {})
    for key in ("adapter_id", "adapter_kind", "software_id", "scene", "layout"):
        if not str(data.get(key) or "").strip():
            raise ValueError("候选适配器条目缺少非空字段：%s" % key)
    if data["adapter_kind"] == "declarative_recipe":
        if not isinstance(data.get("recipe"), dict) or data.get("recipe_path"):
            raise ValueError("登记声明式记忆时请内联 recipe JSON，不接受外部 recipe_path")
        if not data["recipe"]:
            raise ValueError("候选声明式适配器缺少非空 recipe")
    elif not data.get("entry") and not data.get("command"):
        raise ValueError("候选脚本适配器缺少 entry 或 command")
    data["status"] = "candidate"
    data.setdefault("version", "0.1.0")
    data.setdefault("created_at", _now())
    data.setdefault("provenance", {})
    data["provenance"].setdefault("created_at", data["created_at"])
    for key in ("verified_at", "verified_by", "verified_on",
                "verification_history"):
        data.pop(key, None)
    payload = _read_index_payload(target)
    for existing in payload["entries"]:
        if (existing.get("adapter_id") == data["adapter_id"]
                and str(existing.get("version") or "") == str(data["version"])):
            raise ValueError("适配器版本已存在，不能覆盖：%s@%s"
                             % (data["adapter_id"], data["version"]))
    payload["entries"].append(data)
    _write_index_payload(target, payload)
    out = copy.deepcopy(data)
    out["source"] = "local"
    out["_root"] = str(target.resolve())
    return out


def derive_candidate(base_adapter_id, *, new_adapter_id=None, version=None,
                     root=None, memory_roots=None, overrides=None):
    """Create a new candidate copy of an existing memory entry (adapt).

    The base entry is never modified; the new entry gets a distinct adapter_id
    (unless explicitly supplied), provenance and candidate status.
    """
    roots = normalize_roots(memory_roots) if memory_roots is not None else None
    base = find_adapter(base_adapter_id, roots=roots)
    if base is None:
        raise KeyError("找不到用于派生的适配器：%s" % base_adapter_id)
    target = Path(root) if root else local_memory_root(memory_roots)
    existing_ids = {str(e.get("adapter_id")) for e in load_entries(
        [("local", target)] if root or memory_roots is not None else None)}
    if new_adapter_id is None:
        n = 1
        while "%s.adapt%d" % (base["adapter_id"], n) in existing_ids:
            n += 1
        new_adapter_id = "%s.adapt%d" % (base["adapter_id"], n)
    if new_adapter_id in existing_ids:
        raise ValueError("派生适配器 adapter_id 已存在：%s" % new_adapter_id)
    data = copy.deepcopy(base)
    for key in ("_root", "source", "verified_at", "verified_by", "verified_on",
                "verification_history"):
        data.pop(key, None)
    if overrides:
        data.update(copy.deepcopy(overrides))
    data["adapter_id"] = new_adapter_id
    data["version"] = str(version or data.get("version") or "0.1.0")
    data["status"] = "candidate"
    data["provenance"] = {
        "derived_from": base.get("adapter_id"),
        "base_version": base.get("version"),
        "derived_at": _now(),
        "base_source": base.get("source"),
    }
    return register_candidate(data, root=target)


def verify_candidate(adapter_id, *, version=None, root=None, memory_roots=None,
                     verified_by, report_sha, report_path=None,
                     evidence_index=None, verified_on=None,
                     sample_paths=None, note=None):
    """Promote a candidate to verified after the first complete report gate."""
    target = Path(root) if root else local_memory_root(memory_roots)
    payload = _read_index_payload(target)
    match = None
    for row in payload["entries"]:
        if str(row.get("adapter_id")) != str(adapter_id):
            continue
        if version is not None and str(row.get("version") or "") != str(version):
            continue
        match = row
        break
    if match is None:
        # A builtin/shared candidate (e.g. the PyCharm adapter shipped as a
        # candidate) is promoted by creating a local verified override; the
        # distributed entry itself is never mutated.
        fallback = None
        for candidate in load_entries(memory_roots):
            if str(candidate.get("adapter_id")) != str(adapter_id):
                continue
            if version is not None and str(candidate.get("version") or "") != str(version):
                continue
            if candidate.get("status") == "candidate":
                fallback = candidate
                break
        if fallback is None:
            raise KeyError("本地记忆中没有该候选适配器：%s@%s" % (adapter_id, version))
        fallback_source = fallback.get("source")
        data = _entry_for_write(fallback)
        data["status"] = "candidate"
        data["provenance"] = dict(data.get("provenance") or {})
        data["provenance"]["promoted_from_source"] = fallback_source
        # The builtin/shared entry's relative paths are anchored at its own
        # root; a local override must keep absolute paths so runner resolution
        # still reaches the real adapter/sample files.
        fallback_desc = resolve_adapter_descriptor(fallback)
        if fallback_desc.get("entry"):
            data["entry"] = fallback_desc["entry"]
        if fallback_desc.get("adapter_dir"):
            data["adapter_dir"] = fallback_desc["adapter_dir"]
        samples = resolve_sample_paths(fallback)
        if samples:
            data["reference_samples"] = samples
        payload["entries"].append(data)
        match = data
    if match.get("status") == "ported":
        raise ValueError("ported 适配器不能仅凭确认升级；需先按新契约真实复验")
    if match.get("status") == "verified":
        return copy.deepcopy(match)
    if match.get("status") not in ("candidate", "stale"):
        raise ValueError("适配器状态不能升级到 verified：%r" % match.get("status"))
    now = _now()
    match["status"] = "verified"
    match["verified_at"] = now
    match["verified_by"] = str(verified_by or "").strip() or None
    match["verification_report_sha256"] = report_sha
    match["verification_report_path"] = str(report_path) if report_path else None
    match["verification_evidence_index"] = (
        str(evidence_index) if evidence_index else None)
    if verified_on:
        match["verified_on"] = copy.deepcopy(verified_on)
    if sample_paths:
        match["reference_samples"] = list(sample_paths)
    if note:
        match["verification_note"] = str(note)
    match.setdefault("provenance", {})["verified_at"] = now
    match.setdefault("verification_history", []).append({
        "at": now, "verified_by": match.get("verified_by"),
        "report_sha256": report_sha, "report_path": match.get("verification_report_path"),
        "evidence_index": match.get("verification_evidence_index"),
    })
    _write_index_payload(target, payload)
    out = copy.deepcopy(match)
    out["source"] = "local"
    out["_root"] = str(target.resolve())
    return out


def _version_tuple(value):
    parts = re.findall(r"\d+", str(value or ""))
    return tuple(int(x) for x in parts) if parts else None


def _norm_token(value):
    return " ".join(str(value or "").strip().lower().split())


def _norm_dpi(value):
    if value is None or value == "":
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return str(value).strip()


def _reason(code, message):
    return {"code": code, "message": message}


def memory_compatibility(entry, context=None):
    """Compare a memory entry with the current run context.

    Context keys (all optional): ``software_version``, ``os``, ``dpi``,
    ``reference_sample_sha256``.  Missing context values mean "cannot judge"
    and do not mark the memory stale.  An entry may declare an explicit
    ``compatibility`` block with ``software_versions`` (list), or
    ``software_version_range`` ({min,max}), plus ``os``/``dpi`` constraints.
    """
    context = dict(context or {}) if isinstance(context, dict) else {}
    reasons = []
    raw_status = str(entry.get("status") or "").lower()
    if raw_status == "stale":
        reasons.append(_reason("entry_stale",
                               "记忆状态为 stale，需要复验或重新适配"))
    if raw_status == "ported":
        reasons.append(_reason("ported_needs_revalidation",
                               "ported 适配器尚未在新契约下真实复验"))
    comp = entry.get("compatibility") or {}
    if isinstance(comp, dict):
        os_values = comp.get("os")
        if isinstance(os_values, str):
            os_values = [os_values]
        if os_values and context.get("os") is not None and \
                _norm_token(context.get("os")) not in {_norm_token(x) for x in os_values}:
            reasons.append(_reason("os_changed",
                                   "当前系统 %r 不在已验证系统 %r 中"
                                   % (context.get("os"), os_values)))
        dpi_values = comp.get("dpi")
        if isinstance(dpi_values, (str, int, float)):
            dpi_values = [dpi_values]
        if dpi_values and context.get("dpi") is not None:
            allowed = {_norm_dpi(x) for x in dpi_values}
            if _norm_dpi(context.get("dpi")) not in allowed:
                reasons.append(_reason("dpi_changed",
                                       "当前 DPI %r 不在已验证 DPI %r 中"
                                       % (context.get("dpi"), dpi_values)))
    verified_on = entry.get("verified_on") or {}
    if not isinstance(verified_on, dict):
        verified_on = {}
    cur_ver = context.get("software_version")
    if cur_ver not in (None, ""):
        allowed = comp.get("software_versions") if isinstance(comp, dict) else None
        rng = comp.get("software_version_range") if isinstance(comp, dict) else None
        expected = verified_on.get("software_version")
        if allowed:
            if "*" not in allowed and _norm_token(cur_ver) not in {_norm_token(x) for x in allowed}:
                reasons.append(_reason("software_version_changed",
                                       "当前软件版本 %r 不在已验证版本 %r 中"
                                       % (cur_ver, allowed)))
        elif isinstance(rng, dict):
            cur_t = _version_tuple(cur_ver)
            lo = _version_tuple(rng.get("min")) if rng.get("min") else None
            hi = _version_tuple(rng.get("max")) if rng.get("max") else None
            out = False
            if cur_t is None or (lo is not None and cur_t < lo) or (
                    hi is not None and cur_t > hi):
                out = True
            if out:
                reasons.append(_reason("software_version_changed",
                                       "当前软件版本 %r 超出已验证范围 %r"
                                       % (cur_ver, rng)))
        elif expected and _norm_token(cur_ver) != _norm_token(expected):
            reasons.append(_reason("software_version_changed",
                                   "当前软件版本 %r 与已验证版本 %r 不同"
                                   % (cur_ver, expected)))
    cur_os = context.get("os")
    expected_os = verified_on.get("os")
    if cur_os not in (None, "") and expected_os not in (None, "") and \
            _norm_token(cur_os) != _norm_token(expected_os):
        reasons.append(_reason("os_changed",
                               "当前系统 %r 与已验证系统 %r 不同"
                               % (cur_os, expected_os)))
    cur_dpi = context.get("dpi")
    expected_dpi = verified_on.get("dpi")
    if cur_dpi is not None and expected_dpi is not None and \
            _norm_dpi(cur_dpi) != _norm_dpi(expected_dpi):
        reasons.append(_reason("dpi_changed",
                               "当前 DPI %r 与已验证 DPI %r 不同"
                               % (cur_dpi, expected_dpi)))
    cur_ref = (context.get("reference_sample_sha256")
               or context.get("sample_sha256"))
    entry_ref = entry.get("reference_sample_sha256")
    if not entry_ref and isinstance(entry.get("reference_sample_hashes"), dict):
        entry_ref = next(iter(entry["reference_sample_hashes"].values()), None)
    if cur_ref and entry_ref and str(cur_ref).strip() != str(entry_ref).strip():
        reasons.append(_reason("reference_sample_changed",
                               "当前参考样张 SHA 与已验证样张 SHA 不同"))
    codes = []
    for r in reasons:
        if r["code"] not in codes:
            codes.append(r["code"])
    return {
        "compatible": not reasons,
        "needs_revalidation": bool(reasons),
        "reasons": reasons,
        "reason_codes": codes,
        "checked": {
            "software_version": cur_ver,
            "os": cur_os,
            "dpi": cur_dpi,
            "reference_sample_sha256": cur_ref,
        },
    }


def mark_memory_stale(adapter_id, *, version=None, reasons, memory_roots=None,
                      root=None):
    """Mark a local memory entry stale, preserving prior verification history."""
    target = Path(root) if root else local_memory_root(memory_roots)
    payload = _read_index_payload(target)
    match = None
    for row in payload["entries"]:
        if str(row.get("adapter_id")) != str(adapter_id):
            continue
        if version is not None and str(row.get("version") or "") != str(version):
            continue
        match = row
        break
    if match is None:
        return None
    now = _now()
    normalized = []
    for reason in reasons or []:
        if isinstance(reason, dict):
            normalized.append({"code": reason.get("code") or "stale",
                               "message": reason.get("message") or ""})
        elif reason:
            normalized.append({"code": "stale", "message": str(reason)})
    if not normalized:
        normalized = [{"code": "stale", "message": "需要复验"}]
    previous = match.get("status")
    match["previous_status"] = previous
    match["status"] = "stale"
    match["stale_at"] = now
    match["stale_reasons"] = normalized
    match.setdefault("status_history", []).append({
        "at": now, "from": previous, "to": "stale",
        "reasons": copy.deepcopy(normalized),
    })
    _write_index_payload(target, payload)
    out = copy.deepcopy(match)
    out["source"] = "local"
    out["_root"] = str(target.resolve())
    return out


def _append_verification_history(row, record):
    row.setdefault("verification_history", []).append(record)


def revalidate_memory(entry_or_id, *, version=None, memory_roots=None, root=None,
                      requirement=None, context=None, out_dir=None,
                      require_review=True, verified_by=None, adapter_override=None):
    """Run the real adapter and re-establish verified state (or keep stale)."""
    from .screenshot_adapters import run_adapter

    roots = normalize_roots(memory_roots) if memory_roots is not None else None
    if isinstance(entry_or_id, dict):
        entry = copy.deepcopy(entry_or_id)
    else:
        entry = find_adapter(entry_or_id, version=version, roots=roots)
        if entry is None:
            raise KeyError("找不到要复验的适配器：%s@%s"
                           % (entry_or_id, version or "任意版本"))
    adapter_id = entry.get("adapter_id")
    adapter_version = entry.get("version")
    target = Path(root) if root else (
        Path(entry["_root"]) if entry.get("source") == "local" and entry.get("_root")
        else local_memory_root(memory_roots))
    out_dir = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(
        prefix="lab-report-revalidate-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx = dict(entry.get("params") or {}) if isinstance(entry.get("params"), dict) else {}
    if isinstance(context, dict):
        ctx.update(copy.deepcopy(context))
    req = dict(requirement or {})
    req.setdefault("software_id", entry.get("software_id"))
    req.setdefault("scene", entry.get("scene"))
    req.setdefault("layout", entry.get("layout"))
    req.setdefault("part_id", req.get("part_id") or "")
    req.setdefault("slot", req.get("slot") or "")
    if adapter_override is not None:
        descriptor = copy.deepcopy(adapter_override)
    else:
        descriptor = resolve_adapter_descriptor(entry)
    started = _now()
    result = run_adapter(descriptor, req, ctx, out_dir,
                         require_review=require_review)
    now = _now()
    record = {
        "at": now,
        "ok": bool(result.get("ok")),
        "error_code": result.get("error_code"),
        "error": result.get("error"),
        "software_version": ctx.get("software_version") or result.get("software_version"),
        "os": ctx.get("os") or result.get("os"),
        "dpi": ctx.get("dpi") if ctx.get("dpi") is not None else result.get("dpi"),
        "evidence": result.get("evidence"),
        "out_dir": str(out_dir),
        "started_at": started,
    }
    if result.get("ok"):
        payload = _read_index_payload(target)
        row = None
        for candidate in payload["entries"]:
            if str(candidate.get("adapter_id")) != str(adapter_id):
                continue
            if version is not None and str(candidate.get("version") or "") != str(version):
                continue
            row = candidate
            break
        if row is None:
            return {"ok": False, "error_code": "candidate_not_found",
                    "error": "本地记忆索引中没有该适配器条目",
                    "adapter_result": result, "record": record}
        if row.get("status") == "ported":
            return {"ok": False, "error_code": "ported_needs_explicit_promotion",
                    "error": "ported 适配器需按新契约复验后显式升级，不能由普通复验直接覆盖",
                    "adapter_result": result, "record": record}
        previous = row.get("status")
        row["status"] = "verified"
        row["verified_at"] = now
        row["verified_by"] = str(verified_by or "").strip() or row.get("verified_by")
        row.setdefault("verified_on", {})
        for key, value in (("software_version", record["software_version"]),
                           ("os", record["os"]), ("dpi", record["dpi"])):
            if value is not None:
                row["verified_on"][key] = value
        row["last_revalidated_at"] = now
        row["last_revalidation"] = record
        row["previous_status"] = previous
        row["stale_reasons"] = []
        row["stale_at"] = None
        _append_verification_history(row, {
            "at": now, "kind": "revalidation", "from": previous, "to": "verified",
            "verified_by": row.get("verified_by"), "record": record,
        })
        row.setdefault("status_history", []).append({
            "at": now, "from": previous, "to": "verified", "kind": "revalidation",
        })
        _write_index_payload(target, payload)
        out = copy.deepcopy(row)
        out["source"] = "local"
        out["_root"] = str(target.resolve())
        return {"ok": True, "revalidated": True, "entry": out,
                "adapter_result": result, "record": record}
    # Failure: local entries become/stay stale; never silently fall back.
    updated = mark_memory_stale(
        adapter_id, version=version, reasons=[{
            "code": "revalidation_failed",
            "message": "%s: %s" % (result.get("error_code"), result.get("error")),
        }], memory_roots=memory_roots, root=root)
    return {"ok": False, "revalidated": False,
            "error_code": result.get("error_code") or "revalidation_failed",
            "error": result.get("error") or "复验失败",
            "next_actions": result.get("next_actions") or [],
            "adapter_result": result, "record": record,
            "entry": updated or entry}


def resolve_adapter_descriptor(entry):
    """Turn a memory entry into an adapter descriptor with paths resolved."""
    if not isinstance(entry, dict):
        raise ValueError("记忆条目必须是对象")
    root = Path(entry.get("_root") or ".")
    desc = copy.deepcopy(entry)
    # Never leak store-only keys into adapter invocation.
    for key in ("_root", "source", "status", "reference_samples", "samples",
                "memory_md", "verified_at", "verified_on", "provenance",
                "known_limitations", "description", "scene_label", "software_label"):
        desc.pop(key, None)
    adapter_dir = desc.get("adapter_dir")
    if adapter_dir:
        p = Path(str(adapter_dir))
        desc["adapter_dir"] = str(p if p.is_absolute() else (root / p).resolve())
    entry_value = desc.get("entry")
    if entry_value and not desc.get("command"):
        p = Path(str(entry_value))
        if not p.is_absolute():
            base = (Path(desc["adapter_dir"]) if desc.get("adapter_dir")
                    else root)
            if desc.get("adapter_dir") and (root / p).is_file():
                # Some entries keep entry relative to the memory root.
                desc["entry"] = str((root / p).resolve())
                desc["adapter_dir"] = str((root / p).resolve().parent)
            else:
                desc["entry"] = str((base / p).resolve())
                desc.setdefault("adapter_dir", str(base))
    return desc


def resolve_sample_paths(entry):
    """Return absolute paths for an entry's reference samples."""
    root = Path(entry.get("_root") or ".")
    out = []
    for key in ("reference_samples", "samples"):
        value = entry.get(key)
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            continue
        for item in value:
            if not isinstance(item, str) or not item.strip():
                continue
            p = Path(item)
            out.append(str(p if p.is_absolute() else (root / p).resolve()))
    return out


def memory_card(entry):
    """Build a user-facing memory card (dict + readable card_text)."""
    source = str(entry.get("source") or "local")
    status = str(entry.get("status") or "candidate")
    samples = resolve_sample_paths(entry)
    verified_on = entry.get("verified_on") or {}
    if not isinstance(verified_on, dict):
        verified_on = {}
    limitations = entry.get("known_limitations") or []
    if isinstance(limitations, str):
        limitations = [limitations]
    card = {
        "adapter_id": entry.get("adapter_id"),
        "source": source,
        "source_label": SOURCE_LABELS.get(source, source),
        "software_id": entry.get("software_id"),
        "software_label": entry.get("software_label") or entry.get("software_id"),
        "scene": entry.get("scene"),
        "scene_label": entry.get("scene_label") or entry.get("scene"),
        "layout": entry.get("layout"),
        "version": entry.get("version"),
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "verified_at": entry.get("verified_at"),
        "verified_on": {
            "software_version": verified_on.get("software_version"),
            "os": verified_on.get("os"),
            "dpi": verified_on.get("dpi"),
        },
        "reference_samples": samples,
        "known_limitations": list(limitations),
        "description": entry.get("description") or "",
    }
    lines = [
        "来源：%s" % card["source_label"],
        "软件：%s" % card["software_label"],
        "场景：%s" % card["scene_label"],
        "适配器：%s（版本 %s）" % (card["adapter_id"], card["version"] or "未标注"),
        "状态：%s" % card["status_label"],
        "验证时间：%s" % (card["verified_at"] or "未记录"),
    ]
    if card["verified_on"].get("software_version"):
        lines.append("验证软件版本：%s" % card["verified_on"]["software_version"])
    if samples:
        lines.append("参考样张：%s" % "；".join(samples))
    if limitations:
        lines.append("已知限制：%s" % "；".join(str(x) for x in limitations))
    card["card_text"] = "\n".join(lines)
    return card


def memory_cards(entries):
    return [memory_card(e) for e in entries]


def candidate_payload(entries):
    """JSON-friendly candidate list for a requirement (cards + provenance)."""
    out = []
    for entry in entries:
        card = memory_card(entry)
        card["_entry"] = entry
        out.append(card)
    return out
