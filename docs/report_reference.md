---
name: lab-report-skill
description: 通用 Word 实验报告生成助手。学习用户模板和 golden 样本，确认可填范围和版式，按实验任务生成报告并验证正文、源码与真实截图/流程图；后续复用已确认档案。
version: "0.44.0"
reference_only: true
license: MIT
---

# 报告制作进阶参考（v0.44.0 工作流存档）

本页为上版进阶参考；截图接入以 SKILL.md 与 docs/screenshot_memory_workflow.md 为准。

从 Skill 根目录运行以下命令，输出文件写入本次任务工作区。示例名和 part id 必须替换为实际值。先取得用户的 `.docx` 模板、题目、golden 样本（如有）、已有源码和运行条件；没有模板就请用户提供或选择一份实际的模板，不猜造学校格式。CLI 的管道输出和 JSON 文件用 UTF-8。没有真实运行证据，不能把运行结果或异常写成事实。

## 入口：先查可复用档案

```powershell
python core/cli.py use "template.docx" --course "课程名" --report-type "实验报告" --out use.json
```

读 `use.json`：`matched` → [档案复用](#后续生成)；`no_profile` → 首次学习；`ambiguous` → 用户选档案，再带 `--profile-id` 执行；`style_changed`、`profile_missing` 或 `profile_mismatch` → 先解决冲突，不盲目套旧档案。读取已匹配计划的 `usage_line` 和 `parameter_report` 回显参数；新模板创建草稿后用 `params-report --draft`。

## 新模板：从确认范围到交付

**1. 生成草稿并记录用户决定。** 显示 `summary_lines`、`format_description` 和 `pending_confirmations`；集中询问影响成品的待确认项。用实际问题 id 逐条记录，省略 `--value` 表示用户接受该题推荐。新模板不能用样品预览代替完整报告确认。

```powershell
python core/cli.py draft "template.docx" --course "课程名" --report-type "实验报告" --first-learning --out draft.json
python core/cli.py answer draft.json --id q1 --value "沿用模板"
python core/cli.py part-list draft.json
python core/cli.py params-report --draft draft.json
```

填充范围按用户确认的 `display_no` 或标题；正文内容用 `part_id` 作为键。如果只是答复结构题、或字体回答返回 `setting_applied=false`，再用 `part-set` / `set-setting` 应用决定。按 golden 样本保留标题、实际小节和编号；模板自带且不改写的部分设为只读（`part-set draft.json --id ... --fillable false`）。标题后填内容用 `after_first`；多个现有小标题用 `sections`。不要默认用 `append` 或覆盖标题。

**2. 写完整内容和资产。** `content.json` 只含选中部分，例如 `{"part_001":["1. 第一条","2. 第二条"],"part_002":{"现有小标题":["正文"]},"part_003":["1."]}`。普通部分用文本或字符串数组，`sections` 以精确锚点为键，`figure_slots` 只用题号/短图注。代码部分按模板放真实源文件内容；按 golden 给每个编号条目独立成段。不用占位文字代替资产。若 golden 是题号与实拍对应，例：

```powershell
python core/cli.py part-set draft.json --id part_003 --write-mode after_first --figure-labels "1." --figure-layout ide_plus_gui --source-part-ids part_004
```

GUI 用 `ide_plus_gui`（单帧重叠），控制台可用 `single_window`，`screenshot_mode` 必须与图形政策一致。`--source-part-ids` 仅在相应部分确实保存本次运行源代码时使用。启用流程图时，按真实算法写规范，例如 `{"nodes":[{"id":"s","text":"开始","shape":"terminal"},{"id":"e","text":"结束","shape":"terminal"}],"edges":[{"from":"s","to":"e"}]}`（仅结构示例），运行 `python core/cli.py flowchart-check flow.json`。把流程图交给第 4 步的 `--flowchart`，目标须为模板已选的流程图/算法设计表格单元格。若当前模板结构不支持自动嵌入，不要降级门禁；让用户选可支持的位置。只有用户确认本次不需要某资产，才把对应设置设为 `off`。

**3. 需要截图时登记需求和绑定。** 每个题号一条记录：`{"requirements":[{"part_id":"part_003","slot":"1.","software_id":"实际软件标识","scene":"实际场景标识","layout":"ide_plus_gui","params":{}}]}`。展示候选记忆、样张和限制，由用户决定。没有候选自动进入 `new`；`ported/stale` 不能直接沿用。

```powershell
python core/cli.py screenshot-requirements --draft draft.json --spec requirements.json
python core/cli.py screenshot-memory-decide --draft draft.json --requirement-id sr_001 --decision reuse --adapter-id ID
```

`adapt/new` 时，先产出实际 candidate 再绑定。描述符最少包含 `adapter_id,adapter_kind,software_id,scene,layout,version`；脚本适配器用 `adapter_kind=script` 和可解析的 `entry`，接收 `--request` JSON、`--out-dir`，输出契约规定的 `result.json` 和真实证据。已有适配器按其描述符及 README 提供参数；新适配器按 `docs/specs/screenshot-memory.md` 和 `adapters/README.md` 开发，不能假定任意应用已适配。若当前环境无法采集，报告阻塞及所需动作，不伪造或交付半成品。

```powershell
python core/cli.py screenshot-memory-register --file candidate.json
python core/cli.py screenshot-memory-bind --draft draft.json --requirement-id sr_001 --adapter-id ID --version VERSION
```

`adapt` 可用 `screenshot-memory-register --base 旧ID --new-adapter-id 新ID --version VERSION`（可选 `--file` 覆盖配置）。上下文 JSON 填**本次**适配器需要的项目路径、入口、源码与输入/交互，例如 `{"project_dir":"实际项目目录","entry_file":"main.py","source_files":["main.py"],"by_requirement":{"sr_001":{"input_text":"3+5"}}}`。同名字段按全局 context、该需求的局部 context 顺序覆盖草稿需求参数；多个题目分别传 `by_requirement`。无需截图时跳过此步，且不传截图 context。

**4. 生成并检查。** 以下示例同时启用了截图和流程图；不需要某资产时省去对应参数；多个流程图目标可重复传 `--flowchart`。该命令运行适配器、嵌入资产并执行严格验证。仅在 exit 0、`ok=true`、`status=pending_confirmation` 时，展示真实 DOCX 和关键页给用户审阅。失败查看 `error_code`、`next_actions`、`verification`；不要交付失败的 DOCX。截图或版式需要实机/人工复核时如实说明。

```powershell
python core/cli.py first-report-run --draft draft.json --content content.json --out report.docx --context context.json --flowchart part_002=flow.json
```

**5. 用户明确确认后再建档。** 不满意就记录 `first-report-reject --draft draft.json --feedback "实际意见"`，修正、重跑并再次展示；修改设置、填充部分或截图绑定会使已生成的确认记录失效。不要替用户确认，不默认发布记忆。

```powershell
python core/cli.py first-report-confirm --draft draft.json --report report.docx --confirmed-by "用户名称"
python core/cli.py accept draft.json
python core/cli.py finalize draft.json
```

截图状态与边界：

- **先检查运行条件**：截图执行器需要可交互的 Windows 桌面、能前置的目标窗口、允许启动子进程/注入必要输入的沙箱与同等权限，及当前工作区写权限。锁屏、不同完整性或过严格的沙箱可能阻断；VS Code/Electron 已知 Low 完整性下失败，按适配器文档在正常桌面复验，不绕过沙箱。两套 Tk 适配器还需要配置好的 IDE、带 Tk 的项目解释器与运行适配器的 Pillow/numpy。目标窗口、SDK、DPI、源码和输入需按本次任务核对。
- **从零开始不要求已建档**：首次学习在草稿中登记本次需求并选择/绑定可运行适配器；复用时才需要匹配且绑定可用的档案，仍须提供本次项目、源码和输入。只读本页能理解流程，不会使未接入的软件自动可用；碰到缺能力按对应适配器 README 操作或报告阻塞。
- **配方与门禁不同**：可对可定位、允许捕获的 Windows 窗口尝试底层 `screenshot-window` / `screenshot-recipe`。新软件没有匹配记忆时进入 `new`，不会自动生成适配器。证据型 `declarative_recipe` 只接受恰好一个窗口（`single_window`）并要求真实观察退出码；不支持 `ide_plus_gui`、拼接或 overlay。泛用抓图或已有 PNG 不等于可通过报告证据门禁。
- **确认责任**：用户决定模板范围、参数和记忆选择，审阅首份完整 DOCX 后明确确认；需要时处理无法自动解决的弹窗，另行同意共享发布。自动像素/几何复核不替代对运行结果、截图语义和版式的核对。

- `verified`：真实运行 + 证据门禁 + 首次完整报告用户确认；`candidate`：待确认；`ported`：旧实现迁移（Code::Blocks 17 当前状态，**不得冒充 verified**）；`stale`：版本/OS/DPI/样张/上次运行失败触发，必须复验。
- 内置记忆：`screenshot_memory/builtin/`（`codeblocks17.console_compact` / `console_overlap` = ported；`pycharm.tk_single_frame_overlap` = candidate，2026.2.1 + Tk 真实 smoke 已通过、历史验收只升级隔离本地条目；随包条目仍未升级；`vscode.tk_single_frame_overlap` = candidate，适配器/测试已交付但真实 smoke 因当前 DSH Low 完整性/Electron 启动阻止未跑通，需正常桌面按 `adapters/vscode_tk/SMOKE.md` 复验）。未实机不得标 verified。
- `ide_plus_gui` 仍是自动单帧重叠（`single_frame=true, composite=false, overlap_confirmed=true`）；拒绝横向拼接/旧 v0.39 证据；`verify` / `completion-check --evidence` 门禁不降级。
- 共享发布必须用户确认：`screenshot-memory-publish --shared-root screenshot_memory/shared` 先预览，用户明确同意后加 `--user-confirmed`；发布时脱敏本机路径/账号/题目数据；导入默认不信任 verified（需 `--accept-verified`）。导出/导入：`screenshot-memory-export` / `screenshot-memory-import`。
- 未随包交付或验收 Excel、浏览器的场景化适配器；能否低层抓窗口需在目标桌面验证，不能据此宣称整套报告证据链获支持。
- 截图耗时先看 `timings.adapter.stages` 和 `adapter_log.json`。PyCharm/Tk 在已知默认启动目录不兼容时，可按其说明显式选用隔离 profile；这不是跨适配器参数。共享像素扫描仅适用于调用 `ide-run-capture/win_ui.py` 的路径，不代表截图全流程提速。
- 不设固定分钟 SLA；记录 `timings`，避免无谓 CUA 定位与返工。真实 PyCharm 首次冷启动可能 2–3 分钟（隔离 profile/索引），后续复用需实测。
- **弹窗阻塞（通用，不针对单一应用）**：Windows `script` runner 默认启用弹窗看门狗（可关闭），按进程范围和模态窗口规则识别；进程内声明式 runner、直接调用旧截图脚本不走这一层。首次聚焦失败会再试一次，仍失败则返回阻塞。有标题阻塞弹窗约 4.5s、无标题启动/进度弹窗约 20s 后，**先做一次通用「默认动作」**：把弹窗置前按 Enter（= 弹窗自己的默认按钮，如「Open Project」的 This Window、确认框的「确定」），等价于用户按回车；不看应用名/不按窗口类分支，弹窗消失就继续跑（记 `auto_answered` warning）；仍不消失才中止。凭据/付款/许可类（password、sign in、登录、license、激活、支付…）不代答，返回 `error_code=popup_blocking` → 请用户处理；关闭后重跑 `first-report-run` 或 `screenshot-memory-revalidate`。无害提示（Tip of the Day/Release Notes）自动关闭并记 warning。详见 `docs/screenshot_memory_workflow.md` §6。
- **独立桌面弹窗诊断**：遇到疑似阻塞时（包括不在适配器 runner 内），先 `python core/cli.py popup-scan` 获取弹窗标题/进程/kind/hwnd；无害提示可 `popup-dismiss --hwnd <id>`；`user_required` 里除凭据/付款/许可类外，匹配规则且能取得焦点的阻塞弹窗，脚本看门狗才会试一次**通用默认动作**（不看应用名）。独立 CLI 的 `auto_answerable` 只是看门狗策略提示，不会发送按键；仍 `popup_blocking` 才请用户处理。不要反复用 CUA 点击。

## 每次回复的强制参数回显（含演示/实拍）

**每一次**回复开头都先回显参数，不区分正式生成、样品预览、截图实拍、临时演示；缺一次都算交互错误。标准来源是：

- 已有档案：`use ...` 输出中的 `usage_line` + `parameter_report`（或 `params-report --profile <id>`）；
- 首次学习/改稿：`python core/cli.py params-report --draft draft.json`；
- 不要手写/猜参数，不要只贴 `settings.json` 的原始值。

必须包含：**模板名称、课程/类型、档案 id、档案版本、填充范围**；并给出可读的字体、字号、行距、编号、写作风格、截图/流程图参数。推荐格式：

```text
本次使用：《可视化程序设计》实验1- Python数据类型 - 学号 - 姓名
课程/类型：可视化程序设计 / 实验报告
档案：<user>/c4f09a68648647c0（档案版本 v1；技能版本 v0.35.0）
填充范围：全部可填区域（fill_scope=all；8/8 部分）

字体与版式：
- 字体：中文 宋体 / 西文 Times New Roman（沿用模板）
- 字号：小四（12pt，沿用模板）
- 行距：1.5 倍行距（沿用模板；模板值 360/auto）

其他参数：
- 编号：按模板当前顺序（template_order）
- 写作风格：固定学术实验报告体（academic）
- 运行截图：自动生成（auto）；截图方式：同软件运行截图（single_window）
- 流程图：自动生成（auto）
```

强制规则：

- 字体/字号/行距必须用可读中文词：`宋体`、`Times New Roman`、`小四（12pt）`、`固定值 20 磅`、`1.5 倍行距`、`最小值 20 磅`……；不能把 `? + ?`、`inherit_template`、`360/auto`、`12.0pt` 这类内部值当作唯一汇报。内部值只可放括号里作复核。
- 示例仅说明格式，实际以 `parameter_report` 为准：`360/auto` 要报 **1.5 倍行距**，只有 `400/exact` 才是 **固定值 20 磅**；不要套用示例或互相混写。
- **档案版本**取 `profile_version`（一般 `v1`），不是技能版本（如 v0.35.0），也不是建档时的 `skill_version`（如 v0.28.1）；`档案 id` 与版本都要写。
- 把“档案默认参数”和“本次临时参数（`--only`、临时截图 recipe 等）”分开写。临时项必须标注 **“仅本次，未写入档案”**；不要把实拍/演示 recipe 写进档案，也不要把临时参数混成档案默认。
- 档案/草稿参数变化后重新生成 `params-report`，不要复述上一次的旧表。

## 草稿编辑与旧版样品兼容

> **新模板首次学习请以“新模板：从确认范围到交付”为主流程**；以下 `sample → approve-sample`
> 是旧稿兼容/中间预览路径，不能替代首次完整报告的用户确认（`first-report-confirm`）。

1. 请用户上传 `.docx` 模板（先选择实际模板，不凭空生成学校格式）。
2. 使用核心 CLI 读取模板并选候选区域，生成草稿：

   ```bash
   python core/cli.py inspect <模板.docx> --out <工作区>/contract.json
   python core/cli.py defaults <工作区>/contract.json --out <工作区>/defaults.json
   python core/cli.py parts <工作区>/contract.json --out <工作区>/contract_with_parts.json
   python core/cli.py draft <模板.docx> --course <课程> --report-type <报告类型> \
     --ids <确认的候选 region id...> --out <工作区>/draft.json
   ```

3. 阅读 `inspect` 的候选区域与 `draft` 的 `summary_lines`，按设计方案向用户展示：
   - 模板名称、结构指纹；
   - 候选可填部分及模板实际顺序（编号不写死，先显示建议）；
   - 默认填充范围、模板检测到的字体/字号/行间距线索、截图/流程图默认、固定学术风格；
   - 低置信度且会影响结果的项目，集中列入“需确认清单”，附推荐答案，最多 3～5 项。
4. 低置信度且会影响结果的事项用 `ask` 加入“需确认清单”。`create_draft` 会自动加入：未传 `--ids` 时的“自动选择候选部分”、截图开启时的“截图方式”、以及**每次首次学习的“字体、字号、行间距”确认题**（推荐沿用模板）；每项带推荐答案，最多保留 3～5 项。字体/字号/行间距必须让用户明确确认，不能只展示在汇总里。

   **模板结构分类（先于填写，必做）**：`part-list` 与 contract 的 `structure_hints` 给出通用结构线索，不按课程名写死：
   - `suggested_write_mode="sections"`（通常意味着多个短小标题 + 空白占位行）：`make_parts` / `part-add` 已自动设为 `write_mode=sections`；该 part 的内容必须写成 `{锚点标题: 文本或行数组}`，渲染后会清掉空白占位段并逐小标题落位；不要再把整块内容 `append` 到末尾。
   - `template_supplied_candidate=true`（没有空白占位、像模板已给全内容）：这只是**提示，不是自动只读**；若用户没有要求改写该区域，先 `part-list` 核对后用 `part-set --id part_xxx --fillable false` 设为只读，**不要填、不要追加同义复述**。汇总卡也会显示此提示。
   - `write_mode=append` 默认被 `render`/`generate` 拦截：整块追加会越过小标题、堆到单元格末尾，是实验5报告错位/过度填充的直接原因。需要整块追加时必须先得到用户明确同意，再加 `--allow-append`；优先用 `sections` / `after_first` / `replace`。
   - `fillable=false` 的只读部分默认不能写；`--only` / content 也不要包含，若确需填写先 `part-set --fillable true`，或用户明确同意后加 `--allow-readonly`。
   - 不要依赖模板“自动看起来完整”：是否有空白占位、是否有多个小标题，以 `inspect` 的 `structure_hints` 与用户确认的 `part-list` 为准。
   - **参考样板形态 / 图形型部分（figure_policy，必做）**：若参考样板把某个部分做成“题号 + 运行截图，几乎没有描述文字”（例如实验结果），必须把该 part 设为图形型，而不是逼模型写说明文字：

     ```bash
     python core/cli.py part-set draft.json --id part_018 \
       --content-kind figure_slots --figure-labels "1.,2.,3.,4." \
       --figure-layout ide_plus_gui \
       --reference-note "实验1 PDF 第2-3页：题号+同窗截图，无描述文字" \
       --source-part-ids part_014
     ```

     `--figure-layout ide_plus_gui` 用于 GUI 程序；控制台程序可用 `single_window`。`--source-part-ids` 指向附录源码 part，供 completion-check 核对“报告里的源码是不是实际运行那一份”。
     - 图形型 part 的 sample/final `content` 只写题号/短图注：`["1.", "2.", "3.", "4."]` 或 `{"items":[{"slot":"1."}]}`；禁止长段效果描述。`allow_prose=false` 是默认值；写长文会在 audit/sample/completion-check 报错。
     - 图形型 part 不按 `prompt_aspects` 强迫写文字；其维度由图/短图注/evidence 覆盖。
     - 没有参考样板或用户未确认时，不要自行猜测图形型/题号数量；先问用户并记录 `reference`。
5. 用户不调整就按默认生成样品；用户可按汇总卡设置编号修改草稿：

   ```bash
   python core/cli.py settings draft.json
   python core/cli.py set-setting draft.json --index 1 --value "只填第 2 部分"
   python core/cli.py set-setting draft.json --key screenshot --value auto
   python core/cli.py set-setting draft.json --key typography --value '{"body":{"size_pt":10.5,"line_spacing_pt":20,"first_line_chars":2}}'
   ```

   `settings` 返回的 index 是设置序号，与可填部分的 `display_no` 不同；“只填第 2 部分”里的 2 指模板已确认的部分编号。用户说某部分改名、改编号、不填时，用 `part-list` 查看后 `part-set`；需要新增/删除部分用 `part-add` / `part-remove`。

   若用户要改字体/字号/行间距：先 `answer` 记录其回答（如果直接回复了自定义内容，`answer` 会记录但把 `setting_applied` 标为 false），再按用户要求构造 `typography` 设置并写入：`{"heading": {...}, "body": {...}}`，可用字段 `east_asia_font`、`latin_font`、`size_pt`、`bold`、`line_spacing_pt`、`line_rule`、`first_line_chars`、`alignment`、`space_before_pt`、`space_after_pt`。也可写 `"inherit_template"` 恢复沿用模板。渲染时传 `--typography <profile>/typography.json`。

   ```bash
   python core/cli.py part-list draft.json
   python core/cli.py part-set draft.json --id part_001 --label "实验方案" --display-no 4
   python core/cli.py part-set draft.json --id part_002 --fillable false
   python core/cli.py part-set draft.json --id part_003 --write-mode sections
   python core/cli.py part-set draft.json --id part_004 --figure-labels "1.,2." --figure-layout ide_plus_gui
   python core/cli.py part-add draft.json --region-id t0_r8_c0
   python core/cli.py part-remove draft.json --id part_003
   ```

   对每个问题用 `answer` 记录决定；**只有用户明确说“全部按推荐”才可用 `accept --use-recommendations`**。`answer` 如果 `target` 是设置 key（如 screenshot/flowchart/fill_scope）会自动通过 `set_setting` 应用答案；target 不是设置（例如 `parts`）时只记录答案，部分/编号改变需用 part-set/part-add/part-remove。修改设置或部分会让已批准/待确认的样品变成 `stale`，必须重新 `sample` → `approve-sample` 后再 accept。未确认的草稿不能 `accept`。
6. 生成一小段样品（或用户要求的完整草稿）并提交：

   ```bash
   python core/cli.py sample draft.json sample_content.json --note "首版样品"
   ```

   样品 content 建议用 `{part_id: 文本或行数组}` 映射；`write_mode=sections` 的 part 用 `{锚点标题: 文本或行数组}`；**`figure_slots` 的 part 用题号列表/items（如 `["1.", "2.", "3.", "4."]`），不写长段文字、不放“待插入截图”占位句**。然后用 `sample-preview draft.json --out sample_preview.docx` 生成真实模板预览，向用户展示预览并请用户确认“满意/需要改”。不满意时记录 `revise-sample draft.json --feedback "<具体意见>"`，再生成下一版并再次 `sample`；`revision` 会递增。用户明确接受后运行 `approve-sample draft.json`。如果 sample content 只是普通文本，仍可记录，但不能套模板预览。`submit_sample`/`sample-preview` 会拒绝图形型 part 的长描述文字；遇到“无图可放”的矛盾时只写题号并说明正式阶段补图，不要用文字或占位句填满。
7. **样品已 approved 后**，才运行 `accept draft.json`（或 `--use-recommendations`）和 `finalize draft.json`（可加 `--profiles-root`）；之后同一模板不再重复询问。`accept` 会拒绝没有已批准样品的草稿；没有 `accepted`、仍有待确认事项或样品未批准的草稿都会被 `finalize` 拒绝。样品的修改意见会写入 `feedback.jsonl`。

## 后续生成

入口命令生成的 `use.json` 必须为 `matched`。按 `fill_plan.part_ids` 和 `contract.parts` 准备新内容；需要只写部分时，在 `use` 加 `--only "只填第 4、6 部分"` 重新输出计划。只回显当次范围，不写回档案。已有截图绑定会重跑所选部分，必须提供新 `--context`，不会把档案里的项目路径、源码或输入当成当次参数。若新题目的软件、场景或题号与旧档案不同，应先调整档案的确认范围/绑定，不能假借旧证据。旧档案没有截图绑定时走本节后面的手工资产流程，或重新学习模板补齐绑定。

```powershell
python core/cli.py first-report-run --use-plan use.json --content content.json --out report.docx --context context.json --flowchart part_002=flow.json
```

省去本次不需要的资产参数。仅 exit 0、`ok=true`、`status=passed` 才交付；附最终报告与必要验证/证据路径。这里不运行 `confirm/accept/finalize`，不会修改模板档案。以下保留档案维护与低层命令供异常处理和旧流程使用。

- 用户说“以后默认只填第 4、6 部分”时运行：

  ```bash
  python core/cli.py set-default <模板.docx> --course <课程> --report-type <报告类型> \
    --request "只填第 4、6 部分"
  ```

  这会更新档案的 `fill_scope.json`；不要用 `--only` 的临时请求改默认。
- 用户说“修改模板设置/修改档案”时：

  ```bash
  python core/cli.py profile-edit <profile-id> --out draft.json
  ```

  这会读取已学档案生成一个新的可编辑草稿（`profile_version` 加 1，原档案暂不动）；随后照常 set-setting/part-set → sample → sample-preview → approve-sample → accept → finalize。finalize 会覆盖同一个档案 id 并更新索引。`profile-list` 可查看档案 id；`profile-delete <id>` 删除档案目录和索引项（不可撤销）。

  每次覆盖同一档案前会自动保存旧版本到 `profiles/_history/<id>/vN`。查看/恢复：

  ```bash
  python core/cli.py profile-history <profile-id>
  python core/cli.py profile-rollback <profile-id> --to-version 1
  ```
- 每次回复开头回显本次使用的模板（名称/课程/类型/档案 id/档案版本）和填充范围，并带上可读字体字号行距（用 `parameter_report` / `params-report`）；用户可回复“换模板”“修改模板设置”。
- 用户可每次临时指定“只填第 X 部分”“只填某个部分的小节/字段”；按用户确认的编号表解析，未选中的模板部分保持原样。
- “本次只填”不改变默认；“以后都只填……”才更新 `fill_scope.json`。
- 每个编号条目在 Word 中必须独占一段；不同条目不能挤在同一段。`data.json` 用 `\n` 分隔；聊天 Markdown 预览用空行或标准列表。
- 代码区域默认不加额外边框/底纹；模板原有边框保留。
- 学术风格固定：客观、简洁、术语一致；个人偏好只保留弱化的正式表达习惯，不学口语、情绪、口头禅。
- 开放章节（如“六、实验小结（包括……等）”）不默认加固定小标题；按语义覆盖检查，不强制子串。
- 模板结构支持：顶层表格单元格、嵌套表格内层单元格、顶层正文段落、独立文本框（`w:txbxContent`）、块级与内联内容控件（`w:sdt`）、页眉和页脚段落。外层单元格含嵌套表格时仍不能整体替换，只能填它的内层单元格；内联控件只支持文本替换（不支持自动编号/嵌图）；页眉页脚中的文本框/内容控件不单独解析。locator 由 `inspect` 写入 contract.parts，确认部分编号仍以 `display_no` 为准。
- 编号设置：默认 `numbering=template_order`，编号文字由内容自身携带。用户明确要 Word 自动编号时改为 `word_auto`；`render` / `generate` 用 `--numbering word_auto` 或 `--numbering <profile>/settings.json`（也接受 draft.json 路径）指定，`sample-preview` 会自动读取草稿的 numbering。该模式只识别段首显式号码（`1.`、`1、`、`一、`、`（二）` 等），剥掉后写入真正的 Word `w:numPr` + `numbering.xml`，按 part 和阿拉伯/中文样式重新起号；不改变模板原有编号样式，也不支持任意层级/章节编号。未选该设置时不要声称已有 Word 自动编号。
- 生成内容在 render 前运行：

  ```bash
  python core/cli.py deai-content content.json contract_with_parts.json --out content_clean.json
  ```

  也可以直接在 `render` 时用 `--deai` 自动完成同一清理（可加 `--deai-report` 保存报告），推荐默认用这个；`deai-content` 用于需要提前查看清理结果的场景。它会清理 emoji、Markdown 残留、零宽字符等；`·` 按上下文判断（人名/化学式保护）；“综上所述”等套话只给 warnings 不删除；默认跳过标签含附录/源码/代码的 part，可用 `--code-ids` 显式指定。不要误改代码、模板固定文字和开发流程的 `→`。这是格式残留检查，不承诺规避 AIGC 检测。

- 写 Word 前运行内容级启发式检查：

  ```bash
  python core/cli.py audit-content content_clean.json contract_with_parts.json --out content_audit.json
  ```

  `ok=false` 表示有空内容/占位符等必须先修的问题；warnings 可能是口语、重复句、开放章节维度未覆盖或 deai 提醒，要逐条语义复核。`prompt_aspects` 是模板括号提示的要求维度（例如实验小结的收获/心得体会/注意事项/存在问题及解决办法/建议），不强制加小标题。检查返回码：errors 为 1，否则 0。

  推荐直接使用一键管线（等价于 audit → deai → render → verify → manifest）：

  ```bash
  python core/cli.py generate template.docx contract_with_parts.json content.json \
    --out report.docx --audit --deai --typography <profile>/typography.json
  ```

  查看返回的 `status`：`passed` 才通过；`blocked_audit` 表示未写 docx；`verify_failed` 表示文件已写但校验未通过。默认生成 `<输出名>.manifest.json`，可用 `--manifest` 指定路径。

- 流程图（若用户启用/模板要求）：先根据代码或算法生成 `flowchart_spec.json`（节点/连线的标准 spec），再：

  ```bash
  python core/cli.py flowchart-render flowchart_spec.json --svg chart.svg --png chart.png
  python core/cli.py flowchart-embed flowchart_spec.json --docx report.docx \
    --contract contract_with_parts.json --part part_003 --out report_with_chart.docx
  ```

  先运行 `python core/cli.py flowchart-check flowchart_spec.json`，只有 `ok=true` 才嵌入。可先运行 `python core/cli.py asset-plan contract.json settings.json --flowchart-spec flowchart_spec.json` 查看资产计划；`needs_spec`、`needs_target`、`needs_provider` 等状态必须如实告知用户。当前嵌入只支持 `table_cell` 定位的 part；如果目标是段落，需要先让用户确认放到哪个表格部分或暂不外嵌。

- 截图（若用户启用/模板要求）：

  先让用户选截图方式，不能静默假设。模板有“截图/截屏/运行结果”等文字时 `create_draft` 会自动生成确认题；用户后来才 `set-setting ... screenshot auto` 或主动要求截图时，用 `screenshot-mode-question` 补问（幂等，不看模板文字，只看 `screenshot=auto` 且 `screenshot_mode=unset`）：

  ```bash
  python core/cli.py screenshot-choices
  python core/cli.py screenshot-mode-question draft.json
  python core/cli.py set-setting draft.json --key screenshot_mode --value single_window
  ```

  - `single_window`：**仅控制台程序**（同软件运行截图）——在代码所在的编程软件里运行代码，再截同一个窗口；代码和软件自己的 Run 输出在同一张图里；它不是 GUI 程序的默认模式；
  - `ide_plus_gui`：**GUI 程序唯一允许的自动模式**——程序窗口**直接叠在 IDE 上**，由 `run_and_capture` / `gui-workflow` 自动建立 IDE 在后、app 在前的 z-order、校验几何重叠与遮挡，抓整屏后按 IDE 区域裁成 **单帧重叠图 `fig_<shot>.png`**（`single_frame=true, composite=false, overlap_confirmed=true`）；**不再接受把两张分拍图横向拼接**。使用内置 `integrations/ide-run-capture` 子 skill 采集（也可单独使用）；
  - `overlay`：程序界面整窗作底图，外部控制台的运行结果窗口覆盖在它上面；这是合成图，不是 IDE 内运行，仅当运行结果只能出现在独立控制台时用；
  - `side_by_side`：编辑器 + 控制台两窗口左右拼接；默认 `fit=height` 等高适配（较高窗口等比缩到较矮窗口高度，不再白底补空），可显式 `fit=crop` 或 `fit=none`；
  - `full_screen`：整屏截图；
  - `existing_file`：用户已有截图直接插入。

- **GUI 程序（Tkinter / Qt / WinForms 等）必须用 `ide_plus_gui`**：真实运行结果在独立应用窗口。`single_window` 只能截到 IDE 的代码+Run 面板，**不能**把 GUI 结果塞进同一 PyCharm 窗口；`overlay` 只定义“程序界面+外部控制台”，也没有 Tk 的“外部控制台结果窗”，不能假装修成叠窗。GUI 由 `ide-run-capture` 自动采集：`raw_ide`（代码+Run 面板）+ `raw_app`（真实 GUI 窗口）+ **单帧重叠主图 `fig_<shot>.png`**（程序窗口叠在 IDE 上，整屏抓取后裁 IDE 可见区域，`composite=false`）。工具会自动把无关窗口压到 IDE 下面、校验 `app_above_ide` / `overlap_ratio` / `obstructions`；**不需要 Agent 记住“全程不切换窗口”**。`compose_evidence.py` 不再用于 `ide_plus_gui`（旧横向拼接图会被 verify / completion-check 直接拒绝）。不得用裸 GUI 窗口、空窗口、代码截图或文字描述冒充。交互按钮用 `Tab` 聚焦 + `Space` 触发并逐状态复核；Canvas 关闭用 `Window.Close`，确认同一进程继续到 Turtle。实机步骤与坑见 `adapters/PYCHARM_E2E.md` 附录与内置 `integrations/ide-run-capture/SKILL.md`。

  未选择时 `asset-plan` 返回 `needs_mode`；`existing_file` 但没给文件返回 `needs_screenshot_file`；需要抓取时返回 `needs_capture`。

  **推荐用统一命令完成“截图→校验→嵌入”**：

  ```bash
  python core/cli.py screenshot-apply --docx report.docx --contract contract_with_parts.json \
    --part part_003 --draft draft.json --recipe shot_recipe.json \
    --out report_with_shot.docx
  ```

  - `single_window`：`recipe.windows` 必须正好 1 个窗口（代码所在的编程软件）；用 `actions` 调该软件自己的 Run，再用 `type_text` 喂 stdin；
  - `overlay`：`recipe.windows` 必须 2 个窗口，**第 1 个是程序界面底图，第 2 个是外部结果浮窗**；会自动使用 overlay 布局，结果窗口覆盖到底图上；
  - `side_by_side`：`recipe.windows` 必须 2 个窗口（编辑器+输出）；`layout=horizontal` 默认 `fit=height`，按较矮窗口高度等比缩放较高窗口，避免补白；
  - `full_screen`：不需要 recipe；使用 `screenshot-screen` 能力；
  - `existing_file`：用 `--image <png>`（可重复），不抓屏。
  - `ide_plus_gui`：**不走旧 `screenshot-apply`**（它会明确拒绝）；请用内置 `integrations/ide-run-capture/scripts/gui-workflow.py`（自动运行/点击/单帧重叠采集/校验）→ `bundle_evidence.py` → `embed-figures` → `completion-check --evidence`。**不要用 `compose_evidence.py` 横向拼接**；`verify` 要求 `single_frame=true + overlap_confirmed=true`，旧横向拼接会报错。
  可用 `--mode` 直接指定并覆盖 `--draft` 中的选择；`--image-out` 指定截图保存位置；`--out` 省略时原子写回 docx。PNG 会先校验，再通过 `embed-png` 同样的机制追加到 table_cell part。

**同软件运行截图（默认，通用 pattern）**：不要在 recipe 里启动 `cmd`、`new_console` 或 `cmd /K ... python ...` 外部控制台；让 IDE 自己 Run，然后只截 IDE 窗口。不同编辑器只需替换标题和三个 UI 动作（运行快捷键 / 聚焦 Run 输出 / 输入内容），核心不写死 PyCharm：

  ```json
  {
    "windows": [
      {"name": "ide", "title_contains": "<IDE 窗口标题唯一片段>", "method": "auto"}
    ],
    "actions": [
      {"type": "focus", "title_contains": "<IDE 窗口标题唯一片段>"},
      {"type": "hotkey", "keys": ["<IDE 运行当前文件快捷键>"]},
      {"type": "sleep", "seconds": 2.5},
      {"type": "hotkey", "keys": ["<聚焦 Run / 输出面板快捷键>"]},
      {"type": "type_text", "text": "<程序需要的 stdin 文本，含换行；无输入就删掉此动作>"},
      {"type": "sleep", "seconds": 2.0}
    ]
  }
  ```

> **截图自动 DPI 回退（0.39.1）**：Windows 150%/200% 缩放下 `PrintWindow` 可能只把 Tk/WinForms 内容画在左上角、右侧/底部是黑边；`screenshot-recipe` 的 `method=auto` 现在检测 **内容覆盖率**，`<0.88` 时自动改用 AttachThreadInput 前置 + 屏幕抓取（`method_used=screen(auto:partial_content_0.42)`），并在结果里写 `content_coverage` / `fallback_reason`；仍低覆盖会带 `warnings`/`capture_warning`，不要再把黑图当正常交付。`screenshot-window`/`screenshot-apply` 走同一逻辑。`method=print` 保持原始 PrintWindow（无回退）。

  PyCharm 2026.2.1 已验证的映射：运行当前文件 `["shift","f10"]`、聚焦 Run 工具窗口 `["alt","4"]`、`type_text` 输入 stdin；先确保项目已配置 Python 解释器并且 `Shift+F10` 能在 PyCharm 内启动（如出现“未配置 Python 解释器”必须先修复）。`type_text` / `paste_text` 通过剪贴板 + Ctrl+V 把 Unicode/多行文本输入当前焦点控件（`press_enter:true` 可补换行），**必须先聚焦 IDE 的 Run 控制台**，否则会贴进代码编辑器；`hotkey` 前可加 `sleep` 等 Run 控制台出现；程序结束后再截唯一窗口。VS Code、CLion 等只要其 Run 输出在同一窗口内也走这个模式，按本机快捷键填写配方（不要声称未验证的适配已通过）。外部控制台型 IDE（旧版 Code::Blocks/Dev-C++）才退到 overlay 或 side_by_side。

  当运行结果只能在独立控制台窗口时，`shot_recipe.json` 的 `launch` 可启动 IDE/控制台命令并等待窗口，`windows` 负责定位和合成（overlay 只是视觉覆盖，不是 IDE 内运行）：

  ```json
  {
    "launch": [
      {"command": ["g++", "main.cpp", "-o", "main.exe"], "cwd": "<源码目录>", "wait": true},
      {"command": ["cmd.exe", "/K", "title my-console & main.exe"],
       "cwd": "<源码目录>", "new_console": true, "wait_for": "my-console",
       "sleep_s": 0.8, "terminate": true},
      {"command": ["code", "-n", "main.cpp"], "cwd": "<源码目录>"}
    ],
    "windows": [
      {"name": "editor", "title_contains": "main.cpp - Visual Studio Code"},
      {"name": "output", "title_contains": "my-console"}
    ],
    "layout": "overlay",
    "overlay_anchor": "top-right",
    "overlay_margin": 24
  }
  ```

  `launch[]` 的 `command` 是启动命令列表，可选 `cwd`、`wait`（等命令结束，编译/脚本用，非零退出即报错）、`new_console`、`wait_for`（唯一标题片段）、`wait_timeout_s`、`sleep_s`、`terminate`（只结束自己启动且标记的进程）。命令因软件/安装路径而异，需按用户环境填写或让其先打开窗口；没有内置每个 IDE 的适配器，但配方有 `actions[]`：`focus`（按标题/hwnd 聚焦）、`hotkey`（`"shift+f10"` 或 `["shift","f10"]`）、`type_text` / `paste_text`（`text` 或 `value`，可加 `press_enter`；通过剪贴板 Ctrl+V 输入当前焦点控件，用于 Run 控制台 stdin）、`sleep`、`wait_window`、`wait_file`；可在 `launch` 后、截图前执行，因此用户侧 Agent 可以观察并生成自己的 PyCharm 等适配配方（步骤见 `adapters/README.md`，示例 `adapters/pycharm.example.json`；PyCharm 2026.2.1 实机验收记录见 `adapters/PYCHARM_E2E.md`）。热键需要窗口能到前台；不支持任意菜单点击，不会读取 IDE 内部状态。`windows[]` 可用 `title_contains`（必须唯一）或 `hwnd`，可加窗口内 `crop: [x,y,w,h]`；`method` 默认 `auto`：先 PrintWindow，结果疑似黑屏/纯色时自动回退到 screen 抓取（临时前置目标窗口，可能抢一下焦点）；也可显式 `print`/`screen`。`layout=overlay` 时第 1 窗是程序界面底图、第 2 窗是运行结果浮窗；默认放在右上角，可选 `overlay_anchor`（top-left/top-center/top-right/center/bottom-left/bottom-center/bottom-right）、`overlay_margin`（默认 24 px）或 `overlay_position:[x,y]`（底图像素坐标）。如需左编辑右结果的拼接，用 `horizontal`（`gap_px` 控间隔，默认 `fit=height` 做等高缩放；`fit=crop` 按较矮窗口高度从顶部裁切保持像素 1:1；`fit=none` 恢复旧的白底补高；`fit_height` 指定统一高度）或 `vertical`。

  手工分步仍是低层入口：

  ```bash
  python core/cli.py screenshot-list --title-contains "Code::Blocks"
  python core/cli.py screenshot-window --title-contains "<唯一窗口标题片段>" --out run.png
  python core/cli.py screenshot-recipe shot_recipe.json --out run.png
  python core/cli.py embed-png --docx report.docx --contract contract_with_parts.json \
    --part part_003 --image run.png --width 280 \
    --caption "滴定装置" --caption-number 1 --out report_with_shot.docx
  ```

  `embed-png` 支持 `table_cell`（含嵌套内层）、`body_paragraph`、`textbox`、`content_control`；可多次 `--image`。`--caption` 可给每张图加 `图 N  文字` 题注（`--caption-number` 指定起始号；省略取文档已有最大“图 N”+1）；表格/文本框/内容控件为题注独立段，正文段落用同段换行题注以保持 locator 稳定。`screenshot-screen` / `screenshot-rect` 仅在用户明确要求时使用。对 C++/Code::Blocks 课程，若 Windows 装有 Code::Blocks 17 + 自带 MinGW 且源码目录纯 ASCII，也可用：

  ```bash
  python core/cli.py codeblocks-env
  python core/cli.py codeblocks-capture --src-dir <ASCII源码目录> --bin-dir bin \
    --out-dir shots --name exp1-1-1 --job exp1-1-1
  ```

  `codeblocks-env` 返回不可用时如实告知用户，不伪造截图；其他 IDE 用上面的 `launch` + `windows` 配方或人工截图。

## 领域能力

- 数据结构课程：如用户任务是平顶山学院数据结构实验 1–4，可沿用 `domains/pdsu-data-structures/SKILL.md` 的完整专用流程（自动填充、流程图、运行截图）。
- **数据结构实验报告**是平顶山学院《数据结构与算法》课程实验 1–4 的固定模板报告；旧版专门实现 [GMW001/pdsu-lab-report（dsa-lab-report）](https://github.com/GMW001/pdsu-lab-report) 是它的课程专用领域包与本项目前身，模板/字段/宋体五号固定 20 磅规范写死在旧流程里。它是**本项目的数据结构领域包**而不是通用报告入口：写数据结构实验 1–4 可继续用旧仓库的一键专用流程，也可在本项目学习该模板；其他课程、新模板、多模板档案、可读字体字号行距确认、同软件运行截图等统一用本项目。旧仓库首屏已加通用版入口。
- 其他课程：通用核心的 `template_parser`、`settings_resolver`、`onboarding`、`fill_planner`、`profile_store`、`renderer` 以及截图/流程图资产、PNG 嵌入、generate 管线已可用；完整自动对话向导仍由 Agent 驱动，实施前不要虚假声称已生成成品。

## 当前原型可运行的命令

```bash
python core/cli.py inspect <template.docx> --out contract.json
python core/cli.py defaults contract.json --out defaults.json
python core/cli.py parts contract.json --out contract_with_parts.json
python core/cli.py plan contract.json --request "只填第 4、6 部分"
python core/cli.py render <template.docx> contract_with_parts.json content.json --out out.docx
python core/cli.py generate <template.docx> contract_with_parts.json content.json --out report.docx --audit --deai
python core/cli.py render <template.docx> contract_with_parts.json content.json --out out.docx --typography <profile>/typography.json
python core/cli.py render <template.docx> contract_with_parts.json content.json --out out.docx --deai --deai-report deai-report.json
python core/cli.py render <template.docx> contract_with_parts.json content.json --out out.docx --numbering word_auto
python core/cli.py render <template.docx> contract_with_parts.json content.json --out out.docx --numbering <profile>/settings.json
python core/cli.py verify <template.docx> out.docx contract_with_parts.json
python core/cli.py verify <template.docx> out.docx contract_with_parts.json --content content_clean.json --draft draft.json --strict
python core/cli.py completion-check <template.docx> final_report.docx contract_with_parts.json --content content_clean.json --draft draft.json --out completion.json
python core/cli.py completion-check <template.docx> final_report.docx contract_with_parts.json --content content_clean.json --draft draft.json --evidence evidence/index.json --out completion.json
python core/cli.py embed-figures --docx report.docx --contract contract_with_parts.json --part part_018 --map figures_map.json --out report_with_figs.docx
python core/cli.py use <模板.docx> --course <课程> --report-type <报告类型> [--only "第 4、6 部分"]
python core/cli.py set-default <模板.docx> --course <课程> --report-type <报告类型> --request "第 4、6 部分"
python core/cli.py use <模板.docx> --profile-id <profile-id>
python core/cli.py params-report --profile <profile-id>
python core/cli.py params-report --draft draft.json
python core/cli.py profile-list
python core/cli.py profile-edit <profile-id> --out draft.json
python core/cli.py profile-delete <profile-id>
python core/cli.py profile-history <profile-id>
python core/cli.py profile-rollback <profile-id> --to-version 1
python core/cli.py lookup <template.docx> --course <课程> --report-type <报告类型>
python core/cli.py draft <template.docx> --course <课程> --report-type <报告类型> --ids <region...> --out draft.json
python core/cli.py ask draft.json --question "<问题>" --recommendation "<推荐>" --target screenshot
python core/cli.py answer draft.json --id q1 --value "<用户回答>"
python core/cli.py settings draft.json
python core/cli.py set-setting draft.json --index 1 --value "只填第 2 部分"
python core/cli.py part-list draft.json
python core/cli.py part-set draft.json --id part_001 --label "实验方案"
python core/cli.py part-add draft.json --region-id <region_id>
python core/cli.py deai-content content.json contract_with_parts.json --out content_clean.json
python core/cli.py audit-content content_clean.json contract_with_parts.json --out content_audit.json
python core/cli.py flowchart-render flowchart_spec.json --svg chart.svg --png chart.png
python core/cli.py flowchart-check flowchart_spec.json
python core/cli.py flowchart-embed flowchart_spec.json --docx report.docx --contract contract_with_parts.json --part part_003 --out report_with_chart.docx
python core/cli.py asset-plan contract_with_parts.json settings.json --flowchart-spec flowchart_spec.json
python core/cli.py screenshot-list --title-contains "Code::Blocks"
python core/cli.py screenshot-window --title-contains "<窗口标题片段>" --out run.png
python core/cli.py screenshot-recipe shot_recipe.json --out run.png
python core/cli.py screenshot-choices
python core/cli.py screenshot-mode-question draft.json
python core/cli.py screenshot-apply --docx report.docx --contract contract_with_parts.json --part part_003 --draft draft.json --recipe shot_recipe.json --out report_with_shot.docx
python core/cli.py embed-png --docx report.docx --contract contract_with_parts.json --part part_003 --image run.png --caption "滴定装置" --caption-number 1 --out report_with_shot.docx
python core/cli.py codeblocks-env
python core/cli.py codeblocks-capture --src-dir <ASCII源码目录> --bin-dir bin --out-dir shots --name <name> --job <name>
python core/cli.py sample draft.json sample_content.json --note "首版样品"
python core/cli.py sample-preview draft.json --out sample_preview.docx
python core/cli.py revise-sample draft.json --feedback "句子再短一些"
python core/cli.py approve-sample draft.json
python core/cli.py accept draft.json
python core/cli.py accept draft.json --use-recommendations
python core/cli.py finalize draft.json
python -m unittest discover -s tests -v
```

`plan` 需要 `contract_with_parts.json` 里有用户确认过的 `parts`（`id`、`display_no`、`label`、`aliases`、`fillable`、`write_mode`、`content_kind`/`figure_policy`）；`inspect` 输出的是候选区域，不能直接当成已确认的编号表。`render` 的 `content.json` 是 `{part_id: 文本或段落数组}`；**`write_mode=sections` 的 part 是 `{锚点标题: 文本或行数组}`**；**`content_kind=figure_slots` 的 part 只能是题号/短图注（`["1.", ...]` 或 `{"items":[{"slot":"1."}]}`），模板只渲染题号，图片由 `ide-run-capture` + `embed-figures` 完成**。它只写选中的 part，未选中的模板内容保持原样。`--allow-append` / `--allow-readonly` 只能用于用户明确同意的例外，不能默认加上。

渲染后运行 `verify`；`ok=true` 才可视为通过本阶段检查。它检查：未选区域文字未变、选中区域没有 `{{...}}`/`TODO`/“待实际运行…”“运行效果截图待…插入”“暂无截图/流程图”等占位句、选中区域非空、每个编号条目独立成段（段落中不能出现两个 `1. ... 2. ...` 项）；除 document.xml 外，只有所选页眉页脚、自动编号和嵌图引起的合法包内部件变化被允许，其余 zip 部件仍要求字节一致。验证失败时退出码为 2。

### 最终完成门禁（每次交付前必须）

`generate`/`verify` 默认不知道草稿的截图/流程图设置；**“截图=auto / 流程图=auto”是计划，不是完成**。对 `figure_slots` part，`generate` 只渲染题号并返回 **`status=needs_assets` / `ok=false` / `complete=false`**，不会说 `passed`。必须按以下顺序完成真实资产：

1. 用 `ide-run-capture` 真实运行、自动采集 raw IDE + raw GUI + **单帧重叠主图** / evidence（`gui-workflow` 自动重排 z-order、处理遮挡；旧横向拼接被拒绝）；
2. 用 `bundle_evidence.py` 汇总 evidence index；
3. 用 `embed-figures --map` 按 slot 嵌图；`completion-check --evidence` 核对媒体 SHA、图数/顺序、截图模式、raw evidence、源码绑定。

内置采集器位于 `integrations/ide-run-capture/`（报告包内可直接运行；也可独立使用）。在 lab-report-skill 根目录常用命令：

```bash
python integrations/ide-run-capture/scripts/probe_env.py --project <专用项目目录> --python <python.exe>
# 推荐：单命令 GUI 证据编排（IDE profile 驱动；须已适配并验证；需已有 IDE 窗口；权限/焦点/按钮坐标/SHA 校验内置）
python integrations/ide-run-capture/scripts/gui-workflow.py --project <专用项目目录> \
  --file <目标.py> --out-dir evidence/gui --python <python.exe> \
  --profile integrations/ide-run-capture/recipes/pycharm_tk_gui.json \
  --app-title <GUI窗口标题> --interactions evidence/gui/interactions.json \
  --button-map evidence/gui/buttons.json
# 看真实截图/raw_ide_final_exit.png 后，人工确认退出码与画面
python integrations/ide-run-capture/scripts/gui-workflow.py --finalize \
  --out-dir evidence/gui --exit-code 0 --code-visible --gui-visible --cleanup-ok
# 或手动分步：
python integrations/ide-run-capture/scripts/run_and_capture.py --project <专用项目目录> \
  --file <目标.py> --out-dir evidence/gui --shot-name start \
  --recipe integrations/ide-run-capture/recipes/pycharm_tk_gui.json
# 之后用 CUA 做 Tab+Space/GUI 操作并 --capture-only 补截（每步自动单帧重叠图）；再 bundle
python integrations/ide-run-capture/scripts/bundle_evidence.py --spec evidence/report_spec.json --out evidence/index.json
```

**新 IDE 需要适配并验证 `--profile`**：`integrations/ide-run-capture/references/ide_profile.md` 给出字段表、三类打开方式和加新 IDE 的 7 步；VS Code 示例为 `verified:false`。PyCharm 只是已验证的 profile（2026.2.1）；其他 IDE 未实机验证前不能声称已支持。`gui-workflow` 的 `button_map` 是相对 app 窗口 rect 的物理像素偏移，必须按当前 DPI/窗口校准；SHA 不变会停下给校准建议。`--finalize` 的 exit_code/可见性/清理字段必须由 Agent 看真实截图后如实传入，脚本不 OCR、不编造。完整规则见 `integrations/ide-run-capture/SKILL.md`；GUI 交互仍必须真实完成，不能靠脚本伪造。

**v0.39.0 截图 P0 改进**：`gui-workflow` 默认连续帧稳定等待（`--no-wait-stable` 可退回固定 settle）；每步可写 `roi`/`ignore`/`diff_threshold`/`max_diff_pixels`/`max_diff_ratio`，输出 `diff_<shot>.png`，用 ROI/容差 diff 判定点击是否生效（raw SHA 仍存证）；`clicks`/`targets` 支持 `{"by":"uia|ocr|template|button"}` 与 `{"try":[...]}` 回退链。可选依赖 `pip install -r integrations/ide-run-capture/requirements-locator.txt`；机制与边界见 `integrations/ide-run-capture/references/screenshot_pipeline.md`，示例 `examples/calculator_interactions_locator.example.json`。synthetic benchmark 见 `benchmarks/synthetic_results.json`（非真实 GUI）。

```bash
# 图位示例：1.→fig1.png，2.→fig2.png；contract 里 figure_policy.layout=ide_plus_gui
python core/cli.py embed-figures --docx report.docx --contract contract_with_parts.json \
  --part part_018 --map figures_map.json --out report_with_figs.docx
```

所有资产（真实运行截图、流程图）嵌入 docx 之后，必须运行最终门禁，并带上草稿或 settings **和 evidence**：

```bash
python core/cli.py completion-check template.docx final_report.docx contract_with_parts.json \
  --content content_clean.json --draft draft.json \
  --evidence evidence/index.json --out completion_report.json
```

（没有草稿时用 `--settings <settings.json>`；`--content` 用于 sections 锚点/顺序核对与缺失内容检查；`--evidence` 对 `figure_policy` 必填。）
若本次只填部分区域，加 `--only part_x,part_y`（默认范围是全部 fillable，缺内容会报 `missing_content`）；被设为只读的模板自带内容应保持 `fillable=false`，不要放入 `--only`。

它必须 **exit 0 且 `ok=true`** 才可宣称完成；检查项与处置：

- **占位句/空内容**：`待实际运行`、`运行效果截图待插入`、`待插入截图/流程图`、`暂无截图` 等 → 必须真实运行/绘制并嵌入；不能改措辞充数。
- **截图/流程图资产**：若 settings 里对应项为 `auto/on`，会在目标 part（按标签/别名识别）的 `visual_count` 上核对是否**新增了真实的 w:drawing 图片或 w:pict VML 流程图**；`screenshot=auto` 还必须已选 `screenshot_mode`。没有新增 → error。**仅有 visual_count 已不再足够**：有 `figure_policy` 的 part 必须有 evidence，核对 raw_ide/raw_app/**单帧重叠主图**、`exit_code=0`+已观察、按钮 interactions、视觉复核（含自动 overlap_confirmed）、清理；并核对最终 docx 中该 part 新增媒体的 SHA-256/数量/顺序与 evidence composite 完全一致（1×1 PNG、旧图、重复图、错图、**旧横向拼接**都失败）。
- **figure_policy / 截图模式**：`figure_slots` 的 `content` 只能是题号/短图注；长描述 → error。`layout=ide_plus_gui` 必须配 `screenshot_mode=ide_plus_gui`；`single_window`/`overlay` 配 GUI 会报 mode 不一致。旧档案若启用截图但没有 `figure_policy`，会给 `figure_policy_missing` warning；`completion-check` 默认 strict 会失败，必须补 figure_policy 或按旧流程显式复核（不能静默宣称完成）。
- **源码绑定**：`figure_policy.source_part_ids` 指向附录源码 part 时，evidence `source_files` 的 SHA 与文本必须和报告附录源码一致（归一化空白后比对）；不一致 → error。附录 eval 版、实际运行解析版这种矛盾不能再通过。
- **连续空白占位段**（max blank run ≥ 2）→ error；`write_mode=sections` 用锚点映射并清除空白占位段；代码/源码 part 的空白行不误伤。
- **sections 结构**：锚点必须存在且唯一，内容必须按顺序出现在对应锚点后；不符 → error。`--content` 不可省时（有 sections 时）要传。
- **append / 只读**：出现 `write_mode=append` 或选中的 `fillable=false` part 默认直接 error；只有用户明确同意后才可加 `--allow-append` / `--allow-readonly`（并写入回复说明）。`append` 即使被允许也会给 warning。
- **模板自带内容**：`template_supplied_candidate=true` 且被填写时给 `template_supplied_part_filled` warning；`completion-check` 默认 `strict`（warning 也会使门禁失败，`--allow-warnings` 仅在逐条复核并获用户同意后使用）。
- **sections 模板误用其他模式**：给 `sectioned_template_mode_mismatch` warning。

`generate` 对 figure_slots 返回 `needs_assets`（不是 `passed`）；只有 `completion-check --evidence` 通过才可交付。`verify` 也可带 `--draft/--settings/--content/--evidence` 做同一批检查，但最终交付统一用 `completion-check` 留报告。

### 待确认事项规则

- `needs_confirmation[]` 每项包含 `id`、`question`、`recommendation`、`target`、`impact`、`setting_value`、`status`、`answer`；未确认时 `status="pending"`。
- `create_draft` 若未传 `--ids`，会自动选择所有非空区域并生成“候选部分”待确认；传了 `--ids` 表示用户/你已经确认候选部分。无论如何，创建草稿都会自动加入一道 `target=typography` 的“字体、字号、行间距”确认题。
- 每个问题带推荐答案，用户可回复“全部按推荐”；此时运行 `accept draft.json --use-recommendations` 将全部待确认项标为已确认。否则逐项 `answer`。
- 如果 `target` 是草稿已有的设置 key（fill_scope、screenshot、flowchart、typography 等），`answer_confirmation` 会通过 `set_setting` 自动应用答案；`ask` 可加 `--setting-value` 提供与自然语言推荐答案对应的确切值。target 不是设置（如 `parts`）时只记录答案，需要再用 part-set/set-setting 应用。若 `target=typography` 的自定义回答不能被自动识别，`answer` 会记录回答并标 `setting_applied=false`，随后请用 `set-setting --key typography --value '<JSON>'` 写入规格。若自动应用改变了设置，已批准/待确认的样品会变成 `stale`，要重新 sample → approve-sample。
- `finalize` 会拒绝任何仍有 pending 事项的草稿，即使被错误标为 accepted。
- 低置信度但不影响结果的事项只展示为建议，不要加入必须确认的清单，也不写入正式档案。
