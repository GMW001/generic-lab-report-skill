# -*- coding: utf-8 -*-
"""Complete one screenshot flow using the chosen screenshot_mode."""
from pathlib import Path

from .image_embed import embed_pngs, png_size
from .screenshots import capture_recipe, capture_screen

SHOT_MODES = ("ide_plus_gui", "overlay", "single_window", "side_by_side",
              "full_screen", "existing_file")


def apply_screenshot(docx_path, contract, part_id, mode, out_path=None,
                     images=None, recipe=None, image_out=None, width_pt=280.0):
    """Capture/validate screenshot(s) and embed them into one table_cell part.

    mode is the user's screenshot_mode:
      - overlay: recipe.windows must have 2 windows; first is the program
        interface base, second is the run-result window floating on top;
      - single_window: recipe.windows must have 1 window — run the code inside
        that IDE via the recipe actions (actions may use hotkey/type_text) and
        capture the same software window containing code + its Run output;
      - side_by_side: recipe.windows must have 2 windows (editor + output);
      - full_screen: capture the primary screen;
      - existing_file: images must be the user's existing PNG path(s).
    The original docx is untouched when out_path is given.
    """
    if mode not in SHOT_MODES:
        raise ValueError("截图方式必须是 %s；当前=%r。请先让用户选择截图方式。"
                         % (" / ".join(SHOT_MODES), mode))
    if mode == "ide_plus_gui":
        bundled = Path(__file__).resolve().parent.parent / "integrations" / "ide-run-capture"
        raise ValueError(
            "ide_plus_gui 是 GUI 实拍合成模式，不能走 screenshot-apply 的单窗/叠窗抓图。"
            "推荐：用 %s --project <项目> --file <目标.py> --out-dir evidence/gui "
            "--profile <profile.json> --app-title <GUI标题> --interactions <steps.json> "
            "（先 --dry-run；详见 %s）；只有现成窗口时用 %s 采集 raw_ide/raw_app，"
            "再 compose_evidence.py → bundle_evidence.py → embed-figures → "
            "completion-check --evidence。"
            % (bundled / "scripts" / "gui-workflow.py",
               bundled / "references" / "screenshot_pipeline.md",
               bundled / "scripts" / "run_and_capture.py"))
    images = [Path(p) for p in (images or [])]
    capture = None
    if mode == "existing_file":
        if not images:
            raise ValueError("existing_file 需要提供用户已有截图路径（images）")
        shot_paths = images
    else:
        if image_out is None:
            target = Path(out_path) if out_path else Path(docx_path)
            image_out = target.with_name(target.stem + "_screenshot.png")
            while image_out.exists():
                image_out = image_out.with_name(image_out.stem + "_1.png")
        if mode == "full_screen":
            capture = capture_screen(image_out)
        else:
            if not isinstance(recipe, dict):
                raise ValueError("%s 需要提供 recipe JSON（windows 列表）" % mode)
            windows = recipe.get("windows") or []
            if mode == "single_window" and len(windows) != 1:
                raise ValueError("single_window 的 recipe.windows 必须正好 1 个窗口（代码所在的编程软件；Run 输出应在同一窗口内）")
            if mode == "side_by_side" and len(windows) != 2:
                raise ValueError("side_by_side 的 recipe.windows 必须正好 2 个窗口（编辑器+输出）")
            if mode == "overlay":
                if len(windows) != 2:
                    raise ValueError(
                        "overlay 的 recipe.windows 必须正好 2 个窗口（第 1 个程序界面底图，第 2 个运行结果浮窗）")
                recipe = dict(recipe)
                recipe["layout"] = "overlay"
            elif mode == "side_by_side":
                recipe = dict(recipe)
                recipe["layout"] = "horizontal"
            capture = capture_recipe(recipe, image_out)
        shot_paths = [Path(image_out)]
    for p in shot_paths:
        if not p.is_file():
            raise FileNotFoundError("截图文件不存在：%s" % p)
        png_size(p)  # validate PNG header + dimensions
    embedded = embed_pngs(docx_path, contract, part_id, shot_paths,
                          out_path=out_path, width_pt=width_pt)
    return {
        "mode": mode,
        "screenshots": [str(p) for p in shot_paths],
        "capture": capture,
        "embed": embedded,
        "docx": embedded.get("docx"),
    }
