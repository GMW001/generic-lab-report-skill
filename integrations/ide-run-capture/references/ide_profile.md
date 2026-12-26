# IDE profile：通用 IDE 接入方法

`ide-run-capture` 的窗口捕获、DPI 修正、聚焦、点击、合成、证据门禁都不绑定 PyCharm。不同 IDE 的差异集中在 **IDE profile（也就是 recipe JSON）**；换 IDE 只换 profile，不改 `gui-workflow.py` / 报告 skill。

## 字段

```json
{
  "name": "my_ide_gui",
  "kind": "gui",
  "layout": "ide_plus_gui",
  "ide_kind": "vscode",
  "ide_label": "VS Code",
  "verified": false,
  "verified_on": "NOT YET VERIFIED",
  "ide_exe": "code.cmd",
  "open_method": "launch_args",
  "open_args": ["--reuse-window", "{file}"],
  "ide_title": ["{project_name}", "Visual Studio Code"],
  "run_hotkey": ["ctrl", "f5"],
  "wait_after_run_s": 2.5,
  "settle_s": 1.0,
  "wait_new_window": true,
  "app_titles": [],
  "capture": {"ide": true, "app": true},
  "button_map": {}
}
```

| 字段 | 含义 |
|---|---|
| `ide_kind` / `ide_label` | 仅标识与文案；报告证据门禁不依赖具体 IDE |
| `ide_exe` | 可执行文件/启动器；可被 `--ide-exe` 覆盖 |
| `open_method` | `launch_args`（默认，命令行开项目/文件）或 `goto_file`（需要 IDE 自己的快捷搜索浮层；当前验证为 PyCharm 流程） |
| `open_args` | 启动参数模板，支持 `{project}` `{project_name}` `{file}` `{file_name}`；非 PyCharm profile 必须显式填写 |
| `ide_title` | 字符串或数组；IDE 主窗口应匹配的标题片段，支持占位符；用于从所有可见窗口找到 IDE |
| `run_hotkey` | 在该 IDE 中 Run 当前文件的快捷键；**必填**，无通用默认值 |
| `app_titles` | 运行后出现的 GUI 结果窗口标题片段；若为空，需 `wait_new_window: true` |
| `wait_new_window` | 无固定标题时，等第一个新的非 IDE 可见窗口 |
| `button_map` | `{按钮名: [dx,dy]}`，dx/dy 相对 app 窗口 rect 左上角的**物理像素**；每台机器/DPI/字号要校准 |
| `verified` | 是否已在该 IDE/版本上实机走通过整个链路；未验证务必 `false` |
| `overlap` | 可选：自动单帧重叠配置 `{min_ratio, placement, margin, ignore_titles, ignore_classes}`；默认 `min_ratio=0.5, placement=auto`，与 IDE 种类无关 |

## 三种打开方式

1. **`launch_args`（推荐）**：已有/新开 IDE 都通过 `[ide_exe] + open_args` 打开项目+文件，等待窗口标题出现文件名。
   - PyCharm 2026.2.1：`["{project}", "{file}"]`（已验证）
   - PyCharm 2023.2.1：同上（记录中约 12s 打开；Go to File 浮层不可靠，改用此法）
   - VS Code 示例：`["--reuse-window", "{file}"]`（未实机验证）
2. **`goto_file`**：PyCharm 的 `Ctrl+Shift+N` 浮层流程；2023.2.1 曾枚举不到，默认不优先。
3. **CUA 手动打开**：profile 不提供 open_args 时，由 Agent 用 CUA 打开项目/文件；`gui-workflow` 需要已有项目窗口；打开后继续后续抓图或手动分步。

## 通用方法的关键点

- **不要硬编码 IDE**：`gui-workflow` / `open_file` / `probe_env` / `run_and_capture` 的 IDE 相关行为全部读 profile；报告层只认 `raw_ide`、`raw_app`、`composite` 与 evidence index。
- **窗口匹配**：profile 的 `ide_title` 需要能唯一匹配该 IDE 主窗口；VS Code/CLion 多窗口时，优先把 `{project_name}` 放在 `ide_title` 第一项，并确保项目窗口在前台。
- **Run**：不同 IDE 的快捷键不同（PyCharm `Shift+F10`；VS Code 常见 `Ctrl+F5` 但受 keymap 影响）；必须先用 `--dry-run`/人工确认。
- **GUI 结果窗口**：`app_titles` 优先；没有固定标题时 `wait_new_window` 可能误匹配桌面弹窗（CBS 错误、通知等）；一旦误匹配，填真实标题或加 `--app-title`。
- **按钮映射**：`button_map` 不是跨机器通用常量；根据目标窗口的实拍和 DPI 校准；键盘输入到 Tk Entry 失败时优先真实鼠标点击控件，并用单次点击后 SHA 变化验证。
- **权限链**：如果 IDE 是从受限 agent shell 启动的，Run 可能 `exit code 5 / Permission denied`；用 CUA `open_app` 独立桌面会话启动/重启 IDE。`probe_env.py --profile ... --python <目标解释器>` 会输出 `permission_probe`。
- **Electron IDE（VS Code/Cursor 等）环境变量**：agent/DSH shell 可能继承 `ELECTRON_RUN_AS_NODE=1`；直接启动 Electron IDE 会被当 Node（`bad option: --reuse-window` / `Cannot find module`）。`open_file` / `gui-workflow` 的 `launch_env()` 会清除 `ELECTRON_RUN_AS_NODE / ELECTRON_NO_ASAR / VSCODE_DEV`；`probe_env` 检测到会 warning 并给 `unset_electron_node_mode`。若当前 DSH 会话的沙箱仍拒绝 Electron 子进程（例如 `mojo ... Check failed: 拒绝访问`），从桌面正常启动 VS Code 并打开项目，再运行 `gui-workflow`；不要据此声称 profile 已验证。
- **验证边界**：`verified:true` 只代表该 profile 在对应 IDE/版本上做过实机冒烟；`verified:false` 只能 dry-run/小步骤试探，不得说已支持。
- **GUI 重叠（ide_plus_gui）**：不再由 Agent 手工“不切窗口”保证；`overlap_capture.py` 自动按 z-order 重排 IDE→app、压住遮挡、校验覆盖率并裁单帧。profile 的 `overlap` 可调 `min_ratio` / `placement` / `margin` / `ignore_titles` / `ignore_classes`；`placement=preserve` 不移动窗口，重叠不足直接失败。全屏/第二屏/管理员 UIAccess 置顶窗可能无法重叠，会明确失败。

## 加一个新 IDE 的流程

1. 复制 `recipes/ide_profile.template.json` 为 `recipes/<ide>_gui.example.json`，`verified:false`；
2. 填 `ide_exe`、`open_args`、`ide_title`、`run_hotkey`、`app_titles`/`wait_new_window`；
3. 先用 `python scripts/gui-workflow.py --profile ... --dry-run` 检查计划；
4. 若 IDE 已经打开专用项目，运行一次 `gui-workflow` 的初始状态（不写 interactions），确认 raw_ide/raw_app、标题、退出码抓图；
5. 校准 `button_map`，用单次点击 + `capture-only` 核对 SHA 变化；
6. 全部真实走通后，才把 `verified` 改 `true` 并写 `verified_on`；
7. 报告 `figure_policy` 只指定 `layout=ide_plus_gui`，无需指定 IDE。

## 当前配方状态

| 配方 | IDE | 状态 |
|---|---|---|
| `pycharm_console.json` | PyCharm 2026.2.1 | 实机验证（控制台 `single_window`） |
| `pycharm_tk_gui.json` | PyCharm 2026.2.1 | 实机验证（Tk Canvas/Turtle/计算器） |
| `pycharm_community_2023_2.example.json` | PyCharm Community 2023.2.1 | `verified:false`；记录中人工能跑，但完整脚本链路需目标机冒烟 |
| `vscode_python_gui.example.json` | VS Code 1.127.0 | `verified:false`；本机真实路径/扩展/probe/dry-run 已确认，但 DSH 会话启动受 Electron 权限限制，待桌面手动启动后完成全链路 |
| `ide_profile.template.json` | 任意 IDE | 模板，不是可运行配方 |
