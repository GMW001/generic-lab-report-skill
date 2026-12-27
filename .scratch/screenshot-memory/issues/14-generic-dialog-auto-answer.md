# 14: 通用弹窗自决 —— 真的把弹窗答掉，而不是只报错

**背景**：ticket 13 的弹窗看门狗只做「检测 + 中止 + 报错」，Agent 仍会卡在弹窗这一步；
且用户明确要求**不要特殊化 PyCharm 启动方式**，所有应用都要适用。

**要构建什么**：阻塞弹窗（任意应用）超过 grace 后，不直接中止，先按 Windows 自己的
**默认动作**（Enter = 默认按钮）自动应答一次；弹窗消失则适配器继续，仍存在才中止。

**状态**：done（0.42.0）

- [x] 内容判定 `is_auto_answerable(window, texts)`：只看标题 + 控件文字，不按应用名；
      凭据/付款/许可类（password/sign in/登录/license/激活/支付/验证码…）不代答。
- [x] `dialog_texts(hwnd)`：`EnumChildWindows` 枚举控件文字（Win32 对话框可用；Swing 等拿不到时退回只看标题）。
- [x] `_bring_to_front(hwnd)` + `send_default_action(hwnd)`：置前 + `keybd_event(Enter)`。
- [x] `PopupWatch.poll_once`：非无害弹窗 → 先自动应答（`handled` 记 `auto_answered`）→ 再观察
      一个 grace → 仍在才 `blocked` 返回；`auto_answer` 默认 true 可关。
- [x] `screenshot_adapters` 的 warning 文案区分「已按默认按钮自动应答弹窗」与「已自动关闭无害弹窗」。
- [x] 测试：内容判定；自动应答后持续存在 → blocked；凭据类不代答；`tests/test_popup_guard.py` 13 tests OK。
