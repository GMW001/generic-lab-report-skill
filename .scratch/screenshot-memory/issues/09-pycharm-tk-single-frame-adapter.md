# 09: 真实适配器：PyCharm + Tk 单帧重叠

**要构建什么**：一个 PyCharm + Tk 截图适配器，一条命令完成 PyCharm 的启动/复用、打开正确项目、Run、必要交互、自动单帧重叠截图、证据输出；不再要求 Agent 用 CUA 逐步定位窗口或点按钮。它作为内置/共享记忆候选可被 04 选中。

**被谁阻塞**：01（统一适配器入口与脚本型适配器）

**状态**：ready-for-agent

- [ ] 适配器能通过统一入口接收项目/源码/交互/输出参数，处理 IDE 启动/复用、正确打开项目、Run、交互步骤、自动重叠、抓图、证据输出完整路径；常规运行不调用 CUA。
- [ ] 产出符合 v0.40 硬门禁的 GUI 证据：`ide_plus_gui` 单帧重叠（`single_frame=true, composite=false, overlap_confirmed=true`、自动 `overlap` 通过），不得横向拼接；绝不在无合格重叠时静默降级。
- [ ] 复用现有重叠采集/DPI 回退/遮挡归一化/verify/bundle 能力，不复制实现。
- [ ] 在真实 PyCharm + Tk demo（计算器、至少一个多状态交互）上实机 smoke；记录 PyCharm/解释器/DPI 版本；2023.2.1 与 2026.2.1 中未实际运行的版本不得标 verified。
- [ ] 失败（未找到 IDE、打开错项目、找不到窗口、重叠失败、Run 失败）有结构化错误与 next_actions，不伪造成功。
- [ ] 提供适配器元数据/记忆条目（software_id/scene/layout/参数 schema/参考样张/verified 状态）；初始 candidate，按 05/06 在完整报告确认后升级。
- [ ] 记录各阶段耗时（启动/打开/Run/交互/重叠/证据），证明常规路径是程序化适配器而非 Agent CUA 循环。
