# 更新记录

## 0.45.0

- 增加无专用代码的 Windows `declarative_recipe.recipe.workflow`：按本次启动 PID 绑定目标窗口，配置按键/文本/点击并核验画面变化，从本次进程等待得到真实退出码；不可观察就阻塞。保留旧声明式配方。
- 增加双窗 overlay、并排/竖排和复用 DWM/遮挡检查的真实 `ide_plus_gui`；拼接不得冒充单帧。保留既有 verify/报告证据标准，并修复单窗汇总被要求提供第二路原图。
- 支持登记内联声明式记忆，重写 `SKILL.md` 的开箱步骤。不声称任意应用/执行器已经实机通过；参见工作流验收条件。

## 0.44.0

- 仅内置 PyCharm/Tk 适配器新增 `profile_settings.launch_profile=isolated`：已知默认配置不可用时可跳过标准启动尝试；仍优先复用窗口。未测得冷启动或索引提速。
- 共享 `ide-run-capture/win_ui.py` 的非黑内容包围盒使用已有 Pillow 加速。PyCharm/Tk 与 VS Code/Tk 的原始窗口抓图和稳定探测使用此函数；Code::Blocks 传统抓图、`core/screenshots.py` 声明式抓图及整屏重叠帧采集不走此函数。只有函数级实测，截图证据和退出码门禁不变。
- Windows `script` runner 默认启用的通用弹窗看门狗（含通过该入口运行的 PyCharm、VS Code、Code::Blocks）在前台聚焦失败后仅再试一次；仍失败则明确报阻塞，成功发送后不重复按键，凭据类不代答。进程内声明式 runner 和直接执行旧脚本未接入该看门狗。
- 性能基线与验证口径见 `docs/screenshot_memory_workflow.md`；同口径成功实机复测仍待具备可用的交互桌面与 IDE 配置权限。

## 0.43.0

- 固定核心 CLI 的 UTF-8 管道输出；同步档案核心写入版本与 Skill 版本。
- 首次完整报告支持 `--flowchart part_id=spec.json`，校验目标和规格，嵌入后才执行原有严格门禁；每次截图证据目录唯一，重跑不覆盖上一轮。
- `first-report-run --use-plan` 消费 `use --out` 的已匹配计划：只生成本次选中的部分；重跑绑定的截图时必须提供本次上下文；保持档案不变。
- 草稿设置、部分或截图绑定修改后，旧确认失效但保留原证据。弹窗未取得前台焦点时不发送 Enter；`popup-scan` 说明能否自动应答，`popup-dismiss` 仍只关闭无害提示。
- `screenshot-memory-register --base` 支持不带 `--file` 派生；重排 `SKILL.md` 的首次生成与复用操作入口，不改变 golden 格式或截图证据标准。

## 0.42.0（2026-12-27）

按用户反馈「弹窗防护只做检测和报错，其他 Agent 还是被卡在弹窗这一步；且不要特殊化 PyCharm 启动方式，
要所有应用都适用」重做 **通用弹窗自决**（`core/popup_guard.py`，不按应用名分支）：

- 超过 grace 的阻塞弹窗，看门狗**先做一次通用「默认动作」**：`_bring_to_front(hwnd)` → `keybd_event` 按 Enter
  （= Windows 弹窗自己的默认按钮，等价用户按回车）；再把该 hwnd 记 `_answered` 观察一个 grace。
  弹窗消失即继续适配器，`popup_handled` 记 `auto_answered: true`，runner warnings 显示
  「已按默认按钮自动应答弹窗」；仍在才按原 `popup_blocking` 中止。
- 判定只读弹窗自身：标题 + `EnumChildWindows` 枚举到的控件文字（`dialog_texts`）。
  **凭据/付款/许可类**（password、sign in、登录、license、激活、支付、验证码…）不代答；
  其他匹配看门狗规则且允许聚焦的阻塞弹窗（如 Open Project）按默认动作试一次 —— 不写任何 PyCharm 专用分支。
- `popup_guard.auto_answer` 配置（默认 true）可关；`auto_answer: false` 回到旧的「非无害弹窗直接中止」。
- 新增 3 个测试（内容判定 / 自动应答后仍卡则阻塞 / 凭据类不代答），`tests/test_popup_guard.py` 13 tests OK；
  docs/screenshot_memory_workflow.md §6 与 SKILL.md 同步。

## 0.41.0（开发版，2026-12-27）

按“其他 Agent 无法有效使用截图技能、截图不符合标准、截图耗时大”的诉求，实现 **screenshot-memory**（grill-me → to-spec → to-tickets；见 `docs/specs/screenshot-memory.md`、`.scratch/screenshot-memory/`）：

- **统一 Screenshot Adapter 契约**（ticket 01）：公共入口 `core/cli.py screenshot-adapter-run` 执行脚本型适配器；标准输入/输出/证据；复用现有 `verify.py`（`--require-review` / `--strict`），非零退出/缺输出/坏 JSON/门禁失败/stale output 等结构化失败与 next_actions；不按软件名硬编码。
- **声明式 recipe 适配器**（ticket 02）：`adapter_kind=declarative_recipe` 接入同一入口；真实 Tk 窗口端到端通过 verify（含裁剪与 DPI 回退）；只支持 `single_window`，不伪造 `ide_plus_gui`。
- **首次学习格式/填充范围**（ticket 03）：`draft` 输出 `format_description`；未传 `--ids` 时自动询问 `fill_scope`（可答“只填第…/不填第…，其余都填”）；档案保存 `part_ids` 与 `not_filled_part_ids`。
- **截图需求与记忆卡**（ticket 04）：`screenshot-requirements` / `screenshot-memory-candidates` / `screenshot-memory-decide`；按软件+场景匹配内置/共享/本地记忆，展示来源/版本/状态/验证日期/样张/已知限制；用户选 reuse/adapt/new；无匹配自动进入 new；绑定写入档案 `screenshot_bindings.json`。
- **首次完整报告确认门**（ticket 05）：`first-report-run` 真实运行适配器 → 现有 `bundle_evidence` → `generate_report` → `embed_figures` → `verify_render(..., evidence=...)`；`first-report-confirm` 记录 confirmed_at/report SHA/确认人；`first-report-reject` 记录反馈；`accept/finalize` 在确认前拒绝；`sample-preview` 不能替代。完整报告主图优先适配器 `workflow.primary_shot`（PyCharm `result`），raw_ide 优先 `final_exit`。
- **适配器生命周期**（ticket 06）：`candidate → verified` 仅在首次完整报告用户确认后；`screenshot-memory-register` / `--base` 派生 candidate 不改旧条目；`screenshot-memory-bind`；内置 candidate 确认后在本地生成 verified 覆盖副本（不改随包内置）；版本固定绑定。
- **失效与复验**（ticket 07）：版本/OS/DPI/样张/上次运行失败触发 `stale`；`screenshot-memory-revalidate` 真实复验，成功恢复 verified、失败保持 stale；`stale/ported` 不能直接沿用。
- **共享/导出/导入**（ticket 08）：`screenshot-memory-publish` 默认只预览，用户 `--user-confirmed` 后才写共享库；发布前拒绝本机路径/账号/邮箱等泄漏并重写可移植相对路径；`screenshot-memory-export/import` 校验 manifest 校验和，导入 verified 默认降为 candidate（`--accept-verified` 才信任）。
- **真实 PyCharm+Tk 适配器**（ticket 09）：`adapters/pycharm_tk/` 一条命令完成启动/复用→打开项目→Shift+F10 Run→4 步真实点击（3、+、5、=）→每状态自动单帧重叠→关窗真实退出码→verify；2026-12-27 真实 smoke（PyCharm 2026.2.1 / Windows 11 / 144 DPI）成功，5 张单帧重叠图、真实退出码 0、verify 0 error 0 warning；证据 `adapters/pycharm_tk/acceptance/smoke_2026-12-27/`；内置候选记忆 `pycharm.tk_single_frame_overlap`（candidate，待首次完整报告用户确认）。
- **Code::Blocks 迁移**（ticket 10）：旧自动截图迁入 `codeblocks17.console_compact/console_overlap` 脚本适配器与内置记忆；状态 **ported**（本机无 CB17，未在新契约真实复验；旧证据无 raw_ide/raw_app，不冒充 ide_plus_gui/verified）。隔离 profile 等真实环境限制写入 README/SMOKE。
- **VS Code+Tk 适配器**（ticket 11）：`adapters/vscode_tk/` 适配器/descriptor/候选记忆/42 tests 已交付，启动前清 Electron 环境、隔离 user-data-dir、Ctrl+Shift+B tasks、单帧重叠/真实退出码胶水；**真实 VS Code+Tk smoke 未跑通**：DSH 工具 shell Low 完整性，VS Code 启动前退出（0x80000003）/Electron Mojo `OpenProcess 拒绝访问 (0x5)`；统一入口返回 `ide_launch_blocked_electron`，证据 `adapters/vscode_tk/acceptance/blocked_2026-12-27/`；保持 **candidate / verified=false**，需 Medium+ 正常桌面按 SMOKE.md 复验。
- **弹窗阻塞防护（ticket 13，当时行为）**：在脚本适配器 runner 接入按进程与窗口规则检测的 Windows 看门狗。持续阻塞时返回 `popup_blocking`，无害提示可关闭；当时不代答阻塞类弹窗（现行策略见 0.42.0、0.44.0）。历史 Win32 `#32770` 自测见 `.scratch/screenshot-memory/acceptance/popup_guard_selftest.json`；不代表所有软件或 runner 已过实机验收。
- **独立验收与标题保护（ticket 12）**：独立 Agent 按 SKILL 用真实 PyCharm+Tk 完成新模板首次学习；首轮看门狗误杀 PyCharm 冷启动空标题 `SunAwtDialog`（已改 20s untitled grace），复跑 40.05s 成功产出完整报告（真实单帧重叠、真实退出码 0、completion-check 全过）。验收用户发现 `replace` 会把“五、实验结果/六、实验总结”章节标题替换掉 → 新增 `first-report-run` 预检 `heading_would_be_replaced`，要求 `after_first/sections`；完整报告生成后同步把 manifest 从中间态 `needs_assets` 更新为最终 `passed/complete`。修订后 38.27s 生成最终报告（SHA `44223c7e…`，标题保留、真实图嵌入、媒体 SHA 一致）→ 验收用户确认 → builtin PyCharm candidate 在隔离 `memory-local` 升 verified（builtin 不变）→ `accept/finalize` 成功（profile `验收用户（模拟）/5559dbf18bf0be82` v1）；拒绝→修订→确认→记录完整。全量 349 tests OK（skipped=2，其中 1 为 opt-in VS Code live）。VS Code 实机 smoke 仍受 DSH Low 完整性阻塞，ticket 11 保持 candidate。
- **测试**：报告测试 294+ 项（含新增 01–10 测试；`tests/test_pycharm_tk_adapter.py` 24 项，其中 1 项 live skip；声明式 18 项；Code::Blocks 24 项）；真实 PyCharm smoke 证据随包。

**范围外**：非 IDE 软件（Excel/浏览器）本轮不做；不设固定分钟 SLA；不区分弱/强 Agent。首次完整报告确认是用户行为，Agent 不得自行确认。

## 0.40.0（2026-12-26）

按《实验5-运行截图未重叠原因与解决报告》修复“截图未重叠”根因；针对其他 Agent 不稳定、必须普适的问题，把重叠从**依赖 Agent 自觉不切窗**改为**系统自动保证**（内置 `ide-run-capture` v0.6.0）：

- **自动单帧重叠采集**：`run_and_capture` 每个有 app 的状态自动调用 `overlap_capture.py`：读真实 Win32 z-order、DWM 可见边界；AttachThreadInput 聚焦 IDE→app，必要时平移 app 进 IDE、用 topmost 带把 app 放在 IDE 正上方并把 Notepad/置顶弹窗等遮挡压到 IDE 下方；截图前校验 `app_above_ide / overlap_ratio>=min_ratio / obstructions=[]`；失败直接报错不继续。生成整屏裁剪的 `raw_overlap_<shot>.png` 与 `fig_<shot>.png`（字节/SHA 相同，`composite=false, single_frame=true, overlap_confirmed=true`）；抓后恢复位置/置顶。
- **门禁不再放行横向拼接**：`compose_evidence.py` 默认拒绝 IDE+app 拼接（仅 `--allow-side-by-side` 旧版/调试）；`verify` 拒绝 `composite=true`/旧横向图，要求每个有 app 的状态都有合格单帧重叠图、`overlap_confirmed` 自动写入 `visual_review`；`bundle_evidence` 透传 overlap 字段；`core/evidence_gate` 校验 `single_frame/overlap_confirmed/auto_verified/app_above_ide/obstructions/ratio`，`completion-check --evidence` 不再接受旧拼接图。
- **通用性验证**：用真实三窗口（IDE/app/置顶遮挡窗）自动重叠回归通过——遮挡自动归一、抓 IDE+app 同帧、无拼接无桌面背景；纯窗口几何/z-order，不绑定 PyCharm/Tk。参考 pywinauto PR #1468、trycua/cua #1697（DWM 边界）、AutoHotkeyDocs #685（UIAccess 置顶边界）经验；全屏/第二屏/管理员置顶窗可能无法重叠，明确失败不伪造。
- 报告测试 163 项、内置采集器测试 28 项通过；`ide_plus_gui` 的说明从“实拍合成”改为“单帧重叠（程序窗口叠在 IDE 上）”。

## 0.39.1（2026-12-26）

- **修复通用截图主路径的真实 DPI 黑边 bug**：本机 150% 缩放 + Tk 窗口实测，`core/screenshots.py` 的 `capture_window`/`capture_recipe` 之前只在 PrintWindow 全黑时回退；局部 DPI 裁剪（内容只在左上角、右/下黑边，覆盖率 0.42）被当作正常截图交付且无 warning。
  - 现在 `method=auto` 同时检测内容覆盖率（`<0.88` 回退 screen；`blank` 也回退），screen 回退改用 AttachThreadInput 前置 + 恢复；`capture_window`、`screenshot-recipe`、`screenshot-apply` 统一走该逻辑；
  - 返回/输出新增 `content_coverage`、`fallback_reason`、`method=screen(auto:partial_content_0.42)`；仍低覆盖时 `capture_warning`/`warnings` 暴露，不静默交付；
  - 真实回归：`demo_tk_calculator.py` 714×509 截图由覆盖率 0.42（黑边）修复为 1.0；修复前后对比保存在工作区 `screenshot_dpi_fix_evidence/`。
  - 新增 `tests/test_screenshots.py` 的局部 PrintWindow 回退单测与真实 Tk 覆盖率断言；`screenshot-apply --mode ide_plus_gui` 报错改为指向 `gui-workflow.py`/`screenshot_pipeline.md` 的可执行路径。
- 报告测试 163 项通过（含真实 Tk 窗口与局部 PrintWindow 回归）。

## 0.39.0（2026-12-26）

- 按 GitHub 调研（Playwright 稳定截图、Airtest 模板等待、FlaUI/pywinauto UIA、pixelmatch、windows-capture）落地截图 P0 改进；内置 `ide-run-capture` 升 v0.5.0：
  - **连续帧稳定等待**：`gui-workflow` 默认 `--wait-stable`（连续两帧 diff 低于阈值，超时用最后一帧并 warning）；`--no-wait-stable` 退回固定 `--settle`；`stability` 写入 run.json。
  - **ROI/ignore 容差 diff**：`image_diff.py`；`change_detection` + `diff_<shot>.png` 判定点击是否生效；raw SHA/`sha_unchanged_from_prev_shot` 继续存证；默认 `max_diff_pixels=80`/`max_diff_ratio=0.0005`/`threshold=0.1`，每步可覆盖；尺寸不一致按 changed。
  - **点击定位链**：`target_locator.py` + `template_match.py`（NumPy/Pillow NCC，无 OpenCV）：`uia` → `ocr` → `template` → `button_map`；支持 `{"try":[...]}`；旧 button_map/绝对/相对坐标兼容；命中方式/置信度/attempts 入 `targets`。
  - 新增 `requirements-locator.txt`（可选 `uiautomation`/`rapidocr-onnxruntime`/`numpy`）、`references/screenshot_pipeline.md`、`examples/calculator_interactions_locator.example.json`、`benchmarks/`（synthetic 900×700：ROI diff 5.04ms、template 101.67ms、3 帧稳定模拟 47ms vs 旧固定 800ms；非真实 GUI）。
- 报告测试 162 项、内置采集器测试 24 项通过；Hybrid 边界不变：`exit_code`/`visual_review`/`cleanup` 仍人工 `--finalize`，OCR 仅辅助。

## 0.38.1（2026-12-26）

- 修复 Electron IDE（VS Code/Cursor）启动环境：DSH/agent shell 继承的 `ELECTRON_RUN_AS_NODE=1` 会让 VS Code 以 Node 运行（`bad option` / `Cannot find module`）；`ide_profile.launch_env()` 在启动 GUI IDE 前清除该变量，`open_file` 的全部启动路径使用；`probe_env` 检测并给 `unset_electron_node_mode`。
- `probe_env --profile` 对非 PyCharm 项目不再误报 `.idea` 缺失。
- 本机 VS Code 1.127.0（`D:\C\Microsoft VS Code\Code.exe`、Python 扩展、Python 3.13）已确认并跑通 profile probe/dry-run；当前 DSH 会话内 Electron 子进程仍受沙箱限制（`mojo ... 拒绝访问`），VS Code profile 保持 `verified:false`，待从桌面正常启动 VS Code 后完成实机冒烟。
- 内置采集器测试 18 项、报告测试 162 项通过。

## 0.38.0（2026-12-26）

- **通用 IDE 接入**：内置 `ide-run-capture` 升 v0.4.0，新增 `ide_profile.py`；`gui-workflow` / `open_file` / `run_and_capture` / `probe_env` 的 IDE 可执行文件、打开参数、窗口匹配、Run 快捷键、app 窗口、按钮映射全部由 IDE profile 驱动。**PyCharm 只是已验证 profile，不是唯一支持对象**；VS Code 示例 `verified:false` 和通用模板随包提供。
- `gui-workflow` 不再有 PyCharm 默认 recipe，必须显式 `--profile`（`--recipe` 兼容）；非 PyCharm profile 缺 `open_args` 会明确报错，不会静默套 PyCharm 参数；`verified:false` 给 warning。
- 新增 `integrations/ide-run-capture/references/ide_profile.md`（字段表、三类打开方式、7 步接入新 IDE、验证矩阵）；`recipes/vscode_python_gui.example.json`、`ide_profile.template.json`；PyCharm recipes 补 `ide_kind/ide_label/open_args/verified`。
- 通用文案修正：默认合成标签 `IDE：代码 + 运行面板（实拍）`；verify/close_window/next_actions/open_file 从 PyCharm 口径改为 IDE 通用口径（PyCharm 仅示例/已验证项）。
- 报告 `figure_policy` / `ide_plus_gui` / evidence 门禁不依赖 IDE 种类；新 IDE 需配置并验证 profile。报告测试 162 项、内置采集器测试 17 项通过。

## 0.37.0（2026-12-26）

按 v0.36 实验5实机执行记录（30 min，其中 15 min 失败重试/诊断）做效率优化，内置采集器升 `ide-run-capture` v0.3.0：

- 新增 `integrations/ide-run-capture/scripts/gui-workflow.py`：权限链预检 → 确认已有 IDE 窗口（默认不从受限 shell 启动）→ `pycharm64.exe <project> <file>` 直接开文件 → 初始双抓图 → 按 `button_map` 真实鼠标点击 + 每步截图 SHA 对比 → 关窗 → final_exit 抓图 → 自动合并 states/合成/交互 → 停在人工复核；`--finalize --exit-code 0 --code-visible --gui-visible --cleanup-ok` 写回诚实字段并 verify。
- 新增 `focus_window.py` + `win_ui.focus_window` AttachThreadInput 恢复聚焦：解决最小化窗口 CUA 不可见/焦点循环；`probe_env.py` 增加 `permission_probe`（当前工具链 `python -V`），提前识别会引发 Run exit code 5 的受限令牌链并给 CUA open_app 重启建议。
- `open_file.py --method cli`（auto 优先）直接 `pycharm64.exe <project> <file>`，绕开 PyCharm 2023.2.1 Go to File 浮层检测失效；`next_actions.py` 为权限链/焦点/弹窗/无窗口/DPI 黑边/SHA 未变/缺证据/人工字段未填输出结构化下一步；`run_and_capture` / `open_file` / `verify` / `gui-workflow` 接入。
- `run_and_capture.py`：`--capture-only` 自动把 captures/states 合并回 `run.json`，输出 `sha_unchanged_from_prev_shot`；初始 `run.json` 自动 states/required_human_fields/next_actions；`gui-workflow` 自动合成有 ide+app 的状态。
- 报告 `completion-check` / `verify` 输出增加 `next_actions`（figure_policy、ide_plus_gui、evidence、embed-figures、源码同步、空白/sections 等）；`docs/figure_evidence.md`、`SKILL.md`、`README.md`、`integrations/README.md` 同步最快路径。
- 内置采集器离线测试 16 项、报告测试 162 项通过；独立 `ide-run-capture` 本地源仓升 v0.3.0。

## 0.36.0（2026-12-26）

- **整合分发**：将独立 `ide-run-capture` v0.2.0 作为内置子 skill 随报告包分发到 `integrations/ide-run-capture/`（scripts / recipes / references / examples / tests 全套），不再要求用户另装两个包。
- `SKILL.md` / `README.md` / `docs/figure_evidence.md` / `adapters/PYCHARM_E2E.md` 的引用与命令统一改为包内相对路径（`integrations/ide-run-capture/...`）；`screenshot-apply --mode ide_plus_gui` 的报错指向包内采集器；`pipeline` 的 next_actions 也指向内置采集器。
- 报告包 `lab-report-skill-v0.36.0.zip` 现在包含 GUI 采集器；独立 `ide-run-capture/` 源仓库/zip 仍保留，可单独复用。GUI 采集的 CUA 交互与人工复核边界不变。
- 新增 `integrations/README.md` 说明子 skill 版本与交接流程。

## 0.35.0（2026-12-26）

- 修复实验5残留的“文字代替截图、裸 GUI 窗口无代码、overlay 名不副实、门禁只数图”问题：
  - 新增 `content_kind=figure_slots` / `figure_policy`：题号图位 `items`、`allow_prose=false`、`layout=ide_plus_gui`、`reference` 样板说明、`source_part_ids` 源码绑定；`part-set` 支持 `--content-kind/--figure-labels/--expected-figures/--allow-prose/--figure-layout/--reference-note/--source-part-ids/--figure-policy`。
  - 图形型 part 的 sample/final content 只允许题号/短图注；`submit_sample`/`sample-preview`/`content_audit` 校验形态，`prompt_aspects` 不再要求写说明文字；汇总卡显示图位和布局。
  - 新增 `screenshot_mode=ide_plus_gui`（GUI 唯一自动模式；`single_window` 只用于控制台，`overlay` 只用于程序界面+外部控制台）；`screenshot-choices` 6 项，模板含 Tkinter/turtle/GUI 等关键词时推荐 `ide_plus_gui`；`screenshot-apply --mode ide_plus_gui` 明确拒绝并指向 `ide-run-capture`。
  - `embed-figures --map`：按 slot 题号在其中插入图片与图注，不再统一 append 到单元格末尾；返回 media SHA 与 placements。
  - `inspect` 增加 `media_refs`（rId→word/media→SHA-256）；`embed-figures` 写入后可由 completion-check 反查。
  - `completion-check --evidence` / `verify ... --evidence`：消费 evidence index，核对 figure_policy 形态、图数/slot、layout 与 screenshot_mode 一致、raw_ide/raw_app/composite、exit_code/observed、interactions、visual_review、cleanup、**docx 新增媒体 SHA-256/顺序与 composite 一致**、附录源码与 `source_files` 一致；1×1 PNG、裸 GUI 图、错图、复用图、图数不符、源码不一致都失败。启用截图但无 `figure_policy` 的旧档案给 `figure_policy_missing` warning（strict 失败）。
  - `generate` 遇到图形型 part 返回 `status=needs_assets`、`ok=false`、`complete=false`，不再返回 `passed`。
  - 新增 `tests/test_figure_evidence.py` 7 项；全套 158 项通过。
- 配套 `ide-run-capture` 升 v0.2.0（`layout=ide_plus_gui`、run_id、visual_review、evidence bundle、DPI 内容边界检测/屏幕回退、verify 拒收局部黑边/未复核证据）。

## 0.34.0（2026-12-26）

- **实验5报告问题通用化**：把“缺截图/缺流程图、append 错位、空白段、过度填充、占位句、结构错位”做成通用结构提示与完成门禁，不再是一次性修报告。
  - `inspect` 区域新增 `paragraphs` / `paragraph_visuals` / `visual_count` / `structure_hints`（`suggested_write_mode`、`subheadings`、`max_blank_run`、`template_supplied_candidate` 等）；新增 `core/structure_guard.py` 统一结构/占位句规则。
  - 新 `write_mode="sections"`：按模板已有小标题锚点填充 `{锚点标题: 文本或行数组}`，清除空白占位段；`make_parts`/`part-add` 对“多个短小标题+空白行”的模板自动采用 sections；支持 `word_auto` 编号与 sections 组合。
  - `append` 默认拦截（`--allow-append` 才允许），只读 `fillable=false` 默认拦截（`--allow-readonly` 才允许）；模板自带内容候选（无空白占位）会在汇总卡提示，可 `part-set --fillable false`，填充后 `verify` 给 warning。
  - 占位句扩展：`待实际运行`、`运行效果截图待…`、`待插入截图/流程图`、`暂无截图`等进入 audit/verify 错误；`audit-content` 支持 `required_ids`（generate 会要求所选部分全部有内容）和 sections 锚点核对。
  - `verify` 增强：连续空白占位段、sections 锚点/顺序、append/只读误选、模板自带内容误填 warning、`strict`；提供 `--draft/--settings` 时核对截图/流程图是否真的嵌入（`visual_count` 增加；VML 流程图也计入），并检查 screenshot_mode 是否已选。
  - 新增 CLI `completion-check`（最终完成门禁，须 `--draft` 或 `--settings`；`ok=true` 才可宣称完成）；`generate`/`verify` 新增对应参数；一键 generate 不代替最终资产门禁。
  - 新测试 `tests/test_general_guards.py` 15 项（合成“小标题+空白占位”模板、sections、word_auto、占位句、append/只读、空白段、模板自带内容 warning、PNG/VML 资产嵌入、CLI completion-check）；全套 150 项通过。

## 0.33.2（2026-12-26）

- 与数据结构实验报告旧版 Skill 建立双向入口：
  - 旧版 [dsa-lab-report / pdsu-lab-report](https://github.com/GMW001/pdsu-lab-report) README/SKILL/description 增加通用项目入口与“什么是数据结构实验报告、为什么引导到通用项目”的说明；旧仓库 GitHub homepage 指向通用项目；
  - 通用项目 README/SKILL 增加反向溯源：旧仓库是数据结构实验 1–4 的领域专用实现/前身，通用项目保留 `domains/pdsu-data-structures/` 领域包；写数据结构实验可继续旧专用流程，其他课程/新模板统一到通用项目；
  - 旧仓库版本 1.3.42（文档入口更新，不改数据结构流水线）；通用项目版本 0.33.2。

## 0.33.1（2026-12-26）

- 可发现性修正：仓库中文展示名/搜索别名统一加入“**通用实验报告生成助手**”，README 首屏、SKILL 描述与 GitHub 描述/topics 同步补充关键词；仓库英文 URL 保持 `generic-lab-report-skill`，已有链接不失效。
- README 新增“名称与搜索”区，列出常见叫法、关键词与 GitHub 搜索建议（带上作者 `GMW001` 或直接打开链接）。

## 0.33.0（2026-12-26）

- 交互修正：新增**每次回复强制参数回显**，覆盖正式生成、演示与截图实拍；档案/草稿参数一律用中文可读值，不再只贴内部值。
  - 新增 `core/parameter_report.py`、CLI `params-report --draft/--profile`；`use` 结果新增 `parameter_report`、`profile_version` 并修正 `usage_line` 的档案 id/版本（档案版本 `profile_version` v1 与技能版本分开，不再把技能版本当档案版本）；
  - 字体线索解析 `styles.xml` 的 `docDefaults`/Normal 样式并补全默认字体：`? + ?` → `宋体 + Times New Roman`，`? + 宋体` → `宋体`；
  - 字号转换为中文名称（如 `12.0pt` → `小四（12pt）`）；行距转换为 `固定值 20 磅` / `1.5 倍行距` / `最小值 20 磅`，不再展示 `360/auto`、`400/exact` 作为唯一说明；
  - 参数块包含模板、课程/类型、档案 id + 档案版本、填充范围、字体/字号/行距、编号、写作风格、截图/流程图；区分档案默认与本次临时（`--only`、临时 recipe）。
  - `summary_lines`、`settings` 中 typography 显示同步改为可读中文；旧草稿/档案读取时也能动态重算。
- 新增参数报告与模板字体解析测试；`tests/` 共 135 项通过。

## 0.32.0（2026-12-26）

- 运行截图语义修正：默认改为**同软件运行截图**（`single_window`）——在代码所在的编程软件里用该软件自己的 Run 运行，再截同一个软件窗口（代码 + 该软件 Run 输出）；不再默认用外部控制台叠窗。
  - `screenshot-choices` 顺序/推荐改为 `single_window` 第一；显示名改为“同软件运行截图”；`overlay` 仅作为运行结果在独立控制台时的合成备选；
  - 增加“同软件 / IDE 内运行 / in_app”等别名；
- 通用 IDE 配方能力（不写死 PyCharm）：
  - 新增 `actions` 类型 `type_text` / `paste_text`：纯标准库 ctypes 写入剪贴板（Unicode/中文/多行）+ Ctrl+V，输入当前焦点的 Run 控制台；`press_enter` 可补换行；
  - 通用模式 `focus → 运行快捷键 → sleep → 聚焦 Run 面板 → type_text → sleep → 截单窗`；各 IDE 只替换 recipe 的窗口标题、运行快捷键、Run 面板聚焦键和 stdin 文本；
  - PyCharm 2026.2.1 实机验证 `shift+f10` 在 IDE 内运行、`alt+4` 聚焦 Run、`type_text` 粘贴 stdin，并按此流程生成 `shot_ide_1..4.png`；
  - 新增 `adapters/in_app_run.template.json` 与 `adapters/README.md` 的“同软件运行截图”章节；明确 overlay/side_by_side 不冒充 IDE 内运行；
- 新增 `type_text` 动作单元测试与默认推荐/别名测试；

## 0.31.0（2026-12-26）

- 改进并排截图（`side_by_side` / `layout=horizontal`）：
  - 默认 `fit=height` 等高适配：以较矮窗口高度为共同高度，较高窗口等比缩放，不再用白色背景填充较矮窗口下方的空白；完整保留两窗口内容；
  - `fit=crop`：以较矮窗口高度从顶部裁切较高窗口，保持 1:1 像素（不缩放，可能裁掉长代码下方内容）；
  - `fit=none`：恢复旧版补白底行为；`fit_height`：显式指定共同高度，`height` 模式下可放大/缩小；
  - 结果 JSON 新增 `fit`（mode、target_height、各窗口 original/新尺寸、scale、cropped_bottom）；
  - 新增纯标准库中心对齐双线性缩放 `_resize_rgb_rows`；
- 测试补充并排等高适配、裁切、指定高度、原样模式与缩放函数断言；前台焦点被系统其他窗口占用时，桌面热键自动用例改为安全跳过（不再误报失败）；

## 0.30.0（2026-12-26）

- 运行截图默认改为**叠窗截图**（`screenshot_mode=overlay`）：程序界面整窗作底图，运行结果窗口直接覆盖在上面，不再默认拼接；
  - 新增 5 种截图方式：`overlay` / `single_window` / `side_by_side` / `full_screen` / `existing_file`；`screenshot-choices` 返回五项，确认题默认推荐 `overlay`；
  - `capture_recipe` 新增 `layout=overlay`（也接受旧名 `overlap`）：`windows[0]` 是程序界面底图、`windows[1]` 是结果浮窗；`overlay_anchor` 默认 `top-right`，`overlay_margin` 默认 24px，`overlay_position:[x,y]` 可指定像素坐标；输出尺寸等于底图窗口；
  - `screenshot-apply --mode overlay` 要求正好 2 窗 recipe 并自动切到 overlay 布局；`side_by_side` 仍保留为显式选项（2 窗水平拼接）；
  - 增加“叠窗截图 / 运行结果在程序界面上面 / 浮窗 / overlap / overlay”等别名；设置汇总与错误提示同步更新；
  - 旧档案里已存 `side_by_side` 的值仍合法，但本机已学习档案已按用户要求迁移为 `overlay` 并写入变更记录；
- 新增 overlay 合成/定位、`screenshot-apply` overlay、默认推荐与别名测试；单元测试共 122 项通过。

## 0.29.0（2026-12-26）

- 首次学习新增字体/字号/行间距确认题：
  - `ensure_typography_question(draft)` 由 `create_draft` 自动调用（推荐“沿用模板字体、字号和行间距”）；问题列出模板线索并必须回答后才能 accept；
  - `accept_typography_recommendation(draft)` 便于接受推荐；回答推荐不会改变设置/不会让样品失效；
  - 用户回复自定义字体/字号/行间距时，`answer` 会记录回答并标 `setting_applied=false`；随后用 `set-setting --key typography --value '<JSON>'` 写入；
  - typography 行距线索转成易读格式（如 `400/exact` → `20pt 固定值`、`360/auto` → `1.50 倍`）；
- 修复 CLI 尾部 `args.out` 缺陷（所有不写 JSON 文件的命令现在都显式打印 JSON 并返回）：
  - `flowchart-render`、`profile-list`、`profile-delete`、`profile-edit`、`profile-history`、`profile-rollback`、`flowchart-embed`；
  - `profile-edit` 不再把结果 JSON 覆盖到 draft 文件上；`flowchart-embed` 不再把结果 JSON 覆盖到输出 docx 上；
  - 尾部通用输出增加 `getattr(args, "out", None)` 防护；
- 新增 7 项测试（2 项 typography 询问 + 5 项 CLI 尾部回归）；单元测试共 116 项通过。

## 0.28.1（2026-12-26）

- 在真实 PyCharm 2026.2.1 完成验收（Windows 2560×1600 @150% 缩放）：
  - 用项目目录启动 PyCharm 并配置 Python 3.10.20 解释器；Agent 用桌面操作打开 `main.py`；
  - Skill 的 `focus` → `hotkey ["shift","f10"]` → `sleep` → `auto` 截图配方实际触发 PyCharm Run，
    截到 `PyCharm E2E validation OK` / `sum 1..5 = 15` / 退出码 0（2100×1468）；
  - `screenshot-apply --mode single_window` 将截图嵌入报告并 `verify ok=true`；记录见 `adapters/PYCHARM_E2E.md`；
- 验收修复：
  - 设置进程 DPI 感知（`SetProcessDpiAwarenessContext(-4)` 等），修复 150% 缩放下窗口坐标与 GDI 抓屏错位；
  - `focus` / auto-screen 抓取只在窗口最小化时 `SW_RESTORE`，不再把最大化窗口还原并移出屏幕；
  - 修复 `screenshot-list`、`screenshot-choices` 不带 `--out` 时 `AttributeError: args.out`；
- 更新 `adapters/pycharm.example.json`（必须传项目目录、先打开源文件、`method=auto`）与验收截图/文档；
- 新增 1 项 CLI 回归测试；单元测试共 109 项通过。热键仍受权限一致性、默认 keymap 和源文件已打开等条件约束。

## 0.28.0（2026-12-26）

- 截图配方新增通用 `actions[]`（用户侧 Agent 可据此自适配 IDE，无需改核心）：
  - `focus`（按 `title_contains`/`hwnd` 前置窗口）、`hotkey`（字符串 `"shift+f10"` 或列表 `["shift","f10"]`，Windows `keybd_event`）、`sleep`、`wait_window`、`wait_file`；
  - `capture_recipe` 在 `launch[]` 之后、截图之前执行 `actions[]`；`screenshot-recipe` / `screenshot-apply` 自动支持；
  - 新增 `adapters/README.md`（用户侧 Agent 适配步骤与边界）与 `adapters/pycharm.example.json`（PyCharm `pycharm64.exe` + `Shift+F10` 示例）；
- 新增 2 项测试（真实 Tk 窗口的 focus+hotkey+wait_file、hotkey 解析）；单元测试共 108 项通过。
- `actions` 只支持已配置的聚焦/按键/等待；不自动点任意菜单，热键依赖前台焦点，PyCharm 真实操作尚未在本机执行验收。

## 0.27.0（2026-12-26）

- Word 自动编号（`core/numbering.py`）：
  - `numbering` 设置支持 `template_order`（默认）与 `word_auto`；`set_setting` 支持“自动编号/沿用模板”等别名；
  - `render_document(..., numbering="word_auto")` 把选中内容段首 `1.` / `1、` / `一、` / `（二）` 等显式号码剥离，写入 `w:numPr`，自动创建/追加 `word/numbering.xml`（阿拉伯/中文两套 abstractNum，按 part+样式起新 numId）、关系与 Content_Types；
  - `render` / `generate` 新增 `--numbering word_auto` 或 `--numbering <settings.json|draft.json>`；`sample-preview` 自动采用草稿的 numbering 设置；
- 模板结构扩展：
  - `inspect_template` 支持嵌套表格内层单元格（`table_cell` + `nested` locator）、文本框（`textbox`）、块级与内联内容控件（`content_control` / `inline_content_control`）、页眉页脚段落（`header_footer_paragraph`）；
  - `renderer` 可写入上述区域，能写回 header/footer 部件；`make_parts` 可直接把它们作为可填部分；
  - `validators` 允许选中页眉页脚、自动编号和嵌图造成的合法部件变化；未选区域文字不变仍严格检查；
- PNG 嵌入扩展（`core/image_embed.py`）：
  - 支持 `body_paragraph`（作为内嵌图追加到目标段、同段换行题注，保持后续段落 locator 稳定）、`textbox`、`content_control` 和嵌套表格内层单元格；
  - 新增 `caption` / `caption_number`（CLI `--caption` / `--caption-number`）：`图 N  文字` 居中题注，省略起始号时取已有“图 N”最大号+1；
- 新增 11 项测试；单元测试共 106 项通过。仍未在真实 Word/WPS 打开验收；Word 自动编号只处理显式段首号码，不改变模板已有编号样式。

## 0.26.0（2026-12-26）

- 新增统一截图流程 `core/screenshot_apply.py`（`apply_screenshot` / CLI `screenshot-apply`）：
  - 从 `--draft` 读取 `settings.screenshot_mode.value` 或 `--mode` 指定；未选则明确报错；
  - `single_window` / `side_by_side` 校验 recipe 窗口数（1 / 2）后抓取；`full_screen` 整屏抓取；`existing_file` 使用 `--image`；统一校验 PNG 后直接 `embed_pngs`，可用 `--image-out` / `--out`；
- 通用截图配方增强：
  - `method` 默认 `auto`：PrintWindow 结果疑似黑屏/空白（逐像素抽样判定）时自动回退 screen 抓取，临时前置目标窗口并在抓取后恢复前台；
  - 顶层 `launch[]`：可配置 `command` / `cwd` / `wait`（等命令结束并检查退出码）/ `new_console` / `wait_for` / `wait_timeout_s` / `sleep_s` / `terminate`，用于通用启动任意 IDE 或控制台并等待窗口；只结束自己启动且标记 `terminate` 的进程；
- 截图方式选择补问：
  - 新增 `ensure_screenshot_mode_question(draft)` 与 CLI `screenshot-mode-question draft.json`：只要 `screenshot=auto` 且 `screenshot_mode=unset` 就幂等生成/复用确认题；不依赖模板关键词；
  - 模板触发词增加“截屏”；`create_draft` 继续自动调用；
- 新增 9 项测试（统一截图流程 5、launch/auto/wait 3、补问 1）；单元测试共 95 项通过。

## 0.25.0（2026-12-25）

- 档案历史与回滚：
  - `ProfileStore.backup_profile(profile_id)`：覆盖前把当前档案复制到 `profiles/_history/<id>/v<profile_version>`；
  - `finalize_draft` 检测已有档案时先自动备份；
  - `ProfileStore.list_history(profile_id)`、`rollback_profile(profile_id, version)`：恢复历史版本并同步索引；
  - `delete_profile` 同时删除该档案历史；
  - CLI 新增 `profile-history`、`profile-rollback`。
- 新增 1 项回滚测试；单元测试共 86 项通过。

## 0.24.0（2026-12-25）

- 新增 `screenshot_mode` 设置与四种选择：`single_window` 单窗截图、`side_by_side` 并排截图、`full_screen` 整屏截图、`existing_file` 已有截图直接插入；默认 `unset`。
- `create_draft` 检测到模板/样例存在截图要求时自动生成 `screenshot_mode` 确认问题（推荐并排截图），`answer_confirmation` 自动写入设置；`finalize` 把选择保存到 `assets_options.screenshot_mode`。
- `set_setting` 支持 `screenshot_mode` 中英文别名并写入汇总；`plan_assets` 新增 `needs_mode` / `needs_screenshot_file` 状态；CLI 新增 `screenshot-choices`。
- 新增 3 项截图方式测试；单元测试共 85 项通过。

## 0.23.0（2026-12-25）

- 通用截图配方（`core/screenshots.py`）：
  - `capture_recipe(recipe, out_path)`：任意可见窗口按 `title_contains`（唯一）或 `hwnd` 解析，支持每窗 `crop: [x,y,w,h]` 或 `{x,y,w,h}`、`method=print|screen`；
  - 多个窗口支持 `horizontal` / `vertical` 拼接、`gap_px`、`background` / `gap_color`；输出单一 PNG 并返回各窗尺寸；
  - `list_windows` 新增 `pid`；CLI 新增 `screenshot-recipe recipe.json --out run.png`；
- 新增 2 项真实 Tk 双窗口测试（并排拼接、裁剪+竖直布局）；单元测试共 82 项通过。
- 仍未实现：其他 IDE 的自动操作（启动/运行/按键），当前是用户打开窗口后的通用截图。

## 0.22.0（2026-12-25）

- 新增 `core/pipeline.py` 的一键管线 `generate_report(template, contract, content, out_path, selected_ids=None, typography=None, deai=False, audit=False, allow_audit_errors=False, manifest_path=None)`：
  - audit（可选）有 errors 时默认阻断不生成 docx，`status=blocked_audit`；`allow_audit_errors=True` 可继续；
  - deai（可选）→ render → verify → 自动写 JSON manifest（默认 `<输出名>.manifest.json`）；`passed / blocked_audit / verify_failed` 状态；
  - verify 失败不抛异常而是返回报告；manifest 记录 selected parts、audit、deai、verify 结果；
  - CLI 新增 `generate`。
- 新增 3 项管线测试；单元测试共 80 项通过。

## 0.21.0（2026-12-25）

- 新增 Code::Blocks 自动编译+成对截图适配（`core/codeblocks.py`），迁入 `core/compile_codeblocks.py` 与 `core/capture_results.py`：
  - `check_environment(cb_dir, mingw_dir)`：检查 Windows、codeblocks17.exe、cb_console_runner.exe、MinGW；
  - `compile_and_capture(...)`：先编译真实源码采集真实输出，再生成 compact/overlap 成对 PNG；要求源码目录纯 ASCII；环境缺失时先抛出错误，不伪造截图；
  - CLI 新增 `codeblocks-env`、`codeblocks-capture`；
- 本机未安装 Code::Blocks 17，只验证环境检测与参数/错误路径；未实际运行截图流水线，README 已明确标注。
- 新增 3 项测试；单元测试共 77 项通过。

## 0.20.0（2026-12-25）

- 新增通用 PNG 嵌入（`core/image_embed.py`）：
  - `embed_pngs(docx, contract, part_id, images, out_path=None, width_pt=280)`：按 table_cell part 的 locator，在单元格末尾追加一张或多张嵌入型居中图片；
  - 按 `window` 宽度等比缩放，自动分配 `word/media/imageN.png`、唯一 `wp:docPr`/`pic:cNvPr` id、`rId`、关系项与 PNG content type；不传 out 时原子写回；
  - 保留源模板其他部件；body_paragraph 目标明确拒绝；验证 PNG 头与宽高；
  - CLI `embed-png --docx --contract --part --image ... [--width] [--out]`。
- 新增 4 项 PNG 嵌入测试；单元测试共 74 项通过。
- 仍未实现：自动截图编排（Code::Blocks 自动编译+成对截图仍只在 pdsu 领域包）、从代码自动生成 flowchart spec、段落目标图片嵌入。

## 0.19.0（2026-12-25）

- 新增 Windows 通用窗口截图基础 provider（从原领域包迁入 `core/win_capture.py`）：
  - `core/screenshots.py`：`list_windows`、`find_windows`、`capture_window(hwnd)`、`capture_window_by_title`（多窗口时要求改用 hwnd）、`capture_screen`、`capture_rect`；
  - CLI 新增 `screenshot-list`、`screenshot-window`、`screenshot-screen`、`screenshot-rect`；
  - `plan_assets` 的截图状态在 Windows 改为 `needs_capture`（provider 提示），不会谎称自动生成；
  - 只用自建临时 tkinter 窗口验证截取，不截取用户窗口；非 Windows 自动跳过测试。
- 新增 3 项截图测试；单元测试共 70 项通过。
- 仍未实现：Code::Blocks 自动编译+截图集成到通用核心、截图 PNG 自动嵌入表格、从代码/算法生成流程图 spec。

## 0.18.0（2026-12-25）

- 新增流程图 spec 静态校验 `validate_flowchart_spec`：节点 id/重复/形状/text、边端点、decision 分支、terminal 起止、孤立节点、入口不可达等；CLI `flowchart-check`（errors → 退出码 1）。
- 新增资产计划：`find_asset_targets` 按 part 标签/关键词建议截图或流程图位置；`plan_assets` 根据 settings 返回 `disabled / needs_target / needs_spec / missing_spec_file / invalid_spec / ready / needs_provider / ready_external / invalid_target`；CLI `asset-plan`。
- 不假装截图已经生成：没有 provider 时 `screenshot.status=needs_provider`，并在 SKILL/README 写明需领域包或用户提供图片。
- 新增 2 项资产校验/计划测试；单元测试共 67 项通过。

## 0.17.0（2026-12-25）

- 流程图资产能力从原领域包迁入新核心（MIT）：
  - `core/flowchart.py`、`core/export_figures.py`、`core/model_diagram/`；
  - `core/assets.py` 新增 `render_flowchart(spec, svg_path, png_path, scale)`：spec → SVG/PNG；
  - `core/assets.py` 新增 `embed_flowchart(docx, contract, part_id, spec, out_path)`：向 table_cell part 嵌入可编辑 VML 流程图，自动把 0 基 locator 转成引擎的 1 基 table/row/tc；支持另存输出，不改源文件；body_paragraph 目标明确拒绝；
  - CLI 新增 `flowchart-render`、`flowchart-embed`；
- 新增 3 项资产测试（SVG/PNG、表格嵌入、body target 拒绝）；单元测试共 65 项通过。
- 仍未实现：截图自动获取、从代码/算法生成 flowchart spec 的领域编排、段落目标的图像嵌入。

## 0.16.0（2026-12-25）

- 新增非数据结构通用模板 fixture：`tests/fixtures/generic_chemistry_template.docx`（4 个单列表格部分 + 1 个标题段；最后一节为带 5 维提示的开放实验小结）；附生成脚本 `tests/fixtures/build_generic_template.py`。
- 新增 `tests/test_generic_e2e.py` 端到端测试：no_profile → create_draft（4 parts、after_first）→ settings/typography → 绑定设置确认 → sample → sample-preview → verify → approve/accept/finalize → use 回显 → 只填第 3、4 部分（其余区域不变）→ verify 通过。
- 验证通用核心无需数据结构字段即可运行；单元测试共 62 项通过。

## 0.15.0（2026-12-25）

- 档案生命周期与歧义选择：
  - `ProfileStore.get_entry(profile_id)`、`ProfileStore.delete_profile(profile_id)`（删除目录前检查在 root 内，空值拒绝）；
  - `onboarding.reopen_profile(profile_id)`：从已学档案构造可编辑草稿，保留 contract/settings、profile_version 递增，旧档案在 finalize 前保持不变；
  - `usage.resolve_usage(..., profile_id=...)`：多档案 `ambiguous` 时可指定选中；新增 `profile_missing`、`profile_mismatch` 状态；
  - `finalize_draft` 使用草稿的 `profile_version`，支持重新保存已有档案（模板路径就是目标副本时不重复 copy）；
  - CLI 新增 `profile-list`、`profile-edit`、`profile-delete`，`use` 新增 `--profile-id`。
- 新增 3 项档案生命周期测试；单元测试共 61 项通过。

## 0.14.0（2026-12-25）

- 模板括号提示提取：`contract_tools.extract_prompt_aspects` 解析“（包括……等）”为 `prompt_aspects`，`make_parts` 与 `add_part` 写入 part；不把提示词变成强制小标题。
- 新增 `core/content_audit.py`：
  - `audit_content`：空内容、`{{...}}`/TODO/待补充等为 errors；口语词、重复句、deai warnings、`prompt_aspects` 可能未覆盖为 warnings；结果带 stats，`ok = not errors`；
  - 启发式检查不冒充语义判断，提示需 Agent 复核；
  - CLI 新增 `audit-content content contract [--out]`，有 errors 时退出码 1。
- 新增 5 项内容级审计测试；单元测试共 58 项通过。

## 0.13.0（2026-12-25）

- 新增样品模板预览（`core/onboarding.py`）：
  - `render_sample_preview(draft, out_path)`：将 `sample.content` 的 `{part_id: 文本或行数组}` 映射通过 `render_document` 套入模板，带当前 typography；记录 `sample.preview_path` / `preview_rendered_at`；
  - 若 content 不是 part 映射，明确报错，不以纯文本假装套模板成功；
  - CLI 新增 `sample-preview draft.json --out sample_preview.docx`；
  - 新增 2 项测试（模板预览内容落盘、非映射拒绝）；单元测试共 53 项通过。

## 0.12.0（2026-12-25）

- `core/cli.py` 的 `render` 新增 `--deai` 与 `--deai-report PATH`：
  - 在写 Word 之前调用 `clean_content`，按 part 标签自动跳过代码/附录；
  - 渲染结果 JSON 的 `deai` 字段记录 changed/skipped/hits/warnings；
  - `--deai-report` 保存完整清理结果（含清理后的 content）；
  - 修正未提供 `--deai` 却传 `--deai-report` 的调用（argparse 报错）。
- 新增 CLI 集成测试：带 emoji/Markdown 的正文被清理、附录代码原文不动、报告落盘；
- 单元测试共 51 项通过。

## 0.11.0（2026-12-25）

- 字体行距覆盖真正写入 Word（`core/renderer.py`）：
  - `render_document(..., typography=...)` 支持 `{heading:{...}, body:{...}}`、简单 body spec、`inherit_template`/None、带 `overrides` 的档案 typography.json；
  - 支持 `east_asia_font`、`latin_font`、`size_pt`、`bold`、`line_spacing_pt`、`line_rule`、`first_line_chars`、`alignment`、`space_before_pt`、`space_after_pt`；
  - 写入 `w:rFonts`、`w:sz/w:szCs`、`w:b/w:bCs`、`w:spacing`、`w:ind`、`w:jc`；默认保持模板克隆样式；
  - CLI `render` 新增 `--typography`（可读档案 `typography.json` 或直接 spec）；
  - `set-setting --key typography --value '<JSON>'` 可设置并校验自定义字体行距；`finalize` 写 `typography.json` 为 `mode=custom + overrides`；
- 新增 4 项字体行距应用测试；单元测试共 50 项通过。

## 0.10.0（2026-12-25）

修复四项一致性问题：

- 样品过期：`set_setting` 真正改变设置、`set_part`/`add_part`/`remove_part` 修改部分时，已批准/待确认的样品状态改为 `stale`，必须重新 `submit_sample` 并 `approve_sample`；`accept_draft(use_recommendations=True)` 采纳了会改变设置的推荐后也会要求重新确认样品。
- 部分编辑：新增 `get_part_items`、`set_part`、`add_part`、`remove_part` 与 CLI `part-list`/`part-set`/`part-add`/`part-remove`。支持 label、display_no、aliases、fillable、role、write_mode；display_no 冲突拒绝；删除或改为不可填后自动从 fill_scope 移除并回退。
- 样式指纹：`inspect_template` 新增 `style_fingerprint`（字体/字号/行距线索 + 页面设置 + styles/theme/fontTable 定义摘要）；draft/manifest 保存它；`resolve_usage` 检测到同结构但样式变化时返回 `status=style_changed`。
- 确认自动应用：`add_confirmation` 新增 `setting_value`；`answer_confirmation` / `accept_all_recommendations` 对 target 是设置 key 的项自动调用 `set_setting`，并记录 `setting_applied`/`applied_value`；亦扩展了截图/流程图的自然语言归一（“不生成截图/不需要截图”等）。
- 更新 README、SKILL 说明。测试新增 10 项，共 46 项全部通过。

## 0.9.0（2026-12-25）

- 新增样品确认状态机（`core/onboarding.py`）：
  - `submit_sample`：记录 `sample`（revision、status=pending、content、note、submitted_at、feedback）；
  - `request_sample_revision`：记录具体反馈，status=revision_requested，下一版 submit_sample 时 revision 递增；
  - `approve_sample`：记录用户明确接受样品（approved_at）；
  - `accept_draft` 现在要求样品已 approved；`finalize_draft` 同样拒绝未 approved 的样品；
  - 档案 `feedback.jsonl` 现在会写入样品的修改意见（JSONL）。
- CLI 新增 `sample`、`approve-sample`、`revise-sample`；首次学习流程测试覆盖样品确认/修订。
- 新增 2 项样品流程测试；单元测试共 36 项通过。

## 0.8.0（2026-12-25）

- 新增 `core/deai.py`：
  - `clean_text`：清理 emoji、装饰符号、零宽字符、NBSP/全角空格、Markdown 粗体/标题/列表/代码围栏/反引号；`·` 按上下文处理（多处分隔改为顿号，人名/化学式保留并警告单个歧义点）；“综上所述”等 AI 套话只输出 warnings，不自动删除；
  - `clean_content`：按 part 清理，自动跳过 `is_code`、代码类 role 或标签含源码/源代码/源程序/程序清单/代码/附录的 part，支持 `code_part_ids` 显式指定；报告 `skipped_code_part_ids`、`changed_part_ids`、聚合 hits 和 warnings；不修改输入。
- CLI 新增 `deai-content`，输出清理后的 content JSON 和报告。
- 新增 5 项 deai 测试（纯文本清理、上下文点号、代码跳过、套话警告、CLI 端到端）。
- 修复 `deai-content` CLI 分支漏 return 导致的 `UnboundLocalError`。
- 单元测试共 34 项通过。

## 0.7.0（2026-12-25）

- `core/onboarding.py` 新增设置修改：
  - `get_setting_items`：按 `settings` 顺序列出 index / key / label / value / display；
  - `set_setting` / `set_setting_by_index`：按设置编号或 key 修改；
  - `fill_scope` 支持“只填第 2 部分”等 `fill_planner` 语法并生成 display；支持通过 part id 列表；
  - `screenshot` / `flowchart` 支持 auto/off 及中文同义词；
  - 修改写入 `setting_changes`，设置 `source=user`、`status=user_confirmed`，并重算汇总卡；
  - 修复：有待确认项时汇总末尾不再错误显示“无需确认”。
- `finalize_draft` 现在把修改后的 `fill_scope` 写入档案（all 或 selected part_ids），并保存 `change_log.json`。
- CLI 新增 `settings`、`set-setting`。
- 新增 5 项设置修改测试；单元测试共 29 项通过。

## 0.6.0（2026-12-25）

- 新增 `core/usage.py`：
  - `resolve_usage`：按模板指纹/课程/报告类型匹配唯一档案；生成 `usage_line`（本次使用《模板》…，默认填充、本次填充、截图/流程图）；按 `--only` 解析本次临时范围；
  - `set_default_scope`：只有用户说“以后默认”才更新档案 `fill_scope.json`；支持“全部”与“只填第 X 部分/名称”；
  - `no_profile` / `ambiguous` / `matched` 三种返回状态。
- `ProfileStore` 新增 `update_artifact()`。
- CLI 新增 `use`、`set-default`。
- 新增 5 项后续使用测试：回显匹配、本次临时范围不改默认、默认范围持久化、无档案/课程不匹配、CLI 端到端。
- 单元测试共 24 项通过。

## 0.5.0（2026-12-25）

- 新增低置信度待确认事项状态：
  - `pending_confirmations` / `build_summary_lines`；
  - `add_confirmation`：为草稿加入 `q1/q2...` 待确认项，记录 question、recommendation、target、impact、source、confidence、status、answer；
  - `answer_confirmation`：记录用户回答或接受推荐答案；
  - `accept_all_recommendations`；
  - `accept_draft` 现在会拒绝仍有 pending 的草稿；仅在调用方明确传 `use_recommendations=True` 时接受全部推荐；
  - `finalize_draft` 对有 pending 的草稿也拒绝。
- `create_draft` 未指定 `--ids` 时自动选择所有非空区域，并生成一条“候选可填部分/编号”的 q1 待确认事项。
- CLI 新增 `ask`、`answer`，`accept` 新增 `--use-recommendations`。
- 新增 3 项确认规则测试；单元测试共 19 项通过。

## 0.4.0（2026-12-25）

- 新增 `core/validators.py`：`verify_render()` 渲染后验证器。
  - 除 `word/document.xml` 外所有 zip 部件逐字节不变；
  - 未选中的区域文字不变；
  - 选中区域非空、无 `{{...}}` 占位符；
  - 同一段落内不能有两个编号条目（检测 `1. ... 2. ...` 被合并）。
- `core/cli.py` 新增 `verify`；通过退出码 0，失败退出码 2，可用 `--report` 保存 JSON 报告。
- 新增 4 项验证器测试（有效渲染通过、编号合段检出、未选区域改动检出、占位符检出）。
- 单元测试共 16 项通过。

## 0.3.0（2026-12-25）

- 新增 `core/onboarding.py`：首次学习草稿生命周期：
  - `lookup_profiles`：用模板结构指纹、课程、报告类型查已有档案；
  - `create_draft`：inspect → parts 草稿 → 默认设置 + 汇总卡，状态为 `draft`；
  - `save_draft` / `load_draft` / `accept_draft`；
  - `finalize_draft`：只接受已 `accepted` 的草稿，写入正式档案和索引，复制 template.docx、合同、fill_scope、typography、assets_options、formal_preferences、settings、manifest、style_card 和 feedback 文件。
- `ProfileStore` 新增 `default_profiles_root()`（`LAB_REPORT_PROFILES_ROOT` 或用户数据目录）与 `load_profile()`。
- `core/cli.py` 新增 `lookup`、`draft`、`accept`、`finalize`。
- 新增 3 项首次学习测试：草稿未接受不得入库、接受后档案文件齐全与指纹查找、模板改名/字节变化仍按文本表格指纹匹配。
- 单元测试共 12 项通过（含 CLI draft/accept/finalize/lookup 端到端回归）。

## 0.2.0（2026-12-25）

- 新增 `core/renderer.py`：通用 DOCX 填充器原型。支持 `replace`、`after_first`（保留表格单元首段标题）、`append` 三种写入方式；只改选中区域，其他 OOXML 部件逐字节保留。
- 新增 `core/contract_tools.py`：从 inspect 候选区域生成待用户确认的 `parts` 草稿（内部 id、显示编号、locator）。
- `core/cli.py` 新增 `parts` 和 `render` 子命令。
- 增加渲染器测试：选中表格单元格被替换、未选区域不变、除 `word/document.xml` 的其他 zip 部件字节一致、`after_first` 保留标题段。
- CLI 读取带 BOM 的 JSON 使用 `utf-8-sig`；`render --out` 明确输出 docx，不会被统计信息覆盖。
- 单元测试增至 8 项。

## 0.1.0（2026-12-25）

- 新建通用实验报告 Skill 仓库骨架；迁入[设计共识](docs/通用实验报告Skill设计方案.md)。
- 新增通用核心原型：
  - `core/template_parser.py`：模板候选区域、结构指纹、字体行距线索；
  - `core/settings_resolver.py`：默认设置与汇总说明；
  - `core/fill_planner.py`：按已确认编号/名称解析本次填充范围；
  - `core/profile_store.py`：本地档案、索引、原子写 JSON；
  - `core/cli.py`：`inspect` / `defaults` / `plan` 原型命令；
  - `tests/test_core.py`：5 个核心单元测试。
- 迁入原 v1.3.41 `pdsu-data-structures` 领域包，原自动填充、流程图、截图与防雷同能力保留。
- 通用 Word 渲染、首次学习向导完整状态机、领域适配仍未实现。
