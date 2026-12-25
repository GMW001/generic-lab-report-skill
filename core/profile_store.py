# -*- coding: utf-8 -*-
"""Local, versioned user/template profiles. Never writes into the skill directory."""
import json
import os
from pathlib import Path
import re
import shutil
import tempfile


def default_profiles_root():
    """Per-user data directory; never the skill install directory or repo."""
    override = os.environ.get("LAB_REPORT_PROFILES_ROOT")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        return Path(base) / "lab-report-skill" / "profiles"
    base = os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    return Path(base) / "lab-report-skill" / "profiles"


class ProfileStore:
    def __init__(self, root):
        self.root = Path(root)
        self.index_path = self.root / "index.json"

    def _read_json(self, path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def _write_json(self, path, data):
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

    def load_index(self):
        if not self.index_path.exists():
            return []
        return self._read_json(self.index_path)

    def find(self, fingerprint=None, course=None, report_type=None):
        rows = self.load_index()
        return [r for r in rows
                if (fingerprint is None or r.get("structure_fingerprint") == fingerprint)
                and (course is None or r.get("course") == course)
                and (report_type is None or r.get("report_type") == report_type)]

    def get_entry(self, profile_id):
        for row in self.load_index():
            if row.get("id") == profile_id:
                return row
        return None

    def save_profile(self, profile_id, manifest, artifacts):
        """Write JSON artifacts + manifest atomically enough for local use."""
        folder = self.root / profile_id
        for name, payload in artifacts.items():
            self._write_json(folder / (name + ".json"), payload)
        entry = dict(manifest)
        entry["id"] = profile_id
        self._write_json(folder / "manifest.json", entry)
        rows = [r for r in self.load_index() if r.get("id") != profile_id]
        rows.append(entry)
        self._write_json(self.index_path, rows)
        return folder

    def load_profile(self, profile_id):
        folder = self.root / profile_id
        if not folder.is_dir():
            raise FileNotFoundError("档案不存在：%s" % profile_id)
        out = {}
        for path in sorted(folder.glob("*.json")):
            out[path.stem] = self._read_json(path)
        return out

    def update_artifact(self, profile_id, name, payload):
        folder = self.root / profile_id
        if not folder.is_dir():
            raise FileNotFoundError("档案不存在：%s" % profile_id)
        path = folder / (name + ".json")
        self._write_json(path, payload)
        return path

    def delete_profile(self, profile_id):
        """Remove one profile folder and its index entry (no trash/rollback)."""
        entry = self.get_entry(profile_id)
        if entry is None:
            raise KeyError("档案不存在：%s" % profile_id)
        root = self.root.resolve()
        folder = (self.root / profile_id).resolve()
        try:
            folder.relative_to(root)
        except ValueError:
            raise ValueError("拒绝删除档案目录之外的路径：%s" % profile_id)
        if folder == root:
            raise ValueError("拒绝删除整个档案根目录")
        if folder.exists():
            shutil.rmtree(folder)
        history = self._history_root(profile_id)
        if history.exists():
            shutil.rmtree(history)
        rows = [r for r in self.load_index() if r.get("id") != profile_id]
        self._write_json(self.index_path, rows)
        return entry

    def _history_root(self, profile_id):
        return self.root / "_history" / profile_id

    def backup_profile(self, profile_id):
        """Snapshot the current profile into _history/<id>/v<profile_version>."""
        folder = self.root / profile_id
        manifest_path = folder / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError("档案 manifest 不存在：%s" % profile_id)
        manifest = self._read_json(manifest_path)
        version = int(manifest.get("profile_version") or 1)
        history = self._history_root(profile_id) / ("v%d" % version)
        if history.exists():
            shutil.rmtree(history)
        history.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(folder, history)
        return str(history)

    def list_history(self, profile_id):
        root = self._history_root(profile_id)
        if not root.is_dir():
            return []
        versions = []
        for child in root.iterdir():
            if child.is_dir() and re.fullmatch(r"v\d+", child.name):
                versions.append(int(child.name[1:]))
        return sorted(versions)

    def rollback_profile(self, profile_id, version):
        """Restore an archived snapshot into the live profile slot and index."""
        src = self._history_root(profile_id) / ("v%d" % int(version))
        if not src.is_dir():
            raise FileNotFoundError("历史版本不存在：%s v%s" % (profile_id, version))
        dest = self.root / profile_id
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest)
        manifest = self._read_json(dest / "manifest.json")
        manifest["id"] = profile_id
        self._write_json(dest / "manifest.json", manifest)
        rows = [r for r in self.load_index() if r.get("id") != profile_id]
        rows.append(manifest)
        self._write_json(self.index_path, rows)
        return manifest
