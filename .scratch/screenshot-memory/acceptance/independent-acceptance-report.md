# 独立验收报告 — lab-report-skill v0.41.0 新模板首次学习（PyCharm + Tk 单帧重叠）

- 日期：2026-12-27（Asia/Shanghai）
- 验收 Agent：`ticket-12-acceptance`（独立验收；未参与实现，未阅读 core 实现源码/测试）
- 验收对象：`template.docx`（3 个内容区：实验结果 / 实验总结 / 附录）+ `user-brief.md` + `context.json`
- 工作目录：`<WORKSPACE>\lab-report-skill\.scratch\screenshot-memory\acceptance\run`（下称 `run/`）
- **独立 Agent 结论：通过（限定于本场景/本版本）**。首次完整报告经“拒绝 → 修订 → 重跑”后由验收用户确认；`first-report-confirm` → `accept` → `finalize` 全部成功；无阻断遗留。
  遗留限制见 §9（VS Code 未实机、拒绝反馈历史在当前产物中未保留但实现方已修等）。

## 1. 场景与需求达成

| 验收要求 | 结果 | 证据 |
|---|---|---|
| 只填第 1、2 部分（实验结果、实验总结），第 3 部分附录不填、保持原样 | 达成：`selected_part_ids=["part_002","part_003"]`；附录 cell 与模板逐字一致（`unselected_regions_unchanged=true`） | 最终报告；`verification` / `completion_report_rev1.json` |
| 首次学习新模板（`--first-learning`，非 sample） | 达成：draft → 5 个确认题 → 截图需求/记忆卡 → 首次完整报告 → 用户确认 → accept/finalize | `run/logs/01…34`；`run/acceptance-log.md` |
| 实验结果 1 个图位 `1.`，PyCharm + Tk 单帧重叠 | 达成：cell[0] 标题下含 `1.` + 1 张内嵌单帧重叠图（2129×1459）；无长描述文字 | 最终报告；`fig_result.png` |
| 真实运行、真实截图、真实退出码 | 达成：PyCharm 内 Shift+F10 运行 `main.py`，4 步真实点击 3、+、5、=；`exit_code=0, exit_code_observed=true`（Win32 退出码），`raw_ide_final_exit.png` 可见“进程已结束，退出代码为 0” | `evidence/first-run-20261227-142537/sr_001/run.json`、`verification.json` |
| 优先沿用内置 candidate 记忆 | 达成：展示记忆卡（builtin `pycharm.tk_single_frame_overlap` 0.1.0，candidate 未验证，verified_at=null）→ 用户选 reuse；确认后仅本地记忆升级 verified，builtin 不变 | `logs/12`、`logs/13`、`run/memory-local/index.json` |
| 实验总结由 Agent 写简短总结 | 达成：161 字一段，`audit-content ok=true`、`completion-check` 通过 | 最终报告 cell[1]；`content.json` |
| 用户查看完整报告后决定；确认前不标 verified/finalize | 达成：首版被拒（缺章节标题）→ 修正 `after_first` 重跑 → 用户确认；确认前未 finalize | §7、§8 |

**用户决定（按 user-brief 模拟）**：课程=程序设计，类型=实验报告；字体/字号/行距沿用模板（模板未读到显式值，CLI 显示“未读取到”）；截图方式 `ide_plus_gui`；流程图设为 `off`（仅附录标题关键词触发的默认 auto，用户只要 1 个图位+总结）；截图需求 `sr_001` = part_002 / slot `1.` / pycharm / tk_single_frame_overlap / ide_plus_gui；part_002 设 `figure_slots`（labels `1.`）；part_004 附录设 `fillable=false`；报告标题作为模板文字不列为可填项（`part_001` 已从候选移除、模板文字保留）。

## 2. 环境与版本

| 项 | 值 |
|---|---|
| Skill | lab-report-skill **v0.41.0**（SKILL.md frontmatter / 档案 `skill_version` / CHANGELOG） |
| 模板 | `acceptance/template.docx`，结构指纹 `5559dbf18bf0be82`，样式指纹 `0e8b1630db9ca784` |
| OS | Windows 11 (10.0.26300) |
| 屏幕 / DPI | 2560×1600 / 144（150%） |
| PyCharm | 2026.2.1，build 262.9437.214；`D:\PyCharm\PyCharm\PyCharm 2026.2.1\bin\pycharm64.exe` |
| PyCharm SDK | `<PYTHON_ENV>\envs\pytorch`（Python 3.10.20，Tk 8.6） |
| CLI Python | Python 3.13.14（`python core/cli.py`） |
| 适配器 | `pycharm.tk_single_frame_overlap` **0.1.0**（script，ide_plus_gui） |
| 隔离 profile 根 | `LAB_REPORT_PROFILES_ROOT=run/profiles` |
| 隔离本地记忆根 | `LAB_REPORT_SCREENSHOT_MEMORY_ROOT=run/memory-local`（未用 `--memory-root`，未指向 builtin） |
| 隔离 PyCharm profile | `<WORKSPACE>\pycharm_tk_runtime_acceptance`（适配器按 context 创建；未改用户原 profile） |
| 源文件 | `adapters/pycharm_tk/demo/tk_calculator/main.py`，SHA-256 `767b64031ba0f914b99d59032e8da63c89d457fc944047bdc3ae347a9020c1ae`（与 evidence `source_files` 一致） |

## 3. 关键命令与耗时（实测）

| 阶段 | 命令（摘要） | exit | 耗时 / 时间 |
|---|---|---|---|
| 查档案 | `lookup template.docx --course 程序设计 --report-type 实验报告` | 0 | 0.27 s（matches=[]） |
| 首次学习草稿 | `draft template.docx --course 程序设计 --report-type 实验报告 --user "验收用户（模拟）" --first-learning --out run/draft.json` | 0 | 0.27 s（4 候选、4 确认题） |
| 确认格式 | `answer draft.json --id q2 --value "沿用模板字体、字号和行间距"` | 0 | 0.25 s |
| 确认截图方式 | `answer --id q1 --value "<自然语言>"` → 枚举校验失败；`--value ide_plus_gui` 重试 | 1 → 0 | 0.30 → 0.26 s |
| 部分/编号/只读 | `part-remove part_001`；`part-set part_002→display_no1`、`part_003→2`、`part_004→3 --fillable false`；`part-set part_002 --content-kind figure_slots --figure-labels "1." --figure-layout ide_plus_gui` | 0 | 各 0.21–0.26 s |
| 范围/流程图 | `answer --id q3 …`；`answer --id q4 --value "只填第 1、2 部分"`；`set-setting --key flowchart --value off` | 0 | 约 0.2–0.3 s/条 |
| 截图需求 | `screenshot-requirements --draft draft.json --spec requirements.json` | 0 | 0.26 s（sr_001，1 个 builtin candidate） |
| 选记忆 | `screenshot-memory-decide --requirement-id sr_001 --decision reuse --adapter-id pycharm.tk_single_frame_overlap` | 0 | 0.25 s |
| 内容审计 | `audit-content content.json contract_with_parts.json --out content_audit.json` | 0 | 0.26 s（ok=true） |
| **首次报告 #1（失败）** | `first-report-run --draft run/draft.json --content run/content.json --out run/实验报告-完整.docx --evidence-dir run/evidence --context …\context.json --adapter-timeout-s 600` | **2** | **12.52 s**（14:18:40.65→14:18:53.13）`popup_blocking` |
| **首次报告 #2（修正后成功）** | 同上（draft 未改；Lead 修复无标题弹窗 grace 后） | 0 | **40.05 s**（14:21:19.85→14:21:59.86）；report SHA `5aef8454…`，后被拒 |
| 独立门禁（v1） | `completion-check … --out completion_report.json` | 0 | 0.32 s（ok=true, strict=true） |
| **用户拒绝** | `first-report-reject --draft run/draft.json --feedback "…缺章节标题…" --rejected-by "验收用户（模拟）"` | 0 | 0.24 s（14:25:23，revision=1） |
| **修订 write_mode** | `part-set --id part_002 --write-mode after_first`；`part-set --id part_003 --write-mode after_first` | 0 | 0.25 s + 0.21 s |
| **首次报告 #3（修订后成功）** | 同参数重跑 `first-report-run … --adapter-timeout-s 600` | 0 | **38.27 s**（14:25:37.38→14:26:15.61）；report SHA `44223c7e…` |
| 独立门禁（修订版） | `completion-check … --out completion_report_rev1.json` | 0 | 0.32 s（ok=true, strict=true） |
| **用户确认** | `first-report-confirm --draft … --report … --confirmed-by "验收用户（模拟）" --note "标题完整、真实单帧重叠截图、退出码 0，验收通过"` | 0 | 0.25 s（14:28:11） |
| **accept** | `accept run/draft.json` | 0 | 0.25 s（14:28:21，pending=0） |
| **finalize** | `finalize run/draft.json --profiles-root run/profiles` | 0 | 0.27 s（14:28:23） |
| 复用回显 | `use template.docx --course 程序设计 --report-type 实验报告` | 0 | 0.23 s（status=matched） |
| 记忆候选检查 | `screenshot-memory-candidates --software pycharm --scene tk_single_frame_overlap` | 0 | local verified + builtin candidate |

原始输出全部保存在 `run/logs/`（`01_lookup.txt` … `34_profile-list.txt`）；详细过程日志见 `run/acceptance-log.md`。

## 4. 首次失败与弹窗误杀（popup false positive）发现/修复验证

- **失败现象**：首次 `first-report-run` 于 12.52 s 返回 `ok=false, status="failed", error_code="popup_blocking"`，原文：
  `截图需求 sr_001 的适配器失败：检测到阻塞弹窗，已中止适配器进程：（无标题窗口） [pycharm64.exe / SunAwtDialog]`
- **弹窗信息**：`hwnd=9373770`, `pid=27372`, `process=pycharm64.exe`, `title=""`（无标题）, `class_name=SunAwtDialog`, `owner=5572754`（主窗）, `kind=user_required`, `scope=scoped`。失败后 `popup-scan` → `count=0`（弹窗随被中止进程消失）。
- **误杀证据**：隔离 profile 于 14:18:42 创建、14:18:43 启动 PyCharm、14:18:44 打开 tk_calculator、14:18:48 起正常建索引；`idea.log` 无弹窗文案且索引/项目加载仍在正常推进 → 判断为看门狗对 PyCharm 冷启动/索引进度类无标题 `SunAwtDialog` 的误判（Lead 确认）。现场保留：`run/logs/15_first-report-run.log`、`run/first-report-run-failure.json`、`run/evidence/first-run-20261227-141840/`、`run/evidence/pycharm_isolated_idea.log`。
- **修复**：有标题弹窗 grace 4.5 s；无标题启动/进度窗 grace 改为 20 s（`untitled_grace_s`）；真正永久卡住的无标题弹窗仍检测（Lead 说明，单测通过）。
- **修复验证**：随后两次 `first-report-run` 均在同类冷/温启动下成功（40.05 s、38.27 s）；日志显示标准启动 `Start Failed` 后回退隔离 profile（`launch_ms=6313 / 6900`），`samples` 无 `popup_blocking`、`warnings=[]`；两次独立 `popup-scan` 均 `count=0`。
- **额外发现并已由实现方修复**：首次成功后 `manifest` 仍是嵌入前 `needs_assets`；修订版起已同步为最终 `status=passed, ok=true, complete=true, final_verification.ok=true`（见 §5）。

## 5. 最终报告、真实证据与门禁

**最终报告（第 2 版，用户确认版）**
- 路径：`run/实验报告-完整.docx`（260,766 B）
- SHA-256：`44223c7ec9723f0df70e1e4b1b0df699add344d1f1315b71d6c363ffa2ddce41`
- 内容（python-docx + zip 独立核查）：
  - 正文标题：`程序设计实验报告（screenshot-memory 独立验收样例）`；
  - cell[0]：`五、实验结果（包括设计效果、测试数据、运行结果等）` → `1.` → 1 张 inline 图片；无长描述/占位；
  - cell[1]：`六、实验总结` → 161 字总结（与 `content.json` 逐字一致）；
  - cell[2]：`七、附录…` + `本部分保持模板原样（验收时不选择填充）。` 与模板逐字一致；
  - 嵌入媒体唯一：`word/media/image1.png`，243,345 B，SHA-256 `6444ee3635c382b234ad302646547628f9e8734d82eefa2929e475f036a92a2b`（= 新 evidence 主图）；2129×1459，inline 3556000×2436920 EMU。
  - 报告 SHA 实测与 `report_sha256`、`confirmed_report_sha256`、`first_run_confirmation.report_sha256` 一致。
- 旧版（被拒，缺章节标题）备份：`run/backups/rejected_v1_实验报告-完整.docx`，260,185 B，SHA-256 `5aef84540b127cb2071d49609a8ad7af1fbe9427f50df71bd368dbeae13d4f72`。

**最终真实证据（`run/evidence/first-run-20261227-142537/`，38 个文件）**
- `evidence_index.json`（15,734 B，SHA-256 `f9b119fd41234627b97ab5c628694da8f61c03ffd035d0f0ac37be385795e263`）：
  - `kind=gui, layout=ide_plus_gui, run_id=20261227-142546-bc043c`；1 个 figure：slot `1.`, part_id `part_002`, task `sr_001`；
  - `single_frame=true, composite=false, overlap_confirmed=true, auto_verified=true, overlap_ratio=0.9442, app_above_ide=true, min_ratio=0.5, obstructions=[]`；
  - `exit_code=0, exit_code_observed=true`；4 个交互全 `pass=true`（点击 3 / + / 5 / =，ROI diff 生效）；
  - `visual_review.review_type=automatic_pixel_check, human_reviewed=false`（自动像素/几何复核，非语义确认）；`cleanup.temp_files_removed=true, user_files_restored=true`；
  - `source_files[0]` = main.py，SHA `767b6403…`（与当前文件一致）。
- 主图 `sr_001/fig_result.png`（243,345 B，SHA `6444ee…`）：Tk 窗口 `PyCharm Tk 计算器` 显示 `3 + 5 = 8`，叠在 PyCharm `main.py` 编辑器 + Run 面板（`[tk_calculator] = -> 3 + 5 = 8`）上，同一帧；已人工（验收 Agent）查看。
- `sr_001/raw_ide_final_exit.png`（250,158 B，SHA `0a939bcccf7083a6f85488e3c71dc487c266767366c07507d70b3751fcaebf8c`）：Run 面板显示 `窗口关闭，进程退出代码 0` / `进程已结束，退出代码为 0`。
- `sr_001/raw_app_result.png`（34,526 B，SHA `972c7bb16e1f5e85c30be740a987d2ab70684126e3f854ec61cb4e3942692714`）；另有 5 状态 fig/raw/diff、`run.json`、`verification.json`（`ok=true`，raw_ide=6/raw_app=5/composites=5/overlap_single_frame=5/interactions=4）、`adapter_log.json`、`evidence_spec.json`。
- `run/实验报告-完整.manifest.json`（6,839 B，SHA `b5c04523b0d48e19709bc9be7ad2295a1c85845ca911f7bd5d4e101af3272798`）：`status="passed", ok=true, complete=true, completed_at=2026-12-27T14:26:15+08:00`，`final_verification.ok=true, errors=[], warnings=[]`，`evidence_index` 指向上述新 index；`render.write_modes={part_002: after_first, part_003: after_first}`。其中旧 `verify` 字段仍保留嵌入前中间结果（`ok=false`），最终态看 `final_verification`/`status`。
- 独立 `completion-check`（新 evidence）：`run/completion_report_rev1.json`（SHA `51a3b09f57e8153768e5084c30a20342c5890147f1fb7b3e3fc0228808afa094`），exit 0，**ok=true, strict=true, errors=[], warnings=[]**；`figure_evidence.media[0]` new_media=1/expected=1，actual=expected=`6444ee…`。
- 首轮成功版（被拒）证据保留：`run/evidence/first-run-20261227-142120/`，主图 `ba83d6c9…`；对应报告 260,185 B / `5aef8454…`。

## 6. 拒绝与修订记录

1. **用户拒绝首版**（14:25:23）：`报告缺少“五、实验结果（包括设计效果、测试数据、运行结果等）”与“六、实验总结”的章节标题；标题应保留，选中部分内容在标题下完整生成`。
   - `first-report-reject` 返回：`status=rejected, revision=1, rejected_at=2026-12-27T14:25:23+08:00, rejected_by=验收用户（模拟）`，feedback 已记录；见 `run/logs/22_first-report-reject.txt`。
2. **根因**：part_002/part_003 默认 `write_mode=replace`，将 “标题段 + 空白占位段” 的整个表格单元格替换，导致两个章节标题被正文覆盖。首版报告 `word/document.xml` 中两个标题出现 0 次（`run/logs/20` 时已由独立内容核查发现）。
3. **修订**：仅将两个选中 part 改为 `write_mode=after_first`；`content.json`（SHA `a3302eed…`）、已确认范围、记忆选择、截图需求等均未变。未手改 docx。新增的 `heading_would_be_replaced` 预检（SKILL/docs 更新）与 `after_first` 保护在本轮按用户反馈执行；未再制造一次缺标题报告。
4. **重跑**：38.27 s 成功；新报告两个标题各出现 1 次，标题下内容/截图完整（见 §5）；新 evidence index 与旧版不同（新捕获，SHA `6444ee…`）。
5. **观察（实现方已修，未在本轮重测）**：`first-report-reject` 在 draft 中写入的 `revision=1`、`feedback=[…]`、`rejected_at/rejected_by` 被后续 `first-report-run` 的 `first_report` 覆盖清空（当前 draft 为 `revision=0, feedback=[]`，无 `rejected_at`）。本次拒绝历史只保留在 `run/logs/22_first-report-reject.txt` 与 `run/backups/draft_v6_before_reject.json`。Lead/实现方确认拒绝反馈历史保留问题已修复；本轮验收在修复前完成修订，未重测修复后行为。

## 7. 确认 → accept → finalize 结果

- **`first-report-confirm`**（14:28:11，exit 0，0.25 s）：
  - `first_report.status=confirmed`；`confirmed_at=2026-12-27T14:28:11+08:00`；`confirmed_by=验收用户（模拟）`；`confirmation_note=标题完整、真实单帧重叠截图、退出码 0，验收通过`；
  - `confirmed_report_sha256=44223c7e…`；
  - `promotions=[{adapter_id: "pycharm.tk_single_frame_overlap", version: "0.1.0", requirement_id: "sr_001", result: "promoted_verified", verified_at: "2026-12-27T14:28:10+08:00"}]`；
  - `shared_publish_prompt` 已生成：`needs_user_confirmation=true`，候选 `[pycharm.tk_single_frame_overlap 0.1.0]`，`default="暂不发布（仅保留在本地记忆）"`。**未自动发布**；`screenshot_memory/shared/` 不存在。
- **`accept`**（14:28:21，exit 0，0.25 s）：`status=accepted, accepted_at=2026-12-27T14:28:21+08:00, pending_confirmations=0`。
- **`finalize`**（14:28:23，exit 0，0.27 s）：`profile_id=验收用户（模拟）/5559dbf18bf0be82`；`profile_dir=run/profiles/验收用户（模拟）/5559dbf18bf0be82`；manifest：`profile_version=1, status=accepted, skill_version=0.41.0`；`profiles/index.json` 1 条档案。
- **`use` 复核**（0.23 s）：`status=matched, profile_version=1, style_check=matched`，`fill_plan.part_ids=["part_002","part_003"]`；返回可读参数回显（见 §8）。

## 8. 最终 memory 与 profile 状态

**本地记忆（隔离）`run/memory-local/index.json`**（4,208 B，SHA `6c2765f7ba9b97112318b23a06772febc323c4026c6a93d66f027fb41bc8b47b`）：
- 1 条覆盖条目：`pycharm.tk_single_frame_overlap` **v0.1.0**，`status="verified"`；
  - `verified_at="2026-12-27T14:28:10+08:00"`；`verified_on={software_version:"2026.2.1 (262.9437.214)", os:"Windows 11 (10.0.26300)", dpi:144}`；`verified_by="验收用户（模拟）"`；
  - `verification_report_sha256="44223c7e…"`；`verification_report_path=…\run\实验报告-完整.docx`；`verification_evidence_index=…\run\evidence\first-run-20261227-142537\evidence_index.json`；`verification_history` 1 条；
  - `adapter_dir=…\adapters\pycharm_tk`；`entry=…\adapters\pycharm_tk\adapter.py`；`reference_samples=[…\run\evidence\first-run-20261227-142537\sr_001\fig_result.png]`。
- `screenshot-memory-candidates` 复核：本地 verified 条目（source=local，verified_at 如上）排在前面；builtin candidate 仍并列显示。
- **builtin 未被修改**：`screenshot_memory/builtin/index.json` SHA-256 仍为 `1f9bb60ed5d445ccfc98260c439ac85bbf4bcb583b6939abf6f016bb67be19f6`；其中 `pycharm.tk_single_frame_overlap` 仍 `status="candidate", verified_at=null`。
- **用户真实本地记忆未写入**：`C:\Users\<user>\AppData\Local\lab-report-skill\screenshot-memory` 不存在；`--memory-root` 未使用，仅通过 `LAB_REPORT_SCREENSHOT_MEMORY_ROOT=run/memory-local`。

**档案 `run/profiles/验收用户（模拟）/5559dbf18bf0be82/`**：
- `first_run_confirmation.json`（2,570 B，SHA `81146dd56ac6c8adc684b3afa2aace76fc1acb4349a943320e79a8f3606a1595`）：`status=confirmed`、`report_sha256=44223c7e…`、`confirmed_at/by`、`selected_part_ids=[part_002, part_003]`、`promotions`（promoted_verified）、`shared_publish_prompt`、`confirmed_report_sha256`。
- `screenshot_bindings.json`（8,293 B，SHA `ce7a68236262afab306544c225da4b8d4931468bf999ddfaccadee1e88eab1d1`）：`requirements[0]` = `sr_001`（part_002 / slot `1.` / pycharm / tk_single_frame_overlap / ide_plus_gui，参数与 context 一致）；`bindings[0]`：`decision=reuse, adapter_id=pycharm.tk_single_frame_overlap, adapter_version=0.1.0, decided_at=14:18:23`；`all_decided=true`。`selected_memory` 快照记录的是当时决策时的 builtin candidate（未验证）状态；确认后由 `first_run_confirmation.promotions` + 本地 verified 覆盖条目完成升级。
- `settings.json`：`fill_scope=all`（user_confirmed）、`typography=inherit_template`、`screenshot=auto`、`screenshot_mode=ide_plus_gui`、`flowchart=off`、`writing_style=academic`、`numbering=template_order`。
- `fill_scope.json`（SHA `4fdcb594…`）：`mode=all, part_ids=[part_002, part_003], not_filled_part_ids=[], status=accepted`。说明：附录 part_004 因设为 `fillable=false`（模板自带内容只读）而不在 fillable 集合中，故 `not_filled_part_ids` 为空；最终报告已核对附录逐字未变。
- 其余：`manifest.json`、`template.docx`、`template_contract.json`、`typography.json`、`assets_options.json`、`change_log.json`、`formal_preferences.json`、`style_card.md`、`feedback.jsonl`（0 B）、`history` 等。

**最终可读参数回显（`use` 输出 / `params-report --profile` 等价）**

```text
本次使用：template
课程/类型：程序设计 / 实验报告
档案：验收用户（模拟）/5559dbf18bf0be82（档案版本 v1；技能版本 v0.41.0）
填充范围：全部可填区域（fill_scope=all；2/2 部分）

字体与版式：
- 字体：未读取到（沿用模板）
- 字号：未读取到（沿用模板）
- 行距：未读取到（沿用模板）

其他参数：
- 编号：按模板当前顺序；模板有编号则沿用（template_order）
- 写作风格：固定学术实验报告体（academic）
- 运行截图：自动生成（auto）；截图方式：GUI 单帧重叠（ide_plus_gui）
- 流程图：不生成（off）
```

## 9. 遗留限制与观察（不阻断本次验收）

1. **VS Code 未实机**：`vscode.tk_single_frame_overlap` 仍为 candidate/verified=false（DSH Low 完整性下 Electron 启动受阻，见 CHANGELOG/SKILL）；本轮只实测 PyCharm 2026.2.1 + Windows 11 + DPI 144 + 自带 Tk 计算器 demo，其它版本/DPI/任意 Tk 程序/其它软件未实机验证。
2. **拒绝反馈历史**：本轮“拒绝 → 重跑”时，按当时实现，拒绝记录（revision=1/feedback/rejected_at）被重跑覆盖（当前 draft `revision=0, feedback=[]`）；仅存于 `run/logs/22_first-report-reject.txt` 与 `run/backups/draft_v6_before_reject.json`。实现方确认代码已修，本轮未重测修复后行为。
3. **`visual_review` 是自动像素/几何复核，不是语义确认**：`review_type=automatic_pixel_check, human_reviewed=false`。语义正确性（3+5=8、代码/Run 面板与 Tk 同帧）由验收 Agent 看图 + 验收用户确认覆盖。
4. **manifest 中间字段**：成功版 manifest 已 `passed/complete` 且 `final_verification.ok=true`，但保留了嵌入前 `verify.ok=false` 历史字段；`first_report.generation_status` 仍记录 `needs_assets`（首次生成阶段）。最终门禁以 `final_verification` / `first-report-run.verification` / `completion_report_rev1.json` 为准。
5. **`fill_scope.not_filled_part_ids=[]`**：附录以 `fillable=false` 方式排除，未列入 not_filled；报告已确认附录逐字保留（见 §8）。
6. **耗时**：无固定 SLA；首次 PyCharm 隔离 profile 预热后 `launch_ms≈6.3–6.9 s`，两次成功总耗时 40.05 s / 38.27 s；首次失败 12.52 s 是看门狗误杀（已修）。更慢的冷启动环境可能更长（文档建议 `--adapter-timeout-s 600`、`launch_timeout_s≥240`）。
7. **共享发布**：未发布（默认“暂不发布”）；共享根不存在。
8. **验收 Agent 未修改 skill 代码/测试**：`git status` 仅见实现方先前对 `core/first_report.py`、`tests/test_first_report.py` 的修改（非本 Agent 所做）以及未跟踪的 `acceptance/run/`；本 Agent 仅写 `acceptance/run/` 与本报告。
9. 未创建第三个报告版本：完整报告仅 v1（被拒，SHA `5aef8454…`，backups）与 v2（确认通过，SHA `44223c7e…`）两版；修订只改 write_mode 并重跑，未手改 docx。

## 10. 产物索引

- 最终确认报告：`run/实验报告-完整.docx`（SHA `44223c7e…`）、`run/实验报告-完整.manifest.json`
- 最终证据：`run/evidence/first-run-20261227-142537/`（`evidence_index.json`、`sr_001/fig_result.png`、`raw_ide_final_exit.png`、`raw_app_result.png`、`run.json`、`verification.json`、`adapter_log.json` 等）
- 独立门禁：`run/completion_report_rev1.json`；`run/logs/27_completion-check_rev1.txt`
- 修订记录：`run/logs/22_first-report-reject.txt`、`run/logs/23_part-set_after_first.txt`、`run/logs/25_first-report-run_rev1.log`、`run/backups/rejected_v1_*`
- 确认/finalize：`run/logs/29_first-report-confirm.txt`、`run/logs/30_accept.txt`、`run/logs/31_finalize.txt`、`run/logs/32_use_after_finalize.txt`、`run/logs/33_memory-candidates_after_finalize.txt`、`run/logs/34_profile-list.txt`
- 隔离记忆/档案：`run/memory-local/index.json`；`run/profiles/index.json`、`run/profiles/验收用户（模拟）/5559dbf18bf0be82/`
- 首次失败现场：`run/logs/15_first-report-run.log`、`run/first-report-run-failure.json`、`run/evidence/first-run-20261227-141840/`、`run/evidence/pycharm_isolated_idea.log`
- 详细逐条过程：`run/acceptance-log.md`；全部命令输出：`run/logs/01…34`
- 关键 SHA 速查：report `44223c7e…`；evidence index `f9b119fd…`；主图 `6444ee36…`；raw_ide_final_exit `0a939bcc…`；manifest `b5c04523…`；completion rev1 `51a3b09f…`；memory-local index `6c2765f7…`；builtin index `1f9bb60e…`；first_run_confirmation `81146dd5…`；screenshot_bindings `ce7a6823…`；被拒报告 `5aef8454…`；draft 最终 `e8395423…`；content `a3302eed…`。

---

**最终结论：独立验收通过（Python/PyCharm 2026.2.1 / Windows 11 / DPI 144 / Tk 计算器 demo）。** 需求、真实单帧重叠图证、首次完整报告确认门、candidate→verified 本地升级、builtin 不变、隔离 profile/first_run_confirmation/screenshot_bindings 均核验通过；遗留限制已列明。
