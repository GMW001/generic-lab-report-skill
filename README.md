# 通用实验报告生成助手（Generic Lab Report Skill）

> 中文别名：**通用实验报告生成助手** / 通用实验报告生成 Skill / 通用实验报告 Skill / 实验报告生成器。
> 仓库名：`generic-lab-report-skill`；英文别名：Generic Lab Report Skill。

通用实验报告生成助手（v0.41.0 开发版）：上传 Word 模板，学习版式、可填部分、字体/字号/行距和截图/流程图要求，再生成任意课程的实验报告或课程设计报告。

目标：不再绑定数据结构课程。AI 从用户上传的模板学习版式、可填部分、字体行距、截图/流程图选项和少量正式表达偏好，保存到用户本地档案；后续同一模板直接复用。学术风格固定，个人文风弱化；只在与其他人的报告比较时做防雷同检查。

## 截图记忆与首次完整报告（v0.41 开发版）

其他 Agent 截图不稳定、慢、不符合标准的问题，v0.41 通过“**截图适配器 + 记忆库 + 首次完整报告确认门**”解决；完整操作见 [docs/screenshot_memory_workflow.md](docs/screenshot_memory_workflow.md)，规格见 [docs/specs/screenshot-memory.md](docs/specs/screenshot-memory.md)。

- **按软件 × 截图场景的可复用适配器**：统一 `Screenshot Adapter` 契约（脚本型或声明式 recipe）；适配器负责完整路径（启动/打开/Run/交互/重叠/抓图/证据），常规运行不要求 Agent 用 CUA 或虚拟桌面定位。声明式适配器支持单窗口（真实 Tk 验证），`ide_plus_gui` 仍由脚本适配器与现有自动单帧重叠门禁处理。
- **记忆库**：`screenshot_memory/builtin/`（随包内置）、`shared/`（用户确认后发布）与本地记忆（`%LOCALAPPDATA%\lab-report-skill\screenshot-memory`）。按 `软件 + 场景` 匹配；首次学习展示记忆卡，由用户选“沿用 / 基于它修改 / 重新适配”；版本/OS/DPI/样张/上次运行失败会标 `stale` 并要求真实复验，不静默回退。
- **首次学习新流程**（`draft --first-learning`）：查/描述字体字号行距并请用户确认 → 问填哪些/不填哪些（`fill_scope` 保存 `part_ids` 与 `not_filled_part_ids`）→ 登记截图需求并询问是否沿用截图记忆 → 生成**用户选中部分的完整报告**（真实内容 + 真实截图，不是占位/文字描述/样例）→ 过现有 verify / `completion-check --evidence` → 用户看真实 `.docx` 并明确确认（`first-report-confirm`）→ 才 `accept` / `finalize`，才把本次新适配器升为 `verified`。`sample-preview` 只能作中间预览，不能替代。
- **真实适配器与状态**：`pycharm.tk_single_frame_overlap`（PyCharm 2026.2.1 + Tk，Windows 11 / 150% DPI）已完成真实实机 smoke：5 张自动单帧重叠图、真实退出码 0、verify 全过；仍为 **candidate**，待首次完整报告用户确认后升级。`codeblocks17.console_compact` / `console_overlap` 迁入旧自动流程并标为 **ported**（本机无 Code::Blocks 17，未在新契约复验，不冒充 verified）。`vscode.tk_single_frame_overlap` 适配器/42 tests 已交付，但本 DSH 工具 shell 为 Low 完整性，VS Code 启动前退出 / Electron Mojo 被拒，真实 smoke 未跑通，保持 **candidate/verified=false**，需正常桌面复验（`adapters/vscode_tk/SMOKE.md`）。非 IDE 软件（Excel/浏览器）本轮不做。
- **共享/导出/导入**：`screenshot-memory-publish` 默认只预览，用户确认后才写入共享库（`--user-confirmed`）；发布前脱敏本机路径/账号/题目数据；`screenshot-memory-export/import` 携带校验和，导入的 verified 默认降为 candidate（`--accept-verified` 才显式信任）。
- **弹窗不再卡死（通用，不针对单一应用）**：`run_adapter` 带弹窗看门狗（`core/popup_guard.py`）；任意应用/新出现的 native modal 弹窗均可识别；Trust/登录/许可/权限/SDK 配置/更新/Start Failed 等阻塞弹窗会快速终止适配器并返回 `popup_blocking` + 弹窗标题/进程/next_actions（需用户本人处理，绝不自动代答）；Tip of the Day/Release Notes 等无害提示自动关闭并记 warning。任意阶段可用 `popup-scan` 查看弹窗、`popup-dismiss --hwnd` 仅关闭无害提示；Agent 不应在弹窗界面反复用 CUA 等待/点击。
- **独立验收（真实 PyCharm+Tk）**：独立 Agent 只读 SKILL 完成新模板首次学习 → 截图记忆复用 → 首次完整报告 → 用户拒绝（缺章节标题）→ `after_first` 修订 → 再次完整报告 → 用户确认 → verified 提升 → `accept/finalize`；最终报告 SHA `44223c7e…`，真实单帧重叠图（Tk `3+5=8` 叠在 PyCharm 代码/Run 面板上）、真实退出码 0、completion-check 全过。记录见 `.scratch/screenshot-memory/acceptance/independent-acceptance-report.md`；全量 349 tests OK（skipped=2）。

## 名称与搜索

- GitHub 仓库：https://github.com/GMW001/generic-lab-report-skill
- 常见叫法：通用实验报告生成助手、通用实验报告生成 Skill、通用实验报告 Skill、实验报告自动生成器、Word 实验报告模板生成器。
- 搜索关键词：`通用实验报告生成助手`、`实验报告生成`、`实验报告自动生成`、`Word 实验报告模板`、`DOCX 模板学习`、`课程设计报告`、`多模板档案`、`自动编号`、`流程图`、`运行截图`、`PyCharm`、`Code::Blocks`、`AI Agent Skill`、`Python`。
- 在 GitHub 搜不到时，请使用 owner 限定：`user:GMW001 实验报告`、`user:GMW001 通用实验报告生成助手`、`user:GMW001 lab-report`；或直接打开 GMW001 的仓库列表/本仓库链接。站内搜索对 0 星新仓库的中文短句排名不稳定。
- 仓库 topics：`lab-report`、`experiment-report`、`report-generator`、`lab-report-generator`、`word`、`docx`、`word-template`、`docx-template`、`python`、`ai-agent`、`agent-skill`、`llm`、`automation`、`office-automation`、`pycharm`、`course-design`、`template`、`report-automation`、`agent`、`skill`。

## 与数据结构实验报告 Skill 的关系

- 旧的 [dsa-lab-report / 平顶山学院数据结构实验报告助手](https://github.com/GMW001/pdsu-lab-report) 是**数据结构实验 1–4 的课程专用领域包和本项目前身**：固定 golden 模板逐格填充、七阶段流水线、正文宋体五号 / 固定值 20 磅等专用规范，见其 `README.md` 的“什么是数据结构实验报告？为什么引导到通用项目？”。
- 本通用项目从旧流程抽取、演化而来：保留了 `domains/pdsu-data-structures/` 领域包，并增加任意模板学习、多模板档案、可读字体字号行距确认（宋体 / 小四 / 固定值 20 磅）、同软件运行截图、Word 自动编号、通用 DOCX 区域与审计/验证。
- 结论：**写数据结构实验 1–4 可以继续用旧仓库的一键专用流程；新课程、新模板，或需要通用能力时统一用本项目。** 旧仓库首屏已加通用版入口，并把 GitHub homepage 指向本项目。

完整设计见 [docs/通用实验报告Skill设计方案.md](docs/通用实验报告Skill设计方案.md)。

## 当前状态

这是**原型起点**，不是已经完成的通用报告生成器。

已实现：

- `core/template_parser.py`：读取 `.docx` 的顶层/嵌套表格、正文段落、文本框、块级内容控件、页眉页脚段落、候选区域、结构指纹、字体/字号/行距线索；
- `core/settings_resolver.py`：按模板生成默认设置和汇总说明文字（全部填充、沿用模板字体行距、识别到截图/流程图要求则默认开启）；
- `core/fill_planner.py`：按用户确认的部分编号/标题解析“只填第 4、6 部分”；
- `core/profile_store.py`：用户档案与 `index.json` 的本地读写；
- `core/onboarding.py`：首次学习草稿 `create_draft → load/save → 待确认事项 → accept_draft → finalize_draft`，以及按模板指纹查档案 `lookup_profiles`；低置信度项可用 `add_confirmation` 加入汇总卡，未确认时 `accept_draft` 会拒绝；`accept_draft(use_recommendations=True)` 对应“用户全部按推荐”；首次学习自动加入“字体、字号、行间距”确认题（推荐沿用模板，`ensure_typography_question` / `accept_typography_recommendation`）；
- 草稿设置可修改：`get_setting_items`、`set_setting`、`set_setting_by_index`；`fill_scope` 支持“只填第 X 部分”解析并写入档案 `fill_scope.json`，截图/流程图可切换 auto/off，全部修改记录在 `setting_changes`，设置汇总卡会重算；
- 样品流程：`submit_sample` → 用户确认 → `approve_sample`；用户不满意时 `request_sample_revision` 记录反馈，下一版 revision 递增；`accept_draft`/`finalize_draft` 现在要求样品已 `approved`；样品的修改意见写入正式档案的 `feedback.jsonl`；
- 样品预览：`render_sample_preview(draft, out_path)` / `sample-preview` 将 `sample.content`（必须是 `{part_id: 文本或行数组}` 映射）通过同一模板和当前 typography 渲染成 `sample_preview.docx`；在 `sample` 中写入 `preview_path`、`preview_rendered_at`；
- 开放章节维度：`make_parts` / `add_part` 会从模板括号提示（如“包括收获、心得体会、注意事项、存在问题及解决办法、建议等”）提取 `prompt_aspects`，不把这些词强制变成小标题；
- 内容级检查：`core/content_audit.py` 的 `audit_content` / CLI `audit-content` 会启发式检查选中内容——空内容/占位符为 error；口语词、重复句、deai 套话/点号警告、`prompt_aspects` 可能未覆盖为 warning；只提示，不代替语义判断；
- 通用结构提示与完成门禁（0.34.0）：`core/structure_guard.py` + `inspect` 区域的 `paragraphs` / `paragraph_visuals` / `visual_count` / `structure_hints`（短小标题、连续空白占位、`suggested_write_mode=sections`、`template_supplied_candidate`）。`write_mode=sections` 按模板小标题锚点填充 `{锚点标题: 文本或行数组}` 并清除空白占位段；`make_parts`/`part-add` 自动对“多个小标题+空白行”的区域采用 sections；`append` 默认拦截（`--allow-append` 才允许），选只读 `fillable=false` 默认拦截（`--allow-readonly` 才允许）。`verify` 增加占位句（待实际运行/待插入截图/暂无截图等）、连续空白占位段、sections 锚点/顺序、模板自带内容误填、append/只读检查；给 `--draft`/`--settings` 时按目标 part 的 `visual_count` 核对截图/流程图是否真的嵌入（PNG 或 VML 都算）。新增 CLI `completion-check` 作为最终交付门禁（默认 strict；`--allow-warnings` 仅复核后使用）。`;
- 图形槽与证据门禁（0.35.0）：新增 `content_kind=figure_slots` / `figure_policy`（`items` 题号图位、`allow_prose=false`、`layout=ide_plus_gui`、`reference` 参考样板说明、`source_part_ids` 源码绑定）。图形型 part 的 sample/final content 只写题号/短图注；`audit-content`/`submit_sample`/`sample-preview` 拒绝长描述文字，图形型 part 不再被 `prompt_aspects` 强迫写说明；`generate` 对这类 part 返回 `status=needs_assets`（不返回 `passed`）。新增 `screenshot_mode=ide_plus_gui`（GUI 唯一自动模式：PyCharm 代码+真实 GUI 窗口实拍合成；GUI 禁止 `single_window`/`overlay`）。`embed-figures` 按 slot 嵌图；`inspect` 增加 `media_refs`；`completion-check --evidence evidence/index.json` 校验 evidence raw_ide/raw_app/composite、layout、退出码、interactions、视觉复核、cleanup、**最终 docx 新增媒体的 SHA-256/数量/顺序**与附录源码 SHA/文本绑定；1×1 PNG、裸 GUI 图、错图、复用图、图数不符、源码不一致都失败。给启用截图但没有 `figure_policy` 的旧档案 `figure_policy_missing` warning（strict 失败，需补契约）。`;
- 执行效率优化（0.37.0）：内置 `ide-run-capture` v0.3.0 新增 `gui-workflow.py` 单命令编排（权限链预检→已有 IDE→`pycharm64.exe <project> <file>`→Run→`button_map` 鼠标点击→逐步截图 SHA 比对→关窗→final_exit→自动合并 states/合成/交互→人工 `--finalize`）；新增 `focus_window.py`（AttachThreadInput 恢复聚焦）、`next_actions.py`（权限/焦点/弹窗/无窗口/DPI/SHA 未变/证据缺口的结构化下一步）；`probe_env` 增加 `permission_probe`；`run_and_capture --capture-only` 自动合并回 `run.json`。报告 `completion-check`/`verify` 也返回 `next_actions`。
- 通用 IDE 接入（0.38.0）：`gui-workflow` / `open_file` / `run_and_capture` / `probe_env` 改为 **IDE profile 驱动**（`ide_exe`、`open_args`、`ide_title`、`run_hotkey`、`app_titles`、`button_map`、`verified`）；PyCharm 2026.2.1 是已验证 profile，换 IDE 只需换 `--profile`；VS Code 示例与通用模板随包，`verified:false` 须先冒烟。报告 `figure_policy` / `ide_plus_gui` / evidence 门禁与 IDE 种类无关。
- Electron IDE 环境修复（0.38.1）：`launch_env` 清除 agent shell 继承的 `ELECTRON_RUN_AS_NODE=1`（否则 VS Code 以 Node 启动报 `bad option` / `Cannot find module`）；`probe_env` 检测提示。本机 VS Code 1.127.0 的 profile/probe/dry-run 已通；当前 DSH 会话的 Electron 子进程仍受沙箱限制，待桌面启动后完成 `verified` 冒烟。
- 截图效率/准确性 P0（0.39.0）：内置采集器 v0.5.0 新增连续帧稳定等待、ROI/ignore 容差 diff + `diff_<shot>.png`（不再用整窗 SHA 判点击生效；raw SHA 继续存证）、UIA/OCR/模板/button_map 定位链与 `{"try":[...]}` 回退；synthetic 900×700 benchmark：ROI diff 5.04ms、模板 101.67ms、3 帧稳定模拟 47ms vs 旧固定 800ms（**非真实 GUI**）；24 项采集器测试通过。
- 截图 DPI 黑边修复（0.39.1）：`screenshot-recipe`/`capture_window` 的 `method=auto` 新增内容覆盖率检测（<0.88 或 blank 回退 screen，AttachThreadInput 前置）；150% 缩放真实 Tk 窗口从“内容仅左上角 0.42 覆盖率、右/下黑边”修复为完整覆盖率 1.0；结果输出 `content_coverage`/`fallback_reason`/`capture_warning`。修复前后见 `screenshot_dpi_fix_evidence/`。
- 单帧重叠自动采集（0.40.0）：`ide_plus_gui` 不再由 Agent 手工“不切窗”保证，也不再用两张分拍图横向拼接；`run_and_capture`/`gui-workflow` 自动重排 IDE→app z-order、压住 Notepad/置顶遮挡、校验覆盖率与遮挡、整屏裁成 `fig_<shot>.png`（`single_frame=true, composite=false, overlap_confirmed=true`）。`compose_evidence` 默认拒绝横向拼接，`verify` 与 `completion-check --evidence` 拒绝旧拼接；真实三窗口遮挡回归通过，28 项采集器测试通过。
- 一键流水线：`core/pipeline.py` 的 `generate_report` / CLI `generate` 串起可选 audit + deai → render → verify → 写 `<输出名>.manifest.json`；audit 有 error 时默认在渲染前阻断（status=blocked_audit，除非 --allow-audit-errors）；verify 失败返回 verify_failed 而不是抛异常；manifest 记录完整过程；
- 档案生命周期：`ProfileStore.get_entry` / `delete_profile`；`reopen_profile(profile_id)` 把已学档案载入草稿，修改设置/部分后可再次 sample → accept → finalize（同 id 覆写、`profile_version` 递增）；`use --profile-id` 可在多档案歧义时明确选择；
- 档案历史与回滚：覆盖已有档案前自动把旧版本保存到 `profiles/_history/<profile_id>/vN`；`profile-history <id>` 列出历史版本，`profile-rollback <id> --to-version N` 恢复该版本并同步索引；删除档案时一并删除历史；
- 通用性回归：`tests/fixtures/generic_chemistry_template.docx` 是一份非数据结构的化学实验报告模板；端到端测试覆盖首次学习 → 绑定设置的确认 → 自定义 typography → 样品预览 → finalize → `use` → 只填第 3、4 部分 → `verify`，证明核心不依赖数据结构字段。
- 流程图资产：迁入通用的 `flowchart.py` / `export_figures.py` / `model_diagram` 引擎（MIT，来自原领域包）；`core/assets.py` 提供 `render_flowchart`（spec → SVG/PNG）和 `embed_flowchart`（把可编辑 VML 流程图嵌入指定 table_cell part，table/row/tc 自动从 0 基 locator 转 1 基）；CLI `flowchart-render`、`flowchart-embed`；
- 资产计划与校验：`validate_flowchart_spec` 静态检查节点/边/形状/可达性；`find_asset_targets` 按 part 标签关键词建议位置；`plan_assets` 根据 settings 返回 `disabled / needs_target / needs_spec / missing_spec_file / invalid_spec / ready / needs_provider / ready_external` 等状态，不假装已生成截图；
- 截图基础 provider：迁入 `core/win_capture.py`，`core/screenshots.py` 支持 `list_windows`、`find_windows`、`capture_window(hwnd)`、`capture_window_by_title(unique title)`、`capture_screen`、`capture_rect`；底层截图不自动启动程序、不伪造截图；
- 通用截图配方：`capture_recipe` / CLI `screenshot-recipe` 接收 `windows[]`（`title_contains` 或 `hwnd`、可选 `crop`、`method=auto|print|screen`，默认 auto）、`layout=horizontal|vertical|overlay`、`gap_px`、背景色；默认 auto 在 PrintWindow 结果疑似黑屏/空白时回退到 screen 抓取（临时前置窗口）；顶层 `launch[]` 可配置 `command` / `cwd` / `wait` / `new_console` / `wait_for` / `wait_timeout_s` / `sleep_s` / `terminate`，用于通用地启动任意 IDE/控制台并等待窗口；`screenshot-list` 也返回 `pid`；
- Agent 可自适配的 UI 动作：配方新增 `actions[]` —— `focus`（按标题/hwnd 聚焦）、`hotkey`（如 `["shift","f10"]` / `"shift+f10"`，Windows `keybd_event`）、`type_text` / `paste_text`（把 Unicode 文本经剪贴板粘贴到当前焦点的 Run 控制台，`press_enter` 可补换行，用于在 IDE 内给 `input()` 喂 stdin）、`sleep`、`wait_window`、`wait_file`；用户侧 Agent 可生成自己的 PyCharm/IDE 配方，无需改核心代码。示例与适配步骤见 `adapters/README.md`、`adapters/pycharm.example.json`；**已于 PyCharm 2026.2.1 实机验证**，记录与截图见 `adapters/PYCHARM_E2E.md`、`adapters/pycharm_e2e_acceptance.png`（并修复了 150% DPI 抓屏坐标、聚焦时误还原最大化窗口、`screenshot-list` 无 `--out` 崩溃）；
- 截图方式选择：`screenshot_mode` 现为 6 种（`single_window` 同软件运行截图（仅控制台）/ `ide_plus_gui` GUI 单帧重叠 / `overlay` 叠窗截图（仅程序界面+外部控制台）/ `side_by_side` 并排截图 / `full_screen` 整屏截图 / `existing_file` 已有截图直接插入）；CLI `screenshot-choices` 输出六种选项；模板含截图要求时 `create_draft` 自动生成选择问题，控制台默认推荐同软件运行截图，模板含 Tkinter/turtle/GUI 等关键词时默认推荐 `ide_plus_gui`；答案自动写入设置并进入档案 `assets_options.screenshot_mode`；`plan_assets` 在截图开启但方式未选时返回 `needs_mode`，选 `existing_file` 且无文件时返回 `needs_screenshot_file`；
- 同软件运行截图（默认推荐）：`screenshot_mode=single_window`，`recipe.windows` 只放 1 个编程软件窗口；`actions` 用该软件自己的运行快捷键（如 PyCharm `shift+f10`）在软件内运行代码，不再启动外部控制台/不再用叠窗或并排合成。需要 `input()` 的程序用 `type_text` / `paste_text` 向 Run 控制台输入；`type_text` 使用剪贴板 + Ctrl+V，支持中文、多行和 `press_enter`。不同 IDE 只换 recipe 里的标题与快捷键（通用 pattern，不写死 PyCharm）；PyCharm 实机流程：`focus → shift+f10 → 等提示 → alt+4 聚焦 Run → type_text → sleep → 截该窗口`；
- 叠窗截图（仅当运行结果在独立控制台时）：`screenshot_mode=overlay`，recipe 的 `windows[0]` 是程序界面底图，`windows[1]` 是运行结果浮窗，`layout=overlay` 把结果窗口直接覆盖到底图上；默认放在右上角（`overlay_anchor` 可选 top-left/top-center/top-right/center/bottom-left/bottom-center/bottom-right，`overlay_margin` 默认 24px），可用 `overlay_position:[x,y]` 指定底图像素坐标；`screenshot-apply --mode overlay` 会把两窗 recipe 自动切到 overlay 布局；`overlay` 是合成图，运行发生在外部控制台，不是 IDE 内运行；
- 并排截图等高适配：`side_by_side` 走 `layout=horizontal` 时，默认 `fit=height` 把较高窗口等比缩到较矮窗口的高度，避免旧版“较矮窗口下方补白底”的难看空白；`fit=crop` 改为按较矮窗口高度从顶部裁切（保持 1:1 像素、可能裁掉长代码）；`fit=none` 恢复旧行为；`fit_height` 可指定共同高度（`height` 模式可放大/缩小）。输出返回 `fit`（mode/target_height/各窗 original 与 scale/cropped_bottom）；默认 `fit=height` 不需要额外配置；
- 统一截图流程：`core/screenshot_apply.py` 的 `apply_screenshot` / CLI `screenshot-apply` 根据 `screenshot_mode`（或 `--draft` 中的选择）自动完成 capture/已有图校验 → `embed_pngs`；`overlay` 与 `side_by_side` 要求 2 窗配方、`single_window` 要求 1 窗配方、`full_screen` 直接整屏、`existing_file` 用 `--image`；可用 `--image-out` / `--out` 指定 PNG 与 docx；
- 截图模式补问：`ensure_screenshot_mode_question(draft)` / CLI `screenshot-mode-question draft.json`：只要 `screenshot=auto` 且 `screenshot_mode=unset`，就幂等添加（或复用）一道截图方式确认题；`create_draft` 自动调用；模板检测还包含“截屏”关键词；
- 通用 PNG 嵌入：`core/image_embed.py` 的 `embed_pngs` / CLI `embed-png` 支持 `table_cell`（含嵌套表格内层单元格）、`body_paragraph`（作为内嵌图追加到该段并用同段换行加题注，保持段落 locator 稳定）、`textbox`、`content_control`；自动分配媒体名/image id/关系 id，补 `word/media/*`、document.xml.rels 与 Content_Types；`--caption` / `--caption-number` 可生成 `图 N  文字` 居中题注（表格/文本框/控件为独立题注段，正文为同段换行），题注号默认取文档已有最大“图 N”+1；不传 `--out` 时原子写回；
- Word 自动编号：`numbering` 设置支持 `template_order`（默认，不改变内容）与 `word_auto`；后者把选中内容里段首显式号码（`1.` / `1、` / `一、` / `（二）` 等）剥离并写入真正的 Word 自动编号（`w:numPr` + `numbering.xml`，阿拉伯/中文两套编号定义，按 part+样式重新起号）；自动创建或追加已有 numbering 部件及关系/内容类型；`render` / `generate` 支持 `--numbering word_auto` 或 `--numbering <settings.json|draft.json>` 路径；`sample-preview` 自动采用当前草稿的 numbering 设置；
- 模板结构扩展：`inspect_template` 还会识别嵌套表格内层单元格、文本框（`w:txbxContent`）、块级与内联内容控件（`w:sdt`）、页眉页脚段落；新增 locator：`table_cell + nested`、`textbox`、`content_control`、`inline_content_control`、`header_footer_paragraph`；`renderer` 可写这些区域并写回对应 header/footer 部件；`validators` 允许所选页眉页脚、自动编号或嵌图导致的合法包内部件变化。外层包含嵌套表格的单元格仍不可整体替换，但其内层单元格可单独填；
- Code::Blocks 自动编译+成对截图适配（`core/codeblocks.py`，迁入 `core/compile_codeblocks.py` / `core/capture_results.py`）：`check_environment` 检查 Windows + Code::Blocks 17 + MinGW；`compile_and_capture` 真实编译 C++、采集运行输出并生成 compact/overlap 成对 PNG；CLI `codeblocks-env`、`codeblocks-capture`。当前开发机没有 Code::Blocks 17，只完成了检测/命令构造路径的单元测试，**未宣称实际成功截图**；
- 部分编辑：`get_part_items`、`set_part`、`add_part`、`remove_part`；可改 label、display_no、aliases、fillable、role、write_mode；display_no 冲突会拒绝；删除/改为不可填的部分会自动从已选填充范围移除（无剩余时回退为全部可填）；
- 一致性门禁：修改设置、部分、或确认项导致设置变化时，已批准/待确认的样品变为 `stale`；必须重新 `sample → approve-sample` 才能 accept；
- 样式指纹：`inspect_template` 额外输出 `style_fingerprint`（字体/字号/行距、页面设置、styles/theme/fontTable 定义）；后续 `use` 遇到同结构但样式变化的模板会返回 `status=style_changed`，不复用旧档案；
- 确认项自动应用：`add_confirmation` 可带 `setting_value`，`answer_confirmation` 若 `target` 是设置 key 会自动调用 `set_setting`；
- 字体行距覆盖：`render_document(..., typography=...)` 支持 `heading/body` 两套 spec，将中文字体、西文字体、字号、加粗、行距、首行缩进、对齐、段前段后写入生成的段落（Word 的 rFonts/sz/b/spacing/ind/jc）；`typography="inherit_template"`/None 保持模板克隆样式不变；
- 字体/字号/行间距询问：`create_draft` 会把模板检测到的字体、字号、行间距线索放进一道 `target=typography` 确认题，推荐“沿用模板字体、字号和行间距”；必须回答后才能 accept。用户自定义回答若不能自动解析，`answer` 会记录回答并标 `setting_applied=false`，随后用 `set-setting --key typography --value '<JSON>'` 写入自定义规格；
- 可读参数回显：`core/parameter_report.py` 与 CLI `params-report --draft draft.json` / `params-report --profile <id>` 生成每次回复开头的参数块：模板名称、课程/类型、档案 id + **档案版本**（`profile_version`，不是技能版本）、填充范围（含 `fill_scope`）、可读字体字号行距（宋体、小四（12pt）、固定值 20 磅 / 1.5 倍行距等）；`use` 结果新增 `parameter_report` 与 `profile_version`。模板 `? + ?` 字体会从 styles/docDefaults 解析（如宋体 + Times New Roman）；`line_spacing_raw` 会转成“固定值 20 磅 / 1.5 倍行距”；
- `core/contract_tools.py`：把候选区域生成待用户确认的 `parts` 草稿；
- `core/renderer.py`：按已确认的 `parts` 和 locator 写入选中的顶层/嵌套表格单元格、正文段落、文本框、块级/内联内容控件、页眉页脚段落，保留未选区域；一般情况下只改 `word/document.xml`，选中页眉页脚时同时写回对应部件，`word_auto` 编号时新增/修改 numbering 部件；`numbering` 通过 `w:numPr` 应用；
- `core/validators.py` + `core/completion_checks.py`：渲染后验证——未选中区域文字不变、选中区域无扩展占位句、同一段不能挤入两个编号条目（`1. ... 2. ...`）、连续空白占位段、sections 锚点/顺序、append/只读误选、模板自带内容误填 warning；提供 settings 时核对截图/流程图 `visual_count` 是否新增（PNG/VML）与 screenshot_mode；`strict=True` 把 warning 也判失败；允许所选页眉页脚、自动编号和嵌图引起的合法部件变化，其余 zip 部件仍要求字节一致；
- `core/usage.py`：后续使用——按模板查档案、生成“本次使用《…》…”回显、解析本次临时填充范围、更新“以后默认”填充范围并写回 `fill_scope.json`；
- `core/deai.py`：范围感知的 AI 格式痕迹清理——移除 emoji、Markdown 残留、零宽字符、装饰符号；`·` 做上下文判断（人名/化学式保护）；“综上所述”等套话只警告不删除；**自动跳过标签为附录/源码/代码等的 part**；只清理正文内容，不改模板固定文字与代码；
- deai 已接入渲染：`render --deai` 在写 Word 前自动清理正文（跳过代码 part），可加 `--deai-report` 保存清理报告；不再需要手动把 `deai-content` 的输出转给 `render`；
- `domains/pdsu-data-structures/`：保留的 v1.3.41 数据结构专用版领域包（原始自动填充、流程图、截图、防雷同能力完整保留）。

尚未实现（见设计文档第 14 节）：

- 完整首次学习对话的自动编排与样品内容自动生成（核心提供状态与命令，样品正文仍需由 Agent 生成后提交）；
- Code::Blocks 自动截图在真实 CB17 环境的端到端运行验证（本机未安装）；其他 IDE 没有内置适配器，但用户侧 Agent 可用 `adapters/README.md` 的 `launch` + `actions` 配方自行适配（如 PyCharm 的 `Shift+F10`）；动作只支持配置好的聚焦/热键/等待，不支持任意菜单点击；流程图 spec 仍由 Agent 生成；流程图 VML 目前仍只能嵌入 table_cell；
- 嵌套表格只能编辑内层单元格，含嵌套表格的外层单元格仍不能整体替换；内联内容控件只支持文本替换，不支持 Word 自动编号或嵌图；页眉页脚内文本框/内容控件不单独解析；正文嵌图使用同段换行题注（不是独立题注段）；
- Word 自动编号是简化实现：只识别段首显式号码标记，按 part+样式起号，不改变模板已有编号样式，也不支持任意自定义列表层级；全部新 XML 尚未在真实 Word/WPS 中打开验收（本机无 Word/LibreOffice）。

在通用实现完成前，不要把它描述成已经可以生成任意课程报告。

## 快速试运行

以下命令在仓库根目录执行，使用标准库即可：

```bash
python core/cli.py inspect domains/pdsu-data-structures/assets/report_base.docx --out contract.json
python core/cli.py defaults contract.json --out defaults.json
python core/cli.py parts contract.json --out contract_with_parts.json
# content.json 示例：{"part_001": ["第一段", "第二段"]}
python core/cli.py render <模板.docx> contract_with_parts.json content.json --out report.docx
python core/cli.py render <模板.docx> contract_with_parts.json content.json \
  --out report.docx --typography <profile>/typography.json
python core/cli.py render <模板.docx> contract_with_parts.json content.json \
  --out report.docx --deai --deai-report deai-report.json
# 首次学习：查档案 → 草稿 → 用户确认后 accept → finalize
python core/cli.py lookup <模板.docx> --course 数据结构 --report-type 实验报告
python core/cli.py draft <模板.docx> --course 数据结构 --report-type 实验报告 \
  --ids t0_r8_c0 --out draft.json
python core/cli.py ask draft.json --question "截图是否自动生成？" \
  --recommendation "自动生成" --target screenshot
python core/cli.py answer draft.json --id q1 --value "不生成"
python core/cli.py answer draft.json --id q2           # 接受推荐答案
python core/cli.py settings draft.json                  # 查看设置编号
python core/cli.py params-report --draft draft.json    # 回复开头的中文参数回显
python core/cli.py set-setting draft.json --index 1 --value "只填第 2 部分"
python core/cli.py set-setting draft.json --key screenshot --value auto
python core/cli.py set-setting draft.json --key typography --value '{"body":{"size_pt":10.5,"line_spacing_pt":20,"first_line_chars":2}}'
python core/cli.py part-list draft.json
python core/cli.py part-set draft.json --id part_001 --label "实验方案" --display-no 4
python core/cli.py part-add draft.json --region-id <region_id>
python core/cli.py part-remove draft.json --id part_003
python core/cli.py sample draft.json sample_content.json   # 提交一版样品
python core/cli.py sample-preview draft.json --out sample_preview.docx
python core/cli.py revise-sample draft.json --feedback "句子再短一些"
python core/cli.py sample draft.json sample_v2.json        # 提交下一版样品
python core/cli.py approve-sample draft.json               # 用户确认样品后
python core/cli.py accept draft.json                       # 样品 approved 且待确认事项已处理
python core/cli.py accept draft.json --use-recommendations  # 用户明确说“全部按推荐”
python core/cli.py finalize draft.json --profiles-root profiles
python core/cli.py params-report --profile <profile-id>
python core/cli.py params-report --profile <profile-id> --request "只填第 2 部分"  # 本次临时范围，不改档案
python core/cli.py verify <原模板.docx> report.docx contract_with_parts.json
python core/cli.py verify <原模板.docx> report.docx contract_with_parts.json \
  --content content_clean.json --draft draft.json --strict
python core/cli.py completion-check <原模板.docx> final_report.docx contract_with_parts.json \
  --content content_clean.json --draft draft.json \
  --evidence evidence/index.json --out completion.json
python core/cli.py embed-figures --docx report.docx --contract contract_with_parts.json \
  --part part_018 --map figures_map.json --out report_with_figs.docx
python core/cli.py part-set draft.json --id part_018 \
  --content-kind figure_slots --figure-labels "1.,2.,3.,4." \
  --figure-layout ide_plus_gui --reference-note "参考实验1 PDF：题号+同窗截图" \
  --source-part-ids part_014
# 后续使用
python core/cli.py use <模板.docx> --course 数据结构 --report-type 实验报告 \
  --only "只填第 4、6 部分"
python core/cli.py profile-list
python core/cli.py profile-edit <profile-id> --out draft.json
python core/cli.py profile-delete <profile-id>
python core/cli.py profile-history <profile-id>
python core/cli.py profile-rollback <profile-id> --to-version 1
python core/cli.py set-default <模板.docx> --course 数据结构 --report-type 实验报告 \
  --request "只填第 4、6 部分"
python core/cli.py deai-content content.json contract_with_parts.json --out content_clean.json
python core/cli.py audit-content content_clean.json contract_with_parts.json --out content_audit.json
# 推荐的一键管线（audit 有 error 会阻断；可去掉 --audit 只做 deai/render/verify）
python core/cli.py generate template.docx contract_with_parts.json content.json \
  --out report.docx --audit --deai --manifest report.manifest.json
python core/cli.py generate template.docx contract_with_parts.json content.json \
  --out report.docx --numbering word_auto --manifest report.manifest.json
python core/cli.py render template.docx contract_with_parts.json content.json \
  --out report.docx --numbering <profile>/settings.json
python core/cli.py flowchart-render flowchart_spec.json --svg chart.svg --png chart.png
python core/cli.py flowchart-embed flowchart_spec.json --docx report.docx \
  --contract contract_with_parts.json --part part_003 --out report_with_chart.docx
python core/cli.py flowchart-check flowchart_spec.json
python core/cli.py asset-plan contract_with_parts.json settings.json --flowchart-spec flowchart_spec.json
python core/cli.py screenshot-list --title-contains "Code::Blocks"
python core/cli.py screenshot-window --title-contains "运行结果" --out run.png
python core/cli.py screenshot-window --hwnd 123456 --out run.png
python core/cli.py screenshot-recipe shot_recipe.json --out run.png
python core/cli.py screenshot-choices
python core/cli.py screenshot-mode-question draft.json
python core/cli.py screenshot-apply --docx report.docx --contract contract_with_parts.json \
  --part part_003 --draft draft.json --recipe shot_recipe.json --out report_with_shot.docx
python core/cli.py embed-png --docx report.docx --contract contract_with_parts.json \
  --part part_003 --image run.png --width 280 \
  --caption "滴定装置" --caption-number 1 --out report_with_shot.docx
python core/cli.py codeblocks-env
python core/cli.py codeblocks-capture --src-dir <ASCII源码目录> --bin-dir bin \
  --out-dir shots --name exp1-1-1 --job exp1-1-1
python -m unittest discover -s tests -v
```

`inspect` 输出候选区域、结构指纹、样式指纹和样式线索；`parts` 和 `draft` 只生成草稿，未经用户确认不得当作正式编号表。`draft` 若不传 `--ids` 会自动把非空区域列为候选并生成一条待确认问题；此外还会自动生成一道字体/字号/行间距确认题（推荐沿用模板），截图开启时另有截图方式确认题；低置信度项可用 `ask` 添加。`ask --setting-value` 可提供自然语言推荐对应的确切设置值；`answer` 的 target 是设置 key 时会自动应用答案到草稿设置，target 不是设置（如 `parts`）时只记录答案，需要自己用 `part-set`/`part-add`/`part-remove` 处理部分变更。`target=typography` 的自定义文字回答会记录但不会自动写入规格；请按用户回复用 `set-setting --key typography --value '<JSON>'` 应用后继续。`settings` 的编号是“设置编号”，与可填部分编号不同；如“只填第 2 部分”里的 2 指该模板中已确认的 `display_no`。`defaults` 生成默认设置和汇总文字；`render` 只填 JSON 中指定且有内容的部分。`verify` 成功退出码 0，有问题退出码 2；它还能检出“1. ... 2. ...”被合成一段的换行问题。**样品流程必须走 `sample → approve-sample`；用户反馈走 `revise-sample`。`accept_draft` 要求待确认事项清空、样品 approved，且样品未因设置/部分变更而 stale；`finalize` 同样拒绝未 accepted、有 pending 或样品未 approved 的草稿。** 用户档案默认写到 `LAB_REPORT_PROFILES_ROOT`，否则写到 `%LOCALAPPDATA%\lab-report-skill\profiles`（或在 Linux 的 XDG 数据目录）。

样品要套模板出预览时，`sample content` 必须是 `{part_id: 文本或行数组}`；如果只是随便一个字符串，`submit_sample` 仍可记录，但 `sample-preview` 会要求 part 映射。

后续使用 `use` 的状态为 `matched / no_profile / ambiguous / style_changed / profile_missing / profile_mismatch`。同一结构指纹但字体/字号/行距/页面设置等样式发生变更时返回 `style_changed`，不要直接复用旧档案；`ambiguous` 时把 `matches` 的 id 展示给用户，然后用 `use ... --profile-id <id>`。修改已有档案设置用 `profile-edit <profile-id> --out draft.json` 重开草稿，改完仍走 `sample → approve-sample → accept → finalize`；最后会把同一个 id 的档案更新为新版本。`profile-delete` 删除目录和索引，不能撤销。

重新 finalize 同一档案前会自动保存上一版到历史目录；可用 `profile-history` / `profile-rollback` 查看和恢复。回滚不会删除较新的历史备份，`profile-delete` 会同时清掉历史。

`fill_scope`、`assets_options`、`typography` 和 `numbering` 修改会进入档案并生效：`render --typography <profile>/typography.json` 可按档案里的 `heading/body` 覆盖写字体、字号、行距、首行缩进、对齐和段前段后；默认 `inherit_template` 直接保留原模板克隆样式。`numbering` 默认 `template_order`，编号由文本自身携带；选 `word_auto` 后会把选中内容段首的 `1.` / `一、` 等显式号码剥离成真正的 Word 自动编号，渲染时用 `--numbering word_auto` 或 `--numbering <profile>/settings.json` 指定，`sample-preview` 也会自动采用草稿中的编号设置。写作风格仍固定为学术体。

`use` 返回 `status=matched / no_profile / ambiguous`；`--only` 只影响本次，不改档案默认；`set-default` 才会写回 `fill_scope.json`。`use` 结果含 `usage_line`、`parameter_report`、`profile_version`；回显必须同时给出可读字体/字号/行距，不能只贴 `inherit_template`、`360/auto`、`? + ?`。**每次回复**（含演示/实拍）开头都要带此参数回显；档案默认与本次临时参数（`--only`、临时截图 recipe）分开写，临时项注明“仅本次，未写入档案”。详见 `SKILL.md` 的“每次回复的强制参数回显”。

`deai-content` 可单独在 `render` 之前清理生成正文：默认按 part 标签跳过代码/附录内容，也可用 `--code-ids` 显式指定；输出清理后的内容 JSON 与清理报告。**`render --deai` 已把同一步自动接入渲染流程**，并可用 `--deai-report` 留下报告。它是**格式残留清理 + 提示**，不承诺绕过 AIGC 检测，也不会自动删除“综上所述”等文风问题句子。

`audit-content` 在 render 前做内容级启发式检查：`ok=false` 表示有空内容或占位符等必须修的问题；warnings 只是提示（口语、重复句、开放章节维度可能未覆盖、deai 提醒），需要 Agent 按上下文复核。`prompt_aspects` 是要求内容覆盖的维度，不要求做小标题或出现原词。

`generate` 是命令行级别的推荐组合：`--audit` 可先拦截占位符等 errors，`--deai` 在渲染前清理正文，最后自动 verify 并写出 manifest。`status=passed` 才算通过；`blocked_audit` 表示未生成 docx；`verify_failed` 表示文件已写但结构校验未通过。

`flowchart-render` 从流程图 spec 输出 SVG/PNG；`flowchart-embed` 把 spec 以可编辑 VML 嵌入一个 `table_cell` part（部分 locator 需在 contract.parts 中）。当前仅支持 table_cell 定位，spec 仍由 Agent 生成。

`flowchart-check` 在嵌入前校验 spec；`asset-plan` 根据 settings 的 screenshot/flowchart 值、模板 part 标签和目标给出处理计划：ready 才可继续，needs_provider/needs_target/needs_spec 等状态必须如实告知用户，不可当作已生成。

截图底层仍是窗口抓取：先用 `screenshot-list` 确认窗口，再 `screenshot-window` 写 PNG；`screenshot-screen` / `screenshot-rect` 只用于用户明确要求截屏时。`plan_assets` 的 screenshot 状态：未选方式为 `needs_mode`，选 `existing_file` 且无文件为 `needs_screenshot_file`，需要抓取时为 `needs_capture`；没有 provider 时则如实给出提示。要完整走“截图→嵌入”，用 `screenshot-apply`。

`screenshot-recipe` 是通用多窗口方案：在 JSON 里列 1～N 个窗口（按唯一标题片段或 hwnd，可裁剪），指定 horizontal/vertical 拼接即可，适用于 VS Code、Dev-C++、Visual Studio 等任何可见窗口。它可通过顶层 `launch[]` 启动任意配置好的编辑器/控制台命令并等待窗口（不是内置某个 IDE 的适配器），也可以只抓已经打开的窗口；`method=auto` 在 PrintWindow 疑似黑屏时回退到 screen（会临时把目标窗口带到前台）。示例见 SKILL.md。

截图前先让用户选择 `screenshot_mode`：同软件运行截图 / 叠窗截图 / 并排截图 / 整屏截图 / 已有截图直接插入；可用 `screenshot-choices` 展示五项，用 `set-setting --key screenshot_mode --value ...` 写入。**默认推荐同软件运行截图（`single_window`）**：在编程软件自己的 Run 功能里运行代码，截取同一个软件窗口，画面中同时有代码和软件自己的 Run 输出；`windows` 只有 1 个 IDE 窗口，`actions` 用该软件的运行快捷键，`type_text` 可喂 stdin（PyCharm 已实机验证）。不要用外部 `cmd` 启动程序，再用叠窗覆盖——那是合成图，不是 IDE 内运行。若运行结果在独立控制台，才用 `overlay`（两窗 recipe：`windows[0]` 程序界面、`windows[1]` 结果窗口，`layout=overlay`；默认右上角，可用 `overlay_anchor` / `overlay_margin` / `overlay_position` 调整）。若选择 `side_by_side`，默认 `fit=height` 会等高适配：较高窗口等比缩到较矮窗口高度，不会再有白底补空；需要像素不缩放时用 `fit=crop`（按较矮高度从顶部裁切），旧行为用 `fit=none`。只要 screenshot 已开启而方式未选（不管是模板检测还是用户后来手动开启），就调用 `screenshot-mode-question draft.json` 补上确认题（幂等）。之后用 `screenshot-apply` 自动按选择完成抓取/取图、PNG 校验与嵌入。

`embed-png` 把 PNG 追加到 `table_cell`（含嵌套表格内层单元格）、`textbox`、`content_control` 或 `body_paragraph`；可多次 `--image`。表格/文本框/内容控件会追加独立图片段，正文段落则以内嵌图追加到该段并用同段换行放题注（这样不会改变后续段落 locator）。`--caption` 可给每张图加 `图 N  文字` 题注，`--caption-number` 可指定起始图号，省略时取文档已有“图 N”最大号+1。正文题注不是独立段落；`embed_flowchart` 仍是 table_cell 专用。

`codeblocks-capture` 需要 Windows + Code::Blocks 17 + 自带 MinGW，且源码目录必须纯 ASCII；先 `codeblocks-env` 检查。不可用时必须如实提示用户，绝不伪造截图。

**GUI 程序**：Tkinter/Qt/WinForms 等程序的实际运行结果在独立应用窗口，`single_window` 只能截到 IDE 的代码+Run 面板，`overlay` 也只定义“程序界面+外部控制台”，都不适用于 GUI。GUI 必须用 `screenshot_mode=ide_plus_gui`：由内置 [ide-run-capture](integrations/ide-run-capture/SKILL.md) 子 skill（也可单独使用）自动把程序窗口叠在 IDE 上、抓整屏裁成单帧重叠主图（`single_frame=true, composite=false, overlap_confirmed=true`）；不再横向拼接；不能用裸 GUI 窗口、空窗口、代码截图或文字冒充。交互控件可真实操作（如 Tab 聚焦 + Space 触发）后截图。`screenshot-apply --mode ide_plus_gui` 会明确拒绝并指向新流程。

内置采集器路径：`integrations/ide-run-capture/`（`scripts/`、`recipes/`、`references/`、`tests/` 全在报告包内）。在 `lab-report-skill` 根目录直接运行例如：

```bash
python integrations/ide-run-capture/scripts/probe_env.py --project <专用项目目录> --python <python.exe>
python integrations/ide-run-capture/scripts/gui-workflow.py --project <专用项目目录> \
  --file <目标.py> --out-dir evidence/gui --python <python.exe> \
  --profile integrations/ide-run-capture/recipes/pycharm_tk_gui.json \
  --app-title <GUI窗口标题> --interactions evidence/gui/interactions.json \
  --button-map evidence/gui/buttons.json
python integrations/ide-run-capture/scripts/gui-workflow.py --finalize \
  --out-dir evidence/gui --exit-code 0 --code-visible --gui-visible --cleanup-ok
python integrations/ide-run-capture/scripts/run_and_capture.py --project <专用项目目录> \
  --file <目标.py> --out-dir evidence/gui --shot-name start \
  --recipe integrations/ide-run-capture/recipes/pycharm_tk_gui.json
python integrations/ide-run-capture/scripts/bundle_evidence.py --spec evidence/report_spec.json --out evidence/index.json
```

`gui-workflow.py` 是 v0.3.0 引入、v0.4.0 profile 化的单命令编排（预检权限链→开文件→Run→按按钮→自动单帧重叠→ROI diff→关窗→final_exit→人工 finalize）；**换 IDE 只换 `--profile`**（字段见 `integrations/ide-run-capture/references/ide_profile.md`；PyCharm 2026.2.1 已验证，VS Code/2023.2.1 为 `verified:false` 示例）。`button_map` 必须按当前窗口/DPI 校准。它不依赖 Agent 自觉“全程不切窗”：工具自动重排 IDE/app z-order、把遮挡压后、截图前校验重叠；失败直接报错，不会横向拼接。失败会输出结构化 `next_actions`（权限链、焦点、弹窗、无窗口、重叠失败、ROI 未变化等）。

**最终门禁**：`figure_slots` 的 `generate` 只返回 `needs_assets`（不是 `passed`）。必须用 `ide-run-capture` 自动采集 raw_ide+raw_app+**单帧重叠主图**，`bundle_evidence.py` 生成 evidence index，`embed-figures` 按 slot 嵌入，然后运行 `completion-check --evidence evidence/index.json`。它会核对：题号/图位与形态、图数、长描述文字、扩展占位句、连续空白段、sections 布局、append/只读、截图模式/证据 layout、**单帧重叠（`single_frame/overlap_confirmed/auto_verified/app_above_ide/obstructions/ratio`；旧横向拼接直接失败）**、raw evidence、退出码/interactions/visual_review、cleanup、**docx 新增媒体 SHA/顺序与 composite 一致**、附录源码与 `source_files` 一致。1×1 PNG、裸 GUI 图、错图、复用图、图数不符、源码不一致都失败。`ok=true` 且退出码 0 才算完成；`--allow-append` / `--allow-readonly` / `--allow-warnings` 只能用于用户明确同意的例外。

## 目录

```text
SKILL.md                 Skill 入口
AGENTS.md                开发/维护约定
core/                     通用核心原型（模板解析、默认设置、填充计划、档案）
domains/
  pdsu-data-structures/   原 v1.3.41 数据结构领域包（完整保留）
docs/                     设计文档
tests/                    通用核心单元测试
```

## 许可

MIT，见 [LICENSE](LICENSE)。`domains/pdsu-data-structures` 来自 `GMW001/pdsu-lab-report` v1.3.41（MIT）；其中 `skills/word-flowchart` 为第三方 MIT 组件，原始许可与来源文件随领域包保留。详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
