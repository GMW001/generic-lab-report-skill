# screenshot-memory — ticket index

- Spec: [`../../docs/specs/screenshot-memory.md`](../../docs/specs/screenshot-memory.md)
- Local tracker: one ticket per file under `issues/`, numbered in dependency order (`01`–`13`).
- Status vocabulary: `ready-for-agent` on all tickets; readiness is governed by each ticket's **被谁阻塞**.
- **实现状态（2026-12-27）**：01–10、13 已实现、测试并提交；11 适配器/测试/候选记忆已交付，但真实 VS Code smoke 被 DSH Low 完整性阻塞（保持 candidate）；12 独立 Agent 真实 PyCharm 全流程验收通过（用户确认 + finalize），VS Code 实机项仍 blocked。验收记录见 `acceptance/independent-acceptance-report.md`。
- Remaining frontier: 仅 ticket 11 的正常桌面 VS Code 实机 smoke；其余已完成。

| # | Ticket | Blocked by | Delivers |
|---|---|---|---|
| 01 | 统一适配器入口与脚本型适配器（fixture） | 无 | 一条命令跑适配器、产出标准证据、过门禁、结构化失败 |
| 02 | 声明式 recipe 适配器接入统一契约 | 01 | 声明式适配器与脚本型适配器可互换 |
| 03 | 首次学习：模板格式检查/描述/确认 + 显式填充范围 | 无 | 格式描述并请用户确认；用户选择填/不填哪些部分 |
| 04 | 截图需求、记忆卡与用户选择 | 01, 03 | 按软件+场景匹配记忆，展示记忆卡，用户选沿用/修改/重新适配 |
| 05 | 首次完整报告确认门 | 03, 04 | 选中部分完整报告给用户看并明确确认；sample 不能替代 |
| 06 | 适配器生命周期：candidate→verified、adapt 派生、版本保留 | 01, 04, 05 | 用户确认完整报告后才升 verified；旧条目不被覆盖 |
| 07 | 记忆失效检测与复验 | 04, 06 | 版本/OS/DPI/样张/上次失败触发 stale，必须复验 |
| 08 | 共享记忆发布、脱敏、导出/导入 | 06 | 用户确认后才可入共享库/分发包；去隐私；shared/local 不互覆盖 |
| 09 | 真实适配器：PyCharm + Tk 单帧重叠 | 01 | 一条命令完成 PyCharm+Tk 自动单帧重叠证据；真实 smoke |
| 10 | Code::Blocks 旧截图迁移为 `ported` 适配器 | 01 | 旧自动截图迁移到契约，先标 ported，有环境再复验 |
| 11 | 真实适配器：VS Code + Tk 单帧重叠 | 01, 09 | 第二 IDE 单帧重叠；真实 smoke |
| 12 | 独立 Agent 端到端验收、文档与计时 | 02, 05, 07, 08, 09, 10, 11 | 独立 Agent 全流程验收、文档、计时、范围声明 |
| 13 | 弹窗阻塞防护：不让 Agent 卡在应用弹窗界面 | 01 | 弹窗看门狗 → `popup_blocking` 快速失败 + 无害弹窗自动关闭 + 用户处理指引 |

## Rules

- 每个 ticket 是垂直切片：完成它就能演示/验证它承诺的端到端行为。
- 阻塞边只表示“开始前必须先完成”；没有阻塞项的 ticket 可立即开始。
- 未批准的改动不要越界修改父 spec；需要变更接口时在 ticket 内记录并保持既有测试绿色。
- 各 ticket 的验收标准以 `docs/specs/screenshot-memory.md` 为准；如果实现中发现冲突，先停下并回报，不自行放宽证据门禁。
