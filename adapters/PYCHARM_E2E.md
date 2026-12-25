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
