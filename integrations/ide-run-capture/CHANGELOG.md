# 更新记录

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
