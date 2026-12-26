# PyCharm 真实验收记录

日期：2026-12-26。结论：PyCharm 启动、打开项目、真实运行、聚焦/热键、自动截图、嵌入和校验均已实际执行。

## 环境

- Windows 桌面，屏幕 2560×1600，缩放 150%（Win32 物理像素）；
- PyCharm 2026.2.1：`D:\PyCharm\PyCharm\PyCharm 2026.2.1\bin\pycharm64.exe`；
- Python SDK：`D:\AI\Anacond\envs\pytorch`（Python 3.10.20）；
- 验收项目：`D:\AI\DeepSeekWorkSpace\pycharm_e2e_demo`，脚本 `main.py` 输出
  `PyCharm E2E validation OK` / `sum 1..5 = 15`。

## 实际步骤

1. 用 `pycharm64.exe <项目目录>` 启动项目。只传 `main.py` 会进入 LightEdit 并弹出
   “在项目中打开”的对话框；因此适配配方要传项目目录。
2. 首次项目没有 Python 解释器，PyCharm 顶部提示“未配置 Python 解释器”。写入项目
   `.idea/misc.xml` 指向已有 SDK（`project-jdk-name="D:\AI\Anacond\envs\pytorch"`）后重启 PyCharm，
   右下角显示 `pytorch [3.10.20]`，警告消失。
3. 用 Agent 的桌面操作能力（CUA）双击项目树里的 `main.py`；编辑器打开并聚焦。
4. 运行 Skill 配方：`focus` → `hotkey ["shift","f10"]` → `sleep 3` → `windows[method=auto]`。
   PyCharm 的 `Run` 面板出现真实输出，进程退出代码为 0。
5. Skill 的截图回退生效：PyCharm 的 `PrintWindow` 结果全黑，`method=auto` 自动改用
   `screen(auto)`，得到 2100×1468 的完整窗口 PNG。
6. `screenshot-apply --mode single_window --recipe ...` 把截图嵌入目标 `table_cell`；
   `verify` 返回 `ok=true`。

## 发现并修复

- **DPI 感知**：150% 缩放下，未设置 DPI 感知时 `GetWindowRect` 与 GDI 抓屏坐标错位，
  会截到别的窗口/截掉右侧。已在 `core/win_capture.py` 设置
  `SetProcessDpiAwarenessContext(-4)`（回退 `SetProcessDpiAwareness(2)` / `SetProcessDPIAware`），
  窗口坐标和抓屏统一为物理像素。
- **聚焦动作不应恢复最大化窗口**：`ShowWindow(SW_RESTORE)` 可能把最大化窗口缩小并移出屏幕；
  已改为只在 `IsIconic`（最小化）时恢复，`focus`/auto-screen 回退都如此。
- **`screenshot-list` 无 `--out` 时崩溃**：已改为直接打印 JSON 并退出 0；
  `screenshot-choices` 同样修复。
- **权限一致性**：该验收的 PyCharm 由完整权限启动，普通权限进程发送的 `keybd_event`
  会被 Windows 丢弃；同样用完整权限运行 Skill 后 `Shift+F10` 生效。实际用户正常启动
  PyCharm 与运行 Skill 时使用同一用户权限即可；若用户以管理员身份启动 IDE，Skill 也需要同等权限。

## 仍需 Agent 处理的部分

- **源文件必须先打开**：项目打开但未打开 `main.py` 标签时，`Shift+F10` 不会运行目标脚本。
  用户侧 Agent 可以先用桌面操作工具双击项目树里的 `main.py`（本次验收即如此），或者请用户打开；
  这属于配方外的桌面操作，核心不伪装成会自动点击树节点。
- 没有 Python SDK 时先配置解释器；否则 Run 不会正常执行。
- `Shift+F10` 依赖默认 Windows keymap；用户改过快捷键时，需要改配方里的 `keys` 或用其桌面工具点击 Run。
- 只验证了 Windows 桌面；未对 PyCharm 的深色/浅色主题或其它版本逐一验证。

## 证据

- 验收截图：[pycharm_e2e_acceptance.png](pycharm_e2e_acceptance.png)（2100×1468，含编辑器和 Run 输出）
- 验收报告：`D:\AI\DeepSeekWorkSpace\pycharm_e2e_demo\pycharm_e2e_report.docx`
- 验收项目与配方：`D:\AI\DeepSeekWorkSpace\pycharm_e2e_demo\`

![PyCharm 验收截图](pycharm_e2e_acceptance.png)

## 附录：GUI 程序（Tkinter 等）实拍补充（2026-12-26 实验5验证）

`single_window` 只适用于“代码 + Run 控制台输出同窗”的命令行程序。Tkinter/Qt/WinForms 的**真实运行结果在独立应用窗口**，不能塞进 PyCharm Run 面板；应采集「PyCharm 代码+Run 面板」和「真实 GUI 窗口」两块实拍并注明合成/实拍，禁止用空窗口、代码截图或文字描述代替运行结果。

已实机验证的通用操作要点（CUA/桌面工具）：

1. **不要往用户已有项目里塞文件**：新建专用 `pycharm_exp5` 项目目录并配置解释器。原生“打开文件或项目”对话框在 CUA 下焦点不稳定；优先让项目本身就是当前项目，或由用户在 PyCharm 中打开。`Ctrl+Shift+N`（Go to File）→ 输入文件名 → Down/Enter 可在当前项目中打开目标文件。
2. **运行**：`Shift+F10`；确认 PyCharm Run 面板出现目标脚本命令。CUA 的 `appWindows`/`listApps` 可发现新出现的 `python` 应用窗口（标题如 `Canvas 图形绘制`、`Python Turtle Graphics`、`简易计算器`）。
3. **真实交互**：Tk 按钮的 UIA `Invoke` 和坐标点击可能返回 `dispatched=true` 但界面无变化。改用真实键盘焦点：`Tab` 移动到按钮（先用一张截图确认焦点框），`Space` 触发；每次输入后看截图核实显示区/图形变化。`Alt+F4` 等窗口热键不稳定时，用无障碍根元素的 `Window.Close` 关闭 Canvas 窗口，程序才会继续进入 Turtle 等后续步骤。
4. **退出码**：计算器点“退出”或正常关窗后，确认 PyCharm Run 面板显示“进程已结束，退出代码为 0”，再截图。
5. **截图与合成**：分别保存 PyCharm 窗口（代码+Run 面板，不要带项目树/标题也可）与 GUI 窗口的原始捕获；用 Pillow 裁掉无关区域、并排/上下拼接，并在图上或图注写明“实拍/合成”。原始捕获保留，别只留合成图。
6. **安全清理**：只操作自己启动的窗口/进程；不要盲发文本到编辑器（会粘进源码）；关闭后删除临时放入项目的文件与 workspace 记录；若误改用户文件，立即从备份恢复并核对哈希。

当前 `screenshot-recipe` 的 `actions[]` 没有通用鼠标点击/`Tab`/`Space`，所以 GUI 交互由 Agent 用其 CUA/桌面能力真实完成；已打开的 PyCharm + GUI 窗口仍可用 `side_by_side` recipe（`windows` 只列窗口、不写 actions）抓取与合成，最后用 `completion-check --draft draft.json` 校验截图是否真的落地。

> v0.35.0 起 GUI 正式模式为 `screenshot_mode=ide_plus_gui` + `figure_policy`：由内置 `integrations/ide-run-capture` 采集 raw_ide/raw_app/composite 与 evidence index；`completion-check --evidence` 校验媒体 SHA/图数/源码绑定。此前“side_by_side 手动拼图 + completion-check 仅数 visual_count”的写法已不再足够；裸 GUI 图、overlay 和 1×1 PNG 都不能通过。


> **v0.40.0 起（重要）**：`ide_plus_gui` 的期望形态是**程序窗口直接叠在 IDE 上、一张整屏帧裁剪的单帧重叠图**，不是横向拼接。旧 `compose_evidence` 左右拼接不再被接受；`run_and_capture`/`gui-workflow` 会自动重排 IDE→app z-order、压住遮挡、校验重叠后抓图（`single_frame=true, composite=false, overlap_confirmed=true`）。本文件上面的“分拍+合成”属于历史流程，已被 v0.40.0 取代。
