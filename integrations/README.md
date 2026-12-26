# 内置子 skill

## `ide-run-capture`（v0.6.0）

GUI 程序（Tkinter/Qt/WinForms 等）的真实运行与可核查实拍采集器，随 `lab-report-skill` 一起分发；仍可单独复制/安装使用。

- 入口：`integrations/ide-run-capture/SKILL.md`
- 脚本：`scripts/probe_env.py`、`open_file.py`、`run_and_capture.py`、`close_window.py`、`compose_evidence.py`、`bundle_evidence.py`、`verify.py`；v0.3.0 新增 `gui-workflow.py`（单命令编排）、`focus_window.py`（AttachThreadInput 恢复聚焦）、`next_actions.py`；v0.4.0 新增 `ide_profile.py`（通用 IDE profile）；v0.6.0 新增 `overlap_capture.py`（自动 z-order 重排/遮挡处理/单帧重叠）；v0.5.0 新增 `image_diff.py`（ROI/容差 diff + 稳定等待）、`target_locator.py` + `template_match.py`（UIA/OCR/模板/button_map 定位链）
- 配方：`recipes/pycharm_tk_gui.json`（GUI `ide_plus_gui`）、`pycharm_console.json`（控制台 `single_window`，PyCharm 已验证）；`recipes/vscode_python_gui.example.json` 与 `ide_profile.template.json`（通用 profile 示例，`verified:false`）
- 与报告 skill 的交接：
  1. `ide-run-capture` 产出 raw_ide + raw_app + **单帧重叠主图**（程序窗口叠在 IDE 上，`single_frame=true, composite=false, overlap_confirmed=true`）+ evidence index；旧横向拼接不再接受；
  2. 报告 `figure_policy.layout=ide_plus_gui` + `embed-figures` 按 slot 嵌图；
  3. 报告 `completion-check --evidence evidence/index.json` 核对媒体 SHA、图数/顺序、layout、源码绑定。

来源：同工作区独立 `ide-run-capture/` 仓库（v0.6.0）；两边保持同步。独立仓库未建远端时，这个内置副本就是报告分发包中的随包版本。

**通用接入**：换 IDE 只换 `--profile`（`ide_exe`、`open_args`、`ide_title`、`run_hotkey`、`app_titles`、`button_map`、`verified`）；字段与步骤见 `ide-run-capture/references/ide_profile.md`。报告层（figure_policy/evidence）不依赖 IDE 种类。

注意：`ide-run-capture` 的 GUI 键盘/鼠标操作以 CUA 为主；脚本为确定性补充。报告包内也保留了它自己的 `tests/`（离线测试，不打开 IDE）。PyCharm 2023.2.1 与 VS Code 配方仅为 `verified:false` 示例，须先 probe/smoke。
