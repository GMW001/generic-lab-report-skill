#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Aggregate per-figure ide-run-capture outputs into a report evidence index.

Input spec (paths are relative to the spec file unless absolute):

{
  "run_id": "run-1",
  "source_files": ["project/source.py"],
  "figures": [
    {"slot": "1.", "part_id": "part_018",
     "run_json": "evidence/calc/run.json",
     "capture_json": "evidence/calc/capture_calc.json",   # optional
     "composite": "evidence/calc/fig1.png",
     "raw_ide": "evidence/calc/raw_ide_start.png",        # optional override
     "raw_app": "evidence/calc/raw_app_calc.png",          # optional override
     "visual_review": {"reviewed": true, "code_visible": true,
                        "gui_visible": true},
     "interactions": [...]                                # optional override
    }
  ],
  "cleanup": {"temp_files_removed": true, "user_files_restored": true}
}

The resulting index is consumed by lab-report-skill `completion-check --evidence`.
This tool only assembles existing evidence; it never creates screenshots or
invents exit codes/interactions.  Unreviewed GUI figures are rejected unless
--allow-unreviewed is explicitly passed (not recommended for final delivery).
"""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import sys


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _resolve(base, value):
    if isinstance(value, dict):
        value = value.get("path")
    if not value:
        return None
    p = Path(value)
    return p if p.is_absolute() else (base / p)


def _rel(path, out_dir):
    try:
        return str(Path(path).resolve().relative_to(out_dir.resolve()))
    except ValueError:
        return str(Path(path).resolve())


def _load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _file_entry(path, out_dir):
    p = Path(path)
    return {"path": _rel(p, out_dir), "sha256": _sha(p)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="汇总 run/capture JSON 为 report evidence index")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--allow-unreviewed", action="store_true")
    args = ap.parse_args(argv)
    try:
        spec_path = Path(args.spec).resolve()
        spec = _load_json(spec_path)
        base = spec_path.parent
        out = Path(args.out).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        errors, figures = [], []
        spec_figs = spec.get("figures") or []
        if not isinstance(spec_figs, list) or not spec_figs:
            raise ValueError("spec.figures 必须是非空数组")
        run_ids = []
        cleanup = None
        source_union = []
        for i, sf in enumerate(spec_figs):
            run = {}
            if sf.get("run_json"):
                run = _load_json(_resolve(base, sf["run_json"]))
            cap = {}
            if sf.get("capture_json"):
                cap = _load_json(_resolve(base, sf["capture_json"]))
            captures = (cap.get("captures") or []) or (run.get("captures") or [])
            by_role = {}
            for c in captures:
                by_role.setdefault(c.get("role"), []).append(c)

            def _pick(role, explicit):
                if explicit:
                    p = _resolve(base, explicit)
                elif by_role.get(role):
                    p = _resolve(base, by_role[role][0].get("path"))
                else:
                    p = None
                if not p or not p.is_file():
                    raise FileNotFoundError("figures[%d] 缺少 %s 文件：%r" %
                                            (i, role, explicit or role))
                return p

            comp = _resolve(base, sf.get("composite"))
            if not comp or not comp.is_file():
                raise FileNotFoundError("figures[%d] composite 不存在：%r" %
                                        (i, sf.get("composite")))
            comp_rec = {}
            for rec in (run.get("composites") or []):
                rp = _resolve(base, rec.get("path"))
                if rp and rp.is_file() and rp.resolve() == comp.resolve():
                    comp_rec = rec
                    break
            layout = sf.get("layout") or run.get("layout") or (
                "ide_plus_gui" if run.get("kind") == "gui" else "single_window")
            raw_ide = _pick("ide", sf.get("raw_ide"))
            raw_app = (_pick("app", sf.get("raw_app"))
                       if layout != "single_window" or sf.get("raw_app") or by_role.get("app")
                       else None)
            review = dict(sf.get("visual_review") or run.get("visual_review") or {})
            if comp_rec.get("single_frame") and comp_rec.get("overlap_confirmed"):
                review.setdefault("overlap_confirmed", True)
            interactions = sf.get("interactions")
            if interactions is None:
                interactions = run.get("interactions") or []
            exit_code = sf.get("exit_code", run.get("run", {}).get("exit_code"))
            observed = sf.get("exit_code_observed",
                              run.get("run", {}).get("exit_code_observed", False))
            run_id = run.get("run_id") or cap.get("run_id")
            if run_id:
                run_ids.append(run_id)
            item = {
                "slot": sf.get("slot"),
                "part_id": sf.get("part_id") or run.get("part_id"),
                "task": sf.get("task"),
                "run_id": run_id,
                "layout": layout,
                "composite": _file_entry(comp, out.parent),
                "single_frame": bool(comp_rec.get("single_frame")),
                "overlap_confirmed": bool(comp_rec.get("overlap_confirmed")),
                "overlap": comp_rec.get("overlap"),
                "raw_ide": _file_entry(raw_ide, out.parent),
                "raw_app": _file_entry(raw_app, out.parent) if raw_app else None,
                "exit_code": exit_code,
                "exit_code_observed": observed,
                "interactions": interactions,
                "visual_review": review,
            }
            if (layout != "single_window" or run.get("kind") == "gui") and (
                    not review.get("reviewed") or not review.get("code_visible")
                    or not review.get("gui_visible")
                    or (layout == "ide_plus_gui"
                        and review.get("overlap_confirmed") is not True)):
                if not args.allow_unreviewed:
                    errors.append("figures[%d] visual_review 未确认（需看真实截图后填写；"
                                  "ide_plus_gui 还需 overlap_confirmed 单帧重叠自动校验）" % i)
            figures.append(item)
            if not cleanup:
                cleanup = run.get("cleanup") or cap.get("cleanup") or None
            for sfentry in run.get("source_files") or []:
                p = _resolve(base, sfentry)
                if p and p.is_file():
                    source_union.append(p)
        # explicit source_files in spec
        for src in spec.get("source_files") or []:
            p = _resolve(base, src)
            if not p or not p.is_file():
                raise FileNotFoundError("source_files 不存在：%r" % src)
            source_union.append(p)
        source_files = []
        seen = set()
        for p in source_union:
            if p.resolve() in seen:
                continue
            seen.add(p.resolve())
            source_files.append(_file_entry(p, out.parent))
        cleanup = spec.get("cleanup") or cleanup or {}
        if cleanup.get("temp_files_removed") is not True or \
                cleanup.get("user_files_restored") is not True:
            errors.append("cleanup 必须明确 temp_files_removed=true、user_files_restored=true")
        if errors:
            print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False,
                             indent=2), file=sys.stderr)
            return 2
        layouts = {fig["layout"] for fig in figures}
        index = {
            "schema_version": 2, "kind": "gui" if layouts != {"single_window"} else "console",
            "run_id": spec.get("run_id") or (run_ids[0] if len(set(run_ids)) == 1 else None),
            "layout": next(iter(layouts)) if len(layouts) == 1 else "mixed",
            "source_files": source_files,
            "figures": figures,
            "cleanup": cleanup,
            "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        out.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        print(json.dumps(index, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False,
                         indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
