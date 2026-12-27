# VS Code + Tk 单帧重叠 — 实机 smoke 记录（ticket 11）

**结论（2026-12-27）：实机 smoke 未完成，状态保持 `candidate`，`verified=false`。**
本会话（DSH 工具 shell）是 **Low 完整性级别**，Electron/Chromium 无法启动：VS Code 进程在
窗口出现前即退出，或（加 `--no-sandbox` 时）卡在 Mojo 命名管道拒绝访问。没有产生任何真实
截图或通过门禁的证据，也没有 acceptance 样张。完整诊断原文保存在
[`acceptance/blocked_2026-12-27/`](acceptance/blocked_2026-12-27/diagnostics.json)。

> 不是“VS Code 未安装/不可用”：`code.cmd --version` 正常输出 `1.127.0`（见下）。
> 没有出现任何 VS Code 信任/登录/权限/更新弹窗；没有可归因于 VS Code 的窗口。

## 1. 探测到的环境（实测）

| 项 | 值 |
| --- | --- |
| 日期 | 2026-12-27 |
| OS | Windows 11 `10.0.26300`（`platform.system/release` 记录为 `Windows 11 (10.0.26300)`） |
| 屏幕 | 2560 × 1600 |
| DPI | 144（适配器 `GetDpiForSystem`；`GetDpiForWindow` 在窗口出现后会再校正；直接 pwsh 探测可能因 DPI 虚拟化显示 96） |
| 完整性级别 | **low**（`GetTokenInformation(TokenIntegrityLevel)` RID `0x1000`；`whoami /groups` → `Mandatory Label\Low Mandatory Level`） |
| 会话 | Session 6（控制台交互桌面，未锁屏） |
| VS Code | **1.127.0**，commit `4fe60c8b1cdac1c4c174f2fb180d0d758272d713`，release 2026-06-30；`D:\C\Microsoft VS Code\Code.exe`；versioned 布局（`4fe60c8b1c/resources/app/product.json`）；适配器自动探测到（`resolved_from=auto`） |
| VS Code CLI | `D:\C\Microsoft VS Code\bin\code.cmd --version` → `1.127.0 / 4fe60c8b1c… / x64`，exit 0 |
| Python | 3.12.14（`C:\Users\<user>\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`） |
| Tk | 8.6（`tkinter.TkVersion`；import 成功） |
| Pillow / numpy | 12.3.0 / 2.3.5 |
| 继承的环境变量 | `ELECTRON_RUN_AS_NODE=1`（已由适配器 `sanitize_launch_env()` 清除；清除后仍失败，见下） |

环境变量清理本身已实现并有单测；它**不是**本会话的根因。根因是 Low 完整性/沙箱限制。

## 2. 启动尝试与失败诊断（逐条实测）

| # | 尝试（均已先清 `ELECTRON_RUN_AS_NODE` 等） | 结果 |
| --- | --- | --- |
| 1 | `Code.exe --version`，干净 env | exit `0x80000003`（2147483651），stderr 空，无日志、无窗口 |
| 2 | 最小 env、`--user-data-dir <TEMP>/…` 隔离目录、`--disable-workspace-trust` | 同样 `0x80000003`；隔离目录都未创建 |
| 3 | `--no-sandbox` | exit `0xffff7001`（4294930433）；stderr：`OpenProcess: 拒绝访问 (0x5)` → `FATAL:mojo\public\cpp\platform\platform_channel.cc:108 Check failed: . : 拒绝访问 (0x5)` → crashpad `crash server failed to launch, self-terminating` |
| 4 | `--no-sandbox --disable-gpu` / `--in-process-gpu` | 同 #3（`0xffff7001`） |
| 5 | `--no-sandbox --single-process`（25s 超时） | 挂起 25s，无窗口；探针超时后结束进程 |
| 6 | `os.startfile`（ShellExecute）/ `explorer.exe Code.exe …` | 无 Code.exe 进程、无窗口；ShellExecute 仍继承低完整性 |
| 7 | 通过 ticket 01 统一入口真实运行适配器（demo 项目，`input_text=3+5`） | ~1.53s 返回 `ok=false`，`error_code=ide_launch_blocked_electron`，`next_actions=[run_in_normal_desktop_session, reuse_existing_window, do_not_bypass_sandbox]`；无 `run.json`/图片/`verification.json` |

**解释**：Chromium/Electron 需要 Medium 及以上完整性；Low IL 下在窗口出现前触发
`STATUS_BREAKPOINT`（`0x80000003`）。`--no-sandbox` 可越过完整性检查，但 Electron Mojo
依赖命名管道，而本会话沙箱禁止命名管道 → `platform_channel.cc` 检查失败（`0x5`）。
`--user-data-dir` 隔离、清理环境变量、explorer/ShellExecute 都不能改变这一点。
未使用 `--no-sandbox`、计划任务、提权或修改用户设置来绕过会话沙箱（也不应该）。

**弹窗**：没有出现 VS Code 窗口或任何信任/登录/权限/更新对话框。适配器没有向任何已有
桌面窗口发送输入（桌面枚举里只有用户原有的 Chrome/Edge/WorkBuddy/Nahimic 等窗口）。

**耗时**：统一入口失败尝试 `elapsed_s=1.529`（wrapper 总 1525 ms；adapter 1354 ms：
resolve 2 ms + probe 161 ms + launch 约 1.2 s 等待/退出判定）。失败尝试没有达到抓图阶段。

## 3. 已保存的诊断证据（本目录）

- `acceptance/blocked_2026-12-27/diagnostics.json` — 环境、版本、每项探针的命令/退出码/
  stderr 原文、结论、未完成清单、next_actions。
- `acceptance/blocked_2026-12-27/attempt_summary.json` — 统一入口实跑失败的摘要（耗时、
  error_code、next_actions、launch_diagnostics、文件列表）。
- `acceptance/blocked_2026-12-27/runner_result.json` — `run_adapter()` 返回的标准失败结果
  （wrapper 层；`details.adapter.launch_diagnostics` 在其中）。
- `acceptance/blocked_2026-12-27/launch_attempt/` — 适配器进程原始 `result.json`、
  `adapter_log.json`、`_adapter_request.json`、空的 `_vscode_launch_stdout.log`/
  `_vscode_launch_stderr.log`（直接启动均为空 stderr，与探针一致）。
- 这些是**失败诊断**，不是 smoke 证据：没有 `fig_*.png`、没有 `raw_*.png`、没有 `run.json`、
  没有 `verification.json`、没有 `exit_code=0`、没有 acceptance 样张。

成功后**必须**记录（本次未做到，故留空，不得伪造）：
- VS Code 版本/commit、Windows 版本、DPI/屏幕、Python/Tk 版本、完整性级别；
- 运行命令/统一入口参数、各阶段耗时与总耗时；
- 输出证据路径（`fig_result.png`、`raw_ide_final_exit.png`、`run.json`、`verification.json`、
  `result.json`）、`verify.py --require-review` 结果、`run.exit_code=0` 且
  `exit_code_observed=true`、`exit_code_source=win32_process_exit`；
- acceptance 样张（`fig_result.png` 等关键图，勿过大）与 `memory-entry.candidate.json` 的
  `reference_samples` 相对路径；版本兼容性/已知限制；仍保持 candidate，直到 ticket 05/06
  首份完整报告用户确认后再升级 verified。

## 4. 如何在普通桌面会话完成实机 smoke（下一步）

前提：**Medium 及以上完整性**的交互式桌面会话（普通终端/桌面启动，而非 DSH 低完整性
工具 shell），本机已安装 VS Code 1.127.0 与带 Tk 8.6 的 Python。

```powershell
# 1) 确认不在 Low 完整性沙箱：whoami /groups 应显示 Medium Mandatory Level 或更高
cd <repo>\lab-report-skill
$env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"

# 2) opt-in live smoke（真实启动/复用 VS Code → Ctrl+Shift+B → Tk → 点击 → 单帧重叠 → verify）
$env:LAB_REPORT_RUN_LIVE_VSCODE_TK="1"
python -m unittest tests.test_vscode_tk_adapter.VscodeTkLiveSmokeTests -v

# 或直接经统一入口：
#   run_adapter(descriptor, requirement, {"project_dir": ".../demo/tk_calculator",
#               "input_text": "3+5"}, out_dir, timeout_s=600.0, require_review=True)
```

成功后把新证据（建议选 `fig_result.png`、`raw_ide_final_exit.png`、`run.json`、`verification.json`、
`result.json`，控制大小）放到 `adapters/vscode_tk/acceptance/smoke_<YYYY-MM-DD>/`，更新本文件
与 `memory-entry.candidate.json` 的 `reference_samples`/`smoke_tested_on`，并运行现有
`verify.py --manifest run.json --require-review` 复核。仍为 `candidate`，按 ticket 05/06
在完整报告用户确认后才升级 `verified`。若复用已有窗口路径被 UIPI 挡住，请直接在普通
会话运行适配器（由它自己启动 VS Code）。

## 5. 本次做过的边界确认

- 没有修改用户原设置/原 profile：隔离 profile 只用 `--user-data-dir`/`--extensions-dir`
  指向 `%TEMP%/vscode_tk_adapter_profile`（失败发生在创建窗口前；目录由适配器准备）；
  未改 `%APPDATA%/Code`、未改 `~/.vscode/settings.json`。
- 失败发生在启动阶段，未进入 Run/tasks 阶段：demo 自带的 `.vscode/tasks.json` 保持仓库原样，未被改写或恢复动作触碰。
- 没有使用 Agent CUA；没有修改 09/PyCharm 文件、`core/*`、`integrations/*`、spec、tickets
  或既有测试。
- 适配器保持 `candidate`、`verified_on=null`、`reference_samples=[]`；不宣称
  `verified`/已实机验收。
