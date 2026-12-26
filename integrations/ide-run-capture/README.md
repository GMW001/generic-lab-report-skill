# ide-run-capture（v0.6.0）

独立通用 skill：**在 Windows 的任意 IDE 中真实运行程序并采集可核查的实拍证据**。它把「CUA 窗口操作 + 可复用 IDE profile/recipe + 外部校验」沉淀为可复用流程，不依赖报告模板，也不把课程/实验章节写死。**PyCharm 是已验证的一个 profile，不是唯一支持对象**；VS Code 等通过 profile 接入（示例 `verified:false`）。

## 解决什么问题

- 程序有没有真的在 IDE 里运行？Run 面板输出和退出码是什么？
- Tkinter/Qt 等 GUI 窗口是否真实出现、按钮是否真的操作过？
- 截图是不是当前这次运行的真实窗口，而不是旧图、重绘图、空窗口或文字描述？
- 原始截图、合成图、退出码、按钮级回归、清理记录是否齐全且未被篡改？

## 组成

| 文件 | 作用 |
|---|---|
| `SKILL.md` | Agent 必读规则与标准流程（硬规则、停止条件、CUA/脚本分工） |
| `scripts/probe_env.py` | 只读探测 PyCharm 路径、Python/Tk、专用项目、可见窗口 |
| `scripts/open_file.py` | 专用项目启动 + `Ctrl+Shift+N` 弹窗安全检测 + 文件打开校验 |
| `scripts/run_and_capture.py` | `Shift+F10` → 等真实 GUI 窗口 → 原始 PNG；支持交互后 `--capture-only` |
| `scripts/close_window.py` | 按 hwnd/唯一标题 `WM_CLOSE`；关闭 Canvas 窗口让 Turtle 继续 |
| `scripts/overlap_capture.py` | **自动单帧重叠**：z-order 校验、topmost 带重排、遮挡处理、DWM 可见边界、整屏裁剪；不依赖 Agent 不切窗 |
| `scripts/compose_evidence.py` | 旧版/调试标注拼图；`ide_plus_gui` 默认拒绝横向拼接 |
| `scripts/verify.py` | manifest 门禁：raw/合成/退出码/交互/清理/SHA |
| `scripts/bundle_evidence.py` | 把多张图的 run/capture JSON 汇总为报告 `completion-check --evidence` 用的 index |
| `scripts/gui-workflow.py` | 单命令 GUI 证据编排：预检→开文件→Run→鼠标点击→自动单帧重叠→关窗→final_exit→停在人工复核 |
| `scripts/focus_window.py` | AttachThreadInput 恢复/聚焦（最小化窗口、CUA 焦点循环） |
| `scripts/next_actions.py` | 失败 → 结构化 `next_actions` 决策树 |
| `scripts/ide_profile.py` | IDE profile：占位符、窗口匹配、`open_args` 命令、profile 校验 |
| `scripts/image_diff.py` | ROI/ignore 容差 diff、diff 红灰图、wait_for_stable |
| `scripts/target_locator.py` | 点击定位链：UIA / OCR / template / button_map + `try` 回退 |
| `scripts/template_match.py` | NumPy/Pillow NCC 模板匹配（无 OpenCV） |
| `scripts/win_ui.py`, `scripts/win_capture.py` | 纯 ctypes Win32 辅助（窗口枚举、焦点、键盘、剪贴板、DPI 抓屏） |
| `recipes/` | PyCharm console/Tk GUI（已验证）、PyCharm 2023.2.1 示例、**VS Code 示例**、通用 profile 模板 |
| `references/` | `ide_profile.md`（通用 IDE 接入）、`screenshot_pipeline.md`（稳定等待/ROI diff/定位链）、`pycharm_windows.md`（PyCharm 实机经验） |
| `examples/` | 控制台/Tk 演示程序与 evidence manifest 示例 |
| `tests/` | 合成图/manifest/verify 的自动化测试（不需要打开 IDE） |

## 快速开始

### 最快路径（v0.3.0，推荐）

```powershell
# 0) 确认已有 PyCharm 窗口（不要从受限 shell 启动）；probe 先看 permission_probe
python scripts/probe_env.py --project "D:\AI\ide-run-capture-demo" `
  --python "D:\python\python.exe"

# 1) 一条命令：开文件→Run→按按钮→每一步自动单帧重叠截图→关窗→抓退出码
python scripts/gui-workflow.py --project "D:\AI\ide-run-capture-demo" `
  --file demo_tk_calculator.py --out-dir evidence\calculator `
  --profile recipes\pycharm_tk_gui.json `
  --python "D:\python\python.exe" `
  --app-title "IDE Capture Demo" `
  --interactions examples\calculator_interactions.example.json `
  --button-map evidence\calculator\buttons.json

# 2) 看真实截图/raw_ide_final_exit.png，确认退出码和画面后再 finalize
python scripts/gui-workflow.py --finalize --out-dir evidence\calculator `
  --exit-code 0 --code-visible --gui-visible --cleanup-ok
```

`button_map` 是 `{按钮名:[dx,dy]}`，dx/dy 为相对 **app 窗口 rect 左上角的物理像素**；不同窗口/DPI/字体必须重校准。`--interactions` 每步 `{shot,label,clicks,targets,roi,ignore,...}`（见 `examples/calculator_interactions_locator.example.json`）。ROI/容差 diff 未检测到变化会立即停下并给校准下一步，不假装成功。`--finalize` 的 exit_code/可见/清理字段必须由 Agent 看真实截图后如实传入（脚本不 OCR）。

### v0.6.0 单帧重叠自动采集（普适性）

- **不再依赖 Agent 记住“全程不切窗”**：`run_and_capture`/`gui-workflow` 每步自动调用 `overlap_capture.py`：
  - `GetTopWindow/GW_HWNDNEXT` 读真实 z-order；DWM `EXTENDED_FRAME_BOUNDS` 取可见窗口矩形；
  - 自动 IDE→app 聚焦；必要时 topmost 带把 app 放在 IDE 正上方，并把 Notepad/置顶弹窗等遮挡压到 IDE 下方；app 不在 IDE 上则平移（不缩放），抓完恢复位置/置顶；
  - 截图前校验 `app_above_ide`、`overlap_ratio`、`obstructions`；不通过就失败，绝不回退横向拼接；
  - 一张整屏帧裁 IDE 区域 → `raw_overlap_<shot>.png` 与 `fig_<shot>.png`（SHA 相同），`composite=false, single_frame=true, overlap_confirmed=true`。
- **`compose_evidence.py` 默认拒绝 IDE+app 横向拼接**（仅 `--allow-side-by-side` 旧版/调试，且 `verify`/报告门禁拒收）；`verify` 要求每个有 app 的状态都有单帧重叠图；`visual_review.overlap_confirmed` 由自动校验/`--finalize` 写入，不靠口头声明。
- 通用性：纯 Win32 窗口几何/z-order，无 PyCharm/Tk 特定逻辑；真实三窗口（IDE/app/置顶遮挡窗）回归通过，见 `tests/test_ide_run_capture.py::OverlapCaptureTests`。代价/边界：全屏 app、第二屏、管理员 UIAccess 置顶窗可能无法重叠 → 明确失败，不伪造。

### v0.5.0 截图提速/准确性改进（P0）

- **默认等连续两帧稳定**：不再盲等 `settle=0.8s`；`--no-wait-stable` 可退回旧行为。`stability` 记录 frames/elapsed/最后 diff。
- **ROI/ignore 容差 diff**：每步可设 `roi`、`ignore`、`diff_threshold`、`max_diff_pixels`、`max_diff_ratio`；输出 `diff_<shot>.png`。raw SHA 仍保留，变化判定改由 `change_detection`（`method=roi_tolerance`）给出；未超容差就停下并给 next_actions。
- **定位链**：`clicks` 可写 `{"by":"uia"|"ocr"|"template",...}` 或 `{"try":[...]}`；顺序回退到 `button_map`。可选依赖安装：`pip install -r requirements-locator.txt`；不装 UIA/OCR 时 template/button_map 仍可用。
- 示例：`examples/calculator_interactions_locator.example.json`；机制/参数/边界见 `references/screenshot_pipeline.md`。
- Synthetic benchmark：`benchmarks/benchmark_screenshot_pipeline.py`、结果 `benchmarks/synthetic_results.json`（900×700：full diff 9.04ms、ROI 5.04ms、template 101.67ms；3 帧稳定模拟 47ms vs 旧固定 800ms，另加 0.15s 初始绘制延迟；**非真实 GUI**）。

**换 IDE = 换 `--profile`**：复制 `recipes/ide_profile.template.json` 填 `ide_exe/open_args/ide_title/run_hotkey/app_titles`；`references/ide_profile.md` 有 VS Code/CLion 等接入说明。`gui-workflow` 不再有 PyCharm 默认 profile，必须显式传 `--profile`/`--recipe`。用 `--dry-run` 先看计划；`verified:false` 的 profile 先做小步冒烟。

> **VS Code 本机冒烟（2026-12-26，v0.4.1）**：真实路径 `D:\C\Microsoft VS Code\Code.exe`（1.127.0）、Python 扩展与 Python 3.13 均确认；profile `probe_env`/`--dry-run` 通过。发现 DSH shell 继承 `ELECTRON_RUN_AS_NODE=1` 会让 Electron IDE 变成 Node（已由 `launch_env` 清除）。当前 DSH 会话内启动 Electron 仍报 `mojo ... 拒绝访问`，需要从桌面正常启动 VS Code 并打开专用项目后继续；`recipes/vscode_python_gui.example.json` 因此仍是 `verified:false`。

### 手动分步（CUA 主路径/排障）

```powershell
# 1) 只读环境探测；Agent 同时调用 cua.getCapabilities()
python scripts/probe_env.py --project "D:\AI\ide-run-capture-demo" --python "<python.exe>"

# 2) 启动/打开专用项目里的文件（不会往用户已有项目塞文件）
python scripts/open_file.py --project "D:\AI\ide-run-capture-demo" `
  --file demo_tk_calculator.py --launch

# 3) 在 PyCharm 内 Run，并截真实 IDE + GUI 原始窗口
python scripts/run_and_capture.py --project "D:\AI\ide-run-capture-demo" `
  --file demo_tk_calculator.py --out-dir evidence\calculator `
  --shot-name start --recipe recipes\pycharm_tk_gui.json

# 4) 用 CUA 真实 Tab 聚焦 + Space 操作；每次状态变化后补截
python scripts/run_and_capture.py --project "D:\AI\ide-run-capture-demo" `
  --file demo_tk_calculator.py --out-dir evidence\calculator `
  --shot-name calc --capture-only --app-title "IDE Capture Demo"

# 5) 读 Run 面板退出码、填 interactions/cleanup，再合成 + 门禁校验
python scripts/compose_evidence.py --ide-image evidence\calculator\raw_ide_start.png `
  --app-image evidence\calculator\raw_app_start.png `
  --ide-crop "520,60,980,980" --app-crop "0,0,460,300" `
  --out evidence\calculator\fig_calculator.png --manifest evidence\calculator\run.json
python scripts/verify.py --manifest evidence\calculator\run.json

# 6) 多张图汇总为报告 skill 的 evidence index；最终门禁再 --require-review
python scripts/bundle_evidence.py --spec evidence\report_spec.json --out evidence\index.json
```

完整规则与步骤见 [`SKILL.md`](SKILL.md)；PyCharm 2026.2.1 的实测细节与坑见 [`references/pycharm_windows.md`](references/pycharm_windows.md)。

## 设计边界

- **CUA 是主路径，脚本是确定性补充/后备**。Agent 必须先读 CUA capabilities 并遵守 `systemInput`/`sessionLocked`；在 DSH/CUA 环境中不要用脚本绕过 CUA 的权限/拒绝去发系统输入。脚本使用 Win32 系统输入，只在桌面解锁、有权限、与目标 IDE 同权限、且没有 CUA 或用户明确允许在本机运行脚本时使用。
- `capture_window` 现在会检测 PrintWindow 内容的非黑 bbox：`content_coverage < 0.88` 或全黑时自动回退屏幕抓取并记录 `method/content_bbox/fallback_reason`；`verify.py` 拒收仍有局部黑边（coverage 低）的 raw。`--require-review` 要求 `visual_review.code_visible/gui_visible/reviewed` 均由 Agent/人工看图确认。
- GUI 产出 `layout=ide_plus_gui`：raw IDE（代码+Run）+ raw app（真实 GUI）+ **单帧重叠主图**（程序窗口自动叠在 IDE 上，`composite=false`）；`bundle_evidence.py` 汇总 `part_id/slot` 与 SHA，供 lab-report `figure_policy` / `completion-check --evidence` 核对。
- 已验证：Windows 11 + PyCharm 2026.2.1 + Python 3.10.20/Tk 8.6；命令行程序与 Tk Canvas/Turtle/计算器。
- `verify.py` 不做 OCR，也不判断截图像素语义；真实退出码/按钮结果必须由 Agent 看真实截图后写入 manifest。它阻止的是没图、空图、旧图、没退出码、没按钮回归、没清理的“假完成”。
- 原生文件/项目对话框不可靠；必须用专用项目 + 确定性打开方式。**不得把待测文件混入用户已有项目**；必须触碰时先备份 + 记录 SHA-256，结束后恢复并复核。
- GUI 不得用 `single_window` 塞进 Run 面板；必须用单帧重叠（程序窗口叠在 IDE 上），旧横向拼接已被拒绝。
- 其他 IDE/版本未实机验证；`open_file.py` 依赖“Go to File 弹窗独立成为前台窗口”，不满足时会安全中止，走 CUA 观察流程。记录中另一台机器的 PyCharm Community 2023.2.1 仅提供 `recipes/pycharm_community_2023_2.example.json`（`verified:false`），须先 `probe_env.py --ide-exe` 并小规模冒烟。

## 测试

```powershell
python -m unittest discover -s tests -v
```

测试用合成 PNG 验证合成/哈希/manifest 门禁，不需要打开 PyCharm。真实 PyCharm/Tk 的验收方法见 SKILL.md 和 references。

### 当前验证状态

- **离线/真实窗口测试**：`tests/` 28 项通过（含真实三窗口自动重叠+置顶遮挡归一化、几何/裁剪/拒绝拼接、DPI 覆盖率回退、SHA/manifest/verify/bundle、ROI diff、稳定等待、定位链等）。
- **真实操作经验**：来自 2026-12-26 的 PyCharm 2026.2.1 / Tk 8.6 实机实验（CUA 窗口操作 + Tab/Space + Window.Close + 实拍 + 退出码 + 清理），细节见 `references/pycharm_windows.md`。
- **本轮整理为独立包时没有重新启动 PyCharm 跑脚本实机端到端**（遵循 CUA 优先，不在无人授权时用脚本发 UI 输入）；`open_file.py` / `run_and_capture.py` 的按键路径属于按已验证 CUA 步骤实现的 Win32 后备，**首次在目标机器使用前请做一次小规模冒烟并核对原始截图**。`compose_evidence.py` / `verify.py` / `probe_env.py` / `--dry-run` 已离线验证。

## 许可

MIT。`win_capture.py` / `win_ui.py` 的 Win32 抓屏与输入辅助来自同一作者在 `GMW001/generic-lab-report-skill` 中已验证的实现，拆出为独立 skill；`references/pycharm_windows.md` 记录 2026-12-26 的 PyCharm 2026.2.1 实机经验。
