# PyCharm on Windows：CUA 实拍经验与边界

验证环境：Windows 11、PyCharm **2026.2.1**、Python 3.10.20 / Tk 8.6、150% DPI（Win32 物理像素）。
对应实验：Canvas 图形绘制、Turtle 五角星、简易计算器（3+5=8、8÷0 错误提示、123→回退→12、退出码 0）。

## 1. 启动与定位窗口

- CUA 路径：`cua.getCapabilities()` → `cua.findApps("PyCharm")` → `cua.getApp(exe)` → `app.launch()` → `app.getWindows()`；需要输入时 `app.activate()` 切前台，之后重新读窗口树/截图。
- 主窗口标题通常包含项目名 + 当前文件名；Go to File、设置、确认框是**独立顶层窗口**，不要只盯主窗口。
- `launch()` 可能恢复旧项目/最近项目。**正式流程必须使用专用项目目录**，不要因此在用户已有项目里写文件。
- 原生“打开文件或项目”对话框在 CUA 下焦点不稳定。优先：
  1. 用 `scripts/open_file.py --project <专用目录> --launch --file <文件>` 启动专用项目并打开文件；
  2. 若启动参数/Trust 对话框不配合，请用户在 PyCharm 中确认打开专用项目，再由脚本/Agent 打开文件；
  3. **不要**为了省事把待测文件临时塞进用户已有项目（实验5时的应急做法已列为反例）。
- 新项目首次打开可能出现 Trust 提示或“未配置 Python 解释器”。先解决这两项；解释器可写入专用项目 `.idea/misc.xml`（`project-jdk-name` 指向已有 SDK），再重启。没有解释器时 `Shift+F10` 不会得到有效运行结果。

## 2. 打开目标文件

已实测：

1. 确认 PyCharm 主窗口是前台；
2. `Ctrl+Shift+N`（Go to File）；
3. 随后前台出现一个独立弹窗（标题可能为空）；
4. 在弹窗中粘贴唯一文件名（如 `exp5_draw_shapes.py`），按 `Down` → `Enter`；
5. 主窗口标题出现该文件名，说明打开成功。

安全要求：**如果 Ctrl+Shift+N 后前台仍停在主窗口（没有弹窗），立即停止，不要粘贴文件名**——否则可能把文本打进代码编辑器。`scripts/open_file.py` 正是按此规则实现：先等前台离开主窗口，超时即报错退出，再粘贴。

## 3. 在 PyCharm 内真实运行

- 目标文件标签必须已打开并处于活动编辑器；
- `Shift+F10` 让 PyCharm 自己 Run（默认 Windows keymap）；之后等待；
- 用 `cua.listApps()` 查新的 `python` 应用窗口，或 `win_ui.list_windows()` 查新窗口；
- 读 PyCharm Run 面板：真实输出、进程退出代码（如“进程已结束，退出代码为 0”）；
- 若出现 “未配置 Python 解释器”、空输出、红色 traceback、运行的是旧文件/旧进程，**停止并报告**，不要截一张“看起来像运行了”的图。

控制台型程序：代码和 Run 输出应在同一张 PyCharm 窗口截图里。

## 4. Tk GUI 交互（关键坑）

实测环境（Tk 8.6 / Windows）：

- Tk 按钮的 UIA `Invoke`、`performAction` 和像素坐标点击**可能返回 `dispatched=true` 但界面完全不变**；
- 成功后应重新截图确认显示区/图形变化，不能只信返回值；
- 可靠路径是**真实键盘焦点链**：
  - `Tab` 把焦点移到按钮（先用截图确认焦点框在哪）；
  - `Space` 激活按钮；
  - 计算器实测得到：`3+5=8`、`8÷0` 错误提示、`123 → 回退 → 12`；
  - `Tab` 聚焦“退出” + `Space` → 窗口关闭，Run 面板退出码 0；
- `Canvas` 窗口用无障碍根元素 `Window.Close`（或 `close_window.py` 的 `WM_CLOSE`）关闭；同一进程才会继续进入 Turtle 五角星；
- 不要盲目连续发按键；每步操作后重新观察，顺序/焦点不对时先截图再重试。

## 5. 截图与证据

- CUA 的窗口截图是预览（本机为 WebP），保存后应转为 PNG/保留原始；本 skill 的 `win_ui.capture_window` 直接输出 PNG（PrintWindow 优先；全黑或内容 bbox 覆盖不足 88% 时自动屏幕抓取，DPI 物理像素），并记录 `method/content_bbox/content_coverage/fallback_reason`。
- 分别保留：
  - PyCharm 原始窗口（含代码 + Run 面板）；
  - 真实 Tk / GUI 窗口原始截图；
  - 后续交互状态的额外原始截图（如错误提示、回退）。
- 用 `compose_evidence.py` 裁剪 + 并排 + 标注“实拍”/“合成”；**不要只留合成图**，inputs 和 SHA-256 写入 `run.json` / `composites`。
- 不能把空窗口、旧图、重绘图、代码截图当成 GUI 运行结果。图片尺寸过小/类似空白会在 `verify.py` 被拒绝。
- **200% DPI / 不感知 DPI 的 Tk 窗口**：`PrintWindow` 会让 DPI 虚拟化窗口按逻辑尺寸（如 256×336）画进物理位图（512×672）左上角，其余纯黑——看起来“没有铺满/没有重叠”。v0.2.0 用非黑 content bbox 检测并回退屏幕抓取；`verify` 拒收 `content_coverage<0.88` 的 raw。不要手工截掉黑边冒充完整窗口；仍不行就 CUA 重抓并检查遮挡。

## 6. 退出码与交互回归

- Run 面板读到的退出码写进 manifest：`run.exit_code: 0` 与 `run.exit_code_observed: true`；
- GUI 的按钮级回归写进 `interactions[]`：步骤、预期、实际、`pass: true`、对应真实证据文件；
- `scripts/verify.py` 只做结构/哈希/存在性/门禁检查，**不 OCR、不判定像素内容**；退出码和交互结果必须由 Agent 看真实截图后如实填写。

## 7. 安全与清理（实验5教训）

- **不要往用户已有项目里复制临时文件**。若不可避免，先备份、记录原 SHA-256，结束后恢复并再次核对；本次实验曾误触 `exp1_3_contacts.py` 并被 PyCharm 保存，后来从备份恢复并比对 SHA-256——这属于事故，不应重复。
- 只关闭自己启动的 GUI 窗口/仅结束自己标记的进程；不要用 `taskkill /IM python.exe` 清场。
- 结束清理：关闭自己启动的 PyCharm/应用窗口、删除临时项目/文件/workspace 记录；在 manifest 的 `cleanup` 写明 `temp_files_removed: true`、`user_files_restored: true`。
- 锁屏（sessionLocked）或权限不一致（IDE 管理员、脚本普通权限）时停止：CUA 键盘会被丢弃，Win32 `keybd_event` 也可能无效。

## 8. 已知边界

- 仅在本机 Windows + PyCharm 2026.2.1 + Tk 8.6 实机验证；VS Code/CLion 需要换快捷键并用 `--run-hotkey`，未实机验证的适配不要声称通过。
- 自定义 keymap 下 `Ctrl+Shift+N` / `Shift+F10` 可能不同；先看设置或用 CUA 菜单，别硬猜。
- `open_file.py` 依赖“Go to File 弹窗成为前台独立窗口”这一实测行为；版本不同可能直接在主窗口内联搜索，此时脚本会安全中止，改用 CUA 观察后再输入。
- `run_and_capture.py --launch` 用 `pycharm64.exe <project>`；若新实例被旧实例/Trust 对话框拦截，会超时报错，不会假装已打开。
- 多显示器/负坐标/裁剪由 `crop` 参数自行确认；合成前检查原始截图。
- 记录中的另一台机器为 **PyCharm Community Edition 2023.2.1**。本机只实机验证了 2026.2.1；`recipes/pycharm_community_2023_2.example.json` 的 `verified:false`，必须先 `probe_env.py --ide-exe` 指向实际 `pycharm64.exe` 并跑一次小规模冒烟。`Ctrl+Shift+N` / `Shift+F10` 与 Go to File 弹窗行为若不同，改用 CUA 观察流程，不要直接沿用 2026 的结论。
- **与报告 skill 的交接**：报告中的“第五部分=题号+真实截图”由 `figure_policy` 定义；GUI 截图必须 `layout=ide_plus_gui`。`bundle_evidence.py` 生成 `evidence/index.json`，报告的 `completion-check --evidence` 再核对 docx 嵌入媒体的 SHA/顺序与源码绑定。裸 GUI 图、overlay/single_window 冒充、1×1 PNG、旧图/复用图、未确认 visual_review 都不应通过。

## 9. v0.36 实机记录后的效率修复（v0.3.0）

2026-12-26 18:43–19:12 的另一台机器实际执行记录（PyCharm Community 2023.2.1 / Python 3.8.2 / 200% DPI）暴露了 15 分钟失败重试，已固化以下改进：

- **exit code 5 / Permission denied 权限链**：从 agent shell 启动的 PyCharm 可能继承受限令牌，Run 子进程 `python.exe -V → Permission denied`、零输出。现在 `probe_env.py` 增加 `permission_probe`；`run_and_capture` 无 GUI 窗口时 `next_actions` 会提示查 Run 面板/idea.log，并用 **CUA `open_app` 从独立桌面会话启动 PyCharm**；`gui-workflow` 默认不启动 IDE，找不到窗口就返回 `open_ide_via_cua`。
- **最小化窗口 / CUA 焦点循环**：CUA 快照看不到最小化窗口 ≠ 窗口不存在。新增 `focus_window.py` 与 `win_ui.focus_window` 使用 `IsIconic → SW_RESTORE → AttachThreadInput(current, foreground/target) → BringWindowToTop → SetForegroundWindow`；CUA 连续 2 次视觉失败就改查窗口状态，不要重复点击。
- **Go to File 2023.2.1 浮层检测失效**：`open_file.py --method cli` 直接 `pycharm64.exe <project> <file>`（实机约 12s 打开），绕开浮层；GoTo 仍是其他路径的安全后备。
- **键盘到不了 Tk Entry**：Windows Tk 的焦点链可能让 SendInput 字符无效。用 mouse click 走 `button_map`；**任何交互先做单次点击/单字符探针并立即截图比 SHA**，不要连发整串再发现无效。`gui-workflow` 在 SHA 未变时立即返回 `interaction_no_effect` + 校准建议。
- **run.json 手工合并**：`--capture-only` 现在自动把 `captures/states` 合并回 `run.json` 并输出 `sha_unchanged_from_prev_shot`；`gui-workflow` 自动生成 states/composites/interactions，只剩 `exit_code`、`visual_review`、`cleanup` 三个人工字段通过 `--finalize` 显式确认（仍必须看真实截图，不能猜）。
- **失败输出**：`probe_env` / `open_file` / `run_and_capture` / `verify` / `gui-workflow` 输出 `next_actions`（权限、焦点、弹窗、无窗口、DPI 黑边、SHA 未变、缺证据、人工字段未填）；Agent 不必盲试。
- **按钮坐标表**：`gui-workflow --button-map buttons.json`（或 recipe `button_map`）接受 `{按钮名:[dx,dy]}`，相对 **app 窗口 rect 左上角的物理像素**；不同 DPI/字号/窗口需重校准，不能跨机器照抄。示例见 `examples/calculator_interactions.example.json`。

> 提醒：`gui-workflow` 是确定性加速器/后备；CUA 仍是需要视觉判断操作的主路径。`--finalize` 不能替代看真实截图；exit code、按钮结果语义、code_visible/gui_visible 必须实际确认。
