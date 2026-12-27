# 12: 独立 Agent 端到端验收、文档与计时

**要构建什么**：把新流程完整串起来，由**未参与适配的 Agent** 只读更新后的 SKILL，独立完成一次“新模板首次学习 → 格式/填充范围确认 → 截图需求/记忆卡/首次适配或复用 → 首次完整报告 → 用户确认”的端到端交付；记录实际耗时与失败点，并完成最终文档与范围说明。

**被谁阻塞**：02（声明式适配器）、05（首次完整报告确认门）、07（失效与复验）、08（共享记忆发布）、09（PyCharm+Tk）、10（Code::Blocks ported）、11（VS Code+Tk）

**状态**：ready-for-agent

- [x] SKILL / README / reference 更新完整且与实际一致：包含适配器契约、记忆匹配与用户确认、首次完整报告门、`sample` 不可替代、共享/本地记忆、CUA 边界、范围与已知限制；不再声称旧横向拼接是合法 `ide_plus_gui`。
- [x] 一个独立 Agent（非作者）只读 SKILL、不接受额外口头提示，能完成新模板完整流程：格式描述/确认 → 填充范围 → 截图需求/记忆卡 → 首次适配或复用 → 完整报告 → 等待/记录用户确认（含拒绝→`after_first` 修订→再次完整报告→确认）。
- [x] 真实实机 smoke 覆盖 PyCharm+Tk 单帧重叠；证据通过现有 verify/bundle 与报告 `completion-check --evidence`。
- [ ] VS Code+Tk 真实实机 smoke：**未跑通**（DSH Low 完整性阻塞 Electron，见 ticket 11）；保持 candidate/verified=false，需 Medium+ 正常桌面补验；不属于“已覆盖”。
- [x] 验收记录包括：首次适配耗时、适配后常规运行耗时、用户问答/确认耗时、失败点及恢复；无硬性分钟门槛，但记录并展示效率；证明常规运行没有 Agent CUA/虚拟桌面逐步操作。
- [x] Code::Blocks 仅按实际环境呈现 `ported` 或已复验状态；非 IDE 软件明确不在本轮；不把未运行版本/适配器标 verified。
- [x] 旧 v0.39 横向证据被拒、旧档案兼容边界、现有测试（报告与内置采集器）全部保持绿色（全量 349 tests OK，skipped=2）；最终没有占位/sample 冒充完整报告。
- [x] 若独立 Agent 实测未通过，本 ticket 不能标完成；记录未通过原因并反馈到对应 ticket，直到验收通过（popup 误杀与标题缺失均已反馈并修复/重验）。

## 实现 / 验收记录（2026-12-27）

- 独立验收 Agent `ticket-12-acceptance`（未参与实现）只读 SKILL/引用文档，在 `acceptance/run/` 完成新模板全流程；完整报告见 `acceptance/independent-acceptance-report.md`。
- 首次尝试 12.52s 失败：看门狗误杀 PyCharm 冷启动无标题 `SunAwtDialog` → 修复（无标题 20s grace）后 40.05s 成功；验收用户拒绝（缺章节标题）→ `first-report-reject` → 两个选中 part 改 `after_first` → 38.27s 生成修订版（SHA `44223c7e…`，260,766 B，标题保留、真实单帧重叠 Fig + Tk `3+5=8` + 真实退出码 0）→ `completion-check` 全过 → 用户确认（`confirmed_by=验收用户（模拟）`）→ builtin candidate 在隔离 `run/memory-local` 升级 verified（builtin 不变）→ `accept` → `finalize`（profile `验收用户（模拟）/5559dbf18bf0be82` v1）。
- 修正：首报标题保护预检 `heading_would_be_replaced`；最终 manifest 从 `needs_assets` 更新为 `passed/complete`；拒绝/修订历史在重新生成后保留（当前验收 draft 因修复前重跑未含，代码+单测已覆盖）；无标题弹窗误杀修复。
- 速度观测（不设硬门槛）：首次失败 12.52s；修复后 40.05s；修订后 38.27s（PyCharm 预热后 launch ≈6.9s、交互 ≈19.8s）；confirm 0.25s + accept 0.25s + finalize 0.27s；常规路径无 Agent CUA。
- 遗留：VS Code+Tk 实机 smoke 受 DSH Low 完整性阻塞（ticket 11）；真实 PyCharm 仅 2026.2.1/Win11/DPI 144/demo；visual_review 为自动像素检查 + 验收 Agent/用户看图确认；共享记忆未发布（仅生成 `shared_publish_prompt`）。
