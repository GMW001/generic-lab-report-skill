# 图形槽（figure_policy）与证据门禁

适用：`figure_slots` 部分（如“实验结果”= 题号 + 真实运行截图，不写长段说明文字）。

## 1. part 契约

```json
{
  "id": "part_018",
  "content_kind": "figure_slots",
  "figure_policy": {
    "kind": "screenshots",
    "required": true,
    "allow_prose": false,
    "layout": "ide_plus_gui",
    "items": [
      {"slot": "1.", "caption": "Canvas 四种图形"},
      {"slot": "2.", "caption": "Turtle 五角星"},
      {"slot": "3.", "caption": "计算器四则运算"},
      {"slot": "4.", "caption": "计算器回退/清空/除零"}
    ],
    "reference": {
      "source": "《可视化程序设计》实验1 PDF 第2-3页",
      "note": "1.-4. 题号，各题号下直接放 PyCharm 同窗运行截图，无描述文字"
    },
    "source_part_ids": ["part_014"]
  }
}
```

设置命令：

```bash
python core/cli.py part-set draft.json --id part_018 \
  --content-kind figure_slots --figure-labels "1.,2.,3.,4." \
  --figure-layout ide_plus_gui \
  --reference-note "实验1 PDF：题号+同窗截图，无描述文字" \
  --source-part-ids part_014
```

## 2. sample / content

```json
{"part_018": ["1.", "2.", "3.", "4."]}
```

或 `{"part_018": {"items": [{"slot": "1."}, ...]}}`。  
`allow_prose=false` 时只允许题号 + 短图注（默认上限 30 字）；长段效果描述会被 `audit-content` / `submit_sample` / `completion-check` 拒绝。图形型 part 不再按 `prompt_aspects` 强迫写文字。

## 3. evidence index（由 `ide-run-capture/scripts/bundle_evidence.py` 生成）

```json
{
  "schema_version": 2,
  "kind": "gui",
  "run_id": "vis5-calc",
  "layout": "ide_plus_gui",
  "source_files": [{"path": "evidence/source/exp5_calculator.py", "sha256": "..."}],
  "figures": [
    {
      "slot": "1.", "part_id": "part_018", "task": "1", "run_id": "vis5-calc",
      "layout": "ide_plus_gui",
      "single_frame": true, "overlap_confirmed": true,
      "overlap": {"ok": true, "auto_verified": true, "app_above_ide": true,
                  "obstructions": [], "overlap_ratio": 1.0, "min_ratio": 0.5},
      "composite": {"path": "fig1.png", "sha256": "..."},
      "raw_ide": {"path": "raw_ide_1.png", "sha256": "..."},
      "raw_app": {"path": "raw_app_1.png", "sha256": "..."},
      "exit_code": 0, "exit_code_observed": true,
      "interactions": [{"step": "Tab+Space 操作", "pass": true, "evidence": "raw_app_1.png"}],
      "visual_review": {"reviewed": true, "code_visible": true, "gui_visible": true,
                        "overlap_confirmed": true}
    }
  ],
  "cleanup": {"temp_files_removed": true, "user_files_restored": true}
}
```

## 4. figures_map（`embed-figures --map`）

```json
[
  {"slot": "1.", "image": "evidence/gui/fig1.png", "caption": "Canvas 四种图形"},
  {"slot": "2.", "image": "evidence/gui/fig2.png", "caption": "Turtle 五角星"}
]
```

## 5. 最终门禁

```bash
python core/cli.py embed-figures --docx report.docx --contract contract_with_parts.json \
  --part part_018 --map figures_map.json --out report_with_figs.docx
python core/cli.py completion-check template.docx report_with_figs.docx contract_with_parts.json \
  --content content.json --draft draft.json \
  --evidence evidence/index.json --out completion_report.json
```

`completion-check` 必须 exit 0 且 `ok=true`。它核对：

- `figure_policy` 形态（题号/短图注、禁止长文）；
- `layout=ide_plus_gui` 与 `screenshot_mode` 一致（GUI 拒绝 `single_window`/`overlay`）；
- evidence 的 raw_ide/raw_app、**单帧重叠主图**（`single_frame=true, composite=false, overlap_confirmed=true`，`overlap.auto_verified=true`、`app_above_ide=true`、无 `obstructions`、覆盖率≥min_ratio）、exit_code/observed、interactions、visual_review、cleanup；
- **旧横向拼接/二次合成 `composite=true` 直接失败**：`ide_plus_gui` 只接受“程序窗口叠在 IDE 上”的单帧整屏裁剪；`compose_evidence.py` 不再允许默认拼接，旧图会被拒绝；
- **docx 新增媒体的 SHA-256、数量、顺序与 evidence composite 一致**（1×1 PNG、错图、复用图、图数不符都失败）；
- 附录源码与 `source_files` SHA/归一化文本一致；
- 仅有 `visual_count` 的旧方式不再足以宣称完成；旧档案缺 figure_policy 会 warning（strict 失败）。

> GUI 单帧重叠采集使用内置 `integrations/ide-run-capture` 子 skill（也可单独使用）；工具会自动重排 IDE/app 的 z-order、把无关窗口/置顶弹窗压到 IDE 之下，并在截图前校验几何重叠与遮挡；不需要 Agent 记住“不切换窗口”。PyCharm 2023.2.1 仅提供未验证配方示例，须先 probe/冒烟。

推荐先跑单命令编排（IDE profile 驱动；任意 IDE；需已有 IDE 窗口、按钮坐标已校准；PyCharm 仅是已验证 profile）：

```bash
python integrations/ide-run-capture/scripts/gui-workflow.py --project <项目> \
  --file <目标.py> --out-dir evidence/gui --python <python.exe> \
  --profile integrations/ide-run-capture/recipes/pycharm_tk_gui.json \
  --app-title "<GUI窗口标题>" --interactions evidence/gui/interactions.json \
  --button-map evidence/gui/buttons.json
python integrations/ide-run-capture/scripts/gui-workflow.py --finalize \
  --out-dir evidence/gui --exit-code 0 --code-visible --gui-visible --cleanup-ok
```

`--finalize` 的三个人工确认字段必须来自真实截图/Run 面板，不能脚本猜测；脚本会在 ROI/容差 diff 未检出变化、权限链失败或未找到窗口时停止并给出 `next_actions`。

v0.39.0 起 `gui-workflow` 默认连续帧稳定等待；`interactions.json` 每步可写 `roi`/`ignore`/容差并支持 `{"by":"uia|ocr|template|button"}` 或 `{"try":[...]}` 目标链（UIA/OCR 为可选依赖）。机制、参数和边界见 `integrations/ide-run-capture/references/screenshot_pipeline.md`；raw SHA 仍保留，变化判定由 `change_detection` 与 `diff_<shot>.png` 提供。
