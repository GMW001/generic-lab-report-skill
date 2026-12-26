# -*- coding: utf-8 -*-
"""Turn completion-check errors into actionable next steps for other Agents."""


def _act(action, hint):
    return {"action": action, "hint": hint}


def completion_next_actions(errors, warnings=None):
    """Map common completion-gate failures to concrete next commands/actions."""
    text = "\n".join(str(e) for e in (errors or []))
    warns = "\n".join(str(w) for w in (warnings or []))
    out = []
    if "figure_policy_missing" in warns or "未定义 figure_policy" in warns \
            or "figure_policy" in text:
        out.append(_act(
            "define_figure_policy",
            "先给图形型 part 定义契约，例如：`python core/cli.py part-set draft.json "
            "--id <part_id> --content-kind figure_slots --figure-labels \"1.,2.\" "
            "--figure-layout ide_plus_gui --reference-note \"<参考样板说明>\" "
            "--source-part-ids <附录part>`；不要继续用旧 visual_count 口径。"))
    if "ide_plus_gui" in text and ("不一致" in text or "screenshot_mode" in text):
        out.append(_act(
            "set_screenshot_mode",
            "GUI 用 `python core/cli.py set-setting draft.json --key screenshot_mode "
            "--value ide_plus_gui`；single_window/overlay 不适用于 GUI。"))
    if "evidence" in text or "raw_ide" in text or "raw_app" in text \
            or "composite" in text or "真实图证" in text:
        out.append(_act(
            "capture_and_bundle_evidence",
            "运行 `python integrations/ide-run-capture/scripts/gui-workflow.py "
            "--project <项目> --file <目标.py> --out-dir evidence/gui "
            "--app-title <GUI窗口标题> --interactions <steps.json> "
            "--button-map <buttons.json>`；按 next_actions 人工复核后 --finalize，"
            "再写 report_spec.json → bundle_evidence.py → 把回执交给 completion-check --evidence。"))
    if "最终 docx 的图位图片" in text or "媒体 SHA" in text or "embed" in text.lower():
        out.append(_act(
            "embed_figures",
            "用 `python core/cli.py embed-figures --docx <docx> --contract <contract> "
            "--part <part_id> --map <figures_map.json> --out <out.docx>` 按 slot 嵌入；"
            "图片必须是 evidence.composite 同一份文件（不要重压缩/换图）。"))
    if "附录源码" in text or "source_files" in text:
        out.append(_act(
            "sync_source",
            "让附录源码、content JSON 与实际运行文件完全一致；重新提取/更新 "
            "source_files 的 SHA 后再跑 gui-workflow/evidence。"))
    if "连续空白" in text:
        out.append(_act(
            "fix_blank_paragraphs",
            "write_mode=sections 按锚点填并清理空白段，或先清理模板空白占位；"
            "查看 structure_checks.blank_paragraph_issues 的 part_id。"))
    if "占位" in text or "placeholder" in text:
        out.append(_act(
            "replace_placeholder",
            "删除占位句，换真实截图/真实内容；不能用改措辞的待补充句。"))
    if "sections 结构" in text or "sections 锚点" in text:
        out.append(_act(
            "fix_sections_layout",
            "按 structure_checks.section_layout_issues 的 anchor 修正 sections 内容；"
            "重新 render/embed 后再 completion-check。"))
    if "append" in text:
        out.append(_act(
            "replace_append",
            "改用 sections/after_first/replace；append 仅保留用户明确同意的例外。"))
    if not out and (errors or warnings):
        out.append(_act(
            "inspect_completion_report",
            "查看 completion_report.json 的 errors/warnings 与 figure_evidence/structure_checks，"
            "按具体 part_id/path 修复后再跑。"))
    return out
