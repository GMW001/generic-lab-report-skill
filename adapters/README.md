# IDE 适配配方（Agent 可自行生成）

本页主要描述底层 `launch` / `actions` / `windows` 抓图配方。Agent 可按可访问的 Windows 桌面尝试新窗口，但这不是任意软件的自动操作或证据验收。随包场景适配器及状态见 `../docs/screenshot_memory_workflow.md` §4；证据型 `declarative_recipe` 只允许单窗口，不能将本页的拼接或 overlay 当成 `ide_plus_gui` 证据。

## 配方字段

- `launch[]`：按顺序启动命令。
  - `command`：必填，参数列表；`cwd`：工作目录；
  - `wait`：等待命令结束并检查退出码（适合编译器）；
  - `new_console`：新开控制台窗口；
  - `wait_for`：等待含该唯一标题片段的窗口出现；`wait_timeout_s`；
  - `sleep_s`：启动后额外等待；`terminate`：截图后只结束自己启动的该进程。
- `actions[]`：启动后、截图前执行的 UI 动作。
  - `{"type":"focus","title_contains":"..."}` 或 `{"hwnd":123}`：把窗口带到前台；
  - `{"type":"hotkey","keys":["shift","f10"],"title_contains":"..."}`：给指定窗口发快捷键
    （`combo` 也可，如 `"shift+f10"`）；
  - `{"type":"type_text","text":"4\n张三 320\n"}` / `paste_text`：设置剪贴板并向当前焦点
    控件发送 Ctrl+V（支持中文、多行；`press_enter:true` 可自动补末尾换行），用于向 IDE
    的 Run 控制台输入 `input()` 需要的 stdin。**发送前必须先聚焦 Run 控制台**，否则会
    贴进代码编辑器；
  - `{"type":"sleep","seconds":2}`；
  - `{"type":"wait_window","title_contains":"..."}`：等待窗口出现；
  - `{"type":"wait_file","path":".../done.txt","timeout_s":20}`：等待程序输出/标记文件。
- `windows[]`：截图目标；`title_contains` 或 `hwnd`、可选 `crop`、
  `method=auto|print|screen`；`layout=overlay|horizontal|vertical`。
  **同软件运行截图（默认推荐）** 用 `single_window`：`windows` 只放 1 个 IDE 窗口，
  靠 `actions` 触发该 IDE 自己的 Run，不启动外部控制台。
  `overlay` 仅当运行结果只能在独立控制台窗口时用：`windows[0]` 是程序界面底图，`windows[1]` 是外部运行结果浮窗，
  结果窗口直接覆盖在底图上、不拼接；可用 `overlay_anchor`（默认 `top-right`）、
  `overlay_margin`（默认 24px）或 `overlay_position:[x,y]` 调整位置。
  `horizontal` / `vertical` 才用 `gap_px` 拼接并支持背景色。`horizontal`
  （并排截图）默认 `fit=height`：把较高窗口等比缩到较矮窗口高度，避免白底补空；
  若要保持文字原始像素，用 `fit=crop`（按较矮高度从顶部裁切，可能裁掉长代码）；
  `fit=none` 恢复旧行为；`fit_height` 可指定共同高度。
- 其余字段与完整示例见 `../SKILL.md`。

## 同软件运行截图（默认，通用 pattern）

目标：截图中显示的是**代码所在软件自己 Run 出来的结果**，不是外部控制台覆盖/拼接。
配方不写死任何 IDE：只替换窗口标题、运行快捷键、聚焦 Run 面板快捷键和输入文本。

```json
{
  "windows": [{"name": "ide", "title_contains": "<IDE窗口标题唯一片段>", "method": "auto"}],
  "actions": [
    {"type": "focus", "title_contains": "<IDE窗口标题唯一片段>"},
    {"type": "hotkey", "keys": ["<运行当前文件快捷键>"]},
    {"type": "sleep", "seconds": 2.5},
    {"type": "hotkey", "keys": ["<聚焦Run/输出面板快捷键>"]},
    {"type": "type_text", "text": "<stdin 文本，含换行；没有输入就删掉此动作>"},
    {"type": "sleep", "seconds": 2.0}
  ]
}
```

- **PyCharm 2026.2.1 已验证**：运行 `["shift","f10"]`，聚焦 Run `["alt","4"]`，
  用 `type_text` 输入 stdin；需要先配置项目 Python 解释器（黄色警告“未配置 Python 解释器”
  消失）并确认 Run 面板能显示退出码 0。
- **VS Code / CLion / 其他 IDE**：只要 Run 输出显示在同一窗口内，同样用 `single_window`；
  把运行当前文件快捷键、输出面板聚焦方式按本机实际情况填进 `actions`。未在本机实测的
  IDE 不要写成已验证。
- **旧版 Code::Blocks / Dev-C++**：若 Run 自动弹外部控制台，无法同窗显示，才改用
  `overlay` 或 `side_by_side`，并如实说明它是合成图/外部控制台。

## 用户侧 Agent 的适配步骤

1. **观察窗口**：打开目标 IDE 和运行结果，运行
   `python core/cli.py screenshot-list --title-contains "PyCharm"`，
   记下当前窗口的 `title`、`hwnd`、`pid`；不要把 `title_contains` 写成会匹配多个窗口的词。
2. **定位启动方式并配置解释器**：从快捷方式、进程路径或用户告知的安装目录找到
   `pycharm64.exe` / `code` 等可执行文件。默认优先让 IDE 自己的 Run 运行当前文件；
   只有 IDE 确实只能弹外部控制台时，才退回外部 `python main.py` + overlay。
3. **写同软件运行配方**：用上面的通用 pattern；在 IDE 内确认解释器和 Run 可用，再替换
   标题、运行快捷键、Run 面板聚焦键和 stdin 文本。
4. **先试跑截图**：
   `python core/cli.py screenshot-recipe adapters/my_recipe.json --out shots/test.png`。
   人工检查 PNG；标题不唯一 / 等不到窗口 / 运行结果没出来时调整 `wait_for`、
   `actions.sleep`、`wait_file` 或改用 `screenshot-window` 手工补拍。
5. **正式执行**：按 `screenshot_mode` 调 `screenshot-apply`，或
   `embed-png` 嵌入。运行后把配方路径留在报告工作目录，便于下次复用。

## 已知边界

- `hotkey` 使用 Windows 虚拟键 `keybd_event`，需要目标窗口可被带到前台；
  远程桌面/锁屏/焦点被系统拒绝时会失败。
- `type_text` / `paste_text` 会**覆盖系统剪贴板**，并用全局 Ctrl+V 发送到当前焦点控件；
  发送前必须把 Run 控制台聚焦，否则文本可能落进代码编辑器。输入前的等待时间按 IDE
  启动速度调整（可先 `sleep` 或 `wait_window`）。
- 只能发送已配置的按键、等待和截图；不自动点任意菜单、不读取 IDE 内部状态。
  需要鼠标点击时，用户侧 Agent 可以用自己的计算机操作工具完成点击后，再调用
  `screenshot-recipe` / `screenshot-window`。
- 配方是用户/Agent 在用户电脑上生成的，不是核心内置的 IDE 适配器；
  在复用前先用 `screenshot-list` 确认标题和版本没有变化。
- 不要向标题不可信或不属于目标 IDE 的窗口发送热键；启动和关闭 IDE 前先获得用户同意。

## PyCharm 实机验收经验

- 已验证版本：PyCharm 2026.2.1 + Python 3.10.20，完整步骤、截图与修复见
  [PYCHARM_E2E.md](PYCHARM_E2E.md)。截图见 [pycharm_e2e_acceptance.png](pycharm_e2e_acceptance.png)。
- **启动要传项目目录**，不要只传 `main.py`——PyCharm 会把单文件打开成 LightEdit 并弹
  “在项目中打开”；配方的 `command` 用 `pycharm64.exe <项目目录>`。
- **运行前要在编辑器打开源文件**；只打开项目、项目树选中 `main.py` 还不够。
  用户侧 Agent 先用桌面工具双击 `main.py` 或请用户打开，再运行 `focus → hotkey Shift+F10` 配方。
- **先确认 Python 解释器**；没有解释器时 PyCharm 顶部会警告，Run 不工作。
  本验收项目用 `.idea/misc.xml` 的 `project-jdk-name` 指向已安装 SDK 后重启生效。
- **`method` 保持 `auto`**：PyCharm 窗口的 `PrintWindow` 结果是黑屏，auto 会回退 `screen`。
  150% DPI 下已通过设置进程 DPI 感知修正坐标；截图正常为物理像素（本次 2100×1468）。
- **权限要一致**：如果 PyCharm 以管理员身份运行，普通权限的 `keybd_event` 会被丢弃；
  Skill 也要同等权限。正常同用户启动则无需提权。
