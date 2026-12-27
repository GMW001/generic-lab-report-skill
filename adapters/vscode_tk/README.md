# VS Code + Tk 单帧重叠适配器（ticket 11）

一个**脚本型**截图适配器：`vscode.tk_single_frame_overlap`（`scene=tk_single_frame_overlap`，
`layout=ide_plus_gui`，`status=candidate`，`version=0.1.0`）。

一条统一入口调用完成：探测/复用或启动 VS Code → 打开正确项目与入口文件 → 在 VS Code 的
**默认 build task（`Ctrl+Shift+B`）** 里运行 Tk 演示 → 真实按钮点击 → 每个状态由现有
`overlap_capture.py` 做自动单帧重叠抓图 → 关窗后用 Win32 读取 Tk 进程真实退出码 →
抓最终终端画面 → 自动像素复核 → 过现有 `verify.py --require-review` → 写标准证据。
常规运行不使用 Agent CUA。

> **当前状态：candidate，实机 smoke 未完成。** 本会话 DSH 工具 shell 是 Low 完整性级别，
> Electron/Chromium 在窗口出现前以 `0x80000003` 退出；`--no-sandbox` 时 Mojo 命名管道被拒
> `0xffff7001`。没有生成任何真实截图 / `run.json` / `verification.json`，也没有
> acceptance 样张。详见 [SMOKE.md](SMOKE.md) 与
> [acceptance/blocked_2026-12-27/](acceptance/blocked_2026-12-27/diagnostics.json)。
> 因此**不得**把它标为 `verified`，也不要在报告里当作已实机验证的适配器展示。

## 文件

```
adapters/vscode_tk/
  adapter.py                    入口脚本（ticket 01 契约，--request / --out-dir）
  descriptor.json               适配器描述符（adapter_id/software_id/scene/layout/参数/已知限制）
  vscode_profile.json           run_and_capture 的 VS Code profile 基底（Ctrl+Shift+B）
  memory-entry.candidate.json   候选记忆条目（按 builtin 根写相对路径；reference_samples=[]）
  README.md / SMOKE.md          本文件 / 实机 smoke 状态与 blocker
  demo/tk_calculator/           Tk 计算器演示（main.py、ui_layout.json、adapter_scene.json、
                                .vscode/tasks.json 默认 build task 示例）
  acceptance/blocked_2026-12-27/
    diagnostics.json            版本/环境探测与启动失败诊断原文
    attempt_summary.json        统一入口实跑失败尝试摘要（耗时 ~1.5s）
    runner_result.json          run_adapter() 返回的标准失败结果（wrapper 层）
    launch_attempt/             适配器原始 result.json、adapter_log.json、_adapter_request.json、
                                空 _vscode_launch_*.log
tests/test_vscode_tk_adapter.py  42 个默认测试（+1 个 opt-in live smoke）
```

## 接入方式

### 1) 经统一入口（推荐；ticket 01 / `core.screenshot_adapters`）

描述符 `adapter_dir` 是仓库相对路径；调用时请把仓库根作为 cwd，或把 `adapter_dir`
改成绝对路径（`run_adapter` 按 cwd 解析相对路径）：

```python
import json
from pathlib import Path
from core.screenshot_adapters import run_adapter

root = Path(r"<repo>")                      # lab-report-skill 根
descriptor = json.loads((root / "adapters/vscode_tk/descriptor.json").read_text(encoding="utf-8"))
descriptor["adapter_dir"] = str(root / "adapters/vscode_tk")   # 强烈建议绝对化

requirement = {
    "software_id": "vscode", "scene": "tk_single_frame_overlap",
    "layout": "ide_plus_gui", "part_id": "part_001", "slot": "1.",
    "description": "计算器 3+5=8",
}
context = {
    "project_dir": str(root / "adapters/vscode_tk/demo/tk_calculator"),
    "input_text": "3+5",
    "profile_settings": {"launch_timeout_s": 150.0, "wait_app_timeout_s": 30.0},
}
result = run_adapter(descriptor, requirement, context, root / "out" / "vscode_run",
                     timeout_s=600.0, verify_timeout_s=90.0, require_review=True)
# result["ok"], result["evidence"]["run_json"], result["evidence"]["figures"],
# result["evidence"]["verification"], result["error_code"] / ["next_actions"]
```

### 2) 直接脚本调用（同一契约）

```powershell
python adapters/vscode_tk/adapter.py --request <out_dir>/_adapter_request.json --out-dir <out_dir>
```

stdout 输出单个 JSON，并同时写 `out_dir/result.json`。请求结构沿用 ticket 01：
`schema_version/request_id/adapter_id/adapter_kind/requirement/context/out_dir`。

## 一条命令里发生什么

1. **resolve**：校验 identity（`vscode`/`tk_single_frame_overlap`/`ide_plus_gui`）、
   `project_dir`、`source_files`/`entry_file`、`adapter_scene.json`、`ui_layout.json`、
   交互步骤（显式 > 文件 > `input_text` 派生 > scene 默认）。交互步骤/布局/按钮映射
   复用 ticket 09 的软件无关实现。
2. **probe**：定位 `Code.exe`（显式 `ide_exe`/`VSCODE_EXE` → 常见目录/注册表 App Paths/
   PATH/`probe_env` 候选/驱动器通用扫描），读 `product.json` 得到版本（1.127.0 / commit）。
   记录 OS、屏幕 2560×1600、DPI（`GetDpiForSystem`；有窗口后再用 `GetDpiForWindow` 校
   正）、当前进程完整性级别、是否存在 `ELECTRON_RUN_AS_NODE` 等污染变量，并探测
   Python/Tk（`python -c "import tkinter"`，记录版本与 `TkVersion`）。
3. **reuse / launch**：先找标题含项目名、且确实是 VS Code（标题含 Visual Studio Code /
   进程映像 `Code.exe` / Chromium 窗口类）的窗口 → 复用。没有窗口时启动
   `Code.exe --new-window [--user-data-dir … --extensions-dir …] --disable-workspace-trust
   --skip-welcome --skip-release-notes <project> <entry>`；启动前用
   `sanitize_launch_env()` 清除 `ELECTRON_RUN_AS_NODE` / `ELECTRON_NO_ASAR` / `VSCODE_DEV`
   （**不修改**用户环境或设置）。隔离 profile 默认在 `%TEMP%/vscode_tk_adapter_profile/`
   （可用 `isolated_profile_root` / `user_data_dir` / `extensions_dir` 覆盖；`isolated_profile=false`
   可关）。若窗口标题还没显示入口文件，用 `Code.exe --reuse-window --goto <file>:1:1`
   打开并等待标题出现 `main.py`（拒绝向不确定的窗口发 Run 热键）。
4. **Run**：写 `run_and_capture.py` 用的 `_adapter_profile.json`（`ide_kind=vscode`、
   `run_hotkey=["ctrl","shift","b"]`、`wait_new_window=false`、`app_titles`、overlap 设置）。
   适配器在项目里临时写入 **默认 build task** `.vscode/tasks.json`（`type=process`，
   `command=<解析到的 python.exe>`，`args=[<entry>]`，`group={kind:build,isDefault:true}`，
   保证 `Ctrl+Shift+B` 直接运行当前入口），按备份/恢复管理：运行结束时把原内容写回
   （原本没有就删掉文件，连 `.vscode` 目录一起清理）。`manage_tasks_json=false` 时要求
   项目已有默认 build task，否则报 `tasks_config_missing`。
5. **run_and_capture.py**（现有，未改）：聚焦 VS Code → 发 `Ctrl+Shift+B` → 等 Tk 窗口
   （`app_titles`）→ 等稳定 → 抓 `raw_ide_start.png` / `raw_app_start.png` →
   `overlap_capture.py` 单帧重叠抓 `raw_overlap_start.png`/`fig_start.png` → 写 `run.json`。
6. **interactions**：按步骤 `win_ui.click_screen` 真点按钮（比例布局换算坐标；支持
   `keys` / `type_text` / 显式坐标）、`run_and_capture.py --capture-only` 每状态重抓、
   变更检测（`roi_tolerance`）；交互无效即失败，不绕过。
7. **close + exit code**：`win_ui.close_window` 关闭 Tk 窗口后，对 Tk 窗口所属进程句柄
   `WaitForSingleObject` + `GetExitCodeProcess` 取真实退出码（来自真实 Tk 进程，不是 OCR）。
   非 0 直接 `run_exit_nonzero`（`verify.py` 也要求 0）。
8. **final_exit**：`--capture-only --no-app-capture` 抓 `raw_ide_final_exit.png`（终端里可见
   交互日志与退出）。
9. **finalize**：`auto_visual_check`（自动复核单帧 overlap 元数据 + app/IDE 区域像素），
   写 `visual_review` / `cleanup` / `workflow` / `adapter`，调用**现有**
   `verify.py --manifest run.json --out verification.json --require-review`；未过即失败。
   输出 `result.evidence.figures`（`single_frame=true`、`composite=false`、
   `overlap_confirmed=true`、`auto_overlap`、`app_above_ide`、`overlap_ratio`、
   `source_frame`/SHA 齐全）。

**不横向拼接、不静默降级**：没有真实 Tk 窗口时 `app_titles` 找不到就失败
（`gui_window_not_found`），overlap 校验不过就 `overlap_failed`；不会退化成单窗口或拼接图。

## 参数（`context`）

| 参数 | 说明 |
| --- | --- |
| `project_dir` | **必填**；项目目录绝对路径 |
| `source_files` / `entry_file` | 可选；默认 `main.py`；每个源文件记录 SHA-256 |
| `input_text` | 可选；演示计算器 `3+5` → 自动派生按钮点击步骤 |
| `interaction_steps` / `interactions_file` | 可选；步骤数组（`shot/label/clicks/keys/type_text/expect_change/roi/ignore`） |
| `app_titles` | 可选；Tk 窗口标题片段（默认取 `adapter_scene.json`，演示为 `VS Code Tk 计算器`） |
| `scene_config` / `ui_layout` | 可选；默认 `<project>/adapter_scene.json`、`ui_layout.json` |
| `review` | 可选；看图复核字段（`exit_code` 必须等于真实进程退出码） |
| `profile_settings` | 见下 |

`profile_settings` 常用键：`ide_exe`、`python_executable`、`launch_mode`
（`auto`|`reuse`|`launch`）、`run_hotkey`（默认 `["ctrl","shift","b"]`）、
`isolated_profile`（默认 true）、`user_data_dir`、`extensions_dir`、
`isolated_profile_root`、`manage_tasks_json`（默认 true）、`task_label`、`tasks_file`、
`ide_title`、`launch_timeout_s`（120）、`open_timeout_s`（45）、`ready_delay_s`（2）、
`wait_app_timeout_s`（30）、`interaction_settle_s`、`close_timeout_s`、
`final_exit_settle_s`、`overlap`（`min_ratio`/`placement`/`margin`/`ignore_titles`/
`ignore_classes`）、`keep_ide_open`、`button_map`。`context.ide_exe` 也可直接给。
环境变量：`VSCODE_EXE`（Code.exe）、`VSCODE_TK_PYTHON`（Python）。

## 输出（`out_dir`）

`result.json`、`run.json`、`verification.json`、`fig_<shot>.png`、`raw_ide_*.png`、
`raw_app_*.png`、`raw_overlap_*.png`、`diff_<shot>.png`、`adapter_log.json`、
`_adapter_profile.json`、`_vscode_launch_stdout.log` / `_vscode_launch_stderr.log`。
`result.evidence = {run_json, figures[], verification}`；`result.timings` 记录
`resolve_ms/probe_ms/launch_ms/open_ms/run_ms/interactions_ms/close_ms/final_capture_ms/
review_ms/verify_ms` 与总耗时。失败时 `ok=false`，带 `error_code`、`error`、
非空 `next_actions`（详见 `_DEFAULT_ACTIONS`）与 `details.launch_diagnostics`（若失败在启动）。

主要错误码：`invalid_request`、`ide_not_found`、`ide_launch_blocked_electron`、
`ide_launch_failed`、`ide_window_missing`、`open_file_failed`、`ide_window_mismatch`、
`python_runtime_missing`、`tasks_config_missing`、`scene_config_invalid`、
`interactions_required`、`interaction_target_not_found`、`interaction_no_effect`、
`interaction_unexpected_change`、`run_failed`、`gui_window_not_found`、`overlap_failed`、
`app_not_exited`、`exit_code_unavailable`、`run_exit_nonzero`、`final_capture_failed`、
`visual_check_failed`、`review_mismatch`、`verification_failed`、`adapter_internal_error`。

## 环境限制与 blocker（必读）

- **Low 完整性沙箱无法启动 Electron**：Chromium 需 Medium 及以上完整性。本会话直接
  `Code.exe`（已清 `ELECTRON_RUN_AS_NODE`）在窗口出现前退出 `0x80000003`；加
  `--no-sandbox` 后卡在 `platform_channel.cc:108 Check failed … 拒绝访问 (0x5)`（Mojo 命名
  管道被沙箱拒绝）→ `0xffff7001`。`--user-data-dir` 临时目录、最小 env、explorer /
  `os.startfile` 都一样。`code.cmd --version` 正常 → **不是 VS Code 未安装**。
  适配器对此返回 `ide_launch_blocked_electron`，`next_actions` 指向：普通桌面会话运行 /
  复用已有窗口 / 不要用 `--no-sandbox`、计划任务或提权绕过沙箱。
- **普通桌面会话（Medium+）**：直接启动与复用应可用；但本会话**没有实机验证**，所以
  `candidate`。首次冷启动可能 20–60 秒，建议 `launch_timeout_s=150`、`timeout_s=600`。
- 复用已有窗口时：优先不带隔离参数调用 `--reuse-window --goto` 以命中用户默认 profile
  窗口；若不行再带隔离参数重试（日志 `open_file_attempts`）。跨完整性级别的输入注入
  （UIPI）未在本会话验证。
- Run 依赖 VS Code 内置 task runner（默认 build task），**不依赖 Python 扩展 / F5 调试器**。
  默认 `manage_tasks_json=true` 时会在项目 `.vscode/tasks.json` 临时写入并恢复；若项目已有
  自己的默认 build task，可设 `manage_tasks_json=false` 避免改动。
- 只覆盖 `tk_single_frame_overlap`（Tk 计算器 demo）。非 IDE 软件、其它 Tk 程序不在范围。
- `visual_review` 是 `automatic_pixel_check`（自动像素/几何复核 + 自动 overlap 元数据），
  **不是**人工语义确认。`exit_code` 来自 Win32 `GetExitCodeProcess`（真实 Tk 进程），
  `raw_ide_final_exit.png` 留作人工核对。首份完整报告仍需用户确认（ticket 05/06）。

## 与 ticket 09（PyCharm）的关系

- **没有修改任何 ticket 09 文件**。本适配器通过 `importlib` 加载
  `adapters/pycharm_tk/adapter.py`，复用其软件无关的 glue：请求/源文件/布局/交互步骤
  解析、`derive_steps_from_input`、比例按钮映射、`auto_visual_check`、`build_figures`、
  `_call_script`（调用 `verify.py`/`run_and_capture.py`）、Win32 进程/退出码辅助等；
  并把 09 的 `AdapterError` 重新包装成本适配器的错误类型与 next_actions。
- 新增的 VS Code 特有代码只有：可执行文件/版本探测、环境清理、完整性/启动诊断、
  窗口匹配、隔离 profile 参数、默认 build task 的写入/恢复、VS Code profile 与错误表。
- **建议（未做，需改 09 才可）**：后续把上述通用 glue 抽到
  `adapters/_shared/tk_overlap_common.py`（或 `core` 之外的共享模块），让 09 与 11 都从
  那里导入，去掉 11 对 09 `adapter.py` 的 import 依赖与下划线私有名依赖；本次按指示未改
  09 文件。

## 记忆条目与升级

- 候选记忆：`adapters/vscode_tk/memory-entry.candidate.json`（`status=candidate`，
  `verified=false`，`verified_on=null`，`smoke_tested_on.live_smoke_ran=false`，
  `reference_samples=[]`）。`adapter_dir` / `reference_samples` 已按 builtin 记忆根
  （`screenshot_memory/builtin`）写为 `../../adapters/vscode_tk/...`。
- **本次没有改 `screenshot_memory/builtin/index.json`**（避免与 lead 的统一登记冲突）。
  把 `memory-entry.candidate.json` 去掉 `_comment` 后追加到 `entries` 即可被
  `match_memory("vscode", "tk_single_frame_overlap")` 命中；lead 也可按 ticket 09 的方式
  登记。样例/字段请以 `test_vscode_tk_adapter.py::test_descriptor_demo_profile_and_memory_are_candidate`
  为准。
- 升级条件（ticket 05/06）：在真实 VS Code + Tk 完成实机 smoke（产出标准证据且
  `verify.py --require-review` 通过）并取得首份完整报告的用户确认后，才可从 `candidate`
  升到 `verified`；本会话没有做到，保持 `candidate`。

## 测试

```powershell
$env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
python -m unittest tests.test_vscode_tk_adapter -v
python -m unittest discover -s tests -q
```

新测试覆盖：ticket 01 契约（真实 `run_adapter` 子进程）、参数/失败路径（缺项目、缺
`ide_exe`、缺源文件、bad layout、无交互、requirement 不匹配、直接调用非法 identity、
坏请求 JSON、reuse 无窗口、启动器失败诊断）、设置合并、步骤派生/校验、按钮几何、
版本探测（versioned/flat 布局）、`ELECTRON_RUN_AS_NODE` 等环境清理、完整性标签、启动
失败分类（Low IL / Mojo / 通用 / 窗口缺失）、窗口选择（项目+文件优先、拒绝其它进程/
Chrome/小窗口、title hint）、默认 build task 写入/恢复/不托管校验、Python/Tk 探测、
自动像素复核（通过/空白/遮挡/篡改）、单帧证据 fixture 通过**现有** `verify.py
--require-review`、横向拼接 fixture 被拒、真实 Win32 退出码读取、候选/未 verified 声明。
以上均不需要启动 VS Code；默认套件里 live test 被 skip。

实机 smoke 为 opt-in（默认 skip，需在 **Medium 及以上完整性的普通桌面会话**）：

```powershell
$env:LAB_REPORT_RUN_LIVE_VSCODE_TK="1"
python -m unittest tests.test_vscode_tk_adapter.VscodeTkLiveSmokeTests -v
```

成功后的验收记录要求见 [SMOKE.md](SMOKE.md)（版本、Windows/DPI、Python/Tk、命令、
耗时、证据路径、verify 结果、样张；仍为 candidate 直到 ticket 05/06 用户确认）。
