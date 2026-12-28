# pycharm_tk — PyCharm + Tk 单帧重叠适配器（ticket 09）

一条 `run_adapter` 调用完成 **启动/复用 PyCharm → 打开项目与源文件 → Run → 真实按钮交互 →
自动单帧重叠抓图 → 关闭 Tk → 观察真实进程退出码 → 现有 verify.py 门禁 → 标准证据**。
常规运行不调用 CUA / 虚拟桌面，也不复制底层窗口归一化/校验逻辑（复用
`integrations/ide-run-capture` 的 `run_and_capture.py`、`overlap_capture.py`、`win_ui.py`、
`target_locator.py`、`open_file.py`、`verify.py`）。

- 状态：**candidate**（真实 smoke 已通过；按 spec 需首份完整报告经用户确认后才可升级 `verified`）。
- 实机 smoke 记录：[SMOKE.md](SMOKE.md)；证据：[acceptance/smoke_2026-12-27/](acceptance/smoke_2026-12-27/)。
- 已实机验证环境：PyCharm 2026.2.1 (262.9437.214) / Windows 11 (10.0.26300) / 2560×1600 @ 150% (DPI 144) /
  SDK `<PYTHON_ENV>\envs\pytorch`（Python 3.10.20，Tk 8.6）。**PyCharm 2023.2.1 未运行，不得标 verified。**

## 文件

| 文件 | 说明 |
|---|---|
| [`adapter.py`](adapter.py) | 适配器入口（ticket 01 脚本契约）；编排 + 必要胶水 |
| [`descriptor.json`](descriptor.json) | `run_adapter` 适配器描述符（直接传给 `screenshot-adapter-run --adapter`） |
| [`memory-entry.candidate.json`](memory-entry.candidate.json) | 候选记忆条目（供 Lead 写入截图记忆 `index.json`，status=candidate） |
| [`pycharm_profile.json`](pycharm_profile.json) | IDE profile 默认值（`run_and_capture` 用；运行时补 `ide_exe`/`app_titles`/`ide_title`） |
| [`demo/tk_calculator/`](demo/tk_calculator/) | 真实验收演示项目：Tk 计算器（3 个数字/运算符按钮 + `=` + 多状态显示） |
| [`demo/tk_calculator/main.py`](demo/tk_calculator/main.py) | 计算器：`3 → + → 5 → =` 显示 `3 + 5 = 8`；点“退出”/关窗后退出码 0 |
| [`demo/tk_calculator/ui_layout.json`](demo/tk_calculator/ui_layout.json) | 显示区 + 4×4 按钮的**比例布局**（demo 与适配器共用同一份） |
| [`demo/tk_calculator/adapter_scene.json`](demo/tk_calculator/adapter_scene.json) | 场景默认 `app_titles` / `primary_shot` / `interactions` |
| [`demo/tk_calculator/.idea/`](demo/tk_calculator/.idea/) | 最小 PyCharm 项目配置（`misc.xml` 指向本机已注册 SDK） |
| [`acceptance/smoke_2026-12-27/`](acceptance/smoke_2026-12-27/) | 真实 smoke 完整证据（run.json、5 张 fig、verification.json、result.json、adapter_log.json） |
| [`SMOKE.md`](SMOKE.md) | 真实运行记录：版本、命令、耗时、证据、未验证点 |
| [`../../tests/test_pycharm_tk_adapter.py`](../../tests/test_pycharm_tk_adapter.py) | 24 个自动测试（无桌面即可跑；1 个 live smoke 默认 skip） |

## 直接运行（ticket 01 CLI）

从仓库根目录：

```powershell
# requirement.json  例：{"software_id":"pycharm","scene":"tk_single_frame_overlap","layout":"ide_plus_gui","slot":"1.","part_id":"part_001","description":"计算器 3+5=8"}
# context.json      例见下
python core/cli.py screenshot-adapter-run ^
  --adapter adapters/pycharm_tk/descriptor.json ^
  --requirement requirement.json ^
  --context context.json ^
  --out-dir evidence/pycharm_tk ^
  --timeout-s 600
```

`context.json`（演示项目）：

```json
{
  "project_dir": "<WORKSPACE>/lab-report-skill/adapters/pycharm_tk/demo/tk_calculator",
  "input_text": "3+5",
  "profile_settings": {
    "wait_app_timeout_s": 30,
    "launch_timeout_s": 240
  }
}
```

- **首次冷启动/首次索引可能 60–150 秒**（本次 smoke 的隔离 profile 冷启动耗时 149.7 s，几乎触及当时
  `launch_timeout_s=150`）；`run_adapter` 默认 `timeout_s=300` 偏紧，建议 `--timeout-s 600` 并给
  `launch_timeout_s` ≥ 240。已有 PyCharm 窗口并已打开项目时会走复用路径（更快，本次未单独计时）。
- `adapter_dir` 在 `descriptor.json` 里写的是相对仓库根 `adapters/pycharm_tk`。若 cwd 不是仓库根，
  复制描述符并把 `adapter_dir` 改成绝对路径（或直接用 `run_adapter` 传 dict 覆盖）。
- 也可用 Python API：`core.screenshot_adapters.run_adapter(descriptor, requirement, context, out_dir, timeout_s=600)`。

已知默认配置目录会出现 Start Failed，且已有可用的隔离配置时，可传
`profile_settings.launch_profile="isolated"` 和独立可写的 `isolated_profile_root`，
跳过标准启动尝试；已打开正确项目仍优先复用。默认 `standard` 保持原回退行为。
隔离目录与认证/SDK 仍须可用；这不是对冷启动索引耗时的承诺。

## 参数（requirement / context）

`requirement` 需与适配器声明一致：`software_id=pycharm`、`scene=tk_single_frame_overlap`、
`layout=ide_plus_gui`（`adapter_id` 可带可不带；带了必须是 `pycharm.tk_single_frame_overlap`）。

| context 字段 | 必填 | 说明 |
|---|---|---|
| `project_dir` | 是 | PyCharm 项目目录（不能是 `.py` 文件） |
| `source_files` | 否 | 项目内源文件数组；默认 `main.py`；每个文件记录 SHA-256 写入 run.json |
| `entry_file` | 否 | 要在 PyCharm 打开并 Run 的文件；默认首个源文件 / `main.py` |
| `input_text` | 否 | 演示计算器可由 `ui_layout.json` 自动派生点击步骤（`"3+5"` → 点击 3、+、5、=） |
| `interaction_steps` | 否 | 步骤数组；优先于 `input_text`/场景默认。`{shot,label,clicks:[按钮名],keys:[],type_text,expect_change,roi,ignore,sleep}`；`clicks` 支持 button_map 名、`{by:relative/absolute/template/...}` |
| `interactions_file` | 否 | 步骤 JSON 文件 |
| `app_titles` | 否 | Tk 窗口标题片段数组；默认取 `<project_dir>/adapter_scene.json` |
| `profile_settings` | 否 | `ide_exe`、`python_sdk`（+`update_project_sdk`）、`launch_timeout_s`、`open_timeout_s`、`wait_app_timeout_s`、`overlap`、`isolated_profile_fallback`、`isolated_profile_root`、`keep_ide_open` 等 |
| `review` | 否 | 人工/Agent 看图后的 `{reviewed,code_visible,gui_visible,exit_code,reviewer,human_reviewed}`；`exit_code` 必须等于观察到的真实进程退出码 |
| `scene_config` | 否 | 场景配置路径，默认 `<project_dir>/adapter_scene.json` |
| `output_dir` | — | 由 runner 强制为 `--out-dir`（传入值被忽略） |

`clicks` 用按钮名时，适配器用**当前 Tk 窗口客户区** + `ui_layout.json` 的比例布局即时换算屏幕坐标，
不写死 DPI 像素；`roi` 默认取显示区。换项目时提供自己的 `adapter_scene.json` / `ui_layout.json`。

## 流程与证据

1. 解析 request/context → 选 PyCharm（`profile_settings.ide_exe`/`PYCHARM_EXE`/常见路径）→ 读 `product-info.json` 版本。
2. 复用已有项目窗口，或启动 `pycharm64.exe <project> <file>`；标题必须同时含项目名+文件名才发 Run 热键。
   - 受限沙箱里默认 `%APPDATA%/%LOCALAPPDATA%` 无法承载 PyCharm 的 AF_UNIX 目录锁（出现 `Start Failed`）；
     适配器检测后自动回退：把本机 `options/`、`pycharm.key` 等复制到临时隔离目录，用
     `PYCHARM_PROPERTIES` 重定向 config/system/log（**不改用户原 profile**）。普通桌面优先标准启动。
3. `run_and_capture.py --no-open-file` 发 `Shift+F10`→等 Tk 窗口→抓 `raw_ide_start`、`raw_app_start`、自动单帧 `fig_start`。
4. 逐步交互：`win_ui.click_screen`（真实 `mouse_event`）或按键；每步 `run_and_capture --capture-only --wait-stable`
   → 自动重叠 `fig_<shot>.png` + ROI 容差 diff `diff_<shot>.png`；变化未达阈值即失败（绝不静默继续）。
5. `WM_CLOSE` 关 Tk → 用窗口所属 PID 的 Win32 `GetExitCodeProcess` 读**真实退出码**（本次 0；进程
   `<PYTHON_ENV>\envs\pytorch\python.exe`）→ 关窗后抓 `raw_ide_final_exit.png`（Run 面板可见
   “进程已结束，退出代码为 0”）。
6. 自动像素/几何复核（`auto_visual_check`）：全部 composite 必须 `single_frame=true/composite=false/
   overlap_confirmed=true/auto_verified=true`、`app_above_ide=true`、`obstructions=[]`、`overlap_ratio>=min_ratio`、
   图与 `source_frame` 字节一致；主图 app 区域/IDE 暴露区域非空白（记录 std/range/exposed_ratio）。
   通过后写 `visual_review`（`review_type=automatic_pixel_check`，`human_reviewed=false`，
   `human_spot_check_recommended=true`）——**这只是自动复核，不是人工语义确认**。
7. 写 run.json（interactions/exit_code/cleanup/workflow），调用现有 `verify.py --require-review`；通过才 `ok=true`。

结果：`result.json` + `run.json` + `verification.json` + `fig_<shot>.png`/`raw_*`/`diff_*` + `adapter_log.json`。
`evidence.figures` 含**所有状态**的 composite（`start`、`input_1_3`、`input_2_plus`、`input_3_5`、`result`）；
报告图位请取 `shot=="result"`（run.json `workflow.primary_figure == "fig_result.png"`），多状态图保留为交互证据。
`bundle_evidence` 建议 spec：

```json
{"slot":"1.","part_id":"part_001","run_json":"acceptance/smoke_2026-12-27/run.json",
 "composite":"acceptance/smoke_2026-12-27/fig_result.png",
 "raw_ide":"acceptance/smoke_2026-12-27/raw_ide_final_exit.png",
 "raw_app":"acceptance/smoke_2026-12-27/raw_app_result.png"}
```

## 接入记忆 / 注册方式（Lead 负责写入）

`core/screenshot_memory.resolve_adapter_descriptor(entry)` 会把相对路径按**记忆根**解析。内置记忆根
`<repo>/screenshot_memory/builtin/` 下可直接使用 [`memory-entry.candidate.json`](memory-entry.candidate.json)：
`adapter_dir="../../../adapters/pycharm_tk"`、`entry="adapter.py"`；
`reference_samples=["../../../adapters/pycharm_tk/acceptance/smoke_2026-12-27/fig_result.png"]`。
若放入 shared/local 根，请按新根调整这两个相对路径（或本地根用绝对路径）。条目要点：

```json
{
  "adapter_id": "pycharm.tk_single_frame_overlap", "adapter_kind": "script",
  "software_id": "pycharm", "software_label": "PyCharm",
  "scene": "tk_single_frame_overlap", "scene_label": "PyCharm + Tk 单帧重叠（计算器多状态点击）",
  "layout": "ide_plus_gui", "version": "0.1.0", "status": "candidate",
  "verified_at": null, "verified_on": null,
  "entry": "adapter.py", "adapter_dir": "../../../adapters/pycharm_tk",
  "reference_samples": ["../../../adapters/pycharm_tk/acceptance/smoke_2026-12-27/fig_result.png"],
  "known_limitations": ["仅 PyCharm 2026.2.1 实机验证", "visual_review 为自动像素/几何复核", "..."],
  "smoke_tested_on": {"software_version": "2026.2.1 (262.9437.214)", "os": "Windows 11", "dpi": 144}
}
```

**升级条件**：本次仅为 adapter 级实机 smoke，建议保持 `candidate`；按 ticket 05/06 在首份完整报告
经用户明确确认后，再写 `verified_at` / `verified_on` 并升级 `verified`。本次未改 `core/*`、记忆索引或 CLI。

## 失败与 next_actions（结构化，不降级）

`ok=false` + `error_code` + `error` + 非空 `next_actions`，并保留已有证据/`adapter_log.json`：

| error_code | 触发 |
|---|---|
| `project_not_found` / `source_file_not_found` / `interactions_required` / `scene_config_invalid` | 请求/场景不完整 |
| `ide_not_found` / `ide_launch_failed` / `ide_window_missing` / `ide_window_mismatch` | PyCharm 缺失、启动失败/超时、窗口项目不符 |
| `open_file_failed` | 项目/文件无法打开或标题确认不了（信任对话框等） |
| `run_failed` / `gui_window_not_found` | Shift+F10/初始抓图失败、Tk 窗口未出现 |
| `overlap_failed` | 自动单帧重叠门禁失败（`overlap_error_*.json` 留现场）；**不会横向拼接降级** |
| `interaction_target_not_found` / `interaction_no_effect` / `interaction_unexpected_change` | 点击目标/ROI diff 未通过 |
| `app_not_exited` / `exit_code_unavailable` / `run_exit_nonzero` | 真实退出码不可得或非 0 |
| `final_capture_failed` / `visual_check_failed` / `review_mismatch` / `verification_failed` | 最终截图/自动复核/人工 review 不一致/verify 未过 |

## 测试

```powershell
$py = "C:\Users\<user>\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
& $py -m unittest discover -s tests -p test_pycharm_tk_adapter.py -v
# 可选真实 smoke（默认 skip；需要可交互 Windows 桌面 + PyCharm + 可用 SDK）：
$env:LAB_REPORT_RUN_LIVE_PYCHARM_TK = "1"
& $py -m unittest discover -s tests -p test_pycharm_tk_adapter.py -v
```

默认套件不依赖桌面（24 tests：23 pass + 1 live skip）；失败路径通过真实 `run_adapter` 子进程验证。
真实 smoke 本次另用 `run_adapter(..., timeout_s=600, require_review=True)` 跑通，证据见 `acceptance/`。

## 已知限制

- 只验证了 **PyCharm 2026.2.1 / Windows 11 / DPI 144 / Python 3.10.20 + Tk 8.6**；其它版本（含 2023.2.1）
  未运行，适配器会对非 2026.2.1 版本加 warning，不得据此标 verified。
- 仅 `tk_single_frame_overlap` 场景（Tk 计算器 demo）；不是任意 Tk 程序/任意 IDE 的通用适配器。
- 依赖交互式桌面同权限会话；锁屏/服务会话/管理员 IDE 可能失败。`keys`/`type_text` 会动剪贴板（本次未用）。
- 自动 `visual_review` 不验证语义（如“显示 3+5=8”）；本次已人工查看 `fig_result.png` 与
  `raw_ide_final_exit.png` 确认（见 SMOKE.md），但正式报告仍需用户确认门。
- 退出码来自 Tk 窗口进程的 Win32 `GetExitCodeProcess`（真实运行结果），非 OCR；`raw_ide_final_exit.png`
  同步留存 Run 面板截图作人工核对。
- 本次 smoke 冷启动耗时 149.7 s（隔离 profile 首次启动/索引），后续热启动/复用耗时未单独测量；
  总耗时 188.6 s。默认 `timeout_s=300` 偏紧。
