# 截图记忆与首次完整报告工作流（v0.45.0）

本文件是 `SKILL.md` 的展开说明：新模板首次学习不再只问字体和样品，而是把
**截图需求 → 截图记忆/首次适配 → 首次完整报告 → 用户确认** 串成一条有门禁的流程。
Agent 的常规截图由已验证/候选适配器程序化完成，**不需要 Agent 用 CUA 或虚拟桌面逐步定位窗口**。

## 1. 核心原则

- 新模板首次学习使用 `first-learning` 流程；旧的 `sample → approve-sample` 仅保留兼容，
  **不能替代首次完整报告确认**。
- 首次完整报告必须包含用户选中部分的真实内容与真实截图，并通过 `verify` / `completion-check`；
  只给用户一个 `sample_preview.docx` 不算交付。
- 只有用户明确确认后，新模板首次学习才算完成；本次新适配器才从 `candidate` 升为 `verified`。
- 截图记忆按 **软件 + 截图场景** 匹配；展示来源（内置/共享/本地）、版本、状态、验证日期、样张。
- `stale` / `ported` 记忆不能直接沿用：必须复验（`screenshot-memory-revalidate`）或重新适配；
  失败不静默回退到横向拼接或通用猜测。
- `v0.40` 的单帧重叠硬门禁保持：`ide_plus_gui` 必须是自动校验的 `single_frame=true,
  composite=false, overlap_confirmed=true` 图；横向拼接、手工声称重叠、旧 v0.39 证据都拒绝。

## 2. 新模板首次学习（Agent 执行顺序）

以下命令在 skill 根目录运行；`draft.json`、`content.json` 放在工作区。

### 2.1 生成首次学习草稿

```bash
python core/cli.py draft <模板.docx> --course <课程> --report-type 实验报告 \
  --first-learning --out <工作区>/draft.json
```

- 省略 `--ids`：模板非空区域列为候选，并自动出现 `fill_scope` 确认题（问用户“填哪些、哪些不填”）。
- 传 `--ids`：表示用户已明确选择候选范围；不再重复问 `fill_scope`。
- 输出包含 `summary_lines`、`format_description`（字体/字号/行距等可读描述）、
  `pending_confirmations`（id/target/question/recommendation）。
- 先向用户展示格式描述并请其确认；再确认填充范围；再问截图需求。

### 2.2 确认格式、填充范围与截图方式

```bash
# 用 answer 记录用户回答；省略 --value 表示接受推荐
python core/cli.py answer <工作区>/draft.json --id q1
# 用户要修改填充范围时：
python core/cli.py set-setting <工作区>/draft.json --key fill_scope --value "只填第 1、2 部分"
# 或：--value "不填第 3 部分，其余都填"
```

- 字体/字号/行距问题（`target=typography`）必须让用户确认；自定义回答后用
  `set-setting --key typography --value '<JSON>'` 写入规格。
- 未选中的部分保持模板原样；`fill_scope.json` 会保存 `part_ids` 与 `not_filled_part_ids`。
- 若选择 GUI 截图：`set-setting --key screenshot --value auto`、
  `set-setting --key screenshot_mode --value ide_plus_gui`；如模板自动生成截图方式题，用 `answer` 记录用户选择。
- 如模板有图形型部分（实验结果 = 题号+截图），用 `part-set` 标出：

```bash
python core/cli.py part-set <工作区>/draft.json --id <results_part_id> \
  --content-kind figure_slots --figure-labels "1." --figure-layout ide_plus_gui \
  --reference-note "参考样板：题号 + 单帧重叠截图"
```

**保留模板章节标题**：若某选中部分的单元格是“小标题 + 空白/正文”（例如 `五、实验结果（...）`、
`六、实验总结`），不要用默认 `write_mode=replace`（它会把整格/标题替换掉）。先设置：

```bash
python core/cli.py part-set <工作区>/draft.json --id <part_id> --write-mode after_first
```

- 单小标题 + 正文：`after_first`；多个小标题锚点：`sections`；`replace` 只用于整格内容都要被替换的纯正文格。
- `first-report-run` 会预检：若选中部分的首段标题会因 `replace` 丢失，直接返回
  `heading_would_be_replaced` 并给 `part-set ... --write-mode after_first` 的下一步，不浪费 40 秒跑适配器、
  也不会把无标题的报告交给用户。

### 2.3 登记截图需求并匹配记忆

写一个需求 JSON（`requirements.json`）：

```json
{"requirements": [{
  "part_id": "part_001",
  "slot": "1.",
  "software_id": "pycharm",
  "software_label": "PyCharm",
  "scene": "tk_single_frame_overlap",
  "layout": "ide_plus_gui",
  "description": "计算器 3+5=8 运行结果",
  "reference_samples": [],
  "params": {
    "project_dir": "<本次实验项目绝对路径>",
    "input_text": "3+5",
    "software_version": "2026.2.1",
    "os": "Windows 11",
    "dpi": 144
  }
}]}
```

```bash
python core/cli.py screenshot-requirements --draft <工作区>/draft.json \
  --spec <工作区>/requirements.json
```

- 只允许为已选填充部分登记需求；有未确认的 `fill_scope` 时先确认。
- 输出 `requirements[].candidates`（记忆卡）与 `pending_questions`（target=`screenshot_memory`）。
- 对每个候选卡：软件、场景、适配器 id、来源、版本、状态、验证日期、参考样张、已知限制；
  若 `needs_revalidation`，会明确显示“需复验/重新适配”，且不能直接沿用。
- 也可单独查看：
  `python core/cli.py screenshot-memory-candidates --software pycharm --scene tk_single_frame_overlap`。

### 2.4 记录用户的记忆选择

把候选卡展示给用户，让用户选：**沿用 / 基于它修改 / 重新适配**。

```bash
# 沿用（需 adapter_id；多候选时由用户选定）
python core/cli.py screenshot-memory-decide --draft <工作区>/draft.json \
  --requirement-id sr_001 --decision reuse --adapter-id pycharm.tk_single_frame_overlap

# 基于它修改（派生新 candidate，不改旧条目）
python core/cli.py screenshot-memory-decide --draft <工作区>/draft.json \
  --requirement-id sr_001 --decision adapt --adapter-id pycharm.tk_single_frame_overlap

# 重新适配（没有匹配记忆时流程会自动置为 new）
python core/cli.py screenshot-memory-decide --draft <工作区>/draft.json \
  --requirement-id sr_001 --decision new
```

- 没有匹配记忆：不出现“是否沿用”的空问题，需求自动为 `new`（进入首次适配）。
- `adapt`/`new`：由适配器作者/Agent 产出新的 candidate 后登记并绑定：

```bash
# 新写一个候选条目（candidate），或基于已有适配器派生
python core/cli.py screenshot-memory-register --file <工作区>/candidate-entry.json
python core/cli.py screenshot-memory-register --base <adapter_id> --new-adapter-id <新id> --version <版本>
# 绑定到需求（要求 candidate 且 software/scene/layout 匹配）
python core/cli.py screenshot-memory-bind --draft <工作区>/draft.json \
  --requirement-id sr_001 --adapter-id <candidate_id> --version <版本>
```

- 使用内置 `pycharm.tk_single_frame_overlap`（当前 candidate）时可直接 reuse；用户确认首次完整报告后，
  会自动在用户本地记忆生成该版本的 `verified` 覆盖条目，不修改随包内置候选。
- 也可对失效/待复验记忆执行真实复验：

```bash
python core/cli.py screenshot-memory-revalidate --draft <工作区>/draft.json \
  --requirement-id sr_001 --adapter-id <id> --context <工作区>/context.json
```

  成功恢复 verified 并刷新候选卡；失败保持 stale，按返回的 next_actions 修复；不得静默回退。

### 2.5 生成首次完整报告（硬门禁）

先准备 `content.json`：**只放用户选中的填充部分**，且这些部分必须完整（真实正文、真实图位；
不是占位、不是文字描述、不是样张）。图形型 part 的 content 为题号列表，例如 `{"part_001": ["1."]}`。

```bash
python core/cli.py first-report-run --draft <工作区>/draft.json \
  --content <工作区>/content.json --out <工作区>/实验报告-完整.docx \
  [--evidence-dir <工作区>/evidence] [--context <工作区>/context.json] \
  [--flowchart part_id=<工作区>/flow.json]
```

该命令（`core/first_report.py`）：

1. 校验待确认事项已清空、截图需求已决定且适配器已绑定；校验选中部分不会用 `replace` 覆盖章节标题
   （`heading_would_be_replaced`）；
2. 用 ticket 01 适配器契约运行真实适配器（GUI 证据要求单帧重叠通过现有 `verify.py`）；
3. 用现有 `bundle_evidence.py` 汇总证据，`generate_report` 渲染选中部分，`embed_figures` 嵌入主图；启用流程图时传 `--flowchart part_id=spec.json`（可重复），在终检前嵌入已选表格单元格；
4. 用现有 `verify_render(..., evidence=...)` / completion 门禁复核；产出 `first_report` 记录
   （`pending_confirmation`，含真实报告路径、SHA、adapter_bindings、evidence index、timings）；
   同时把生成阶段的 `needs_assets` manifest 更新为最终 `passed/complete` 清单；
5. 失败直接返回结构化 `error_code` / 门禁错误，不把失败报告交给用户确认。

适配器选择规则（`adapter_versions` 固定绑定）：

- reuse：从记忆解析 `adapter_id + version`；候选/已验证（非 stale/ported）才可运行；
- adapt/new：使用 `screenshot-memory-bind` 绑定的 candidate；未绑定时返回 `adapter_not_bound`；
- 适配器运行失败且原记忆是 verified：本地记忆会标记 `stale`（`last_run_failed`），下次必须先复验；
- 主图选择：优先适配器 `run.json` 的 `workflow.primary_shot`/`primary_figure`（PyCharm 用 `result` 主图）；
  否则取最后一张匹配 slot 的图；证据的 raw_ide 优先用 `final_exit` 状态，raw_app 用主图状态。

### 2.6 用户查看并明确确认/拒绝

- 向用户展示实际完整 `.docx` 路径与关键页（真实截图、选中部分完整内容）；**不是 `sample_preview`**。
- 用户明确确认后：

```bash
python core/cli.py first-report-confirm --draft <工作区>/draft.json \
  --report <工作区>/实验报告-完整.docx --confirmed-by "<用户>" --note "已看完整报告"
```

  该操作记录 `confirmed_at`、`confirmed_by`、报告 SHA；把本次新/改 candidate 升级为 verified
  （`promotions`）；并给出 `shared_publish_prompt`（是否写入共享库，默认不发布）。

- 用户不满意时记录拒绝（不确认）：

```bash
python core/cli.py first-report-reject --draft <工作区>/draft.json --feedback "<具体意见>"
```

  修正 content / 交互 / 适配器后，重新 `first-report-run` 并再次请用户看完整报告。
- 查看状态：`python core/cli.py first-report-status --draft <工作区>/draft.json`。

### 2.7 完成首次学习 / 后续复用

```bash
python core/cli.py accept <工作区>/draft.json   # 首次完整报告已确认，无需 sample
python core/cli.py finalize <工作区>/draft.json
```

- 首次完整报告确认前，`accept` / `finalize` 会明确拒绝；`sample-preview` 不能满足首次完整报告门。
- 档案 `screenshot_bindings.json` 保存每条需求绑定的 `adapter_id`/`adapter_version`/decision；
  `first_run_confirmation.json` 保存用户确认记录。后续同模板直接复用档案与绑定，不再重复问。
- 新模板命中同一软件+场景时，仍展示记忆卡并请用户选择。

## 3. 共享记忆与导出/导入

首次完整报告确认后，如产生新的 verified 适配器，`first-report-confirm` 输出
`shared_publish_prompt`（不会自动发布）：

```bash
# 先预览（只读；不加 --user-confirmed 不写共享库）
python core/cli.py screenshot-memory-publish --adapter-id <id> --version <版本> \
  --shared-root screenshot_memory/shared
# 用户看预览并明确同意后：
python core/cli.py screenshot-memory-publish --adapter-id <id> --version <版本> \
  --shared-root screenshot_memory/shared --user-confirmed

# 导出/导入（导入的 verified 默认降为 candidate；--accept-verified 才显式信任）
python core/cli.py screenshot-memory-export --adapter-id <id> --out <导出目录>
python core/cli.py screenshot-memory-import --bundle <导出目录>
```

- 发布前脱敏：拒绝 Windows/UNC/用户目录绝对路径、账号/邮箱等；共享条目重写为可移植相对路径并带校验和。
- 只发布 `verified`；发布不修改本地条目；共享/本地同软件+场景冲突并存，由用户选择，不静默覆盖。
- 共享库中的脚本带已验证身份信息；导入默认不信任其中的 verified，需用户显式信任。
- 共享根默认 `screenshot_memory/shared/`；内置 Code::Blocks ported 与 PyCharm candidate 随包在
  `screenshot_memory/builtin/`。

## 4. 内置/已交付适配器与当前验收状态

| 适配器 | 软件/场景 | 当前状态 | 说明 |
|---|---|---|---|
| `codeblocks17.console_compact` / `codeblocks17.console_overlap` | Code::Blocks 17 控制台 | **ported** | 旧自动截图迁入新契约；本机无 CB17，未在新契约复验；不能当 verified |
| `pycharm.tk_single_frame_overlap` | PyCharm + Tk 单帧重叠 | **candidate（真实 smoke 已通过）** | 2026.2.1/Windows 11/DPI 144 实机 smoke：单帧重叠 5 张、真实退出码 0、verify 通过；历史 v0.41 独立验收用模拟用户决定升级了隔离本地条目，随包仍为 candidate |
| `vscode.tk_single_frame_overlap` | VS Code + Tk 单帧重叠 | **candidate（真实 smoke 未跑通）** | 适配器/测试已交付（42 tests）；DSH 工具 shell 为 Low 完整性，VS Code 启动前退出 / Electron Mojo `OpenProcess 拒绝访问`；无 smoke 证据、`verified=false`；需 Medium+ 正常桌面按 `adapters/vscode_tk/SMOKE.md` 复验 |
| 声明式 recipe runner（非随包记忆条目） | 单窗；v0.45 新增双窗 | 历史 Tk 单窗；新 workflow 有模拟 Win32 契约测试 | 旧配方仍限单窗；新增 `recipe.workflow` 支持 overlay、side_by_side、ide_plus_gui，实机状态见 §8 |
| 非 IDE 软件（Excel/浏览器） | — | **无随包场景适配器或验收** | 可尝试底层 Windows 单窗抓取，不等于有报告运行证据 |

## 5. 边界与注意

- **常规运行不使用 Agent CUA**；适配器内部用程序化 Win32 / ide-run-capture；CUA 仅首次探索/作者兜底。
- 不设固定分钟 SLA；记录 timings，目标是不做无谓 CUA 定位、不反复重拍。PyCharm 首次冷启动可能 2–3 分钟，
  受隔离 profile/索引影响；后续复用应更快，需实际测量。
- `ported` 不得冒充 verified；`stale` 不得直接沿用；`candidate` 需首次完整报告用户确认。
- 历史 `sample` 路径仍可用作中间预览/旧流程兼容，但新模板首次学习的验收门是首次完整报告确认。
- 测试：`python -m unittest discover -s tests -q`（需 UTF-8 环境）；真实 PyCharm smoke 证据在
  `adapters/pycharm_tk/acceptance/smoke_2026-12-27/`。

## 6. 弹窗阻塞与卡死防护（ticket 13；0.42.0 起通用默认动作自动应答）

截图过程中 IDE/应用出现弹窗（Trust Project、登录、许可证、权限、SDK 选择、更新提示、
Start Failed、Tip of the Day、Tk messagebox 等）时，不能让 Agent 无限等待或用 CUA 在弹窗上反复点击。

- Windows 上从 `run_adapter` 的 `script` runner 启动的适配器默认有**通用**弹窗看门狗，不针对某个应用写死。进程内声明式 runner、直接执行旧截图脚本或显式关闭 `popup_guard` 时不走这层。启用时：适配器启动的目标进程及其子进程
  由进程树自动覆盖；复用已在运行的应用或外部进程时，适配器可用 `popup_guard.target_processes` /
  `target_pids` 声明。默认 `global_fallback=true` 还会识别运行期间**新出现的 native modal/提示弹窗**
  （例如 `#32770` 对话框、owned modal frame、带 Trust/登录/许可/更新等标题的窗口），只覆盖实际匹配规则且能访问的窗口；这不是 Excel、浏览器等软件的截图支持声明。启动前已存在窗口、普通主窗口、Go to File 等瞬时窗口、OS shell 窗口不误报。
- 持久阻塞弹窗超过 grace（**有标题**默认约 4.5s；**无标题**启动/进度类默认 20s，可用
  `popup_guard.untitled_grace_s` 配置；避免误杀 PyCharm 冷启动的空白 `SunAwtDialog`）→
  **0.42.0 起先做一次通用「默认动作」**：把弹窗置前并按 Enter（= 弹窗自己的默认按钮，如「Open Project」的
  「This Window」、提示框的「确定」），等价于用户按回车；不看应用名、不按窗口类分支。弹窗消失就继续跑，
  `popup_handled` 里记 `auto_answered: true` 并在 warnings 里显示「已按默认按钮自动应答弹窗」；
  如果前台聚焦失败，下一轮仅再试一次（不向别的窗口发键）；两次均失败返回 `foreground_unavailable`。
  已发出 Enter 后若再等一个 grace 仍在 → 立即终止适配器进程树，返回 `error_code="popup_blocking"`，
  `error`/`details.popups` 含标题、进程、窗口类与原因；`next_actions` 指引用户处理并重跑；**不会等到 300s timeout**。
- 无害提示（Tip of the Day / Release Notes / What's New 等）仍自动 `WM_CLOSE` 并作为 warning 记录；
  **凭据/付款/许可类**（标题或控件文字含 password、sign in、登录、license、激活、支付、验证码…）
  需要只有用户才有的信息，**不代答**，仍按 `popup_blocking` 交给用户。
- 多数阻塞弹窗（Open Project、确认框、提示框、Trust 等）现在会被**通用默认动作自动答掉**，Agent 不需要
  再手工点。只有遇到 `popup_blocking`（凭据/付款/许可类，或按过默认按钮仍不消失）时：停止当前重试，
  把弹窗标题/提示给用户看，请用户关闭或处理；弹窗关闭后重跑 `first-report-run` 或
  `screenshot-memory-revalidate`。不要用 CUA 在弹窗界面反复点击/等待。
- 即使不在适配器 runner 内，也可调用桌面诊断 CLI：
  `python core/cli.py popup-scan` → 返回扫描匹配到的阻塞弹窗标题/进程/类/hwnd/kind/next_actions；
  `auto_answerable` 只描述看门狗策略，不会按键。对无害提示可用 `popup-dismiss --hwnd <hwnd>`；其余弹窗此命令不会关闭，
  必须请用户处理。它不是某个 IDE 的专用逻辑。
- 已知预防：PyCharm 的 Start Failed 由隔离 profile 回退处理；VS Code 启动可加
  `--disable-workspace-trust --skip-welcome --skip-release-notes`（以及隔离 `--user-data-dir`）；
  适配器内部程序化方式优先，不把弹窗处理变成 Agent 的手工步骤。
- 适配器通过 descriptor 的 `popup_guard` 配置（`target_processes`/`target_pids`、`allowed_processes`、
  `ignore_title_substrings`、`grace_s`、`global_fallback`、`auto_answer`）接入；默认开启、默认 global fallback、
  默认 `auto_answer: true`；由 Windows script runner 启用时才执行上述策略；调试时可 `"popup_guard": false`。


## 7. 截图性能诊断与复测

- 历史真实 smoke：`adapters/pycharm_tk/acceptance/smoke_2026-12-27/`。以 `result.json.timings.total_ms`（适配器口径）作分母，`timings.stages` 与日志互证；`step_ms` 已包含于 `interactions_ms`，不能重复计入。整次 runner 另含准备和外层验证。
- 原始记录的前三阶段为 `launch_ms=149696`、`interactions_ms=25782`、`run_ms=8966`，适配器总计 `188254 ms`；记录了标准启动失败后隔离冷启动，**未单独记录索引与重试各自耗时**。交互的稳定等待保留，捕获仍需要实际像素与单帧重叠。
- 共享 `win_ui.capture_window` 的包围盒加速可用于 PyCharm/Tk、VS Code/Tk 及其他实际调用该函数的路径。不覆盖 Code::Blocks 传统抓图、声明式 `core/screenshots.py` 抓图、重叠主图的整屏采集。
- `profile_settings.launch_profile=isolated` 仅由 PyCharm/Tk 适配器读取。只有已知默认配置目录不可用且具备可用隔离配置时才设置。这避免失败尝试，不跳过冷启动或索引。保持隔离目录不变可复用该上下文的缓存，不要在冷/热测试间混用统计。
- 用相同桌面、SDK、DPI、项目、输入、超时、冷/热缓存策略和启动模式分别跑旧/新版本；每次输出到独立目录，核对 exit code 真实观察、交互通过、单帧重叠、`verification.json.ok=true` 后才比较端到端耗时。显式隔离与标准启动后回退的比较应另列。像素扫描微基准不等于端到端测量。


## 8. v0.45 无代码工作流：验收与边界

- **软件侧验收**：不给目标软件写专用适配器代码，只用 JSON 配置驱动启动、取得前台、真实输入、观察画面变化、截取真实像素并核验退出；现有 verify 与报告门禁均通过，才能认定该软件与场景有效。针对锁屏、安全桌面、保护内容、不可前置、不同完整性、远程会话限制、启动器转交其他进程、长驻不退出等，不能承诺“任意 Windows 软件”。新路径仅操作本次启动 exe 所有的目标窗，第二个窗口（底图）需提前打开，不向底图发输入。
- **Agent 侧验收**：未参与开发的 Agent 以 SKILL.md 为唯一流程说明，从零完成模板学习、新场景配置、真实报告生成和用户确认；用标准 CLI，不要求特定 CUA、Agent 或沙箱。运行时仍须有 Windows 交互桌面、必要权限和用户配合；失败/缺环境不能记通过。历史独立验收不等于 v0.45 新路径通过。
- **证据**：单窗只要求真实单窗；overlay/side_by_side 保留 raw 及来源、真实交互和自动像素复核；ide_plus_gui 用共享 overlap_capture 的 DWM 边界、前后遮挡判断与同帧 SHA，不可回退拼接。自动像素/ROI 检查不能证明业务值或 Word 版式正确；用户在首次报告确认时审阅。
- **真实退出**：新 workflow 从所启动进程的 wait 取值；不接受由 recipe 填写退出码、交互通过或重叠字段。仅请求关闭自己的窗口，不强杀作为成功证据。独立后台进程、弹窗阻塞、缺真实退出信号均可能失败。旧配方继续兼容其既有证据方式。
- **当前缺口**：v0.45 的双窗调用与证据契约有模拟测试，未做可用桌面的新软件成功验收。字符映射表 smoke 实际启动并定位了目标窗，但当前执行器无法确认前台，返回 focus_failed，在输入/证据阶段前停止。尚未完成只读 SKILL 的独立 Agent 新流程验收；没有通用弹窗自动处理、超过两窗或跨目标窗动作；内联 recipe 记忆限本地登记/复用，不支持共享打包。
