# 11: 真实适配器：VS Code + Tk 单帧重叠

**要构建什么**：一个 VS Code + Tk 的截图适配器，一条命令完成 VS Code 启动/复用、正确打开项目、Run/Tk 运行、必要交互、自动单帧重叠、证据输出；作为第二 IDE 的实机验收，证明方法不是 PyCharm 专用。

**被谁阻塞**：01（统一适配器入口与脚本型适配器）、09（PyCharm + Tk 适配器）

**状态**：ready-for-agent

- [ ] 适配器按 VS Code profile 处理启动/复用、打开项目/文件、Run、交互与 Tk 单帧重叠，并能经统一入口产出标准证据；常规运行不要求 Agent CUA。
- [ ] 产出满足 v0.40 硬门禁的单帧重叠图（`single_frame=true, composite=false, overlap_confirmed=true`，自动 overlap 校验通过）；不得横向拼接或静默降级。
- [ ] 在目标机真实 VS Code + Tk demo 上 smoke，记录实际 VS Code 版本、Python/Tk、DPI、Windows 环境；未实机运行的版本不标 verified。
- [ ] 处理 Electron IDE 的已知环境问题（如继承 `ELECTRON_RUN_AS_NODE` 时的启动失败），启动前清理；失败给清晰诊断，不假称软件不可用。
- [ ] 提供适配器元数据/记忆条目（software_id/scene/layout/参数/样张/状态）；初始 candidate，按 05/06 在完整报告确认后升级。
- [ ] 失败（VS Code 未安装/不能启动、窗口未出现、找不到 app、重叠失败、Run 失败）有结构化错误与 next_actions。
- [ ] 记录耗时；自动测试不依赖真实 VS Code（用 fixture + 接口测试），真实 smoke 在验收环境执行。

## 实现 / 验收记录（2026-12-27）

- 已交付 `adapters/vscode_tk/`（adapter/descriptor/profile/candidate memory/demo/README/SMOKE/blocked 诊断）与 `tests/test_vscode_tk_adapter.py`（42 tests，含 1 live skip）。
- 真实 VS Code+Tk smoke **未跑通**：本 DSH 工具 shell 为 Low 完整性；清 `ELECTRON_RUN_AS_NODE` 后直接启动在窗口出现前退出 `0x80000003`；`--no-sandbox` 触发 Electron Mojo `OpenProcess: 拒绝访问 (0x5)` / exit `0xffff7001`。这不是安装/弹窗问题；未绕过沙箱。统一入口真实运行 1.53s 返回 `ok=false, error_code=ide_launch_blocked_electron`，无 run/图/verification。
- 因此本适配器保持 **candidate / verified=false / reference_samples=[]**；需在 Medium+ 正常桌面会话按 `adapters/vscode_tk/SMOKE.md` 跑 live smoke，并走首次完整报告确认后才可升级 verified。
- 内置记忆已登记 `vscode.tk_single_frame_overlap`（candidate）；查看/真实复验按 `docs/screenshot_memory_workflow.md`。
