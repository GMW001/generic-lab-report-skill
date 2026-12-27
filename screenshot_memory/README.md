# 截图记忆库（screenshot-memory）

这里的 `builtin/` 随 skill 分发；用户现场适配的 candidate/记忆默认写到本机数据目录
（`%LOCALAPPDATA%\lab-report-skill\screenshot-memory`，可用 `LAB_REPORT_SCREENSHOT_MEMORY_ROOT` 或 `--memory-root` 覆盖）。
`shared/` 是用户确认后写入的共享库位置（脱敏后由用户显式发布，不自动写入）。

## 目录

- `builtin/index.json` — 随包内置记忆：Code::Blocks 17 的 `console_compact` / `console_overlap`（**ported**）；`pycharm.tk_single_frame_overlap`（**candidate**，2026.2.1 真实 smoke 已通过）；`vscode.tk_single_frame_overlap`（**candidate**，真实 smoke 受 DSH Low 完整性阻止，待正常桌面复验）。
- `shared/` — 共享库（`publish_to_shared` 写入；发布前需用户确认并脱敏）。
- 本机 `local` root — 用户首次适配的 `candidate` 与 verified 记忆（不随包分发）。

## 状态

- `candidate` — 新适配/派生副本，未经首次完整报告确认，不能当已验证。
- `verified` — 真实运行通过现有证据门禁 + 用户确认首次完整报告；可被首次学习匹配。
- `ported` — 旧实现已迁入新契约，但尚未在新契约下真实复验（Code::Blocks 17 当前状态）；不能冒充 verified。
- `stale` — 版本/OS/DPI/样张/上次运行失败触发，必须先 `screenshot-memory-revalidate`。

## 常用命令

```bash
# 查看某软件/场景的记忆卡（含来源、版本、状态、样张、需复验原因）
python core/cli.py screenshot-memory-candidates --software codeblocks17 --scene console_compact

# 登记新候选（adapt/new 首次适配）
python core/cli.py screenshot-memory-register --file candidate.json
python core/cli.py screenshot-memory-register --base <adapter_id> --new-adapter-id <id> --version 1.1.0

# 绑定候选到草稿的 adapt/new 截图需求
python core/cli.py screenshot-memory-bind --draft draft.json --requirement-id sr_001 --adapter-id <candidate_id>

# 失效记忆复验（失败保持 stale，不静默回退）
python core/cli.py screenshot-memory-revalidate --adapter-id <id> --context ctx.json

# 首次完整报告被用户确认后，预览/发布到共享库（不加 --user-confirmed 只预览，不写）
python core/cli.py screenshot-memory-publish --adapter-id <id> --shared-root screenshot_memory/shared
python core/cli.py screenshot-memory-publish --adapter-id <id> --shared-root screenshot_memory/shared --user-confirmed

# 导出/导入（导入的 verified 默认降为 candidate，需显式 --accept-verified 才信任）
python core/cli.py screenshot-memory-export --adapter-id <id> --out export_dir
python core/cli.py screenshot-memory-import --bundle export_dir
```

Code::Blocks 17 的真实环境复验见 `adapters/`/`adapters/PYCHARM_E2E.md` 与 ticket 10；当前环境没有 Code::Blocks 17，因此内置条目仍为 `ported`。
