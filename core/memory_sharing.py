# -*- coding: utf-8 -*-
"""Shared memory publication, sanitisation, export/import (ticket 08).

Publishing is never automatic: ``publish_to_shared`` returns a preview and
requires an explicit ``user_confirmed=True`` before touching the shared root.
Sanitisation rejects local absolute paths, account identifiers and personal
data instead of silently writing them into the skill repository/distribution.
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil

from .screenshot_memory import (
    find_adapter,
    load_entries,
    local_memory_root,
    memory_card,
    normalize_roots,
    resolve_adapter_descriptor,
)

SHARING_SCHEMA_VERSION = 1

LEAK_PATTERNS = [
    (re.compile(r"(?i)\b[a-z]:[\\/]"), "Windows 绝对路径"),
    (re.compile(r"\\\\[^\\\s]+\\"), "UNC 路径"),
    (re.compile(r"(?i)(?:/users/|/home/|/root/)"), "用户目录绝对路径"),
    (re.compile(r"(?i)\bwxid_[a-z0-9_]+"), "账号标识"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "疑似邮箱/账号"),
]


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha_file(path):
    return _sha_bytes(Path(path).read_bytes())


def _find_leaks(data):
    """Return labels for sensitive patterns in text or bytes."""
    if isinstance(data, bytes):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1", errors="ignore")
    else:
        text = str(data)
    found = []
    for pattern, label in LEAK_PATTERNS:
        if pattern.search(text):
            found.append(label)
    return sorted(set(found))


def _scan_or_raise(data, label):
    leaks = _find_leaks(data)
    if leaks:
        raise ValueError("共享发布脱敏失败：%s 含疑似敏感信息（%s）；请先脱敏后再确认发布"
                         % (label, "、".join(leaks)))


def _slug(value):
    text = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "adapter")).strip("_-")
    return text[:80] or "adapter"


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def _safe_relative(path):
    p = Path(str(path))
    if p.is_absolute() or ".." in p.parts:
        raise ValueError("包内路径非法（必须是包内相对路径）：%r" % path)
    return p.as_posix()


def _copy_adapter_files(entry, memory_roots=None):
    """Collect adapter source files as package-relative bytes and rewrite entry."""
    roots = normalize_roots(memory_roots) if memory_roots is not None else None
    desc = resolve_adapter_descriptor(entry)
    if not desc.get("entry"):
        raise ValueError("共享发布要求适配器有可复制的 entry 脚本/配方文件；command 不适合作可移植发布")
    src_entry = Path(desc["entry"])
    if not src_entry.is_file():
        raise FileNotFoundError("适配器入口不存在：%s" % src_entry)
    root = Path(entry.get("_root") or ".")
    if entry.get("source") == "local" or entry.get("_root"):
        try:
            src_entry.resolve().relative_to(root.resolve())
        except ValueError:
            raise ValueError("适配器入口不在其记忆根目录内，拒绝发布：%s" % src_entry)
    slug = _slug(entry.get("adapter_id"))
    pkg_dir = "adapters/%s" % slug
    adapter_dir = Path(desc.get("adapter_dir") or src_entry.parent)
    files = {}
    if adapter_dir.resolve() == root.resolve() or adapter_dir == src_entry.parent:
        # Copy the adapter's own directory when it is a dedicated subfolder;
        # otherwise only the entry file.
        try:
            rel_dir = adapter_dir.resolve().relative_to(root.resolve())
        except ValueError:
            rel_dir = None
        if rel_dir is not None and str(rel_dir) not in (".", ""):
            for p in sorted(adapter_dir.rglob("*")):
                if not p.is_file():
                    continue
                rel = p.relative_to(adapter_dir)
                if any(part in ("__pycache__", ".git", ".svn") for part in rel.parts):
                    continue
                if p.suffix.lower() in (".pyc", ".pyo"):
                    continue
                if p.stat().st_size > 2 * 1024 * 1024:
                    raise ValueError("适配器目录内文件过大，拒绝共享发布：%s" % rel)
                data = p.read_bytes()
                if p.suffix.lower() in (".py", ".json", ".md", ".txt", ".yaml", ".yml",
                                        ".toml", ".ini", ".cfg", ".js", ".ts"):
                    _scan_or_raise(data, "%s/%s" % (pkg_dir, rel.as_posix()))
                files["%s/%s" % (pkg_dir, rel.as_posix())] = data
            pkg_entry = src_entry.resolve().relative_to(adapter_dir.resolve()).as_posix()
        else:
            data = src_entry.read_bytes()
            _scan_or_raise(data, "%s/%s" % (pkg_dir, src_entry.name))
            files["%s/%s" % (pkg_dir, src_entry.name)] = data
            pkg_entry = src_entry.name
    else:
        data = src_entry.read_bytes()
        _scan_or_raise(data, "%s/%s" % (pkg_dir, src_entry.name))
        files["%s/%s" % (pkg_dir, src_entry.name)] = data
        pkg_entry = src_entry.name
    return files, pkg_dir, pkg_entry


def _sanitize_history(entry):
    out = []
    for item in entry.get("verification_history") or []:
        if not isinstance(item, dict):
            continue
        clean = {k: copy.deepcopy(item[k]) for k in
                 ("at", "kind", "verified_by", "report_sha256", "from", "to")
                 if k in item and not isinstance(item.get(k), dict)}
        if "record" in item and isinstance(item["record"], dict):
            rec = item["record"]
            clean["record"] = {k: copy.deepcopy(rec[k]) for k in
                               ("at", "ok", "error_code", "software_version", "os", "dpi")
                               if k in rec}
        out.append(clean)
    return out


def _prepare_payload(entry, memory_roots=None, include_samples=True):
    """Build sanitized package bytes/entry; never writes to disk."""
    if not isinstance(entry, dict):
        raise ValueError("记忆条目必须是对象")
    if entry.get("status") != "verified" and entry.get("status") != "candidate":
        raise ValueError("只有 verified（或待导出的 candidate）记忆可以做共享/导出准备；"
                         "当前状态：%r" % entry.get("status"))
    if entry.get("adapter_kind") == "declarative_recipe":
        raise ValueError("内联 recipe 暂只支持本机登记；尚未实现可脱敏的共享打包")
    files, pkg_dir, pkg_entry = _copy_adapter_files(entry, memory_roots)
    clean = {
        k: copy.deepcopy(entry[k]) for k in (
            "adapter_id", "adapter_kind", "software_id", "software_label",
            "scene", "scene_label", "layout", "version", "status",
            "verified_at", "verified_by", "verified_on", "compatibility",
            "known_limitations", "description", "parameters", "param_schema",
            "reference_sample_sha256", "reference_sample_hashes",
            "verification_report_sha256",
        ) if k in entry
    }
    clean["adapter_dir"] = pkg_dir
    clean["entry"] = pkg_entry
    clean["verification_history"] = _sanitize_history(entry)
    clean["provenance"] = {}
    for k in ("derived_from", "base_version", "derived_at", "base_source"):
        if isinstance(entry.get("provenance"), dict) and k in entry["provenance"]:
            clean["provenance"][k] = copy.deepcopy(entry["provenance"][k])
    if not clean["provenance"]:
        clean["provenance"] = {"published_at": _now()}
    # Samples: copy bytes, rewrite paths to relative package paths.
    samples = {}
    sample_paths = entry.get("reference_samples") or []
    if isinstance(sample_paths, str):
        sample_paths = [sample_paths]
    rewritten = []
    if include_samples:
        used = set()
        entry_root = Path(entry.get("_root") or ".")
        for raw in sample_paths:
            p = Path(str(raw))
            if not p.is_absolute():
                p = (entry_root / p).resolve()
            if not p.is_file():
                continue
            name = p.name
            base = name
            i = 1
            while name in used:
                name = "%s_%d%s" % (p.stem, i, p.suffix)
                i += 1
            used.add(name)
            data = p.read_bytes()
            _scan_or_raise(data, "samples/%s" % name)
            samples["samples/" + name] = data
            rewritten.append("samples/" + name)
    if rewritten:
        clean["reference_samples"] = rewritten
    else:
        clean.pop("reference_samples", None)
    files.update(samples)
    _scan_or_raise(json.dumps(clean, ensure_ascii=False, default=str),
                   "index entry %s" % clean.get("adapter_id"))
    card = memory_card(dict(clean, _root=""))
    memory_md = "\n".join([
        "# 截图记忆：%s" % clean.get("adapter_id"),
        "",
        "软件：%s" % (clean.get("software_label") or clean.get("software_id")),
        "场景：%s" % (clean.get("scene_label") or clean.get("scene")),
        "布局：%s" % clean.get("layout"),
        "适配器版本：%s" % clean.get("version"),
        "状态：%s" % clean.get("status"),
        "验证时间：%s" % (clean.get("verified_at") or "未记录"),
        "",
        "## 说明",
        "",
        str(clean.get("description") or ""),
        "",
        "## 已知限制",
        "",
        "\n".join("- %s" % x for x in (clean.get("known_limitations") or [])),
        "",
        "## 入口",
        "",
        "`%s/%s`" % (clean["adapter_dir"], clean["entry"]),
        "",
    ])
    _scan_or_raise(memory_md, "memory.md")
    files["memory.md"] = memory_md.encode("utf-8")
    return {"entry": clean, "files": files, "samples": samples, "memory_md": memory_md}


def preview_publication(entry_or_id, *, version=None, memory_roots=None,
                        include_samples=True):
    roots = normalize_roots(memory_roots) if memory_roots is not None else None
    entry = (entry_or_id if isinstance(entry_or_id, dict)
             else find_adapter(entry_or_id, version=version, roots=roots))
    if entry is None:
        raise KeyError("找不到要发布的适配器：%s" % entry_or_id)
    if entry.get("status") != "verified":
        raise ValueError("只有 verified 的适配器可以写入共享库；当前：%r"
                         % entry.get("status"))
    payload = _prepare_payload(entry, roots, include_samples=include_samples)
    return {
        "adapter_id": payload["entry"].get("adapter_id"),
        "version": payload["entry"].get("version"),
        "entry": payload["entry"],
        "files": sorted(payload["files"]),
        "requires_user_confirmation": True,
        "shared_write_performed": False,
    }


def _load_index(root):
    path = Path(root) / "index.json"
    if not path.is_file():
        return {"schema_version": SHARING_SCHEMA_VERSION, "entries": []}
    payload = _read_json(path)
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        raise ValueError("共享记忆索引格式无效：%s" % path)
    return payload


def _save_index(root, payload):
    _write_json(Path(root) / "index.json", payload)


def publish_to_shared(entry_or_id, shared_root, *, version=None,
                      memory_roots=None, user_confirmed=False,
                      include_samples=True):
    """Publish one verified adapter to shared memory only with user confirmation."""
    roots = normalize_roots(memory_roots) if memory_roots is not None else None
    entry = (entry_or_id if isinstance(entry_or_id, dict)
             else find_adapter(entry_or_id, version=version, roots=roots))
    if entry is None:
        raise KeyError("找不到要发布的适配器：%s" % entry_or_id)
    if entry.get("status") != "verified":
        return {"ok": False, "published": False,
                "error_code": "only_verified_can_publish",
                "error": "只有 verified 的适配器可以发布到共享库；当前：%r"
                         % entry.get("status")}
    preview = preview_publication(
        entry, version=entry.get("version"), memory_roots=roots,
        include_samples=include_samples)
    if not user_confirmed:
        return {
            "ok": False, "published": False,
            "error_code": "user_confirmation_required",
            "needs_user_confirmation": True,
            "message": "共享发布需要用户明确确认；先向用户展示 preview，确认后再传 user_confirmed=True",
            "preview": preview,
        }
    shared_root = Path(shared_root).expanduser().resolve()
    payload = _prepare_payload(entry, roots, include_samples=include_samples)
    index = _load_index(shared_root)
    clean = payload["entry"]
    for row in index["entries"]:
        if (row.get("adapter_id") == clean.get("adapter_id")
                and str(row.get("version") or "") == str(clean.get("version") or "")):
            return {"ok": False, "published": False,
                    "error_code": "already_published",
                    "error": "共享库中已存在同 adapter_id+version：%s@%s"
                             % (clean.get("adapter_id"), clean.get("version"))}
    # Write payload files first, then the index entry (so index never points
    # at missing files).
    written = []
    for rel, data in payload["files"].items():
        target = shared_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        written.append(rel)
    index["entries"].append(clean)
    _save_index(shared_root, index)
    pub_dir = shared_root / "publications" / _slug(
        "%s@%s" % (clean.get("adapter_id"), clean.get("version")))
    _write_json(pub_dir / "manifest.json", {
        "schema_version": SHARING_SCHEMA_VERSION,
        "adapter_id": clean.get("adapter_id"), "version": clean.get("version"),
        "published_at": _now(), "user_confirmed": True,
        "files": sorted(written), "entry": clean,
    })
    return {"ok": True, "published": True, "shared_root": str(shared_root),
            "entry": clean, "published_files": sorted(written),
            "manifest": str(pub_dir / "manifest.json")}


def export_memory_package(entry_or_id, out_dir, *, version=None,
                          memory_roots=None, include_samples=True):
    """Export one sanitized adapter package with checksums (no network/cloud)."""
    roots = normalize_roots(memory_roots) if memory_roots is not None else None
    entry = (entry_or_id if isinstance(entry_or_id, dict)
             else find_adapter(entry_or_id, version=version, roots=roots))
    if entry is None:
        raise KeyError("找不到要导出的适配器：%s" % entry_or_id)
    payload = _prepare_payload(entry, roots, include_samples=include_samples)
    out_dir = Path(out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    files = dict(payload["files"])
    index = {"schema_version": SHARING_SCHEMA_VERSION,
             "entries": [payload["entry"]]}
    files["index.json"] = (json.dumps(index, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    manifest = {
        "schema_version": SHARING_SCHEMA_VERSION,
        "kind": "screenshot-memory-export",
        "exported_at": _now(),
        "adapter_id": payload["entry"].get("adapter_id"),
        "version": payload["entry"].get("version"),
        "files": [],
    }
    written = []
    for rel, data in sorted(files.items()):
        rel_safe = _safe_relative(rel)
        target = out_dir / rel_safe
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        manifest["files"].append({"path": rel_safe, "sha256": _sha_bytes(data),
                                  "bytes": len(data)})
        written.append(rel_safe)
    _write_json(out_dir / "manifest.json", manifest)
    return {"ok": True, "export_dir": str(out_dir), "files": written,
            "manifest": str(out_dir / "manifest.json"),
            "entry": payload["entry"]}


def _verify_manifest(bundle_dir):
    bundle_dir = Path(bundle_dir).expanduser().resolve()
    manifest_path = bundle_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError("导入包缺少 manifest.json：%s" % manifest_path)
    manifest = _read_json(manifest_path)
    if manifest.get("schema_version") != SHARING_SCHEMA_VERSION:
        raise ValueError("不支持的导出包 schema_version：%r" % manifest.get("schema_version"))
    for item in manifest.get("files") or []:
        rel = _safe_relative(item.get("path"))
        p = bundle_dir / rel
        if not p.is_file():
            raise ValueError("导入包文件缺失：%s" % rel)
        if _sha_file(p) != item.get("sha256"):
            raise ValueError("导入包校验和不匹配：%s" % rel)
    return bundle_dir, manifest


def import_memory_package(bundle_dir, *, memory_roots=None, target_root=None,
                          accept_verified=False):
    """Import a package into local memory; untrusted verified stays candidate."""
    bundle_dir, manifest = _verify_manifest(bundle_dir)
    index = _read_json(bundle_dir / "index.json")
    entries = index.get("entries") if isinstance(index, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("导入包 index.json 没有有效条目")
    if target_root is None:
        target_root = local_memory_root(memory_roots)
    target_root = Path(target_root).expanduser().resolve()
    payload = _load_index(target_root)
    imported, errors = [], []
    manifest_files = {_safe_relative(item.get("path")) for item in
                      manifest.get("files") or []}
    for raw in entries:
        entry = copy.deepcopy(raw)
        adapter_id = entry.get("adapter_id")
        version = entry.get("version")
        if any(r.get("adapter_id") == adapter_id
               and str(r.get("version") or "") == str(version or "")
               for r in payload["entries"]):
            errors.append("本地已存在同版本适配器：%s@%s" % (adapter_id, version))
            continue
        entry_errors = []
        adapter_prefix = (
            _safe_relative(entry.get("adapter_dir")).rstrip("/") + "/"
            if entry.get("adapter_dir") else "")
        entry_rel = (
            _safe_relative(adapter_prefix + str(entry.get("entry") or ""))
            if entry.get("entry") else "")
        if entry_rel and (entry_rel not in manifest_files
                          or not (bundle_dir / entry_rel).is_file()):
            entry_errors.append("导入包缺少适配器入口：%s" % entry_rel)
        for rel in entry.get("reference_samples") or []:
            rel_safe = _safe_relative(rel)
            if rel_safe not in manifest_files or not (bundle_dir / rel_safe).is_file():
                entry_errors.append("导入包缺少参考样张：%s" % rel_safe)
        if entry_errors:
            errors.extend(entry_errors)
            continue
        original_status = entry.get("status")
        if original_status == "verified" and not accept_verified:
            entry["status"] = "candidate"
            entry.setdefault("provenance", {})["imported_status"] = "verified"
            entry["provenance"]["imported_verified_requires_confirmation"] = True
        elif original_status == "verified" and accept_verified:
            if not entry.get("verified_at") or not entry.get("verified_on"):
                entry["status"] = "candidate"
                entry.setdefault("provenance", {})["imported_status"] = "verified"
            else:
                entry["status"] = "verified"
        else:
            entry["status"] = original_status or "candidate"
        # Copy declared bundle files into local memory under a unique dir.
        slug = _slug(adapter_id)
        local_dir = "imports/%s" % slug
        files_to_copy = []
        if adapter_prefix:
            for rel in sorted(manifest_files):
                if rel.startswith(adapter_prefix):
                    files_to_copy.append((rel, "%s/%s" % (
                        local_dir, rel[len(adapter_prefix):])))
        for rel in entry.get("reference_samples") or []:
            files_to_copy.append((rel, "samples/%s/%s" % (slug, Path(rel).name)))
        for src_rel, dst_rel in files_to_copy:
            src = bundle_dir / _safe_relative(src_rel)
            data = src.read_bytes()
            _scan_or_raise(data, "导入包 %s" % src_rel)
            dst = target_root / dst_rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
        if entry.get("entry"):
            entry["adapter_dir"] = local_dir
        if entry.get("reference_samples"):
            entry["reference_samples"] = [
                "samples/%s/%s" % (slug, Path(rel).name)
                for rel in entry["reference_samples"]]
        entry.setdefault("provenance", {})["imported_at"] = _now()
        entry["provenance"]["bundle_adapter_id"] = manifest.get("adapter_id")
        payload["entries"].append(entry)
        imported.append({"adapter_id": adapter_id, "version": version,
                         "status": entry["status"],
                         "original_status": original_status})
    if errors:
        return {"ok": False, "imported": imported, "errors": errors,
                "target_root": str(target_root)}
    _save_index(target_root, payload)
    return {"ok": True, "imported": imported, "count": len(imported),
            "target_root": str(target_root),
            "accept_verified": bool(accept_verified)}
