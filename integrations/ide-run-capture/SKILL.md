---
name: ide-run-capture
description: 在 Windows 的任意 IDE/编辑器中真实 Run 程序并采集可核查的实拍证据（IDE profile 驱动；PyCharm 2026.2.1 已实机验证，VS Code 等提供未验证 profile 示例）：开项目/文件、Run 快捷键、窗口匹配、鼠标/键盘交互、Tkinter 等 GUI 窗口真实操作、单帧重叠截图（程序窗口自动叠在 IDE 上）、退出码与按钮级回归、SHA-256 manifest 校验。用于需要证明“代码确实在 IDE 里跑过、GUI 真的操作过”或 IDE 运行截图/程序运行证据时；不用于伪造/占位/仅静态代码截图。
version: "0.6.0"
license: MIT
---

# ide-run-capture — IDE 真实运行与可核查实拍

**定位**：独立于报告生成/排版 skill 的通用「运行—观察—实拍—校验」能力。输入是 **IDE + 专用项目目录 + 目标文件 + 程序类型（console / GUI）**；输出是原始窗口截图、**单帧重叠主图**（`fig_*.png`）、`run.json` 与 `verify.py` 报告。

已验证环境：Windows 11、PyCharm **2026.2.1**、Python 3.10.20 / Tk 8.6。**PyCharm 只是一个 profile**：任意 IDE 都通过 IDE profile 接入（`ide_exe` / `open_args` / `ide_title` / `run_hotkey` / `app_titles` / `button_map`）；VS Code 等示例配方是 `verified:false`，未实机验证前不得声称已通过。完整字段见 `references/ide_profile.md`。

> **Electron IDE（VS Code/Cursor 等）**：agent/DSH shell 可能带 `ELECTRON_RUN_AS_NODE=1`，直接启动会变 Node（`bad option` / `Cannot find module`）。`open_file`/`gui-workflow` 的 `launch_env` 会清除该变量；`probe_env` 也会检测 warning。当前 DSH 会话中 Electron 子进程仍可能被沙箱拒绝（`mojo ... 拒绝访问`）；此时请从桌面正常启动 VS Code 并打开项目，再跑 `gui-workflow`，不要标 `verified:true`。

> **CUA 优先 / 权限边界**：在带 computer-use/CUA 的运行环境（如 DeepSeek Harness）中，**所有 UI 观察、聚焦、按键与截图都按 computer-use 规则走 CUA**；不要用本 skill 的 Win32 脚本去绕过 `systemInput=false`、`sessionLocked`、权限拒绝或用户拒绝。脚本用于没有 CUA 的本地自动化、或用户明确允许你在本机运行脚本的场景；使用前确认桌面已解锁、脚本与 IDE 同权限，并告知用户。CUA 报 `systemInput` 不可用时，不要改用脚本偷偷发系统输入。

---

## 不可违反的硬规则

1. **先探测能力**：在任何 CUA 调用前执行 `cua.getCapabilities()`；尊重 `sessionLocked`、`systemInput`、键盘作用域与 approvals。`sessionLocked=true` 立即停止。CUA 报告无系统输入权限时，不要绕过它去发系统键盘/鼠标；本 skill 的 Win32 脚本同样是真实系统输入，只能在你有权限、桌面已解锁、与 IDE 同权限级别时使用，并先告知用户。锁屏或权限不一致时停止并报告。
2. **每一步后重新观察**：操作后重新取 `getWindows()` / 截图 / 前台窗口；`dispatched=true`、`Invoke` 返回、脚本退出 0 **都不等于成功**。成功判据只能是：真实窗口截图里的变化、主窗口标题、IDE Run 面板输出/退出码、按钮级回归。
3. **原生文件/项目对话框不可靠**：不用它做关键路径。使用**专用项目目录 + 确定的启动/打开方式**（`open_file.py --project ... --launch`、CLI 参数、已打开的专用项目或 recent-projects），**绝不把待测文件塞进用户已有项目**。必须临时触碰用户文件时，先备份并记录 SHA-256，结束后恢复并复核。
4. **GUI 不能用 single_window 硬塞**：Tkinter/Qt/WinForms 的真实结果在独立应用窗口。用 `run_and_capture.py` / `gui-workflow.py` **自动**把 IDE 放后、app 放前，校验几何重叠与遮挡，抓整屏裁成**单帧重叠图**（`fig_*.png`：`single_frame=true, composite=false, overlap_confirmed=true`）。不得把 GUI 截图塞进 Run 面板、不得用空窗口/旧图/重绘图/代码截图冒充，**不得用横向拼接冒充重叠**。**GUI 报告证据统一 `layout=ide_plus_gui`**，`completion-check --evidence` 会拒收拼接图/不匹配 layout。
5. **Tk 按钮优先 Tab + Space**：UIA `Invoke` / `performAction` / 像素坐标点击可能返回 `dispatched=true` 但界面无变化。真实键盘焦点链 + 每步截图确认。Canvas 等额外窗口用 `Window.Close` / `close_window.py`（WM_CLOSE），让同一进程继续到后续阶段。
6. **只相信四类证据**：真实窗口截图（raw）、实际按键后的显示结果、IDE 退出码、按钮级回归。没有读到“退出代码为 0”之前，`exit_code` 必须留空并继续处理；不能猜。
7. **失败即停止**：程序没运行、解释器缺失、Trust/模态框、窗口未出现、焦点不对、文件未打开、截图空白、退出码非 0 → 收集当前状态并报告。**禁止**用“待运行/稍后插入”文字、占位图、重绘图或旧截图代替；不要修图。
8. **不盲发按键**：只在确认焦点/弹窗正确后粘贴或输入。Go to File 弹窗未确认时绝不能粘贴文件名（会写进编辑器）。只关闭自己启动的窗口/进程，不用 `taskkill /IM python.exe` 清场。
9. **先清理再声称完成**：关闭自己启动的窗口，删除临时项目/文件和 workspace 记录；清理与用户文件恢复写入 manifest，并通过 `verify.py` 才算完成。

---

## 目录

```text
ide-run-capture/
  SKILL.md
  scripts/
    probe_env.py        # 只读探测：PyCharm / Python+Tk / 专用项目 / 当前窗口
    open_file.py        # Ctrl+Shift+N + 弹窗确认 + 标题校验；可 --launch 专用项目
    run_and_capture.py  # Shift+F10 → 等 GUI 窗口 → 原始 PNG；支持 --capture-only
    close_window.py     # 按 hwnd/唯一标题 WM_CLOSE（IDE 默认拒绝）
    gui-workflow.py     # 单命令编排（预检/开文件/Run/鼠标交互/自动单帧重叠/补截/关窗/final_exit）
    overlap_capture.py  # 自动 z-order 重排 + 遮挡处理 + 单帧整屏裁剪（通用 Windows 窗口几何）
    focus_window.py     # IsIconic→SW_RESTORE→AttachThreadInput→SetForegroundWindow
    next_actions.py     # 失败→结构化下一步决策树
    compose_evidence.py # 旧版/调试用标注拼图；ide_plus_gui 默认拒绝拼接
    bundle_evidence.py  # 汇总多图 run/capture → 报告 completion-check 用 evidence index
    verify.py           # manifest 门禁：raw/合成/退出码/交互/清理/SHA
    win_ui.py / win_capture.py  # 纯 ctypes Win32 辅助（DPI 感知）
  recipes/
    pycharm_console.json
    pycharm_tk_gui.json
    pycharm_community_2023_2.example.json  # verified:false，先 probe/smoke
  references/pycharm_windows.md
  examples/
    demo_console.py
    demo_tk_calculator.py
    evidence_manifest.example.json
  tests/
```

脚本只依赖 Python 标准库；只有 `compose_evidence.py` 需要 Pillow。它们是 **CUA 的确定性补充/后备**：CUA 负责观察与 GUI 交互，脚本负责可重复的打开/运行/抓取/合成/校验。

---

## 最快路径（v0.6.0，profile 驱动 + 自动单帧重叠 + 稳定等待/ROI diff/定位链）

如果 IDE 已有一个打开着专用项目的窗口（**不要从受限 agent shell 启动，否则可能 exit code 5**），用 `gui-workflow.py` + IDE profile 把记录里 15 次手工命令压成一条：

```bash
python scripts/gui-workflow.py --project "D:\AI\ide-run-capture-demo" \
  --file demo_tk_calculator.py --out-dir evidence\calculator \
  --profile recipes\pycharm_tk_gui.json \
  --python "D:\python\python.exe" --app-title "IDE Capture Demo" \
  --interactions examples\calculator_interactions.example.json \
  --button-map evidence\calculator\buttons.json

# 看真实截图 / raw_ide_final_exit.png 后，人工确认退出码和画面
python scripts/gui-workflow.py --finalize --out-dir evidence\calculator \
  --exit-code 0 --code-visible --gui-visible --cleanup-ok
```

**换 IDE 只换 profile**（或改命令行的 `--ide-exe/--app-title/--button-map`）：复制 `recipes/ide_profile.template.json`，填写 `ide_kind / ide_exe / open_args / ide_title / run_hotkey / app_titles / button_map`。示例：`recipes/vscode_python_gui.example.json`（`verified:false`，先 `--dry-run` 与单步冒烟）。`--profile` 必填；不再内置 PyCharm 默认值。

它内置：

- `permission_probe` 预检（`python -V`）→ 若受限，直接提示 CUA `open_app` 独立桌面会话重启 IDE；
- 确认已有 IDE 窗口才继续；默认不从 shell 启动；
- profile 的 `open_args` 直接开项目/文件（PyCharm 示例 `pycharm64.exe <project> <file>`；绕开 2023.2.1 Go to File 浮层检测失效；VS Code 示例 `--reuse-window {file}`）；
- `AttachThreadInput` 聚焦（修复最小化窗口 CUA 不可见/焦点循环）；
- **点击目标定位链**：`uia`（可选 `uiautomation`）→ `ocr`（可选 RapidOCR）→ `template`（NumPy/Pillow NCC）→ `button_map`（相对 app 窗口 rect 的物理像素）；`{"try":[...]}` 依次回退，目标命中方式/置信度/attempts 写入 `targets`；
- **连续帧稳定等待**：默认 `--wait-stable`，连续两帧 diff 低于阈值才抓图；`--no-wait-stable` 退回固定 `--settle`；超时使用最后一帧并 warning；
- **ROI/ignore 容差 diff**：`change_detection` 判定变化区域（默认 `max_diff_pixels=80`/`max_diff_ratio=0.0005`/`threshold=0.1`，每步可覆盖），输出 `diff_<shot>.png`；**不再用整窗 SHA 判“是否生效”**；raw SHA 继续存证；未检测到变化立即停下并给 next_actions；
- 自动把 `capture_*` 合并进 `run.json`，每步自动生成 **单帧重叠主图**（自动 IDE 在后/app 在前、把遮挡窗口压到 IDE 下方、校验 z-order/覆盖率/遮挡）、自动填 `states/composites/interactions`；**不再横向拼接**；
- 停在诚实人工字段：`exit_code`、`visual_review`、`cleanup` 必须由 Agent 看真实截图后通过 `--finalize` 显式确认（脚本不 OCR、不编造）。

`button_map` 是 `{按钮名:[dx,dy]}`，dx/dy 相对 **app 窗口 rect 左上角**的物理像素；不同窗口/DPI/字号要重校准。`interactions` 每步 `{shot,label,clicks,targets,expected,expect_change,roi,ignore,diff_threshold,max_diff_pixels,max_diff_ratio}`；`clicks` 支持旧按钮名/`[x,y]`，也支持 `{"by":"uia|ocr|template|button",...}` 与 `{"try":[...]}` 链；示例见 `examples/calculator_interactions_locator.example.json`。`roi/ignore` 相对 **app 窗口图像**。`expect_change` 默认 true；点击不该改变画面时设 false。脚本不会猜按钮坐标，也不会在变化未超过容差时假装成功。完整机制/参数见 `references/screenshot_pipeline.md`，可选依赖见 `requirements-locator.txt`。

需要 CUA 做特殊交互或 `gui-workflow` 不适用的窗口时序时，再走下面的手动分步；`gui-workflow --dry-run` 可只看计划。`exit code 5 / Permission denied` 时先看 `probe_env` 的 `permission_probe`，再用 CUA `open_app` 独立桌面会话重启 IDE。`gui-workflow` / `run_and_capture` / `open_file` / `probe_env` 都支持 `--profile`（profile 字段与各 IDE 接入步骤见 `references/ide_profile.md`）。

---

## 标准流程（手动分步 / CUA 主路径）

### 0. 准备专用项目（先于任何输入）

- 新建专用目录（例如 `D:\AI\ide-run-capture-demo`），只放本次要运行的 `.py` 与自己的资源；不要用用户现有项目当试验场。
- 在 `probe_env.py` 中确认解释器有 `tkinter`/`turtle`；首次 PyCharm 打开若出现 **Trust Project** 或 **未配置 Python 解释器**，先处理并截图，完成后才继续。
- 已有可用项目窗口时可直接使用；没有窗口时用 `--launch` 或让用户打开专用项目。原生对话框不稳时停在这里，不要猜焦点。

```bash
python scripts/probe_env.py --ide-exe "D:\PyCharm\PyCharm\PyCharm 2026.2.1\bin\pycharm64.exe" \
  --project "D:\AI\ide-run-capture-demo" --python "<python.exe>" --out evidence/probe.json
```

Agent 另外执行 `cua.getCapabilities()`；脚本无法读取 CUA capabilities。`probe_env.py` 返回 `ok=false` 时不要继续发送输入。

### 1. 打开目标文件

**CUA 方式**（可观察每一步）：
1. `app.getWindows()` 找主窗口，`activate()` 后重新截图；
2. `Ctrl+Shift+N`；
3. 重新 `getWindows()`：应出现独立 Go to File 弹窗；
4. 在弹窗 `typeText/paste` 唯一文件名 → `Down` → `Enter`；
5. 主窗口标题出现目标文件名。

**脚本方式**（含安全弹窗检测）：

```bash
python scripts/open_file.py --project "D:\AI\ide-run-capture-demo" \
  --file demo_tk_calculator.py --launch --ide-exe "<pycharm64.exe>"
```

脚本在 Ctrl+Shift+N 后前台没有离开主窗口时会**直接报错退出，不粘贴文本**。
若环境是 PyCharm 2023.2.1（Go to File 浮层枚举不到）或想更快，用 `--method cli`（默认 auto 在给了 project/exe 时走它）：直接 `pycharm64.exe <project> <file>`，按窗口标题确认，通常 10s 左右；不必走 Ctrl+Shift+N。失败时看 `next_actions` 的 `open_file_cli`。

### 2. 运行并抓取首次原始截图

```bash
# GUI（Tkinter）：真实 GUI 窗口 + IDE 分别截图
python scripts/run_and_capture.py --project "D:\AI\ide-run-capture-demo" \
  --file demo_tk_calculator.py --out-dir evidence\calculator \
  --shot-name start --recipe recipes\pycharm_tk_gui.json

# 控制台：只截 IDE 代码+Run 同窗
python scripts/run_and_capture.py --project "D:\AI\ide-run-capture-demo" \
  --file demo_console.py --out-dir evidence\console --shot-name console \
  --recipe recipes\pycharm_console.json
```

- 脚本：聚焦 PyCharm → 确认打开文件（如指定）→ `Shift+F10` → 等待标题匹配的真实 GUI 窗口（`--app-title`/recipe，或 `--wait-new-window`）→ 用 DPI 感知的 PrintWindow/屏幕回退截原始 PNG。
- 若 GUI 窗口未出现，脚本保存诊断截图和可见窗口列表，返回失败（exit 2）；**不要直接手动伪造成成功**，先看 Run 面板/弹窗。
- 想完全走 CUA 时：按同样顺序操作并调用 `getScreenshot()` 保存；注意 CUA 预览可能是 WebP，转 PNG 只做格式转换、不修改像素内容。

### 3. GUI 交互 + 逐状态补截（CUA 主责）

1. 每次交互后重新截图，先确认焦点框/显示区；
2. 用 `Tab` 移动焦点、`Space` 触发；不要盲信 UIA Invoke 或坐标点击；
3. 需要多张状态图时，每完成一个真实状态，用 `--capture-only` 补截：

```bash
python scripts/run_and_capture.py --project "D:\AI\ide-run-capture-demo" \
  --file demo_tk_calculator.py --out-dir evidence\calculator \
  --shot-name calc --capture-only --app-title "IDE Capture Demo" \
  --recipe recipes\pycharm_tk_gui.json
```

   写文件为 `capture_calc.json`，**不会覆盖首次的 `run.json`**。

4. Canvas 等额外窗口关闭：优先 CUA 无障碍根元素 `Window.Close`；或

```bash
python scripts/close_window.py --title "Canvas 图形绘制" --timeout 5
```

5. 退出 GUI（如 Tab 到“退出” + Space）；回到 PyCharm 看 Run 面板，确认出现真实输出与“进程已结束，退出代码为 0”，再补截最终 IDE 状态：

```bash
python scripts/run_and_capture.py --project "D:\AI\ide-run-capture-demo" \
  --file demo_tk_calculator.py --out-dir evidence\calculator \
  --shot-name final_exit --capture-only --no-app-capture \
  --recipe recipes\pycharm_tk_gui.json
```

6. 把真实看到的结果写入 `run.json`（后续 `verify.py` 会强制）：
   - `run.exit_code = 0`、`run.exit_code_observed = true`；
   - `interactions[]` 每项：`step`、`expected`、`actual`、`pass: true`、`evidence`（真实原始截图路径）；
   - `cleanup`: `temp_files_removed: true`、`user_files_restored: true`（真的清理/恢复后才写）。
   v0.3.0 起初始 `run.json` 已自动写 `states/required_human_fields/next_actions`；每次 `--capture-only` 会自动合并 `captures/states` 回 `run.json` 并给 `sha_unchanged_from_prev_shot`，不必再手拼 4 个 `capture_*.json`。若用 `gui-workflow`，这些字段都已自动处理，只剩 `--finalize` 的人工确认。

### 4. 单帧重叠主图（自动，不再拼接）

`run_and_capture.py`（被 `gui-workflow` 调用）在每次有 app 的截图状态中自动调用 `overlap_capture.py`：

1. 用 `GetTopWindow/GW_HWNDNEXT` 读取真实 z-order；用 DWM `DWMWA_EXTENDED_FRAME_BOUNDS` 取可见窗口矩形；
2. `AttachThreadInput` 聚焦 IDE → app；必要时用 `HWND_TOPMOST` 带把 app 放在 IDE 正上方，并把区域内其它置顶窗/被 Agent 切到前面的 Notepad 压到 IDE 下方；
3. 若 app 初始不在 IDE 上，自动平移（不缩放）到 IDE 内；截图后恢复位置/置顶状态；
4. 截图前校验 `app_above_ide`、`overlap_ratio >= min_ratio`（默认 0.5）、`obstructions == []`；不满足就**失败并给 next_actions**；
5. 用屏幕抓取得到一张真实整屏帧，裁 IDE 可见区域 → `raw_overlap_<shot>.png` 与 `fig_<shot>.png`（字节相同），记录 `overlap` 元数据。

记录字段（`run.json.composites[]`）：
`layout=ide_plus_gui`、`composite=false`、`single_frame=true`、`overlap_confirmed=true`、`overlap={ok,auto_verified,app_above_ide,overlap_ratio,obstructions,crop,...}`、`source_frame`、`source_frame_sha256`、`inputs`（ide/app 溯源）。

**不要再用 `compose_evidence.py` 给 `ide_plus_gui` 做横向拼接**：现在默认会报错；只有显式 `--allow-side-by-side` 才能生成旧版横向图，而 `verify` / `completion-check --evidence` 会拒绝它。若重叠失败（窗口全屏/在另一屏/有管理员置顶窗等），工具会停下，不会偷偷拼图。

通用配置：recipe/profile 可加
```json
"overlap": {"min_ratio": 0.5, "placement": "auto", "margin": 24,
            "ignore_titles": [], "ignore_classes": []}
```
`placement`: `auto`（必要时移入 IDE，保留右侧/下侧区域）/`preserve`（不移动，重叠不足则失败）/`center`/`top-left`/`bottom-right`。命令行对应 `--overlap-min-ratio/--overlap-placement/--overlap-ignore-title`。`--allow-no-overlap` 仅供旧流程/调试，不能被 `ide_plus_gui` 门禁接受。

### 5. 最终校验（交付前必须）

```bash
python scripts/verify.py --manifest evidence\calculator\run.json --require-review --out evidence\calculator\verification.json
```

`--require-review` 要求 `visual_review.reviewed/code_visible/gui_visible` 都经 Agent/人工看真实截图确认；`overlap_confirmed` 由自动重叠校验/`--finalize` 写入，不靠 Agent 口头声明。必须 **exit 0 且 `ok=true`**。检查项与常见失败：

- `captures`：PNG 存在、非空白小图、SHA 一致；GUI 必须同时有 `role=ide` 与 `role=app`，且不能同图复用；
- `composites`：GUI 必须有带 `inputs` 的**单帧重叠图**：`single_frame=true`、`composite=false`、`overlap_confirmed=true`、`overlap.auto_verified/ok/app_above_ide=true`、`obstructions=[]`、`overlap_ratio >= min_ratio`、`fig` 与 `source_frame` SHA 相同、无 app 状态缺图；**旧横向拼接 `composite=true` 直接 error**；
- `run.exit_code==0` 且 `exit_code_observed==true`；
- GUI 的 `interactions` 非空、全部 `pass=true`、有真实 evidence 文件；
- `cleanup.temp_files_removed`、`cleanup.user_files_restored` 都为 true；
- 若有 `source_files`，校验文件与 SHA-256；建议用 `sha256sum`/PowerShell `Get-FileHash` 加入本次源码哈希。
- `content_coverage < 0.88` 或 `capture_warning`（DPI 黑边/内容只占左上角）→ error；`layout` 必须是 `ide_plus_gui`；`run_id`、`raw_ide`、`raw_app`、`composite` 必须同一次运行。`win_ui.capture_window` 现已做非黑 content bbox 检测并自动回退屏幕抓取，但仍会被 `verify` 复核。

`verify.py` **不 OCR、不判断屏幕里的数字/图形是否正确**；它阻止的是“没图、旧图、空图、没退出码、没交互证据、没清理”的假完成。真实内容由 Agent 看真实截图核对。

### 6. 汇总为报告证据（与 lab-report-skill 对接）

报告类 skill 的 `figure_policy` / `completion-check --evidence` 需要一份 index。写 `report_spec.json`（示例见 `examples`）：

```json
{
  "run_id": "vis5-calc",
  "source_files": ["project/exp5_calculator.py"],
  "figures": [
    {"slot": "1.", "part_id": "part_018", "task": "1",
     "run_json": "evidence/calc/run.json",
     "capture_json": "evidence/calc/capture_calc.json",
     "composite": "evidence/calc/fig_calculator.png"}
  ]
}
```

```bash
python scripts/bundle_evidence.py --spec evidence\report_spec.json --out evidence\index.json
```

`bundle_evidence.py` 只汇总已存在证据，不制造截图/退出码；未完成 `visual_review` 的 GUI 证据默认拒绝（`--allow-unreviewed` 仅调试，不建议最终交付）。最终由 `lab-report-skill completion-check --evidence evidence/index.json` 再将 index 与 docx 中实际嵌入媒体的 SHA/顺序、图数/题号、源码绑定交叉核对。

---

## 证据目录约定

```text
evidence/<name>/
  run.json                    # 首次运行 + captures + 后续填的 exit/interactions/cleanup
  capture_calc.json           # --capture-only 的状态补截记录
  raw_ide_start.png           # PyCharm 原始截图
  raw_app_start.png           # 真实 GUI 窗口原始截图
  raw_app_calc.png
  fig_start.png / .png.json   # 带标注合成图 + 来源/SHA
  verification.json           # verify.py 输出
```

不要把 `dispatched` 日志、脚本 stdout 或“待运行”占位句当截图；不要删除 raw 只保留合成图。

---

## 与其他 skill 的分工

- 本 skill 只负责 **IDE 内真实运行 + 实拍证据**；报告排版、插图位置、占位句/字数控管仍由调用方（如 lab-report 类 skill）负责。
- 报告类 skill 调用本 skill 后，应持有最终 `raw_app` / `raw_ide` / composite / `verification.json`，并在最终完成门禁里核对图片确实嵌入、不再有“待实际运行/截图待插入”等文字。
- 不要在本 skill 中写死课程、实验章节或报告模板。

## 常见问题

- **`open_file.py` 报“没有出现独立 Go to File 弹窗”**：先看当前窗口截图；可能版本不同（内联搜索）、焦点不在主窗口或模态框挡着。不要重试盲粘贴；改用 CUA 观察/操作，或确认项目已正确打开后重试。
- **`--launch` 超时**：旧 PyCharm 实例、Trust 对话框或启动慢。查看 `probe_env.py` 的 `running_windows` 和桌面；确认专用项目可打开后再试，不要切换到用户项目。
- **Tk 按键没反应**：焦点可能不在窗口；先截图看焦点框，确认 `Tab` 次数/顺序。不要连续按 Space；必要时先 `Window.Close` 重新进入。
- **Run 面板退出码找不到**：窗口被挡住/未滚到底；重新截图；没看到就保持 `exit_code_observed=false`，不能猜 0。
- **截图局部黑边/内容只占左上角**：DPI 虚拟化（DPI 不感知的 Tk 窗口按逻辑尺寸自绘，抓图端拿物理矩形）。`win_ui.capture_window` 现在用 `content_bbox/content_coverage` 检测并自动回退屏幕抓取；`verify` 对 `content_coverage<0.88` 拒收。若仍出现，检查是否 target 被其他窗口遮挡，用 CUA 重抓，不要手工裁掉黑边冒充完整窗口。
- **多显示器/150% 或 200% DPI**：脚本已启用 DPI 感知并记录 `content_coverage`；若裁剪坐标不对，先用 `--ide-crop` 调整或用 CUA 重新取图。200% 下 DPI 不感知 Tk 的原始图必须验证无黑边。
