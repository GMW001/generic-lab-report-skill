# 真实 PyCharm + Tk 单帧重叠 smoke 记录（ticket 09）

- 日期：2026-12-27（Asia/Shanghai）
- 结论：**通过**。真实 PyCharm 2026.2.1 启动、打开 `tk_calculator/main.py`、Shift+F10 Run、
  4 步真实按钮点击、5 张自动单帧重叠图、关窗后真实退出码 0、现有 `verify.py --require-review` 通过；
  `run_adapter` 返回 `ok=true`。
- 状态建议：**candidate**（adapter 级 smoke 通过；按 spec 需首份完整报告经用户确认后才升级 `verified`）。

## 环境

| 项 | 值 |
|---|---|
| OS | Windows 11（`platform.version()` 10.0.26300） |
| 屏幕 / DPI | 2560×1600；DPI 144（150%）；`GetWindowRect` 为物理像素 |
| PyCharm | 2026.2.1，build 262.9437.214；`D:\PyCharm\PyCharm\PyCharm 2026.2.1\bin\pycharm64.exe` |
| Python SDK（PyCharm 项目解释器） | `<PYTHON_ENV>\envs\pytorch\python.exe` — Python 3.10.20，Tk 8.6 |
| 适配器运行时解释器 | `C:\Users\<user>\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe` — Python 3.12.14，Pillow 12.3.0，numpy 2.3.5 |
| 项目 | `adapters/pycharm_tk/demo/tk_calculator`（本次新写；`main.py` + `ui_layout.json` + `adapter_scene.json` + `.idea`） |
| PyCharm 2023.2.1 | 本机未安装、未运行 → 未验证 |

## 实际命令

通过 ticket 01 公共入口 `core.screenshot_adapters.run_adapter` 调用（等价于
`python core/cli.py screenshot-adapter-run --adapter adapters/pycharm_tk/descriptor.json --requirement ... --context ... --out-dir adapters/pycharm_tk/acceptance/smoke_2026-12-27 --timeout-s 600`）：

```python
adapter = json.load(open("adapters/pycharm_tk/descriptor.json", encoding="utf-8"))
adapter["adapter_dir"] = r"<WORKSPACE>\lab-report-skill\adapters\pycharm_tk"
requirement = {"software_id": "pycharm", "scene": "tk_single_frame_overlap",
               "layout": "ide_plus_gui", "part_id": "part_001", "slot": "1.",
               "description": "Tk 计算器 3 + 5 = 8（PyCharm 单帧重叠）"}
context = {
    "project_dir": r"<WORKSPACE>\lab-report-skill\adapters\pycharm_tk\demo\tk_calculator",
    "input_text": "3+5",                       # → 自动派生点击步骤：3, +, 5, =
    "profile_settings": {
        "isolated_profile_root": r"<WORKSPACE>\pycharm_tk_runtime",
        "wait_app_timeout_s": 30.0, "launch_timeout_s": 150.0,
    },
}
result = run_adapter(adapter, requirement, context,
                     r"<WORKSPACE>\lab-report-skill\adapters\pycharm_tk\acceptance\smoke_2026-12-27",
                     timeout_s=600.0, verify_timeout_s=90.0, require_review=True)
```

全程没有调用 CUA / 虚拟桌面；输入是适配器进程内的 Win32 `mouse_event` / `keybd_event`（经
`ide-run-capture/scripts/win_ui.py`），Run 是 `run_and_capture.py` 发 Shift+F10。

## 结果

- `run_adapter`：`ok=true, status="success", error_code=null`，`software_version="2026.2.1 (262.9437.214)"`，
  `os="Windows 11 (10.0.26300)"`，`dpi=144`，`warnings=[]`，总耗时 **188.6 s**。
- 分段耗时（`result.timings.adapter.stages`，ms）：
  `resolve 3, probe 91, launch 149696, open 1202, run 8966, interactions 25782 (4 steps 25780), close 201,
  final_capture 1823, review 314, verify 149, total 188254`。
  **launch 149.7 s 几乎等于当时 `launch_timeout_s=150`**：这是隔离 profile 的首次冷启动+索引；
  标准启动先出现 `Start Failed`（见下）后自动回退。热启动/复用路径本次未单独计时；建议
  `launch_timeout_s>=240`、`--timeout-s 600`。
- 交互：4 步 `input_1_3 → input_2_plus → input_3_5 → result`，均为 `button_map`（由当前客户区 +
  比例布局即时换算，coord 分别 `(710,693) (905,402) (514,547) (905,693)`），`roi=[54,78,756,125]`，
  ROI 容差 diff 均 `changed=true`（changed_pixels 2456 / 981 / 1578 / 2398），`pass=true`。
- 5 张 composite：`start, input_1_3, input_2_plus, input_3_5, result`，全部
  `single_frame=true, composite=false, overlap_confirmed=true, auto_verified=true,
  app_above_ide=true, obstructions=[], overlap_ratio=0.9442, min_ratio=0.5`，
  `sha256==source_frame_sha256`，`source_frame` 与图字节相同。
- 退出码：Tk 窗口 pid 46116，image `<PYTHON_ENV>\envs\pytorch\python.exe`，
  `run.exit_code=0, exit_code_observed=true, exit_code_source="win32_process_exit"`
  （Win32 `GetExitCodeProcess`）。`raw_ide_final_exit.png` 的 Run 面板也可读到
  “进程已结束，退出代码为 0”。
- `verify.py --require-review`：`verification.json` → `ok=true, errors=[], warnings=[]`；
  checks 全 true：`raw_captures_present, overlap_single_frame_confirmed, composites_present,
  exit_code_zero_and_observed, gui_interactions_verified, cleanup_acknowledged`；
  summary：`raw_ide=6, raw_app=5, composites=5, overlap_single_frame=5, interactions=4`。
- `visual_review`：自动像素/几何复核（`review_type="automatic_pixel_check"`, `human_reviewed=false`）：
  `reviewed=true, code_visible=true, gui_visible=true, overlap_confirmed=true`；
  主图 app 区域 std 82.1/range 255（77556 采样），IDE 暴露区域 std 31.6/range 238.7，
  exposed_ratio=0.7756。**这是自动复核，不是人工语义确认**。
- 人工查看（本次由实现工程师用图片查看，不是 CUA）：
  - `fig_result.png`（2129×1459）：Tk 窗口叠在 PyCharm 上，显示区为 **`3 + 5 = 8`**；
    下方 PyCharm 编辑器可见 `main.py` 源码；Run 面板可见
    `[tk_calculator] 3 -> 3`、`+ -> 3 +`、`5 -> 3 + 5`、`= -> 3 + 5 = 8`。
  - `raw_ide_final_exit.png`（2100×1468）：关窗后的 PyCharm，Run 面板显示
    `[tk_calculator] 窗口关闭，进程退出代码 0` 与 `进程已结束，退出代码为 0`。
- 证据目录：[`acceptance/smoke_2026-12-27/`](acceptance/smoke_2026-12-27/)
  关键文件：`fig_result.png`、`raw_ide_final_exit.png`、`raw_app_result.png`、`run.json`、
  `verification.json`、`result.json`、`adapter_log.json`、`diff_*.png`、`raw_*`（5 状态 + final）、
  `_adapter_request.json`、`_adapter_profile.json`、`capture_*.json`。

## 环境限制与过程中发现

1. **默认配置目录下 PyCharm 启动失败（本会话沙箱限制）**：直接 `pycharm64.exe <project> <file>` 弹出
   “Start Failed”，堆栈为 `java.net.SocketException: Permission denied: bind` →
   `DirectoryLock.tryListen`。原因是当前 DSH 会话的沙箱只允许 AF_UNIX bind 在 workspace / 会话 temp，
   不允许 `%APPDATA%\JetBrains` / `%LOCALAPPDATA%\JetBrains`。普通桌面会话不受此限。
   - 适配器的处理：`startup_probe_timeout_s` 内检测 `Start Failed` → 关闭对话框 → 自动回退到
     **隔离 profile**：把本机 `%APPDATA%\JetBrains\PyCharm2026.2` 的 `options/`、`pycharm.key`、
     `disabled_plugins.txt`、`bundled_plugins.txt` 复制到
     `profile_settings.isolated_profile_root`（本次 `<WORKSPACE>\pycharm_tk_runtime`），
     写 `idea.properties`（`idea.config.path/system.path/log.path/plugins.path`），用
     `PYCHARM_PROPERTIES` 启动。**不改用户原配置**。日志 `adapter_log.json.launch_attempts` 记录了
     标准启动 `start_failed` 与 `isolated_profile_fallback`；成功窗口标题 `tk_calculator – main.py`，
     `open_file=null`（项目+文件由启动参数直接打开）。
   - 在普通桌面会话中，标准启动成功就不会走隔离回退；如已有 PyCharm + 项目窗口则直接复用。
2. `demo` 里曾放 `README.md` 时，PyCharm 首次会默认打开 README 使标题为 `tk_calculator – README.md`；
   已把 demo 说明移到本 README，避免污染标题确认（适配器要求标题同时含项目名+`main.py` 才发 Run 热键）。
3. 首次运行 `input_text="3+5"` 自动派生步骤被采纳（`interactions_source="derived_from_input_text"`）；
   场景默认 `adapter_scene.json` 步骤存在但本次未用到。
4. 本项目 `.idea/misc.xml` 的 SDK 指向本机 `<PYTHON_ENV>\envs\pytorch`；换机器可传
   `profile_settings.python_sdk` + `update_project_sdk=true`（改写 `misc.xml`）或手工改 SDK。

## 未验证 / 未做

- PyCharm 2023.2.1 及其它版本、其它 DPI/分辨率、macOS/Linux：未运行。
- 普通桌面会话的标准启动路径成功案例未在本次会话重新验证（本会话只能走隔离回退）；`reuse` 已有窗口路径
  与热启动耗时也未单独测量。
- 任意 Tk 程序/画布 demo：未做；仅验证自带 `tk_calculator`。
- 没有运行完整的“首份报告 → 用户确认 → candidate→verified”流程（ticket 05/06/12）；因此状态保持 candidate。
- `test_pycharm_tk_adapter.py` 的 live smoke 测试默认 skip；本次真实运行由上面的 `run_adapter` 脚本驱动完成
  （同一 descriptor/requirement/context），证据已归档到 `acceptance/`。
- 全量 `python -m unittest discover -s tests -q`：本报告撰写时正在后台运行；最终汇报会给结果。
