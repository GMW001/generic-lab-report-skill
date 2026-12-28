#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prototype CLI: inspect a template and resolve default settings."""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.template_parser import inspect_template  # noqa: E402
from core.settings_resolver import resolve_defaults  # noqa: E402
from core.fill_planner import resolve_fill_request  # noqa: E402
from core.contract_tools import make_parts  # noqa: E402
from core.renderer import render_document  # noqa: E402
from core.validators import verify_render  # noqa: E402
from core.usage import resolve_usage, set_default_scope  # noqa: E402
from core.parameter_report import draft_parameter_report, profile_parameter_report  # noqa: E402
from core.deai import clean_content  # noqa: E402
from core.content_audit import audit_content  # noqa: E402
from core.assets import (  # noqa: E402
    embed_flowchart,
    plan_assets,
    render_flowchart,
    validate_flowchart_spec,
)
from core.screenshots import (  # noqa: E402
    capture_recipe,
    capture_rect,
    capture_screen,
    capture_window,
    capture_window_by_title,
    list_windows,
    screenshot_choices,
)
from core.image_embed import embed_figures, embed_pngs  # noqa: E402
from core.codeblocks import check_environment, compile_and_capture  # noqa: E402
from core.pipeline import generate_report  # noqa: E402
from core.screenshot_apply import apply_screenshot  # noqa: E402
from core.screenshot_adapters import run_adapter  # noqa: E402
from core.screenshot_memory import match_memory, memory_card, normalize_roots  # noqa: E402
from core.screenshot_memory import derive_candidate, register_candidate  # noqa: E402
from core.screenshot_memory import revalidate_memory  # noqa: E402
from core.memory_sharing import (  # noqa: E402
    export_memory_package,
    import_memory_package,
    preview_publication,
    publish_to_shared,
)
from core.popup_guard import scan_current, dismiss_window as dismiss_popup_window  # noqa: E402
from core.first_report import (  # noqa: E402
    confirm_first_complete_report,
    first_report_status,
    reject_first_complete_report,
    run_first_complete_report,
)
from core.structure_guard import WRITE_MODES  # noqa: E402
from core.profile_store import ProfileStore, default_profiles_root  # noqa: E402
from core.onboarding import (  # noqa: E402
    accept_draft,
    add_confirmation,
    add_part,
    add_screenshot_requirement,
    answer_confirmation,
    approve_sample,
    bind_adapted_adapter,
    create_draft,
    decide_screenshot_memory,
    describe_template_format,
    ensure_screenshot_mode_question,
    finalize_draft,
    get_part_items,
    get_setting_items,
    load_draft,
    lookup_profiles,
    pending_confirmations,
    resolve_screenshot_requirements,
    request_sample_revision,
    reopen_profile,
    render_sample_preview,
    remove_part,
    save_draft,
    set_part,
    set_setting,
    set_setting_by_index,
    submit_sample,
)


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _memory_roots_arg(values):
    """Parse --memory-root values (source=path or bare local path)."""
    if not values:
        return None
    items = []
    for value in values:
        text = str(value).strip()
        if "=" in text:
            source, path = text.split("=", 1)
            items.append({"source": source.strip() or "local",
                          "path": path.strip()})
        else:
            items.append({"source": "local", "path": text})
    return normalize_roots(items)


def _load_settings_arg(draft_path=None, settings_path=None):
    """Read settings from a draft.json (preferred) or standalone settings JSON."""
    if draft_path:
        draft = _read_json(draft_path)
        return draft.get("settings") if isinstance(draft, dict) else None
    if settings_path:
        return _read_json(settings_path)
    return None


def _numbering_arg(value):
    """Accept template_order/word_auto or a profile settings.json / draft.json path."""
    if not value:
        return None
    path = Path(value)
    if not path.is_file():
        return value
    obj = _read_json(path)
    if isinstance(obj, dict):
        if isinstance(obj.get("settings"), dict):
            entry = obj["settings"].get("numbering")
            if isinstance(entry, dict) and entry.get("value") is not None:
                return entry["value"]
        entry = obj.get("numbering")
        if isinstance(entry, dict) and entry.get("value") is not None:
            return entry["value"]
        if obj.get("value") is not None:
            return obj["value"]
    return value


def main(argv=None):
    ap = argparse.ArgumentParser(description="通用实验报告 Skill 原型核心")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="读取模板候选区域与结构指纹")
    p.add_argument("template")
    p.add_argument("--out")

    p = sub.add_parser("defaults", help="从 inspect 结果生成默认设置与汇总文字")
    p.add_argument("contract")
    p.add_argument("--out")

    p = sub.add_parser("plan", help="按已确认的部分编号解析本次填充范围")
    p.add_argument("contract")
    p.add_argument("--request", default="全部")
    p.add_argument("--out")

    p = sub.add_parser("parts", help="从候选区域生成待用户确认的 parts 草稿")
    p.add_argument("contract")
    p.add_argument("--ids", nargs="*", help="选中的 region id；省略则取所有非空区域")
    p.add_argument("--out")

    p = sub.add_parser("render", help="把 JSON 内容写入选中的模板区域")
    p.add_argument("template")
    p.add_argument("contract", help="包含已确认 parts 的 contract JSON")
    p.add_argument("content", help="JSON：{part_id: 文本或行数组}")
    p.add_argument("--out", required=True)
    p.add_argument("--only", help="只写这些 part id，逗号分隔；默认全部 fillable")
    p.add_argument("--typography", help="可选：字体行距覆盖 JSON（{body:{...}, heading:{...}} 或带 overrides 的档案）")
    p.add_argument("--numbering", help="template_order（默认）/word_auto，或 settings.json/draft.json 路径")
    p.add_argument("--deai", action="store_true",
                   help="渲染前自动运行范围感知 deai 清理（跳过代码/附录部分）")
    p.add_argument("--deai-report", help="可选：--deai 的清理报告 JSON 写到此路径")
    p.add_argument("--allow-append", action="store_true",
                   help="明确确认后允许 write_mode=append（默认拦截，防止整块内容追加到模板末尾）")
    p.add_argument("--allow-readonly", action="store_true",
                   help="明确确认后允许写入 fillable=false 的只读部分")

    p = sub.add_parser("generate", help="一键流水线：可选 audit/deai → render → verify → manifest（figure_slots 需后续 evidence/embed/needs_assets）")
    p.add_argument("template")
    p.add_argument("contract")
    p.add_argument("content")
    p.add_argument("--out", required=True)
    p.add_argument("--only", help="只写这些 part id，逗号分隔；默认全部 fillable")
    p.add_argument("--typography", help="可选：字体行距覆盖 JSON")
    p.add_argument("--numbering", help="template_order（默认）/word_auto，或 settings.json/draft.json 路径")
    p.add_argument("--deai", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--allow-audit-errors", action="store_true")
    p.add_argument("--manifest", help="可选：manifest 路径（默认 <输出名>.manifest.json）")
    p.add_argument("--allow-append", action="store_true",
                   help="明确确认后允许 write_mode=append")
    p.add_argument("--allow-readonly", action="store_true",
                   help="明确确认后允许写入 fillable=false 的只读部分")
    p.add_argument("--strict", action="store_true", help="把警告也视为门禁失败")

    p = sub.add_parser("lookup", help="按模板结构指纹查已有档案")
    p.add_argument("template")
    p.add_argument("--profiles-root")
    p.add_argument("--course")
    p.add_argument("--report-type")
    p.add_argument("--out")

    p = sub.add_parser("draft", help="生成首次学习草稿（尚未写入正式档案）")
    p.add_argument("template")
    p.add_argument("--course", required=True)
    p.add_argument("--report-type", required=True)
    p.add_argument("--user", default="default")
    p.add_argument("--ids", nargs="*", help="用户确认的候选 region id；省略则取所有非空区域")
    p.add_argument("--first-learning", action="store_true",
                   help="首次学习新模板：要求首次完整报告经用户确认后才能 finalize（ticket 05）")
    p.add_argument("--out", required=True)

    p = sub.add_parser("accept", help="记录用户已接受草稿的设置/汇总")
    p.add_argument("draft")
    p.add_argument("--use-recommendations",
                   action="store_true",
                   help="用户明确说“全部按推荐”时，确认全部待确认项并接受草稿")

    p = sub.add_parser("finalize", help="把已接受的草稿写入正式档案和索引")
    p.add_argument("draft")
    p.add_argument("--profiles-root")

    p = sub.add_parser("ask", help="给草稿添加一个低置信度待确认事项（附推荐答案）")
    p.add_argument("draft")
    p.add_argument("--question", required=True)
    p.add_argument("--recommendation", required=True)
    p.add_argument("--target")
    p.add_argument("--impact")
    p.add_argument("--setting-value", help="target 是设置 key 时，确认后写入的确切值")

    p = sub.add_parser("answer", help="记录待确认事项的用户回答；省略 --value 表示接受推荐")
    p.add_argument("draft")
    p.add_argument("--id", required=True)
    p.add_argument("--value")

    p = sub.add_parser("settings", help="列出草稿中按顺序编号的设置")
    p.add_argument("draft")

    p = sub.add_parser("set-setting", help="按设置编号或 key 修改草稿设置并重建汇总卡")
    p.add_argument("draft")
    p.add_argument("--index", type=int)
    p.add_argument("--key")
    p.add_argument("--value", required=True)
    p.add_argument("--display", help="可选：设置汇总里显示的文字")
    p.add_argument("--note", help="可选：记录修改原因")

    p = sub.add_parser("sample", help="提交样品内容，进入待用户确认状态")
    p.add_argument("draft")
    p.add_argument("content", help="样品内容 JSON（任意 JSON；通常是 {part_id: 文本}")
    p.add_argument("--note")

    p = sub.add_parser("approve-sample", help="记录用户已确认当前样品")
    p.add_argument("draft")

    p = sub.add_parser("sample-preview", help="把样品 content（part_id 映射）按模板渲染成预览 DOCX")
    p.add_argument("draft")
    p.add_argument("--out", required=True)

    p = sub.add_parser("revise-sample", help="记录用户对样品不满意的意见，等待提交下一版")
    p.add_argument("draft")
    p.add_argument("--feedback", required=True)

    p = sub.add_parser("part-list", help="列出草稿中的部分（id、display_no、label、aliases、fillable、write_mode、structure_hints）")
    p.add_argument("draft")

    p = sub.add_parser("part-set", help="修改某个部分的 label/编号/别名/是否可填等")
    p.add_argument("draft")
    p.add_argument("--id", required=True)
    p.add_argument("--label")
    p.add_argument("--display-no", type=int)
    p.add_argument("--aliases", help="逗号分隔")
    p.add_argument("--fillable", choices=["true", "false"])
    p.add_argument("--role")
    p.add_argument("--write-mode", choices=list(WRITE_MODES))
    p.add_argument("--content-kind", choices=["prose", "figure_slots"],
                   help="figure_slots = 题号+截图型；建议用 --figure-policy 或 --figure-labels 设置")
    p.add_argument("--figure-policy", help="figure_policy JSON 文件路径")
    p.add_argument("--figure-labels", help="题号列表，逗号分隔，例如 '1.,2.,3.,4.'")
    p.add_argument("--expected-figures", type=int)
    p.add_argument("--allow-prose", choices=["true", "false"])
    p.add_argument("--figure-layout",
                   choices=["ide_plus_gui", "single_window", "overlay",
                            "side_by_side", "existing_file"])
    p.add_argument("--reference-note", help="参考样板形态说明")
    p.add_argument("--source-part-ids", help="附录源码 part id，逗号分隔")

    p = sub.add_parser("part-add", help="从候选区域新增一个部分")
    p.add_argument("draft")
    p.add_argument("--region-id", required=True)
    p.add_argument("--label")
    p.add_argument("--display-no", type=int)
    p.add_argument("--aliases", help="逗号分隔")
    p.add_argument("--fillable", choices=["true", "false"], default="true")
    p.add_argument("--role")
    p.add_argument("--write-mode", choices=list(WRITE_MODES),
                   help="省略时按结构提示自动选择：有多个小标题+空白占位则 sections，否则 replace")

    p = sub.add_parser("part-remove", help="删除一个部分")
    p.add_argument("draft")
    p.add_argument("--id", required=True)

    p = sub.add_parser("verify", help="验证渲染结果：改动范围、占位符、结构、空白段；提供 draft/settings 时核对截图/流程图资产")
    p.add_argument("template")
    p.add_argument("rendered")
    p.add_argument("contract")
    p.add_argument("--only", help="本次选中的 part id，逗号分隔；默认全部 fillable")
    p.add_argument("--content", help="可选：content JSON；用于 sections 锚点/内容顺序核对")
    p.add_argument("--evidence", help="可选：ide-run-capture evidence index JSON；核对 GUI 图证与媒体 SHA")
    p.add_argument("--draft", help="可选：draft.json；提供 settings 做资产完成门禁")
    p.add_argument("--settings", help="可选：settings.json 或 assets_options；做资产完成门禁")
    p.add_argument("--allow-append", action="store_true")
    p.add_argument("--allow-readonly", action="store_true")
    p.add_argument("--strict", action="store_true", help="把警告也视为失败")
    p.add_argument("--report", help="把验证报告写成 JSON 文件")

    p = sub.add_parser("completion-check", help="最终完成门禁：占位句/空白段/sections/append/只读/截图与流程图是否真正落地")
    p.add_argument("template")
    p.add_argument("rendered")
    p.add_argument("contract")
    p.add_argument("--content", help="content JSON；sections 核对与缺失内容检查需要")
    p.add_argument("--evidence", help="ide-run-capture evidence index JSON；figure_policy 必填图证（图像素/模式/源码绑定/docx 媒体 SHA）")
    p.add_argument("--draft", help="draft.json；读取 settings 判断截图/流程图要求（与 --settings 二选一）")
    p.add_argument("--settings", help="settings.json 或 assets_options（与 --draft 二选一）")
    p.add_argument("--only", help="本次选中的 part id，逗号分隔；默认全部 fillable")
    p.add_argument("--allow-append", action="store_true")
    p.add_argument("--allow-readonly", action="store_true")
    p.add_argument("--allow-warnings", action="store_true", help="警告不导致失败")
    p.add_argument("--out", help="把完成门禁报告写成 JSON 文件")

    p = sub.add_parser("use", help="下次使用：按模板查档案、显示模板回显并生成本次填充计划")
    p.add_argument("template")
    p.add_argument("--profiles-root")
    p.add_argument("--course")
    p.add_argument("--report-type")
    p.add_argument("--only", help="仅本次临时填充范围，例如 '第 4、6 部分'；不改默认")
    p.add_argument("--profile-id", help="多档案歧义时明确选择某个档案 id")
    p.add_argument("--out")

    p = sub.add_parser("set-default", help="用户说“以后默认”时更新档案的默认填充范围")
    p.add_argument("template")
    p.add_argument("--request", required=True, help="例如 '第 4、6 部分' 或 '全部'")
    p.add_argument("--profiles-root")
    p.add_argument("--course")
    p.add_argument("--report-type")
    p.add_argument("--out")

    p = sub.add_parser("params-report", help="生成每次回复开头的可读参数回显（宋体/小四/固定值20磅式字体行距、档案版本与填充范围）")
    p.add_argument("--draft", help="从 draft.json 生成")
    p.add_argument("--profile", help="从已学习档案 id 生成")
    p.add_argument("--profiles-root")
    p.add_argument("--request", help="本次临时填充范围；只影响本次显示，不改档案")
    p.add_argument("--json", action="store_true", dest="as_json", help="输出结构化 JSON，而不是可读文本块")

    p = sub.add_parser("deai-content", help="范围感知地清理生成内容中的 AI 格式痕迹（跳过代码部分）")
    p.add_argument("content", help="{part_id: 文本或行数组}")
    p.add_argument("contract", help="含 parts 的 contract JSON")
    p.add_argument("--out", required=True)
    p.add_argument("--code-ids", nargs="*", help="额外指定哪些 part 是代码，绝不能清理")

    p = sub.add_parser("audit-content", help="内容级启发式检查：占位符、口语、重复句、开放章节维度")
    p.add_argument("content", help="{part_id: 文本或行数组}")
    p.add_argument("contract", help="含 parts 的 contract JSON")
    p.add_argument("--out", help="可选：将 JSON 报告写到文件")

    p = sub.add_parser("profile-list", help="列出已学档案索引")
    p.add_argument("--profiles-root")

    p = sub.add_parser("profile-delete", help="删除一个档案目录并从索引移除")
    p.add_argument("id")
    p.add_argument("--profiles-root")

    p = sub.add_parser("profile-edit", help="从已有档案生成可编辑草稿，修改后走 sample→accept→finalize")
    p.add_argument("id")
    p.add_argument("--profiles-root")
    p.add_argument("--out", required=True)

    p = sub.add_parser("profile-history", help="列出档案的历史备份版本")
    p.add_argument("id")
    p.add_argument("--profiles-root")

    p = sub.add_parser("profile-rollback", help="把档案恢复到某个历史备份版本")
    p.add_argument("id")
    p.add_argument("--to-version", type=int, required=True)
    p.add_argument("--profiles-root")

    p = sub.add_parser("flowchart-render", help="把流程图 spec 渲染成 SVG/PNG")
    p.add_argument("spec")
    p.add_argument("--svg")
    p.add_argument("--png")
    p.add_argument("--scale", type=float, default=2.0)

    p = sub.add_parser("flowchart-embed", help="把流程图嵌入指定 table_cell 部分（VML 可编辑）")
    p.add_argument("spec")
    p.add_argument("--docx", required=True)
    p.add_argument("--contract", required=True)
    p.add_argument("--part", required=True)
    p.add_argument("--out")

    p = sub.add_parser("flowchart-check", help="静态检查流程图 spec 的节点/边/可达性")
    p.add_argument("spec")

    p = sub.add_parser("asset-plan", help="根据 settings 给出截图/流程图资产计划（不做实际截图）")
    p.add_argument("contract")
    p.add_argument("settings", help="settings JSON（草稿的 settings 对象或档案 settings.json）")
    p.add_argument("--flowchart-spec")
    p.add_argument("--screenshots", help="可选 JSON：{part_id: png_path 或 [png_path...]}")
    p.add_argument("--out", help="可选：报告 JSON 文件")

    p = sub.add_parser("screenshot-list", help="列出可见窗口（不截图）")
    p.add_argument("--title-contains")

    p = sub.add_parser("screenshot-window", help="按 hwnd 或唯一标题截取窗口 PNG")
    p.add_argument("--hwnd", type=int)
    p.add_argument("--title-contains")
    p.add_argument("--out", required=True)

    p = sub.add_parser("screenshot-screen", help="截取主屏幕 PNG（仅在用户明确要求时用）")
    p.add_argument("--out", required=True)

    p = sub.add_parser("screenshot-rect", help="截取屏幕矩形 PNG")
    p.add_argument("--x", type=int, required=True)
    p.add_argument("--y", type=int, required=True)
    p.add_argument("--width", type=int, required=True)
    p.add_argument("--height", type=int, required=True)
    p.add_argument("--out", required=True)

    p = sub.add_parser("screenshot-recipe", help="按配方抓取多个窗口、裁剪并拼成一张 PNG（任意软件）")
    p.add_argument("recipe", help="JSON：windows/title_contains/hwnd/crop/layout")
    p.add_argument("--out", help="输出路径；也可写在 recipe.out")

    p = sub.add_parser("screenshot-adapter-run",
                       help="按统一 Screenshot Adapter 契约执行一个截图适配器（ticket 01）")
    p.add_argument("--adapter", required=True, help="适配器描述符 JSON")
    p.add_argument("--requirement", required=True, help="截图需求 JSON")
    p.add_argument("--context", help="本次运行上下文 JSON（项目/源码/输入/输出等，可选）")
    p.add_argument("--out-dir", required=True, help="本次证据输出目录")
    p.add_argument("--timeout-s", type=float, default=None)
    p.add_argument("--verify-timeout-s", type=float, default=None)
    p.add_argument("--no-require-review", action="store_true",
                   help="允许 visual_review 未完成的证据通过 verify（仅中间阶段）")
    p.add_argument("--strict", action="store_true", help="verify warning 也视为失败")

    p = sub.add_parser("screenshot-requirements",
                       help="登记首次学习的截图需求并按软件+场景匹配截图记忆（ticket 04）")
    p.add_argument("--draft", required=True)
    p.add_argument("--spec", required=True,
                   help="JSON：需求数组或 {requirements:[...]}；字段 part_id/slot/software_id/scene/layout/...")
    p.add_argument("--memory-root", action="append", default=[],
                   help="可选：source=path 或本地路径；省略时用内置/共享/本地默认根")
    p.add_argument("--no-save", action="store_true", help="只计算并输出，不写回 draft")

    p = sub.add_parser("screenshot-memory-candidates",
                       help="列出某软件+场景（或某草稿需求）的截图记忆候选卡")
    p.add_argument("--draft")
    p.add_argument("--requirement-id")
    p.add_argument("--software")
    p.add_argument("--scene")
    p.add_argument("--memory-root", action="append", default=[])

    p = sub.add_parser("screenshot-memory-decide",
                       help="记录用户对某个截图需求的记忆选择：reuse / adapt / new")
    p.add_argument("--draft", required=True)
    p.add_argument("--requirement-id", required=True)
    p.add_argument("--decision", required=True, choices=["reuse", "adapt", "new"])
    p.add_argument("--adapter-id", help="reuse 必填（多候选时）；adapt 时可作基础适配器")
    p.add_argument("--note", help="用户选择的原始说明")

    p = sub.add_parser("screenshot-memory-register",
                       help="登记新的候选适配器到本地记忆（adapt/new 首次适配用）")
    p.add_argument("--file", help="候选适配器 JSON；与 --base 一起用时为覆盖字段")
    p.add_argument("--base", help="基于已有适配器派生新候选（adapt）；给出 base adapter_id")
    p.add_argument("--new-adapter-id", help="派生的新 adapter_id（省略自动生成）")
    p.add_argument("--version", help="候选版本；省略沿用 base/文件中的版本")
    p.add_argument("--memory-root", action="append", default=[],
                   help="本地记忆根；省略用默认本地根")

    p = sub.add_parser("screenshot-memory-bind",
                       help="将新候选适配器绑定到 adapt/new 的截图需求")
    p.add_argument("--draft", required=True)
    p.add_argument("--requirement-id", required=True)
    p.add_argument("--adapter-id", required=True)
    p.add_argument("--version", help="候选版本；省略取找到的版本")
    p.add_argument("--memory-root", action="append", default=[])
    p.add_argument("--note")

    p = sub.add_parser("screenshot-memory-revalidate",
                       help="真实复验一份失效/stale 截图记忆；成功恢复 verified，失败保持 stale")
    p.add_argument("--draft", help="草稿路径（可选；提供则刷新该需求的候选卡）")
    p.add_argument("--requirement-id", help="草稿截图需求 id（与 --draft 一起用）")
    p.add_argument("--adapter-id", help="要复验的适配器 id；草稿单候选时可省略")
    p.add_argument("--version", help="要复验的适配器版本")
    p.add_argument("--context", help="本次运行上下文 JSON（项目/源码/版本/DPI 等）")
    p.add_argument("--out-dir", help="复验证据输出目录（默认 <draft目录>/evidence/revalidate/<req>）")
    p.add_argument("--memory-root", action="append", default=[])
    p.add_argument("--verified-by", default="用户")

    p = sub.add_parser("screenshot-memory-publish",
                       help="预览/发布已验证适配器到共享记忆库（需 --user-confirmed 才写入）")
    p.add_argument("--adapter-id", help="要发布的适配器 id")
    p.add_argument("--version", help="可选：指定版本")
    p.add_argument("--entry", help="可选：直接给适配器条目 JSON（测试/预览）")
    p.add_argument("--shared-root", required=True, help="共享记忆库目录（如 skill 的 screenshot_memory/shared）")
    p.add_argument("--memory-root", action="append", default=[])
    p.add_argument("--no-samples", action="store_true", help="不随共享包含参考样张")
    p.add_argument("--user-confirmed", action="store_true",
                   help="用户已看预览并明确同意写入共享库；缺少时只预览、不写")

    p = sub.add_parser("screenshot-memory-export",
                       help="导出一个脱敏的截图记忆包（带校验和，不联网）")
    p.add_argument("--adapter-id", help="要导出的适配器 id")
    p.add_argument("--entry", help="可选：直接给适配器条目 JSON")
    p.add_argument("--version", help="可选：指定版本")
    p.add_argument("--out", required=True, help="导出目录")
    p.add_argument("--memory-root", action="append", default=[])
    p.add_argument("--no-samples", action="store_true")

    p = sub.add_parser("screenshot-memory-import",
                       help="校验并导入截图记忆包到本地记忆；默认不把导入的 verified 当已验证")
    p.add_argument("--bundle", required=True, help="导出包目录（含 manifest.json）")
    p.add_argument("--memory-root", action="append", default=[])
    p.add_argument("--accept-verified", action="store_true",
                   help="显式信任导出包中带验证记录的 verified 条目（默认降为 candidate）")

    p = sub.add_parser("first-report-run",
                       help="按首次学习草稿或已匹配档案计划生成完整报告并验证")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--draft", help="首次学习草稿")
    source.add_argument("--use-plan", help="use --out 写出的 matched 计划；生成报告但不修改档案")
    p.add_argument("--content", required=True, help="本次完整内容 JSON（只含用户选中的填充部分）")
    p.add_argument("--out", required=True, help="完整报告 docx 输出路径")
    p.add_argument("--flowchart", action="append", default=[],
                   help="嵌入已选部分的流程图：part_id=spec.json（可重复）")
    p.add_argument("--evidence-dir", help="可选：证据根目录（默认 <out 所在目录>/evidence）")
    p.add_argument("--context", help="本次运行上下文 JSON（项目/源码/输入等，可合并 requirement.params）")
    p.add_argument("--memory-root", action="append", default=[])
    p.add_argument("--adapter-override", action="append", default=[],
                   help="requirement_id=adapter.json；用于 adapt/new/测试时绑定适配器描述符")
    p.add_argument("--adapter-timeout-s", type=float, default=300.0,
                   help="每个截图适配器的超时秒数（PyCharm 首次冷启动建议 600）")
    p.add_argument("--no-save", action="store_true", help="只计算输出，不写回 draft")

    p = sub.add_parser("first-report-confirm",
                       help="记录用户已查看并明确确认首次完整报告（写 confirmed_at/sha/确认人）")
    p.add_argument("--draft", required=True)
    p.add_argument("--report", help="用户刚查看的完整报告 docx；省略则用 first_report.report_path")
    p.add_argument("--confirmed-by", required=True, help="确认人（用户）")
    p.add_argument("--note")
    p.add_argument("--memory-root", action="append", default=[],
                   help="本地记忆根；用于把本次首次适配的 candidate 升级为 verified")

    p = sub.add_parser("first-report-reject",
                       help="记录用户对首次完整报告的拒绝/修改意见（不确认）")
    p.add_argument("--draft", required=True)
    p.add_argument("--feedback", required=True)
    p.add_argument("--rejected-by")

    p = sub.add_parser("first-report-status", help="查看首次完整报告确认门状态")
    p.add_argument("--draft", required=True)

    p = sub.add_parser("screenshot-choices", help="列出五种截图方式（让用户选择，不自动替用户决定）")

    p = sub.add_parser("popup-scan",
                       help="扫描当前桌面阻塞弹窗（任意应用；通用，不针对单一软件）")
    p = sub.add_parser("popup-dismiss",
                       help="仅关闭无害信息弹窗，不会对其他弹窗发送默认动作")
    p.add_argument("--hwnd", type=int, required=True)

    p = sub.add_parser("screenshot-mode-question", help="screenshot 开启但截图方式未选时，给草稿添加确认题")
    p.add_argument("draft")

    p = sub.add_parser("screenshot-apply", help="按 screenshot_mode 完成 截图/已有图 → 校验 → 嵌入 docx")
    p.add_argument("--docx", required=True)
    p.add_argument("--contract", required=True)
    p.add_argument("--part", required=True)
    p.add_argument("--draft", help="从该草稿的 settings.screenshot_mode.value 读取方式")
    p.add_argument("--mode", choices=["overlay", "single_window", "ide_plus_gui",
                                      "side_by_side", "full_screen", "existing_file"])
    p.add_argument("--recipe", help="overlay/single_window/side_by_side 的 recipe JSON")
    p.add_argument("--image", action="append", default=[], help="existing_file 的 PNG，可重复")
    p.add_argument("--image-out", help="可选：截图 PNG 输出路径")
    p.add_argument("--out", help="可选：输出 docx（省略则原地替换）")
    p.add_argument("--width", type=float, default=280.0)

    p = sub.add_parser("embed-png", help="把一张或多张 PNG 追加到表格单元格/正文段落/文本框/内容控件")
    p.add_argument("--docx", required=True)
    p.add_argument("--contract", required=True)
    p.add_argument("--part", required=True)
    p.add_argument("--image", action="append", required=True)
    p.add_argument("--width", type=float, default=280.0)
    p.add_argument("--caption", action="append", help="图题文字（不含图号，可重复对应每张图）")
    p.add_argument("--caption-number", type=int, help="起始图号；省略则自动取已有最大图号+1")
    p.add_argument("--out", help="可选；省略则原地替换（原子写）")

    p = sub.add_parser("embed-figures", help="按 slot 题号把图片插入对应图位（不追加到单元格末尾）")
    p.add_argument("--docx", required=True)
    p.add_argument("--contract", required=True)
    p.add_argument("--part", required=True)
    p.add_argument("--map", required=True,
                   help="figures JSON：[{slot,image,caption}] 或 {figures:[...]}")
    p.add_argument("--width", type=float, default=280.0)
    p.add_argument("--caption-number", type=int)
    p.add_argument("--out", help="可选；省略则原地替换（原子写）")

    p = sub.add_parser("codeblocks-env", help="检查 Code::Blocks 17 + MinGW 自动截图环境")
    p.add_argument("--cb-dir")
    p.add_argument("--mingw-dir")

    p = sub.add_parser("codeblocks-capture", help="Code::Blocks 自动编译真实源码、取真实输出并截成对 PNG")
    p.add_argument("--src-dir", required=True)
    p.add_argument("--bin-dir", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--cb-dir")
    p.add_argument("--mingw-dir")
    p.add_argument("--style", choices=["compact", "overlap"], default="compact")
    p.add_argument("--name", action="append", default=[], help="要编译的源码名（可多次）")
    p.add_argument("--input", action="append", default=[], help="NAME=TEXT")
    p.add_argument("--job", action="append", default=[], help="NAME 或 NAME=INPUT（可多次）")

    args = ap.parse_args(argv)
    # Register the declarative recipe runner only when the CLI actually runs
    # (not at import time): importing core.cli remains side-effect free.
    from core.screenshot_declarative import register_declarative_recipe_runner
    register_declarative_recipe_runner()
    if args.command == "inspect":
        result = inspect_template(args.template)
    elif args.command == "defaults":
        contract = _read_json(args.contract)
        result = resolve_defaults(contract)
    elif args.command == "plan":
        contract = _read_json(args.contract)
        parts = contract.get("parts", [])
        result = {"part_ids": resolve_fill_request(args.request, parts)}
    elif args.command == "parts":
        contract = _read_json(args.contract)
        result = dict(contract)
        result["parts"] = make_parts(contract, args.ids or None)
    elif args.command == "render":
        contract = _read_json(args.contract)
        content = _read_json(args.content)
        selected = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
        typography = _read_json(args.typography) if args.typography else None
        deai_summary = None
        if args.deai_report and not args.deai:
            ap.error("--deai-report 需要同时提供 --deai")
        if args.deai:
            cleaned = clean_content(content, contract.get("parts", []))
            content = cleaned["content"]
            deai_summary = {k: v for k, v in cleaned.items() if k != "content"}
            if args.deai_report:
                Path(args.deai_report).write_text(
                    json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
        result = render_document(args.template, args.out, contract,
                                 contract.get("parts", []), content, selected,
                                 typography=typography,
                                 numbering=_numbering_arg(args.numbering),
                                 allow_append=args.allow_append,
                                 allow_readonly=args.allow_readonly)
        if deai_summary is not None:
            result["deai"] = deai_summary
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "generate":
        contract = _read_json(args.contract)
        content = _read_json(args.content)
        selected = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
        typography = _read_json(args.typography) if args.typography else None
        result = generate_report(args.template, contract, content, args.out,
                                 selected_ids=selected, typography=typography,
                                 numbering=_numbering_arg(args.numbering),
                                 deai=args.deai, audit=args.audit,
                                 allow_audit_errors=args.allow_audit_errors,
                                 manifest_path=args.manifest,
                                 allow_append=args.allow_append,
                                 allow_readonly=args.allow_readonly,
                                 strict=args.strict)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    elif args.command == "lookup":
        result = lookup_profiles(args.template, args.profiles_root,
                                 args.course, args.report_type)
    elif args.command == "draft":
        draft = create_draft(args.template, args.course, args.report_type,
                             user=args.user, region_ids=args.ids or None,
                             first_learning=bool(args.first_learning))
        save_draft(draft, args.out)
        print(json.dumps({"draft": args.out, "status": draft["status"],
                          "summary_lines": draft["summary_lines"],
                          "format_description": describe_template_format(draft),
                          "pending_confirmations": [
                              {"id": q.get("id"), "target": q.get("target"),
                               "question": q.get("question"),
                               "recommendation": q.get("recommendation")}
                              for q in pending_confirmations(draft)]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "accept":
        draft = accept_draft(load_draft(args.draft),
                             use_recommendations=args.use_recommendations)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "status": draft["status"],
                          "accepted_at": draft["accepted_at"],
                          "pending_confirmations": len([
                              q for q in draft.get("needs_confirmation", [])
                              if q.get("status", "pending") == "pending"])},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "ask":
        draft = load_draft(args.draft)
        qid = add_confirmation(draft, args.question, args.recommendation,
                               target=args.target, impact=args.impact,
                               setting_value=args.setting_value)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "question_id": qid,
                          "summary_lines": draft["summary_lines"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "answer":
        draft = load_draft(args.draft)
        q = answer_confirmation(draft, args.id, args.value)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "question": q,
                          "summary_lines": draft["summary_lines"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "settings":
        draft = load_draft(args.draft)
        print(json.dumps(get_setting_items(draft), ensure_ascii=False, indent=2))
        return 0
    elif args.command == "set-setting":
        if (args.index is None) == (args.key is None):
            ap.error("set-setting 需要 --index 或 --key 二选一")
        draft = load_draft(args.draft)
        value = args.value
        if value.lstrip().startswith(("{", "[")):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                pass
        if args.index is not None:
            setting = set_setting_by_index(draft, args.index, value,
                                           display=args.display, note=args.note)
        else:
            setting = set_setting(draft, args.key, value,
                                  display=args.display, note=args.note)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "setting": setting,
                          "summary_lines": draft["summary_lines"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "sample":
        draft = load_draft(args.draft)
        sample = submit_sample(draft, _read_json(args.content), note=args.note)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "revision": sample["revision"],
                          "status": sample["status"],
                          "submitted_at": sample["submitted_at"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "approve-sample":
        draft = load_draft(args.draft)
        sample = approve_sample(draft)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "status": sample["status"],
                          "approved_at": sample["approved_at"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "sample-preview":
        draft = load_draft(args.draft)
        result = render_sample_preview(draft, args.out)
        save_draft(draft, args.draft)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "revise-sample":
        draft = load_draft(args.draft)
        sample = request_sample_revision(draft, args.feedback)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "revision": sample["revision"],
                          "status": sample["status"],
                          "feedback": sample["feedback"][-1]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "part-list":
        draft = load_draft(args.draft)
        print(json.dumps(get_part_items(draft), ensure_ascii=False, indent=2))
        return 0
    elif args.command == "part-set":
        draft = load_draft(args.draft)
        changes = {}
        for attr in ("label", "aliases", "role"):
            value = getattr(args, attr)
            if value is not None:
                changes[attr] = value
        if args.display_no is not None:
            changes["display_no"] = args.display_no
        if args.fillable is not None:
            changes["fillable"] = args.fillable == "true"
        if args.write_mode is not None:
            changes["write_mode"] = args.write_mode
        if args.content_kind is not None:
            changes["content_kind"] = args.content_kind
        figure_args_given = any([
            args.figure_policy is not None, args.figure_labels is not None,
            args.expected_figures is not None, args.allow_prose is not None,
            args.figure_layout is not None, args.reference_note is not None,
            args.source_part_ids is not None,
        ])
        if figure_args_given:
            if args.figure_policy:
                policy = _read_json(args.figure_policy)
            else:
                current = next((p for p in draft.get("contract", {}).get("parts", [])
                                if p.get("id") == args.id), {})
                policy = copy.deepcopy(current.get("figure_policy") or {})
            if args.figure_labels is not None:
                policy["items"] = [
                    {"slot": x.strip()} for x in args.figure_labels.split(",")
                    if x.strip()]
            if args.expected_figures is not None:
                policy["expected_count"] = args.expected_figures
            if args.allow_prose is not None:
                policy["allow_prose"] = args.allow_prose == "true"
            if args.figure_layout is not None:
                policy["layout"] = args.figure_layout
            if args.reference_note is not None:
                ref = policy.get("reference")
                if not isinstance(ref, dict):
                    ref = {}
                ref["note"] = args.reference_note
                policy["reference"] = ref
            if args.source_part_ids is not None:
                policy["source_part_ids"] = [
                    x.strip() for x in args.source_part_ids.split(",") if x.strip()]
            changes["figure_policy"] = policy
        if args.content_kind == "prose" and not figure_args_given:
            changes["figure_policy"] = None
        if not changes:
            ap.error("part-set 至少需要修改一个字段")
        part = set_part(draft, args.id, **changes)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "part": part,
                          "summary_lines": draft["summary_lines"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "part-add":
        draft = load_draft(args.draft)
        part = add_part(draft, args.region_id, label=args.label,
                        display_no=args.display_no, fillable=args.fillable == "true",
                        role=args.role, aliases=args.aliases, write_mode=args.write_mode)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "part": part,
                          "summary_lines": draft["summary_lines"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "part-remove":
        draft = load_draft(args.draft)
        part = remove_part(draft, args.id)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft, "removed": part["id"],
                          "summary_lines": draft["summary_lines"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "finalize":
        result = finalize_draft(load_draft(args.draft), args.profiles_root)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "verify":
        contract = _read_json(args.contract)
        selected = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
        content = _read_json(args.content) if args.content else None
        settings = _load_settings_arg(args.draft, args.settings)
        result = verify_render(args.template, args.rendered, contract, selected,
                               settings=settings, content=content,
                               allow_append=args.allow_append,
                               allow_readonly=args.allow_readonly,
                               strict=args.strict,
                               evidence=args.evidence)
        text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.report:
            Path(args.report).write_text(text, encoding="utf-8")
        print(text, end="")
        return 0 if result["ok"] else 2
    elif args.command == "completion-check":
        if not args.draft and not args.settings:
            ap.error("completion-check 需要 --draft 或 --settings，以便核对截图/流程图是否真正落地")
        contract = _read_json(args.contract)
        selected = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
        content = _read_json(args.content) if args.content else None
        settings = _load_settings_arg(args.draft, args.settings)
        result = verify_render(args.template, args.rendered, contract, selected,
                               settings=settings, content=content,
                               allow_append=args.allow_append,
                               allow_readonly=args.allow_readonly,
                               strict=not args.allow_warnings,
                               evidence=args.evidence)
        text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        print(text, end="")
        return 0 if result["ok"] else 2
    elif args.command == "use":
        result = resolve_usage(args.template, args.profiles_root, args.course,
                               args.report_type, args.only, profile_id=args.profile_id)
    elif args.command == "set-default":
        result = set_default_scope(args.template, args.request, args.profiles_root,
                                   args.course, args.report_type)
    elif args.command == "params-report":
        if bool(args.draft) == bool(args.profile):
            ap.error("params-report 需要 --draft 或 --profile 二选一")
        root = args.profiles_root or default_profiles_root()
        if args.draft:
            result = draft_parameter_report(load_draft(args.draft),
                                            profiles_root=root,
                                            request=args.request)
        else:
            store = ProfileStore(Path(root))
            entry = store.get_entry(args.profile)
            if entry is None:
                raise KeyError("档案不存在：%s" % args.profile)
            profile = store.load_profile(args.profile)
            result = profile_parameter_report(entry, profile, store.root / args.profile,
                                              request=args.request)
        if args.as_json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(result["text"])
        return 0
    elif args.command == "deai-content":
        content = _read_json(args.content)
        contract = _read_json(args.contract)
        report = clean_content(content, contract.get("parts", []),
                               code_part_ids=args.code_ids or None)
        Path(args.out).write_text(json.dumps(report["content"], ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
        summary = dict(report)
        summary.pop("content")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "audit-content":
        content = _read_json(args.content)
        contract = _read_json(args.contract)
        result = audit_content(content, contract.get("parts", []))
        text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        print(text, end="")
        return 0 if result["ok"] else 1
    elif args.command == "profile-list":
        root = Path(args.profiles_root or default_profiles_root())
        result = ProfileStore(root).load_index()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "profile-delete":
        root = Path(args.profiles_root or default_profiles_root())
        result = ProfileStore(root).delete_profile(args.id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "profile-edit":
        draft = reopen_profile(args.id, args.profiles_root)
        save_draft(draft, args.out)
        result = {"draft": args.out, "profile_id": args.id,
                  "profile_version": draft["profile_version"],
                  "summary_lines": draft["summary_lines"]}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "profile-history":
        root = Path(args.profiles_root or default_profiles_root())
        result = {"profile_id": args.id,
                  "versions": ProfileStore(root).list_history(args.id)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "profile-rollback":
        root = Path(args.profiles_root or default_profiles_root())
        result = ProfileStore(root).rollback_profile(args.id, args.to_version)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "flowchart-render":
        result = render_flowchart(args.spec, svg_path=args.svg, png_path=args.png,
                                  scale=args.scale)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "flowchart-embed":
        contract = _read_json(args.contract)
        result = embed_flowchart(args.docx, contract, args.part, args.spec, args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "flowchart-check":
        spec = _read_json(args.spec)
        result = validate_flowchart_spec(spec)
        text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        print(text, end="")
        return 0 if result["ok"] else 1
    elif args.command == "asset-plan":
        contract = _read_json(args.contract)
        settings = _read_json(args.settings)
        screenshots = _read_json(args.screenshots) if args.screenshots else None
        result = plan_assets(contract, settings, flowchart_spec=args.flowchart_spec,
                             screenshots=screenshots)
        text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        print(text, end="")
        return 0
    elif args.command == "screenshot-list":
        result = list_windows(args.title_contains)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-window":
        if (args.hwnd is None) == (args.title_contains is None):
            ap.error("screenshot-window 需要 --hwnd 或 --title-contains 二选一")
        if args.hwnd is not None:
            result = capture_window(args.hwnd, args.out)
        else:
            result = capture_window_by_title(args.title_contains, args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-screen":
        result = capture_screen(args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-rect":
        result = capture_rect(args.x, args.y, args.width, args.height, args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-recipe":
        recipe = _read_json(args.recipe)
        result = capture_recipe(recipe, args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-adapter-run":
        adapter = _read_json(args.adapter)
        requirement = _read_json(args.requirement)
        if isinstance(requirement, dict) and isinstance(requirement.get("requirement"), dict):
            requirement = requirement["requirement"]
        context = _read_json(args.context) if args.context else {}
        if isinstance(context, dict) and isinstance(context.get("context"), dict):
            context = context["context"]
        kwargs = {"require_review": not args.no_require_review,
                  "strict": bool(args.strict)}
        if args.timeout_s is not None:
            kwargs["timeout_s"] = args.timeout_s
        if args.verify_timeout_s is not None:
            kwargs["verify_timeout_s"] = args.verify_timeout_s
        result = run_adapter(adapter, requirement, context, args.out_dir, **kwargs)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 2
    elif args.command == "screenshot-requirements":
        draft = load_draft(args.draft)
        draft["first_run_required"] = True
        spec = _read_json(args.spec)
        items = spec.get("requirements") if isinstance(spec, dict) else spec
        if not isinstance(items, list) or not items:
            ap.error("--spec 必须是非空需求数组或 {'requirements': [...]}")
        roots = _memory_roots_arg(args.memory_root)
        known = {"part_id", "slot", "software_id", "software_label", "scene",
                 "layout", "description", "reference_samples", "params"}
        added = []
        for item in items:
            if not isinstance(item, dict):
                ap.error("每条截图需求必须是对象")
            params = dict(item.get("params") or {})
            for key, value in item.items():
                if key not in known:
                    params.setdefault(key, value)
            req = add_screenshot_requirement(
                draft,
                part_id=item.get("part_id"),
                slot=item.get("slot", ""),
                software_id=item.get("software_id"),
                scene=item.get("scene"),
                layout=item.get("layout", "single_window"),
                software_label=item.get("software_label"),
                description=item.get("description", ""),
                reference_samples=item.get("reference_samples"),
                params=params,
            )
            added.append(req["requirement_id"])
        result = resolve_screenshot_requirements(draft, roots=roots)
        if not args.no_save:
            save_draft(draft, args.draft)
        print(json.dumps({
            "draft": args.draft,
            "added_requirement_ids": added,
            "requirements": result["requirements"],
            "pending_questions": result["pending_questions"],
            "summary_lines": draft["summary_lines"],
        }, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-memory-candidates":
        roots = _memory_roots_arg(args.memory_root)
        software, scene = args.software, args.scene
        if args.draft and args.requirement_id:
            draft = load_draft(args.draft)
            req = next((r for r in draft.get("screenshot_requirements", [])
                        if r.get("requirement_id") == args.requirement_id), None)
            if req is None:
                ap.error("草稿中没有这个截图需求：%s" % args.requirement_id)
            software, scene = req.get("software_id"), req.get("scene")
        if not software or not scene:
            ap.error("需要 --software 与 --scene，或 --draft 与 --requirement-id")
        cards = [memory_card(e) for e in match_memory(software, scene, roots=roots)]
        print(json.dumps({"software_id": software, "scene": scene,
                          "count": len(cards), "candidates": cards},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-memory-decide":
        draft = load_draft(args.draft)
        req = decide_screenshot_memory(
            draft, args.requirement_id, args.decision,
            adapter_id=args.adapter_id, note=args.note)
        save_draft(draft, args.draft)
        print(json.dumps({"draft": args.draft,
                          "requirement": req,
                          "summary_lines": draft["summary_lines"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-memory-register":
        if not args.file and not args.base:
            ap.error("screenshot-memory-register 需要 --file 或 --base")
        payload = _read_json(args.file) if args.file else {}
        roots = _memory_roots_arg(args.memory_root)
        root = None
        if roots:
            local = next((r["path"] for r in roots if r["source"] == "local"), None)
            if local is None:
                ap.error("--memory-root 需要包含 local=路径 来写入候选")
            root = local
        try:
            if args.base:
                entry = derive_candidate(
                    args.base, new_adapter_id=args.new_adapter_id,
                    version=args.version, root=root, memory_roots=roots,
                    overrides=payload if isinstance(payload, dict) else None)
            else:
                entry = register_candidate(payload, root=root, memory_roots=roots)
        except (ValueError, KeyError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        print(json.dumps({"ok": True, "entry": entry}, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-memory-bind":
        draft = load_draft(args.draft)
        roots = _memory_roots_arg(args.memory_root)
        try:
            req = bind_adapted_adapter(
                draft, args.requirement_id, args.adapter_id,
                adapter_version=args.version, memory_roots=roots, note=args.note)
        except (ValueError, KeyError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        save_draft(draft, args.draft)
        print(json.dumps({"ok": True, "requirement": req}, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-memory-revalidate":
        roots = _memory_roots_arg(args.memory_root)
        draft = None
        req = None
        adapter_id = args.adapter_id
        version = args.version
        ctx = _read_json(args.context) if args.context else {}
        out_dir = args.out_dir
        if args.draft:
            draft = load_draft(args.draft)
            if not args.requirement_id:
                ap.error("与 --draft 一起使用需要 --requirement-id")
            req = next((r for r in draft.get("screenshot_requirements", [])
                        if r.get("requirement_id") == args.requirement_id), None)
            if req is None:
                ap.error("草稿中没有这个截图需求：%s" % args.requirement_id)
            merged = dict(req.get("params") or {})
            merged.update(ctx)
            ctx = merged
            adapter_id = adapter_id or req.get("adapter_id")
            if not adapter_id:
                ids = req.get("candidate_adapter_ids") or []
                if len(ids) == 1:
                    adapter_id = ids[0]
                else:
                    ap.error("复验需要 --adapter-id（多个候选时）")
            if not version and not req.get("adapter_id"):
                for c in req.get("candidates") or []:
                    if c.get("adapter_id") == adapter_id:
                        version = c.get("version")
                        break
            if not out_dir:
                out_dir = str(Path(args.draft).resolve().parent / "evidence"
                              / "revalidate" / args.requirement_id)
        if not adapter_id:
            ap.error("需要 --adapter-id，或在 --draft/--requirement-id 中指定")
        try:
            result = revalidate_memory(
                adapter_id, version=version, memory_roots=roots,
                requirement=req, context=ctx, out_dir=out_dir,
                require_review=True, verified_by=args.verified_by)
        except (KeyError, ValueError, FileNotFoundError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        if draft is not None:
            resolve_screenshot_requirements(draft, roots=roots)
            save_draft(draft, args.draft)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 2
    elif args.command == "screenshot-memory-publish":
        roots = _memory_roots_arg(args.memory_root)
        target = _read_json(args.entry) if args.entry else args.adapter_id
        if target is None:
            ap.error("需要 --adapter-id 或 --entry")
        try:
            if args.user_confirmed:
                result = publish_to_shared(
                    target, args.shared_root, version=args.version,
                    memory_roots=roots, user_confirmed=True,
                    include_samples=not args.no_samples)
            else:
                preview = preview_publication(
                    target, version=args.version, memory_roots=roots,
                    include_samples=not args.no_samples)
                result = {
                    "ok": False, "published": False,
                    "error_code": "user_confirmation_required",
                    "needs_user_confirmation": True,
                    "message": "以下是脱敏预览；确认后加 --user-confirmed 才会写入共享库",
                    "preview": preview,
                }
        except (KeyError, ValueError, FileNotFoundError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if (result.get("ok") or result.get("needs_user_confirmation")) else 2
    elif args.command == "screenshot-memory-export":
        roots = _memory_roots_arg(args.memory_root)
        target = _read_json(args.entry) if args.entry else args.adapter_id
        if target is None:
            ap.error("需要 --adapter-id 或 --entry")
        try:
            result = export_memory_package(
                target, args.out, version=args.version, memory_roots=roots,
                include_samples=not args.no_samples)
        except (KeyError, ValueError, FileNotFoundError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 2
    elif args.command == "screenshot-memory-import":
        roots = _memory_roots_arg(args.memory_root)
        try:
            result = import_memory_package(
                args.bundle, memory_roots=roots,
                accept_verified=bool(args.accept_verified))
        except (KeyError, ValueError, FileNotFoundError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 2
    elif args.command == "first-report-run":
        if args.use_plan:
            plan = _read_json(args.use_plan)
            if plan.get("status") != "matched":
                ap.error("--use-plan 需要 use 返回 status=matched 的计划")
            draft = {
                "template": {"path": plan["template_path"]},
                "contract": plan["contract"],
                "settings": copy.deepcopy(plan["settings"]),
                "screenshot_requirements": (plan.get("screenshot_bindings") or {}).get("requirements", []),
            }
            draft["settings"]["fill_scope"] = {"value": plan["fill_plan"]["part_ids"]}
        else:
            draft = load_draft(args.draft)
        content = _read_json(args.content)
        roots = _memory_roots_arg(args.memory_root)
        context = _read_json(args.context) if args.context else {}
        if args.use_plan:
            selected = set(plan["fill_plan"]["part_ids"])
            if (any(item.get("part_id") in selected for item in draft["screenshot_requirements"])
                    and not context):
                ap.error("复用截图绑定必须用 --context 提供本次项目、源码和运行参数")
            # Drop historical source/input/project values, but retain omitted
            # requirements so the partial-run gate can identify their scope.
            draft["screenshot_requirements"] = [
                {**item, "params": {}} for item in draft["screenshot_requirements"]
            ]
        overrides = {}
        for item in args.adapter_override:
            if "=" not in item:
                ap.error("--adapter-override 需要 requirement_id=adapter.json：%s" % item)
            rid, path = item.split("=", 1)
            overrides[rid.strip()] = _read_json(path.strip())
        flowcharts = {}
        for item in args.flowchart:
            part_id, sep, path = item.partition("=")
            part_id, path = part_id.strip(), path.strip()
            if not sep or not part_id or not path or part_id in flowcharts:
                ap.error("--flowchart 需要唯一的 part_id=spec.json")
            flowcharts[part_id] = path
        result = run_first_complete_report(
            draft, content, args.out, evidence_dir=args.evidence_dir,
            memory_roots=roots, context=context,
            adapter_overrides=overrides or None, require_review=True,
            adapter_timeout_s=args.adapter_timeout_s, flowcharts=flowcharts)
        if result.get("ok"):
            if args.use_plan:
                result.pop("first_report", None)
                result["status"] = "passed"
            elif not args.no_save:
                save_draft(draft, args.draft)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 2
    elif args.command == "first-report-confirm":
        draft = load_draft(args.draft)
        roots = _memory_roots_arg(args.memory_root)
        try:
            rec = confirm_first_complete_report(
                draft, report_path=args.report,
                confirmed_by=args.confirmed_by, note=args.note,
                memory_roots=roots)
        except (ValueError, FileNotFoundError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        save_draft(draft, args.draft)
        print(json.dumps({"ok": True, "first_report": rec}, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "first-report-reject":
        draft = load_draft(args.draft)
        try:
            rec = reject_first_complete_report(
                draft, args.feedback, rejected_by=args.rejected_by)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        save_draft(draft, args.draft)
        print(json.dumps({"ok": True, "first_report": rec}, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "first-report-status":
        draft = load_draft(args.draft)
        print(json.dumps({"ok": True,
                          "first_report": first_report_status(draft),
                          "record": draft.get("first_report")},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-choices":
        result = screenshot_choices()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "popup-scan":
        popups = scan_current()
        print(json.dumps({"ok": not popups, "count": len(popups),
                          "popups": popups,
                          "next_actions": ([
                              {"action": "show_popup_to_user",
                               "hint": "仅扫描，不代答；独立操作中请用户处理阻塞弹窗。"
                                       "无害信息弹窗可用 popup-dismiss；适配器运行内由看门狗按策略处理。"}
                          ] if popups else [])},
                         ensure_ascii=False, indent=2))
        return 0 if not popups else 2
    elif args.command == "popup-dismiss":
        popups = scan_current()
        match = next((p for p in popups if p.get("hwnd") == args.hwnd), None)
        if match is None:
            print(json.dumps({"ok": False, "error_code": "popup_not_found",
                              "error": "当前桌面上没有该 hwnd 的阻塞弹窗",
                              "popups": popups}, ensure_ascii=False, indent=2))
            return 2
        if match.get("kind") != "benign":
            print(json.dumps({
                "ok": False, "error_code": "user_action_required",
                "error": "该弹窗不是无害信息弹窗（%s）；popup-dismiss 不会关闭或代答"
                         % match.get("reason"),
                "popup": match,
                "next_actions": [{"action": "ask_user_close_popup",
                                  "hint": "把标题/提示给用户看，请用户关闭或处理后再重试"}],
            }, ensure_ascii=False, indent=2))
            return 2
        dismissed = dismiss_popup_window(args.hwnd)
        print(json.dumps({"ok": bool(dismissed), "dismissed": bool(dismissed),
                          "popup": match, "auto_dismissed": bool(dismissed)},
                         ensure_ascii=False, indent=2))
        return 0 if dismissed else 2
    elif args.command == "screenshot-mode-question":
        draft = load_draft(args.draft)
        qid = ensure_screenshot_mode_question(draft)
        save_draft(draft, args.draft)
        print(json.dumps({"question_id": qid, "summary_lines": draft["summary_lines"]},
                         ensure_ascii=False, indent=2))
        return 0
    elif args.command == "screenshot-apply":
        contract = _read_json(args.contract)
        mode = args.mode
        if args.draft and not mode:
            draft = _read_json(args.draft)
            mode = draft.get("settings", {}).get("screenshot_mode", {}).get("value")
        if not mode or mode in ("unset", "auto"):
            ap.error("还没有选择截图方式：先运行 screenshot-choices 并写入 screenshot_mode")
        recipe = _read_json(args.recipe) if args.recipe else None
        result = apply_screenshot(args.docx, contract, args.part, mode,
                                  out_path=args.out, images=args.image,
                                  recipe=recipe, image_out=args.image_out,
                                  width_pt=args.width)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "embed-png":
        contract = _read_json(args.contract)
        result = embed_pngs(args.docx, contract, args.part, args.image,
                            out_path=args.out, width_pt=args.width,
                            caption=args.caption, caption_number=args.caption_number)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "embed-figures":
        contract = _read_json(args.contract)
        mapping = _read_json(args.map)
        figures = mapping.get("figures") if isinstance(mapping, dict) else mapping
        if not isinstance(figures, list):
            ap.error("--map 必须是 figures 数组或 {'figures': [...]}")
        result = embed_figures(args.docx, contract, args.part, figures,
                               out_path=args.out, width_pt=args.width,
                               caption_number=args.caption_number)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    elif args.command == "codeblocks-env":
        result = check_environment(args.cb_dir, args.mingw_dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["available"] else 1
    elif args.command == "codeblocks-capture":
        inputs = {}
        for item in args.input:
            if "=" not in item:
                ap.error("--input 需要 NAME=TEXT：%s" % item)
            name, text = item.split("=", 1)
            inputs[name] = text
        result = compile_and_capture(args.src_dir, args.bin_dir, args.out_dir,
                                     names=args.name or None, inputs=inputs,
                                     jobs=args.job or None, cb_dir=args.cb_dir,
                                     mingw_dir=args.mingw_dir, style=args.style)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if getattr(args, "out", None):
        Path(args.out).write_text(text, encoding="utf-8")
        print("written=%s" % args.out)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    # Commands are consumed by other Agents through redirected pipes.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
