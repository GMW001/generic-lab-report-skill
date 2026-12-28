---
name: lab-report-skill
description: 从用户的 Word 模板生成实验报告；用可配置 Windows 截图工作流和证据门禁验收。
version: "0.45.0"
license: MIT
---

# 实验报告：最短可执行路径

从 Skill 根目录运行，模板、源码、证据和报告放本次任务工作区。以下文件名、问题 id、part id、软件标识和用户名称均用实际值替换；JSON 用 UTF-8。先拿到题目、Word 模板、golden 样本（如有）、实际运行输入和用户授权。每次回复回显 `use` 返回的 `usage_line` 和 `parameter_report`，草稿阶段用 `params-report --draft draft.json`；不猜格式或运行结果。

**1. 查档案；新模板先确认。**

```powershell
python core/cli.py use template.docx --course "课程" --report-type "实验报告" --out use.json
python core/cli.py draft template.docx --course "课程" --report-type "实验报告" --first-learning --out draft.json
python core/cli.py answer draft.json --id q1 --value "沿用模板"
python core/cli.py part-list draft.json
python core/cli.py params-report --draft draft.json
```

`matched` 跳到步骤 4 的复用命令；`ambiguous` 请用户选择后以 `--profile-id` 重查；`style_changed` 不直接复用。新模板展示草稿的汇总、检测到的版式和待确认项，用实际 id 逐一记录用户答案（省略 `--value` 仅用于用户接受推荐）。按 golden 保留标题和编号：`part-set draft.json --id part_001 --write-mode after_first`，多锚点用 `sections`；只读部分不填。首次学习不要求已有档案。

**2. 有截图才配图位与需求。** 用用户确认的截图模式；示例为单窗；双窗将模式、图位和需求三处一致改为 `overlay`、`side_by_side` 或 `ide_plus_gui`。

```powershell
python core/cli.py set-setting draft.json --key screenshot --value auto
python core/cli.py set-setting draft.json --key screenshot_mode --value single_window
python core/cli.py part-set draft.json --id part_001 --write-mode after_first --figure-labels "1." --figure-layout single_window
python core/cli.py screenshot-list
python core/cli.py screenshot-requirements --draft draft.json --spec requirements.json
```

`requirements.json`：`{"requirements":[{"part_id":"part_001","slot":"1.","software_id":"app","scene":"experiment","layout":"single_window"}]}`。输出有候选时展示状态与限制，请用户决定；沿用用 `screenshot-memory-decide --draft draft.json --requirement-id sr_001 --decision reuse --adapter-id ID`。无候选自动进入 `new`，不会自动生成证据；`stale/ported` 不直接沿用。无需截图须经用户确认后设为 `off`。

**3. 新软件：写配置，不写适配器代码。** 以下为字段模板（不是已验收软件）；先替换真实 exe、窗口标题和输入。exe 必须直接拥有实验目标窗口；最后一个窗口属于该进程。命令与输入须经用户同意，只操作指定窗口。

```json
{"adapter_id":"local.app.experiment","adapter_kind":"declarative_recipe","software_id":"app","scene":"experiment","layout":"single_window","version":"0.1.0",
 "recipe":{"windows":[{"title_contains":"目标窗口唯一标题片段"}],
 "workflow":{"command":["C:/path/to/app.exe"],"steps":[{"action":"hotkey","keys":["space"]}]}}}
```

保存为 `adapter.json`。动作有 `focus`、`hotkey`、`text`（`text` 字段）、`click`（`target` 为相对窗口物理像素 `[x,y]` 或通用定位器对象）；动作需观察到像素变化（`text` 使用系统剪贴板，会覆盖其内容），可用 `roi:[x,y,w,h]` 聚焦结果区。双窗在前面加唯一底图窗口，并至少有一个可核验动作。side_by_side 默认水平，可在 recipe 加 `"layout":"vertical"`。无动作只适合单窗静态展示；不要给需要验证的实验省去动作。项目源码与运行参数放 `context.json`（如 `{"source_files":["实际源码的绝对路径"]}`；无内容填 `{}`）。要消除记忆里的本机路径，命令或标题可引用 `${context.command}` / `${context.title}`，其中 command 在 context 里是完整 argv。

```powershell
python core/cli.py screenshot-adapter-run --adapter adapter.json --requirement requirement.json --context context.json --out-dir smoke --strict
python core/cli.py screenshot-memory-register --file adapter.json
python core/cli.py screenshot-memory-bind --draft draft.json --requirement-id sr_001 --adapter-id local.app.experiment --version 0.1.0
```

`requirement.json` 是上一步 requirements 数组内的单条对象。先看真实截图和 `verification.json`；失败读 `error_code` / `next_actions`，不要登记成已验证。窗口找不到就核对 exe 的实际 PID/标题；失焦检查桌面权限或请用户处理阻塞弹窗；交互无变化调整目标/ROI；退出不可观察、重叠不成立就阻塞，不用假退出码、拼图或旧图顶替。

**4. 生成完整报告，过门禁才展示。** `content.json` 按已选 `part_id` 写实际正文，例如 `{"part_001":["1."],"part_002":["1. 实验步骤"]}`；sections 用现有小标题作键，源码与图证同源。需流程图时加 `--flowchart part_002=flow.json`（先 `flowchart-check flow.json`，目标须为已选表格单元格）；无截图时省略 context。

```powershell
python core/cli.py first-report-run --draft draft.json --content content.json --context context.json --out report.docx
# 已匹配档案改用下行，不改档案；临时范围在 use 时用 --only 指定。
python core/cli.py first-report-run --use-plan use.json --content content.json --context context.json --out report.docx
```

仅 `ok=true` 且为 `pending_confirmation`（首次）或 `passed`（复用）才展示。首次必须给用户看真实 DOCX、关键截图和版式；自动核验不是语义或版式确认。用户拒绝就用 `first-report-reject --draft draft.json --feedback "实际意见"`，修订重跑。只有明确确认才执行：

```powershell
python core/cli.py first-report-confirm --draft draft.json --report report.docx --confirmed-by "用户"
python core/cli.py accept draft.json
python core/cli.py finalize draft.json
```

**边界**：需要可交互、可见、可前置的 Windows 普通桌面与足够权限；双窗像素核验用 Pillow，交互差异使用现有图像依赖（Pillow）。受保护窗口、安全桌面、转交既有进程、退出不可观察、无法验证动作的应用不保证支持。overlay/并排是二次合成，不冒充单帧。随包 PyCharm/VS Code 仍为 candidate，Code::Blocks 为 ported；新路径不意味着它们或其他软件实机验收。发布共享另征用户同意；本版内联 recipe 不支持共享打包。进阶参考：`docs/report_reference.md`；验收条件和 `integrations/ide-run-capture` 证据细节见 `docs/screenshot_memory_workflow.md`。
