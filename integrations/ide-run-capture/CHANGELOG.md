# 更新记录

## 0.6.0（2026-12-26）

针对实验5 v0.39 的「运行截图未重叠」报告与“其他 Agent 智力不稳定、方法必须普适”的要求，把重叠从**依赖 Agent 自觉**改为**系统自动保证**：

- 新增 `overlap_capture.py`：用 Win32 z-order（`GetTopWindow/GW_HWNDNEXT`）+ DWM `EXTENDED_FRAME_BOUNDS` 读取真实窗口矩形；自动 `AttachThreadInput` IDE→app 聚焦、必要时平移 app 进 IDE、用 topmost 带把 app 放到 IDE 正上方并把其他置顶窗/被切到前面的 Notepad 压到 IDE 下方；抓完恢复位置/置顶。截图前硬校验 `app_above_ide`、`overlap_ratio>=min_ratio`、`obstructions==[]`；失败抛 `OverlapError` 并写 `overlap_error_<shot>.json`，**绝不回退横向拼接**。
- `run_and_capture` 对 GUI（`layout=ide_plus_gui`）默认要求重叠（`--allow-no-overlap` 仅供调试），自动产出 `raw_overlap_<shot>.png` + `fig_<shot>.png`（字节相同，SHA 相等）及 `composites[]`：`layout=ide_plus_gui, composite=false, single_frame=true, overlap_confirmed=true, auto_verified=true, overlap{...}, source_frame, crop, inputs`；`merge_capture_state` 合并 composites/overlap。
- `gui-workflow` 不再自动调用 `compose_evidence` 拼接；每步使用自动重叠图；`--finalize` 由 `composites[].overlap.auto_verified` 自动写 `visual_review.overlap_confirmed`，不依赖 Agent 口头声明；`required_human_fields`/next_actions 更新。
- `compose_evidence.py` 默认拒绝 IDE+app 横向拼接（仅 `--allow-side-by-side` 旧版/调试）；`verify.py` 拒绝 `composite=true`/旧横向图，要求每个有 app 的状态都有单帧重叠图、`single_frame/overlap_confirmed/auto_verified/app_above_ide/obstructions/ratio/source_frame SHA`；新增 `checks.overlap_single_frame_confirmed`。
- `bundle_evidence.py` 透传 `single_frame/overlap_confirmed/overlap`；lab `evidence_gate` 同样要求单帧重叠 + `visual_review.overlap_confirmed`；旧拼接直接失败。
- 通用性：纯窗口几何/z-order，不绑定 IDE；真实三窗口 Tk 回归（IDE/app/置顶 Notepad 遮挡）通过，证明遮挡自动归一化/单帧裁剪/校验；28 项采集器测试通过。参考 [pywinauto PR #1468](https://github.com/pywinauto/pywinauto/pull/1468)、[trycua/cua #1697](https://github.com/trycua/cua/pull/1697/commits/27a28b8d67ab5fde7697e397045e69df01861b70)、[AutoHotkeyDocs #685](https://github.com/AutoHotkey/AutoHotkeyDocs/pull/685) 的 DWM 边界/z-order/UIAccess 边界经验。

## 0.5.0（2026-12-26）

按 GitHub 调研（Playwright 稳定截图、Airtest 模板等待、FlaUI/pywinauto UIA、pixelmatch、windows-capture）落地 P0 截图效率/准确率改进：

- **连续帧稳定等待**：新增 `image_diff.wait_for_stable`；`run_and_capture --wait-stable` 等连续两帧 diff 低于阈值（默认 timeout 4s / interval 0.15s / threshold 0.12 / max_diff_pixels 120 / max_diff_ratio 0.0015），用稳定帧作 `raw_app`，替代固定 `settle=0.8`；`gui-workflow` 默认开启，`--no-wait-stable` 回退；超时用最后一帧并 warning，`stability` 写入 run.json。
- **ROI/ignore 容差 diff**：新增 `image_diff.py`（逐像素最大通道差阈值、changed_pixels/ratio、bbox、`ignore` 区域、`diff_out` 红灰差异图、尺寸不一致按 changed）。`run_and_capture` 保留 raw SHA/`sha_unchanged_from_prev_shot`，新增 `change_detection`；`gui-workflow` 默认 `max_diff_pixels=80`/`max_diff_ratio=0.0005`/`threshold=0.1`，每步可覆盖，输出 `diff_<shot>.png`，不再用整窗 SHA 判定点击是否生效。
- **点击目标定位链**：新增 `target_locator.py`、`template_match.py`（NumPy/Pillow NCC，无 OpenCV）：`uia`（可选 `uiautomation`）→ `ocr`（可选 RapidOCR）→ `template` → `button_map`；支持 `{"try":[...]}` 回退、`{"by":...}` 目标；旧 string/[x,y]/button/relative/absolute 兼容；命中信息/置信度/attempts 写入 `targets`。
- 新增 `requirements-locator.txt`（可选依赖）、`references/screenshot_pipeline.md`、`examples/calculator_interactions_locator.example.json`、`benchmarks/benchmark_screenshot_pipeline.py` 与 synthetic 结果。
- Synthetic 900×700：image_diff 全图 9.04 ms、ROI 5.04 ms、template 101.67 ms；wait_for_stable 3 帧模拟 47 ms（含 2×10ms interval）对比旧固定 800 ms；51 像素 caret 变化被容差忽略。**非真实 GUI benchmark**，真实窗口耗时待目标机测。
- 离线测试 24 项通过（新增 ROI/ignore/尺寸不一致/wait 稳定与超时、template match、OCR/UIA fake 定位链、旧 button_map 兼容）。

## 0.4.1（2026-12-26）

- **Electron IDE 启动环境修复（VS Code 本机冒烟发现）**：DSH/agent shell 可能带有 `ELECTRON_RUN_AS_NODE=1`；VS Code/Cursor 等继承后会以 Node 启动（`bad option: --reuse-window` / `Cannot find module`）。`ide_profile.launch_env()` 在启动 GUI IDE 前清除 `ELECTRON_RUN_AS_NODE / ELECTRON_NO_ASAR / VSCODE_DEV`，`open_file` 的 launch/CLI 打开路径均使用；`probe_env` 会检测并 warning + `unset_electron_node_mode`。
- `probe_env --profile` 不再对非 PyCharm 项目输出 `.idea` 警告；`probe_env` 的 `next_actions` 拆出构建，兼容 ELECTRON 模式提示。
- 离线测试 18 项通过（新增 `launch_env` 清除 Electron Node 模式测试）；VS Code 本机冒烟：真实 `Code.exe` 路径/版本 1.127.0、Python 扩展、profile probe/dry-run 通过；当前 DSH 会话内启动 Electron 仍受 `mojo ... Check failed: 拒绝访问` 环境限制，`vscode_python_gui.example.json` 保持 `verified:false`，待桌面手动启动 VS Code 后继续。

## 0.4.0（2026-12-26）

- **通用 IDE profile 化**：新增 `ide_profile.py`；`gui-workflow` / `open_file` / `run_and_capture` / `probe_env` 的 IDE 启动参数、窗口匹配、Run 快捷键、窗口标题全部来自 profile：
  - `ide_exe`、`open_method`（`launch_args` / `goto_file`）、`open_args`（`{project}` `{project_name}` `{file}` `{file_name}` 占位符）、`ide_title`、`run_hotkey`、`app_titles`、`wait_new_window`、`button_map`、`verified`；
  - `gui-workflow` 不再有 PyCharm 默认 recipe，必须显式 `--profile`/`--recipe`；`open_file --profile`、`probe_env --profile` 同样通用；
  - 非 PyCharm profile 缺少 `open_args` 会报错，不会静默套用 PyCharm 的 `<project> <file>` 参数；`verified:false` 给 warning。
- 新增 `references/ide_profile.md`：字段表、三种打开方式、加新 IDE 的 7 步流程、当前配方验证矩阵；
- 新增 `recipes/vscode_python_gui.example.json`（`verified:false`）与 `recipes/ide_profile.template.json`；PyCharm recipes 补 `ide_kind/ide_label/open_args/verified`。
- 默认合成标签从“PyCharm”改为通用“IDE：代码 + 运行面板（实拍）”；`verify` / `close_window` / `next_actions` / `open_file` 文案改为 IDE 通用（PyCharm 仅作已验证示例）。
- 离线测试 17 项通过（新增 PyCharm/VS Code profile 构建与校验）。

## 0.3.0（2026-12-26）

基于实验5 v0.36 实机执行记录（30 min，其中 15 min 是失败重试/诊断）做效率优化：

- 新增 `gui-workflow.py` 单命令编排：权限预检 → 确认 IDE 窗口 → `pycharm64.exe <project> <file>` 直接开文件 → 初始双抓图 → 按 `button_map` 鼠标点击 + 每步截图 SHA 对比 → `close_window` → final_exit 抓图 → 自动合并/合成 → 停在人工复核点；`--finalize --exit-code 0 --code-visible --gui-visible --cleanup-ok` 写回诚实字段并 verify。
- 新增 `focus_window.py`：`IsIconic → SW_RESTORE → AttachThreadInput(current, foreground/target) → BringWindowToTop → SetForegroundWindow`；`win_ui.focus_window` 同步改用该方案，解决最小化窗口 CUA 不可见/焦点循环。
- 新增 `next_actions.py`：所有主要失败（exit code 5 / 权限、Go to File 弹窗、焦点、无 GUI 窗口、DPI 黑边、SHA 未变、缺证据、人工字段未填）输出结构化 `next_actions`；`run_and_capture` / `open_file` / `verify` / `gui-workflow` 接入。
- `probe_env.py` 增加 `permission_probe`（当前工具链运行 `python -V`），提前暴露会引发 exit code 5 的受限令牌链，并给 CUA `open_app` 重启建议。
- `open_file.py` 新增 `--method cli`（默认 auto 优先）：直接 `pycharm64.exe <project> <file>`，绕开 2023.2.1 Go to File 浮层检测失效。
- `run_and_capture.py`：`--capture-only` 自动把 captures/states 合并回 `run.json`（不再手拼 4 个 capture JSON），输出 `sha_unchanged_from_prev_shot` 与警告；初始 `run.json` 自动填 states/required_human_fields/next_actions。
- `gui-workflow.py` 支持 `--button-map`（相对 app rect 的物理像素偏移）与 `--interactions` 步骤；交互后 SHA 未变立即返回 `interaction_no_effect` 和校准建议，不再连发整串才发现键盘/坐标失效。
- 离线测试 16 项通过（新增 next_actions、gui-workflow dry-run/finalize、click 解析、状态自动合并）。

## 0.2.0（2026-12-26）

- 修复 200% DPI 下 DPI 不感知 Tk 窗口的 `PrintWindow` 黑边/内容只占左上角问题：
  - `win_ui.capture_window` 新增非黑内容边界框 `content_bbox` / `content_coverage` 检测；coverage < 0.88 或全黑时自动回退**屏幕抓取窗口物理矩形**；记录 `method`、`dpi`、`fallback_reason`、`capture_warning`。
  - `verify.py` 拒收 `content_coverage < 0.88`、`capture_warning`、明显伪造/复用/未确认的 raw；GUI 需 `layout=ide_plus_gui`；新增 `--require-review` 与 `visual_review(reviewed/code_visible/gui_visible)`。
  - `run_and_capture.py` 输出 `run_id`、`layout`、capture metadata、`visual_review` 占位；`--capture-only` 复用 run_id 且不覆盖首次 run.json。
- 新增 `bundle_evidence.py`：把多个 `run.json`/`capture_*.json` 汇总成报告 skill 的 `evidence/index.json`（slot、part_id、raw/composite SHA、exit code、interactions、visual_review、cleanup、source_files）；未完成 visual_review 默认拒绝。
- 新增 2023.2.1 配方示例 `recipes/pycharm_community_2023_2.example.json`（**未在本机实机验证**，`verified:false`；须先 probe/smoke）。
- 离线测试由 10 增至 12 项：新增部分黑边 bbox 检测与 evidence bundle/review 门禁。

## 0.1.0（2026-12-26）

- 首次从实验5的 PyCharm 实机流程拆出独立 skill `ide-run-capture`：
  - 独立于 lab-report skill，不写死课程/章节/模板；
  - SKILL 硬规则：CUA capabilities 优先、每步重新观察、专用项目、弹窗确认后才粘贴、GUI 不塞 Run 面板、Tk 优先 Tab+Space、Window.Close、真实截图/退出码/按钮回归、失败即停、清理与备份；
  - 脚本：`probe_env.py`、`open_file.py`、`run_and_capture.py`、`close_window.py`、`compose_evidence.py`、`verify.py`，以及纯 ctypes `win_ui.py` / `win_capture.py`；
  - recipes：`pycharm_console.json`、`pycharm_tk_gui.json`；
  - references：`pycharm_windows.md`（PyCharm 2026.2.1 / Tk 8.6 实机经验与已知坑）；
  - examples：控制台、Tk 计算器、manifest 示例；
  - tests：10 项离线测试（合成/SHA/manifest 门禁/probe/dry-run）。
- 验证边界：真实 PyCharm/Tk 流程来自已完成的 CUA 实机操作；本轮整理为独立包未再启动 PyCharm 执行脚本端到端；`open_file.py` / `run_and_capture.py` 首次在目标机使用前应做一次小规模冒烟确认（README 已注明）。
