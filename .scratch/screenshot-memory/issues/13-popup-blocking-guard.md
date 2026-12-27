# 13: 弹窗阻塞防护：不让 Agent 卡在应用弹窗界面

**要构建什么**：截图适配器运行期间，若 IDE/应用出现模态弹窗（Trust 项目、登录、许可、权限、SDK 选择、更新提示、Start Failed、Tip of the Day、Tk messagebox 等），看门狗能识别并**快速中止**，返回 `popup_blocking` 和弹窗标题/进程/类名/下一步；无害信息弹窗（Tip of the Day/Release Notes）可安全关闭并记录警告；安全/登录/许可/信任/权限类提示绝不自动代答。Agent 不再无限等待或用 CUA 在弹窗上反复点击。

**被谁阻塞**：01（统一适配器入口与脚本型适配器；看门狗接入 runner）

**状态**：ready-for-agent

- [x] 新增**通用**弹窗看门狗与纯分类器（不绑定单一应用）：适配器启动的任意目标应用及其子进程由进程树自动覆盖；复用已开应用/外部进程可用 `popup_guard.target_processes`/`target_pids` 声明；默认 `global_fallback=true` 还识别运行期间新出现的 native modal / 提示弹窗（任意软件，含 Excel/Qt/Tk 等），不依赖 IDE 名称；忽略主窗口、Go to File 等瞬时窗口与 OS shell 窗口。
- [x] 持久阻塞弹窗（超过 grace 秒）会终止适配器进程树，`run_adapter` 返回 `ok=false`、`error_code="popup_blocking"`、`error` 含标题/进程/类名、`details.popups` 与可执行 `next_actions`；不等到 timeout。
- [x] Trust/登录/许可/权限/SDK/更新/Start Failed 等 `user_required` 弹窗绝不自动回答；仅 Tip of the Day/Release Notes/What's New 等无害信息弹窗自动关闭并作为 warning 记录。
- [x] 普通主窗口（IDE/main）与瞬时 Go to File 弹窗不被误判；非适配器/IDE 进程的窗口（浏览器/其他应用）不干扰。
- [x] 自动测试覆盖分类器、进程树过滤、阻塞中止、无害弹窗自动关闭 warning；真实适配器（PyCharm/其他）走同一 runner 即获得保护；不依赖真实弹窗测试。
- [x] 文档/SKILL 明确：遇到 `popup_blocking` 停止并请用户关闭/处理（尤其登录/许可/信任/权限），不要用 CUA 反复点弹窗；关闭后重跑；PyCharm 用隔离 profile/VS Code 用 `--disable-workspace-trust` 等防止已知弹窗；常规路径不靠 Agent 手工逐步点弹窗。
- [x] 现有全部测试保持绿色；新增 `tests/test_popup_guard.py`；本次修复不改变单帧重叠/证据门禁。
- [x] 通用性测试：未知应用（如 excel.exe）新增 `#32770`/owned modal frame 弹窗可在 global fallback 下被识别；启动前已存在窗口不误判、未知应用主窗口不误判、explorer/shell 不误判。
- [x] 通用 Agent 入口：`python core/cli.py popup-scan` 扫描当前桌面任意应用的阻塞弹窗（标题/进程/类/kind/scope + next_actions）；`popup-dismiss --hwnd <id>` 只能关闭无害信息弹窗；Trust/登录/许可/权限/未知弹窗明确 `user_action_required`，不代答。
- [x] **真实 Win32 弹窗自测**：临时脚本弹出真实 `#32770` 模态框（标题 `Popup Guard Self-Test`）→ 看门狗 **5.73s** 内终止 `python.exe`、关闭弹窗并返回 `popup_blocking`（title/process/class/hwnd + next_actions）；随后 `popup-scan` count=0。结果保存于 `.scratch/screenshot-memory/acceptance/popup_guard_selftest.json`。
- [x] **误杀修正（独立验收发现）**：PyCharm 冷启动/索引进度会弹无标题 `SunAwtDialog`（owner=主窗），4.5s grace 会误杀。现在**有标题弹窗**按 `grace_s`（默认 4.5s），**无标题弹窗**按 `untitled_grace_s`（默认 20s）；健康启动不再被打断，真正卡死的无标题弹窗仍会在 20s 后被识别/中止。`popup_guard.untitled_grace_s` 可配置。
