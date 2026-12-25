# -*- coding: utf-8 -*-
"""Flowchart asset helpers built on the migrated standard flowchart engine."""
import shutil
from pathlib import Path
import subprocess
import sys

_CORE_DIR = Path(__file__).resolve().parent
_FLOWCHART = _CORE_DIR / "flowchart.py"


def _run(args):
    proc = subprocess.run([sys.executable, str(_FLOWCHART)] + args,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "flowchart engine failed").strip())
    return proc.stdout


def render_flowchart(spec_path, svg_path=None, png_path=None, scale=2.0):
    """Render a flowchart spec to SVG and/or PNG with the migrated engine."""
    spec_path = Path(spec_path)
    if not spec_path.is_file():
        raise FileNotFoundError("流程图 spec 不存在：%s" % spec_path)
    args = ["--spec", str(spec_path)]
    if svg_path:
        Path(svg_path).parent.mkdir(parents=True, exist_ok=True)
        args += ["--svg", str(svg_path)]
    if png_path:
        Path(png_path).parent.mkdir(parents=True, exist_ok=True)
        args += ["--png", str(png_path), "--scale", str(scale)]
    if not svg_path and not png_path:
        raise ValueError("至少提供 svg_path 或 png_path")
    output = _run(args)
    return {
        "spec": str(spec_path),
        "svg": str(svg_path) if svg_path else None,
        "png": str(png_path) if png_path else None,
        "stdout": output.strip(),
    }


def embed_flowchart(docx_path, contract, part_id, spec_path, out_path=None):
    """Embed the editable VML flowchart into one table-cell part.

    The source docx is left unchanged unless out_path equals docx_path.
    Returns a small manifest. Body-paragraph targets are not supported yet.
    """
    parts = {p["id"]: p for p in contract.get("parts", [])}
    if part_id not in parts:
        raise KeyError("part id 不存在：%s" % part_id)
    locator = parts[part_id].get("locator", {})
    if locator.get("kind") != "table_cell":
        raise ValueError("流程图嵌入目前只支持 table_cell 定位")
    spec_path = Path(spec_path)
    if not spec_path.is_file():
        raise FileNotFoundError("流程图 spec 不存在：%s" % spec_path)
    source = Path(docx_path)
    target = Path(out_path) if out_path else source
    if source.resolve() != target.resolve():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    # flowchart.py's table/row/tc arguments are 1-based; contract locators are 0-based.
    output = _run([
        "--spec", str(spec_path), "--embed", str(target),
        "--table", str(locator["table"] + 1),
        "--row", str(locator["row"] + 1),
        "--tc", str(locator["cell"] + 1),
    ])
    return {
        "docx": str(target),
        "part_id": part_id,
        "locator": locator,
        "stdout": output.strip(),
    }
