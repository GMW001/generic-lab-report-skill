# 01: 统一适配器入口与脚本型适配器（fixture）

**要构建什么**：给一条截图需求，调用方通过一个统一的适配器入口执行脚本型适配器；适配器负责自己的完整路径并输出标准证据，系统用现有 verify/bundle 门禁验收，成功返回可用的图形结果与耗时，失败返回结构化错误与 next_actions。先用 fixture 适配器把成功/失败两条路径端到端跑通，不依赖真实 IDE。

**被谁阻塞**：无（可立即开始）

**状态**：ready-for-agent

- [ ] 存在一个公共入口（CLI/库 API 皆可）接收 `ScreenshotAdapter` 请求（适配器标识、截图需求、本次项目/源码/输入/输出目录），调用适配器，不要求核心代码按 PyCharm/VS Code/Code::Blocks 分支。
- [ ] 适配器输入/输出契约与 spec 第 2 节一致：输入 JSON 包含 requirement/context/out_dir；输出包含 ok/status/error/next_actions/evidence（run_json、figures、verification）/timings；脚本适配器与后续声明式适配器共用该契约。
- [ ] 一个 fixture 脚本适配器可以产出标准证据（单帧重叠或单窗口，按需求），并**通过现有 `ide-run-capture` verify 与 bundle/evidence gate**；不新建第二套校验器。
- [ ] 非零退出、缺输出文件、畸形 JSON、缺证据、门禁失败都返回 `ok=false`、明确 `error_code`/`error` 与 `next_actions`，绝不误判为成功。
- [ ] 结果包含适配器/软件/场景与分阶段耗时（至少总耗时与适配器执行耗时）；正常路径不调用 CUA。
- [ ] 自动测试覆盖成功、失败、畸形输出与非零退出；现有测试套件保持绿色。
- [ ] 适配器运行不会写死具体软件路径；软件差异仅通过适配器参数/实现进入。
