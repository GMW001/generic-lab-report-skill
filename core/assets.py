# -*- coding: utf-8 -*-
"""Flowchart asset helpers built on the migrated standard flowchart engine."""
import json
import os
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


_SHAPES = {"terminal", "io", "process", "decision", "connector", "predefined"}
_ASSET_KEYWORDS = {
    "flowchart": ("流程图", "设计思想", "算法描述", "设计方案", "算法", "方案"),
    "screenshot": ("截图", "运行结果", "实验结果", "数据记录", "实验数据", "数据", "现象"),
}


def validate_flowchart_spec(spec):
    """Static sanity checks for a flowchart spec; does not draw anything."""
    errors, warnings = [], []
    if not isinstance(spec, dict):
        return {"ok": False, "errors": ["spec 顶层必须是 JSON 对象"],
                "warnings": [], "nodes": 0, "edges": 0}
    nodes = spec.get("nodes")
    edges = spec.get("edges")
    if not isinstance(nodes, list) or not nodes:
        errors.append("nodes 必须是非空数组")
        nodes = []
    if not isinstance(edges, list):
        errors.append("edges 必须是数组")
        edges = []
    ids = set()
    outgoing = {}
    indegree = {}
    for i, node in enumerate(nodes):
        if not isinstance(node, dict):
            errors.append("nodes[%d] 必须是对象" % i)
            continue
        nid = node.get("id")
        if not nid:
            errors.append("nodes[%d] 缺少 id" % i)
            continue
        if nid in ids:
            errors.append("node id 重复：%s" % nid)
        ids.add(nid)
        if node.get("shape") not in _SHAPES:
            errors.append("node %s 的 shape 无效：%r" % (nid, node.get("shape")))
        if not str(node.get("text", "")).strip():
            errors.append("node %s 缺少 text" % nid)
    for i, edge in enumerate(edges):
        if not isinstance(edge, dict):
            errors.append("edges[%d] 必须是对象" % i)
            continue
        a, b = edge.get("from"), edge.get("to")
        if a not in ids:
            errors.append("edge from 指向不存在的节点：%r" % a)
        if b not in ids:
            errors.append("edge to 指向不存在的节点：%r" % b)
        if a in ids and b in ids:
            outgoing.setdefault(a, 0)
            outgoing[a] += 1
            indegree[b] = indegree.get(b, 0) + 1
    for node in nodes:
        if isinstance(node, dict) and node.get("shape") == "decision" and outgoing.get(node.get("id"), 0) < 2:
            warnings.append("decision 节点 %s 少于两个出边，可能缺少“是/否”分支" % node.get("id"))
    for nid in sorted(ids):
        if indegree.get(nid, 0) == 0 and outgoing.get(nid, 0) == 0:
            warnings.append("节点 %s 是孤立节点，没有入边也没有出边" % nid)
    if nodes and not any(isinstance(n, dict) and n.get("shape") == "terminal" for n in nodes):
        warnings.append("没有 terminal 起止节点")
    if nodes and not any(indegree.get(n.get("id"), 0) == 0 for n in nodes if isinstance(n, dict) and n.get("id") in ids):
        warnings.append("所有节点都有入边，可能存在环、没有入口")
    # Reachability from roots (nodes with no incoming edge).
    adj = {n.get("id"): [] for n in nodes if isinstance(n, dict) and n.get("id") in ids}
    for edge in edges:
        if isinstance(edge, dict) and edge.get("from") in adj and edge.get("to") in adj:
            adj[edge["from"]].append(edge["to"])
    roots = [nid for nid in adj if indegree.get(nid, 0) == 0]
    seen = set(roots)
    stack = list(roots)
    while stack:
        cur = stack.pop()
        for nxt in adj[cur]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    for nid in sorted(set(adj) - seen):
        warnings.append("节点 %s 从入口不可达" % nid)
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "nodes": len(nodes), "edges": len(edges)}


def find_asset_targets(contract, kind):
    keywords = _ASSET_KEYWORDS.get(kind, ())
    out = []
    for p in contract.get("parts", []):
        label = " ".join([str(p.get("label", ""))] +
                         [str(x) for x in (p.get("aliases") or [])])
        score = sum(1 for kw in keywords if kw in label)
        if score:
            out.append((score, p["id"], p.get("display_no"), p.get("label")))
    out.sort(key=lambda x: (-x[0], x[1]))
    return [{"part_id": pid, "display_no": no, "label": label, "score": score}
            for score, pid, no, label in out]


def plan_assets(contract, settings, flowchart_spec=None, screenshots=None, targets=None):
    """Suggest how to satisfy screenshot/flowchart settings without pretending to run them."""
    plan = {}
    settings = settings or {}
    targets = targets or {}
    for kind in ("flowchart", "screenshot"):
        value = (settings.get(kind) or {}).get("value", "off")
        enabled = str(value).lower() in ("auto", "on", "true", "生成", "自动生成")
        explicit = targets.get(kind) if isinstance(targets, dict) else None
        candidates = explicit if explicit is not None else [
            x["part_id"] for x in find_asset_targets(contract, kind)
        ]
        valid_ids = {p["id"] for p in contract.get("parts", [])}
        bad = [pid for pid in candidates if pid not in valid_ids]
        item = {"enabled": enabled, "value": value,
                "candidates": find_asset_targets(contract, kind),
                "target_part_ids": list(candidates)}
        if not enabled:
            item["status"] = "disabled"
        elif bad:
            item["status"] = "invalid_target"
            item["message"] = "目标 part 不存在：%s" % "、".join(bad)
        elif not candidates:
            item["status"] = "needs_target"
        elif kind == "flowchart":
            if not flowchart_spec:
                item["status"] = "needs_spec"
            else:
                path = Path(flowchart_spec)
                if not path.is_file():
                    item["status"] = "missing_spec_file"
                else:
                    try:
                        spec = json.loads(path.read_text(encoding="utf-8-sig"))
                        invalid = validate_flowchart_spec(spec)
                    except Exception as exc:
                        invalid = {"ok": False, "errors": [str(exc)]}
                    if invalid["ok"]:
                        item["status"] = "ready"
                        item["provider"] = "core.assets.embed_flowchart"
                        item["flowchart_spec"] = str(path)
                    else:
                        item["status"] = "invalid_spec"
                        item["spec_errors"] = invalid["errors"]
        else:
            mode = (settings.get("screenshot_mode") or {}).get("value", "unset")
            item["mode"] = mode
            mapping = screenshots or {}
            if mode in (None, "", "unset", "auto"):
                item["status"] = "needs_mode"
                item["message"] = "先让用户选择截图方式：同软件运行截图 / 叠窗截图 / 并排截图 / 整屏截图 / 已有截图直接插入"
            elif mode == "existing_file" and not mapping:
                item["status"] = "needs_screenshot_file"
                item["message"] = "用户选择已有截图，请提供 PNG 文件路径后用 embed-png 插入"
            elif mapping:
                paths = []
                for pid in candidates:
                    val = mapping.get(pid)
                    if isinstance(val, str):
                        paths.append(val)
                    elif isinstance(val, list):
                        paths.extend(str(v) for v in val)
                item["status"] = "ready_external" if paths else "needs_provider"
                item["provider"] = "provided screenshots" if paths else None
                item["screenshot_files"] = paths
            else:
                if os.name == "nt":
                    item["status"] = "needs_capture"
                    item["provider"] = "core.screenshots.capture_window"
                    item["message"] = ("先打开/launch 目标窗口并写 recipe，再用 screenshot-apply 按 screenshot_mode 抓取并嵌入；"
                                       "也可用 screenshot-window + embed-png 手工分步")
                else:
                    item["status"] = "needs_provider"
                    item["message"] = "当前平台没有窗口截图 provider；需领域包或用户提供图片"
        plan[kind] = item
    return plan
