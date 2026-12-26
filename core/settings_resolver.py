# -*- coding: utf-8 -*-
"""Resolve safe first-only defaults from template contents.

The returned values are suggestions; low-confidence decisions belong in
needs_confirmation and must not be written to a permanent profile before the
user confirms them.
"""

from .parameter_report import line_spacing_label, resolve_typography_hints


def _top_item(pairs):
    return pairs[0][0] if pairs else ""


def _line_spacing_label(raw):
    return line_spacing_label(raw)


def resolve_defaults(contract):
    regions = contract.get("regions", [])
    all_text = "\n".join(r.get("text", "") for r in regions)
    has_screenshot = any(k in all_text for k in ("截图", "截屏", "运行结果"))
    has_flowchart = "流程图" in all_text
    hints = contract.get("typography_hints", {})
    resolved = resolve_typography_hints(hints)
    typography_summary = "；".join(
        ["字体：%s" % resolved["font_text"],
         "字号：%s" % resolved["size_text"],
         "行距：%s" % resolved["line_spacing_text"]]
    )
    settings = {
        "fill_scope": {"label": "填充范围", "value": "all", "source": "default", "confidence": "high",
                       "status": "default", "display": "全部可填区域（个人信息格默认留空）"},
        "numbering": {"label": "编号", "value": "template_order", "source": "template", "confidence": "high",
                      "status": "default", "display": "按模板当前顺序；模板有编号则沿用"},
        "typography": {"label": "字体行距", "value": "inherit_template", "source": "template", "confidence": "high",
                       "status": "default", "display": "沿用模板：" + typography_summary},
        "writing_style": {"label": "写作风格", "value": "academic", "source": "default", "confidence": "high",
                          "status": "default", "display": "固定学术实验报告体"},
        "screenshot": {"label": "运行截图", "value": "auto" if has_screenshot else "off",
                       "source": "text_hint", "confidence": "medium", "status": "default",
                       "display": ("模板存在截图相关要求，默认自动生成" if has_screenshot
                                   else "未检测到截图要求，默认关闭")},
        "flowchart": {"label": "流程图", "value": "auto" if has_flowchart else "off",
                      "source": "text_hint", "confidence": "medium", "status": "default",
                      "display": ("模板存在流程图相关要求，默认自动生成" if has_flowchart
                                  else "未检测到流程图要求，默认关闭")},
        "screenshot_mode": {"label": "截图方式", "value": "unset", "source": "default", "confidence": "low",
                            "status": "default",
                            "display": "待选择（同软件运行截图 / GUI 实拍合成 / 叠窗截图 / 并排截图 / 整屏截图 / 已有截图直接插入）"},
    }
    summary = [
        "模板：%s（结构指纹 %s）" % (contract.get("template_name", "未命名模板"),
                                    contract.get("structure_fingerprint", "?")),
        "将按以下设置处理：",
        "1. 填充范围：全部可填区域（个人信息格默认留空）",
        "2. 编号：按模板当前顺序；模板有编号则沿用",
        "3. 字体行距：沿用模板（%s）" % typography_summary,
        "4. 写作风格：固定学术实验报告体",
        "5. 运行截图：%s" % ("自动生成" if has_screenshot else "不生成（未检测到相关要求）"),
        "6. 流程图：%s" % ("自动生成" if has_flowchart else "不生成（未检测到相关要求）"),
        "7. 截图方式：待选择（同软件运行截图 / GUI 实拍合成 / 叠窗截图 / 并排截图 / 整屏截图 / 已有截图直接插入）",
        "无需确认，将按以上设置生成样品。如需调整，请直接回复编号。",
    ]
    return {
        "schema_version": 1,
        "template": {"name": contract.get("template_name"),
                     "structure_fingerprint": contract.get("structure_fingerprint")},
        "settings": settings,
        "summary_lines": summary,
        "needs_confirmation": [],
    }
