# Screenshot Memory — 软件截图适配器与记忆库

**Status**: ready-for-agent  
**Feature slug**: screenshot-memory  
**Product**: `lab-report-skill`（内置 `ide-run-capture` 同步维护）  
**Date**: 2026-12-27  
**Origin**: 对实验5 v0.39 未重叠报告与“其他 Agent 无法有效使用截图技能”的 grilling → to-spec

## Problem Statement

实验报告截图目前对使用 skill 的 Agent 不可靠，也不高效：

1. **不可用/不合标准**：Agent 可能切错窗口、把 PyCharm 盖住、拍不到程序窗口叠在 IDE 上的画面，或者把两张分拍图拼在一起；旧流程没有自动重叠约束，`visual_review` 与门禁又不检查形态，错误证据能一路通过。
2. **耗时大**：Agent 用虚拟桌面/CUA 逐步定位窗口、点击、校准坐标、等待、重拍；这些操作对“截图”这件事本身是低效的。一次报告可能要 30 分钟，其中约一半是失败重试。
3. **不可复用**：Code::Blocks 曾经有一套专用的、快速的自动截图实现，但它是一次性脚本；换一个软件（PyCharm、VS Code、Excel 等）或换一个模板，就要从零再写一次流程，且没有地方保存已验证的截图方法。
4. **首次学习不完整**：模板首次学习主要围绕字体/版式与 `sample`，没有把“这份报告需要哪些软件截图、什么形态、怎么截”一并问清楚；首次运行也可能只给用户一个 `[样品]`，没有交付用户选中部分的完整报告。

用户要的不是更会操作 CUA 的 Agent，而是：**任何软件，适配一次后，后续由程序化适配器快速、准确、按报告标准截图；适配与使用方式可以被记忆、复用、核验和共享。**

## Solution

在 `lab-report-skill` 中增加一层**按软件与截图场景组织的截图适配器 + 记忆库**，并把首次完整报告确认作为新模板学习的最终验收门。

1. **首次学习一个新模板**：先检查并描述模板字体、字号、行间距等格式，询问用户是否按该格式生成；再询问用户**需要填哪些部分、哪些不填**；再问清每个需要截图的题号/图位需要什么软件、什么形态、怎么操作。
2. **截图记忆匹配**：对每个截图需求，检索内置共享库与本机记忆；向用户展示记忆卡（软件、场景、来源、版本、验证日期、样张），询问“沿用 / 基于它修改 / 重新适配”。同一模板后续使用不再重复询问；新模板命中旧软件/场景时仍要做这一次确认。
3. **截图适配器**：把软件截图流程封装为统一契约的适配器——声明式 recipe 或脚本型适配器。适配器负责启动或打开、准备/编译/Run、输入或交互、窗口布局/单帧重叠、抓图裁剪、证据输出的完整路径。常规运行只调用适配器，**不要求 Agent 用 CUA/虚拟桌面逐步定位**。
4. **首次完整报告确认**：按用户选中的填充范围，生成这些部分的完整内容与真实截图（不是占位、不是文字描述、不是样张），通过报告与证据门禁后交给用户查看。用户确认后，模板档案才完成首次学习，本次新适配器才升级为 `verified`；用户不满则修改、重拍、重适配后再次确认。
5. **记忆共享**：适配器与记忆可分内置共享库与用户本地库。首次完整报告确认后，再询问用户是否将新适配器脱敏写入共享 skill 仓库/分发包；用户确认才可发布。匹配时同时展示共享与本地候选，由用户选择是否采用。
6. **沿用既有证据硬门禁**：GUI 的 `ide_plus_gui` 必须是程序窗口叠在 IDE 上的自动单帧重叠图；横向拼接、无自动重叠校验的图一律拒绝。不新增第二套证据校验器。

## User Stories

1. As a user learning a new template, I want the Agent to inspect the template's fonts, sizes, line spacing and other formatting and describe them back to me, so that I can decide whether the generated report should follow the template formatting.
2. As a user learning a new template, I want to be asked which fillable parts to fill and which not to fill, so that the report only changes what I asked for.
3. As a user, I want the selected parts to be complete — real generated content, real screenshots, no placeholders, no "describe the result in words", no sample-only content — so that the first report I see is actually deliverable.
4. As a user, I want unselected template parts to remain untouched, so that my original template content is not silently overwritten.
5. As a user, I want the first learning flow to ask which software screenshots are needed, in which scene/layout, and how the program should be operated, so that screenshot requirements are explicit rather than guessed.
6. As a user, I want requirements collected per part/slot (e.g. experiment 1 Code::Blocks console, experiment 2 PyCharm+Tk overlap), so that one report can mix multiple software/screenshot forms.
7. As a user, I want previously verified screenshot memories for the same software + scene to be shown to me during first-time template confirmation, so that I can choose whether to follow an existing proven method.
8. As a user, I want to choose among "use this memory", "modify based on it", or "adapt from scratch", so that I am never forced into a stale or unsuitable method.
9. As a user, I want to see the memory's source (builtin/shared/local), software/version, verification date, status, and reference sample image, so that I can make an informed choice.
10. As a user, I want multiple candidate memories (or multiple versions for the same software/scene) listed when they exist, so that I can select the right one or create a new candidate.
11. As a user, I want no "memory reuse" question when no verified or candidate memory exists; I want to enter a first-adaptation flow directly instead.
12. As a user, I want a new screenshot adapter to be written only as a candidate, and to become `verified` only after it has really run, produced gate-passing evidence, and my first complete report is confirmed — not merely because an Agent claims it works.
13. As a user, I want the first run of a new template to result in a complete report for my selected parts, so that I can review the real output instead of receiving a document labelled "sample" or "preview" as the deliverable.
14. As a user, I want the first complete report to include the actual selected content, actual embedded screenshots, correct formatting and passing verification/completion checks, so that I can judge whether the template profile and adapters are ready to be remembered.
15. As a user, I want to reject the first complete report with specific feedback; when I reject, I want the Agent to revise, re-capture, or re-adapt and show me another complete report, without marking the work verified.
16. As a user, I want my explicit confirmation to be recorded with the report hash, timestamp and confirmer, so that no Agent can later claim I approved a sample or an incomplete report.
17. As a user, I want the first-run confirmation to bind adapter verification: new adapters stay `candidate` until the first complete report containing them is confirmed, so that a single lucky screenshot run cannot become permanent memory.
18. As a user, I want a later use of the same template to reuse its profile and already-confirmed screenshot memories without asking the same onboarding questions again, so that repeated reports are fast.
19. As a user, I want a different report that needs the same software + screenshot scene to still prompt me with the previous memory and ask whether to use it, so that reuse across reports is deliberate.
20. As a user, I want memories to be marked stale and require revalidation when the software version, OS, DPI, sample, window structure, or last run result indicates a change, so that old automation is not silently reused after the UI moves.
21. As a user, I want the system to fail clearly and tell me the next action when a screenshot cannot be produced to standard, instead of silently falling back to side-by-side composition.
22. As a user, I want GUI evidence to be a single-frame overlap screenshot where the program window sits over the IDE and both are visible in one screen frame, so that the screenshot matches the report's required form.
23. As a user, I want old horizontal concatenations and manually marked overlap images without automatic overlap verification to be rejected, so that the previous failure cannot recur.
24. As a user, I want the final exit code to come from the real IDE Run panel or observed runtime result, not from an OCR guess, so that the evidence remains truthful.
25. As a user, I want Code::Blocks' previously working automatic screenshot behavior preserved and migrated into the adapter/memory model, so that existing value is not lost.
26. As a user, I want the old Code::Blocks adapter to be marked `ported` until it really runs under the new contract, so that historical verification is not confused with current verification.
27. As a user, I want VS Code + Tk single-frame overlap to be the second-IDE acceptance case, and I want non-IDE software (Excel/browser) explicitly deferred rather than falsely claimed as supported.
28. As a user, I want the regular adapted screenshot path to be programmatic and fast, not a sequence of Agent CUA window-hunting steps, so that screenshot time drops substantially after adaptation.
29. As a user, I want timing recorded for each stage without a rigid minute cutoff, so that "faster" is measured and bottlenecks are visible rather than negotiated as an arbitrary SLA.
30. As a user, I want any Agent — not a separately defined "weak agent" or "strong agent" class — to be able to read the SKILL and complete the workflow, so that the method does not depend on Agent persona or intelligence assumptions.
31. As an Agent using the skill, I want to know the exact required order and current state of onboarding, so that I do not skip screenshot requirements or invent a memory decision.
32. As an Agent using the skill, I want to call one uniform screenshot command for a requirement and let the selected adapter handle the entire path, so that I do not need software-specific window management, coordinate calibration, or evidence assembly.
33. As an Agent using the skill, I want new software to be added only through a documented adapter contract, so that adding software does not require changing core report logic.
34. As an Agent using the skill, I want structured failure diagnostics and next actions when an adapter is missing, stale, unavailable, or fails, so that I can ask the user for the right thing rather than guess.
35. As an Agent authoring an adapter, I want declarative recipes for simple flows and script adapters for complex flows to expose the same input/output contract, so that Code::Blocks-style automation still fits.
36. As an Agent authoring an adapter, I want to run it against a real target and produce standard evidence, so that its verification is grounded in the same gate as all other evidence.
37. As a user, I want newly adapted software to be shareable through the skill repository/distribution only after I confirm, with user paths, source files, account details and exercise data removed, so that sharing is possible without leaking my local context.
38. As a user, I want built-in/shared memories and local memories both searchable, with clear provenance and versioning, so that a shared update does not silently overwrite a local adaptation.
39. As a user, I want an adapter authoring attempt that never produces a valid overlap or complete report to stop and ask for user input, rather than delivering a fabricated or degraded screenshot.
40. As a user, I want the first-run requirements on typography, fill scope and screenshot needs to be asked together during the first learning conversation, so that I do not answer the same questions across separate sessions.
41. As a user, I want an explicit way to decline a suggested memory and choose "adapt from scratch", after which the old memory remains untouched and the new candidate is separate.
42. As a maintainer, I want memory records and shared adapters to carry provenance, version, verification evidence and sample images, so that contributions can be reviewed and rolled back.

## Implementation Decisions

### 1. Domain model and states

- **ScreenshotRequirement**: one screenshot needed by a selected part/slot: `software_id`, `scene`, `layout`, `description`, optional `reference_sample`, optional user-specified `interaction` / input parameters. Requirements are per part and slot; a report may contain several.
- **ScreenshotAdapter**: one software × scene × flow adapter. Contains a stable `adapter_id`, `software_id`, `software_label`, `scene`, `layout` (`single_window` or `ide_plus_gui` for this scope), `adapter_kind` (`declarative_recipe` or `script`), parameter schema/defaults, entry point/runner reference, status, version, provenance, verification evidence, reference sample(s), timestamps and `verified_on`.
- **ScreenshotMemoryEntry**: a directory record for an adapter plus human-readable memory card (software, scene, status, source, version, verification date, sample, what it does, parameters, known limitations, provenance). Machine index is authoritative for matching; Markdown is generated/maintained as readable memory.
- **TemplateBinding**: stored in the template profile: selected fill parts (and explicitly excluded parts), screenshot requirements, chosen `adapter_id` per requirement, report-specific parameters, first-run confirmation record.
- **AdapterStatus**: `candidate` (new/untested or modified), `verified` (real run + gate + complete-report user confirmation), `ported` (legacy behavior migrated, not yet revalidated under the new contract), `stale` (needs revalidation). `stale` is not usable without revalidation; `verified` never silently degrades.
- **MemorySource**: `builtin` (shipped with skill), `shared` (in the skill repo/distribution, including user-contributed adapters accepted for sharing), `local` (user machine only).
- **MemoryDecision**: `reuse`, `adapt` (copy existing memory into a new candidate), `new` (adapt from scratch). Existing verified entries are never mutated in place by "adapt"; they are copied/versioned.

### 2. One new seam: Screenshot Adapter contract (process boundary)

All software-specific differences are behind one uniform, process-level contract. Core onboarding, memory, report generation and evidence validation must not branch on PyCharm, VS Code, Code::Blocks or any other software name.

- A **single adapter invocation** receives one JSON request and writes one JSON result plus an evidence directory.
- Both declarative-recipe adapters and script adapters implement the same contract; the declarative runner compiles a recipe into the same invocation shape. Existing `screenshot-recipe` capabilities are an implementation substrate for declarative adapters, not a second public contract.
- The adapter owns the full path for its scene: start/attach the software, open the correct project/file, prepare inputs, compile/Run/interact, wait, arrange the required window state (including single-frame overlap), capture/crop/compose as allowed by the requirement, and emit standard evidence.
- The core owns: requirement resolution, memory matching/user decision, adapter selection/invocation, passing report-specific parameters, collecting results, running existing evidence/report gates, and state transitions.

Decision-dense type shape (from the agreed design):

```json
// input (one file passed to the adapter; report-specific parameters only)
{
  "adapter_id": "pycharm.tk_single_frame_overlap",
  "requirement": {
    "software_id": "pycharm", "scene": "tk_single_frame_overlap",
    "layout": "ide_plus_gui", "part_id": "part_018", "slot": "1.",
    "description": "计算器 3+5=8"
  },
  "context": {
    "project_dir": "<current run>", "source_files": ["..."],
    "input_text": "<optional>", "interaction_steps": ["..."],
    "profile_settings": "only what the adapter needs",
    "output_dir": "<current run evidence dir>"
  }
}
```

```json
// output (stdout JSON or output file; evidence paths relative to output_dir)
{
  "ok": true, "adapter_id": "...", "software_id": "...", "scene": "...",
  "status": "success", "error": null, "next_actions": [],
  "evidence": {
    "run_json": "run.json",
    "figures": [
      {"slot": "1.", "path": "fig_calculator.png", "sha256": "...",
       "single_frame": true, "composite": false, "overlap_confirmed": true,
       "overlap": {"ok": true, "auto_verified": true, "app_above_ide": true,
                   "overlap_ratio": 1.0, "obstructions": []}}
    ],
    "verification": "verification.json"
  },
  "timings": {"total_ms": 0, "stages": {"launch": 0, "run": 0, "capture": 0}},
  "software_version": "...", "os": "...", "dpi": null
}
```

- Non-zero exit or `ok=false` must include a structured `error_code`, a safe human-readable `error`, and `next_actions`; the runner must never interpret missing output as success.
- Adapters may use deterministic programmatic automation internally (Win32 window operations, scripted clicks/hotkeys, screen capture) as needed. **Normal runs must not require Agent CUA or step-by-step virtual-desktop operation.** CUA is only for initial exploration/authoring fallback.
- Adding a new software means adding/registering an adapter; no core switch statement on software.
- Adapter outputs are fixed evidence artifacts; no second evidence format or validator is introduced.

### 3. Memory matching, selection and precedence

- Match key is **software_id + scene** (the primary reuse unit); software version, OS and DPI are compatibility metadata, not the primary key.
- At first learning for a new template, resolve each requirement against both shared (`builtin` + `shared`) and `local` memories. Show a memory card for each verified/candidate match with source, software/label, scene, adapter version, status, verification date, reference sample and known limitations.
- The user chooses `reuse` / `adapt` / `new`; if multiple candidates, list them and let the user pick one. A recommendation may pre-select the best exact verified match, but it is not applied without user confirmation at first learning.
- No exact match: no memory question; enter first-adaptation (`new`) flow. Do not force a generic recipe as if it were an adapter.
- Same template, later use: use the stored adapter binding and profile without re-asking onboarding/memory questions.
- Different template, same software + scene: show the previous memory again and ask whether to follow it (this is explicitly desired across experiment reports).
- Matching never auto-promotes a candidate, never auto-replaces a verified entry, and never hides a `stale`/version-mismatch warning.
- `adapt` produces a new candidate copy with new revision/provenance; the original stays untouched.

### 4. New-template onboarding and first complete report flow

The flow is ordered; no step may be silently skipped:

1. **Inspect and describe template formatting**: inspect fonts, font sizes, line spacing and related typography; present a readable description; ask the user whether to generate according to it (existing typography confirmation question may be reused/extended).
2. **Fill-scope confirmation**: ask which parts the user wants filled and which not. Save the explicit selected/excluded set. Unselected parts remain byte/structural content as in the template (subject to existing verify rules).
3. **Screenshot requirements**: for each selected part that needs screenshots (per template figures/slots and user answer), collect software, scene/layout, required operation, optional reference sample and any per-run parameters. If the selected parts contain no screenshot need, record that explicitly and skip screenshot adapters for this run.
4. **Memory resolution**: for each requirement, perform the matching/reuse prompt from §3. Record the user's decisions.
5. **Adapter execution/adaptation**: for `reuse`, run the selected verified adapter. For `adapt`/`new`, create/edit a candidate, run it for real, validate evidence, and iterate as needed. A new adapter is not verified yet.
6. **Generate the first complete report**: fill **all user-selected parts** with complete generated content and actual screenshots at the required slots; do not leave placeholders, prose substitutes, "待插入", or sample-only content. Existing content/quality checks remain.
7. **Gate**: run `verify` / `completion-check --evidence` (the existing gates) on the rendered report and evidence; figure slots require evidence; GUI requires qualified single-frame overlap; media SHA and source binding must pass.
8. **User reviews the real complete report**: present the actual complete `.docx` (and key pages/screenshots) and ask for explicit approval. A `[样品]` / `sample-preview` file is never sufficient as the first-run deliverable; sample preview may remain an optional internal checkpoint but cannot satisfy this gate.
9. **Confirm**: record first-run confirmation (`confirmed_at`, `report_sha256`, confirmer, selected parts, adapter revisions). Only then:
   - mark the template profile's first learning complete;
   - promote adapters introduced/modified in this flow from `candidate` to `verified`;
   - save the `TemplateBinding` (selected parts, requirements, adapter IDs/params, confirmation record).
10. **Reject/revise**: record user feedback; keep confirmation `pending/rejected`; re-render/re-capture/re-adapt and repeat from the affected step. Confirmation cannot be inferred, defaulted, or written true by an Agent without an explicit user decision.

`sample`/`sample-preview` states remain only optional intermediate mechanisms. The first-run gate is a new, explicit "complete report confirmed" state; `accept_draft`/`finalize_draft` alone cannot stand in for it.

### 5. Adapter adaptation, verification and staleness

- New or modified adapters start as `candidate`. Their scripts/recipes live in a user-local candidate area until promoted by user confirmation (or explicitly prepared for shared publication).
- Promotion to `verified` requires: real target run, standard evidence, existing evidence gate pass, and first complete report confirmed by the user with that adapter's figure(s).
- `ported` is used for legacy adapters (e.g. old Code::Blocks logic) migrated before revalidation under the new contract. `ported` is not usable as an accepted `verified` adapter without an explicit revalidation run in a suitable environment.
- A memory becomes `stale/needs-revalidation` when any of: software major/known version boundary changes, OS/DPI changes materially, reference sample hash or window structure no longer matches, or last run fails. The run should first attempt a revalidation smoke; if it fails, do not silently use the old automation.
- Memory has provenance (source, author/tool, created/updated), version and retention of previous versions; updates do not overwrite previous verified records. A stale entry is shown with a warning and cannot be silently auto-selected.
- DPI/window clipping and overlap geometry remain handled by the existing capture primitives (content coverage, DWM bounds, z-order/topmost normalization, obstruction check) reused under adapters.

### 6. Memory storage, sharing and privacy

- Two layers: **built-in/shared** adapters and memory cards are distributable with the skill repository/package; **local** candidates and user-specific memories stay on the user's machine in the user data area (alongside, not inside, the skill installation).
- A template profile stores only the selected parts, requirements, adapter references/versions, run parameters and first-run confirmation record; it does not duplicate adapter code.
- After a first complete report is confirmed, the system asks the user whether to publish the new/updated adapter and memory card to the shared library/distribution. Publication happens only with explicit user confirmation, as a reviewed commit/release contribution.
- Shared publications must be sanitized: remove absolute user paths, source files/exercise data, account identifiers, local logs and personal screenshots unless explicitly cleared; include version, provenance, sanitized reference sample(s), verification info and known limitations.
- Shared and local entries both surface in matching with provenance; user decides which to use. A shared update never silently overwrites a local binding; the user can continue using the local version or switch.
- Adapter scripts in the shared library must be marked verified and have a known origin; unreviewed scripts are not run automatically. Export/import of memory (for backup or manual transfer) is supported; automatic cross-machine sync is not required.

### 7. Evidence and gate reuse

- All screenshot adapters emit evidence that is judged by the **existing** `ide-run-capture` verification and the report evidence gate; no second validator.
- For GUI (`ide_plus_gui`), the existing v0.40.0 standard remains mandatory: single-frame overlap screenshot (`single_frame=true`, `composite=false`, `overlap_confirmed=true`, automatic `overlap` with `app_above_ide=true`, `overlap_ratio>=min_ratio`, `obstructions=[]`, `source_frame` SHA equal); horizontal/vertical concatenation and manually asserted overlap without automatic metadata are rejected.
- Console/single-window evidence (e.g. Code::Blocks console) keeps its existing layout/gate rules.
- Adapter automation must capture the real final exit state (e.g. IDE Run panel) as evidence; `exit_code`/`exit_code_observed` must come from a real human/Agent reading of that evidence. OCR may be a hint but is never the sole fact. Existing `visual_review`/`cleanup` fields remain required; automatic overlap confirmation is written from the automatic overlap metadata, not from an Agent's unsupported claim.
- Old v0.39 horizontal evidence is rejected; a manually re-shot single-frame from before the new metadata is not accepted without migration verification or re-running the new adapter.

### 8. Runtime, CUA boundary and timing

- Routine adapted runs are **one command entry per requirement/run**: Agent supplies only the current project/source/input/slot parameters; the adapter performs the rest. Agent must not be required to choose windows, compute coordinates, set z-order, compose images, or assemble `run.json`.
- CUA/virtual-desktop operation is not part of the regular path. CUA may be used only while exploring/authoring a new adapter and as an explicit fallback when a target cannot be automated; the resulting adapter still has to run programmatically for `verified` status.
- No fixed minute threshold is an acceptance gate. Measure and record per-stage timings (template inspection, questions/confirmation, adapter execution, capture, rendering, gate, user review) in the first-run record and runtime result so bottlenecks are visible. The old Code::Blocks ~5 min is a reference point, not a hard SLA; first adaptation has no time cap.
- Efficiency requirement is behavioral: once adapted, use deterministic programmatic capture instead of per-run Agent CUA window hunting; avoid repeated manual retries, fixed sleeps where waiting can be event/stable-frame based, and repeated re-capture when a qualified frame already exists.

### 9. Seams and component responsibilities

- **New seam (only one)**: the Screenshot Adapter contract in §2. Tests inject fixture/fake adapters through it; new software plugs in here; core is software-agnostic.
- **Reuse existing onboarding/profile seam**: public CLI + onboarding draft/answer/accept/finalize + `ProfileStore`; add the minimum complete-report first-run state, memory decisions and requirements; do not create a second onboarding or profile system.
- **Reuse existing evidence seam**: `ide-run-capture` verify/bundle + lab `evidence_gate` / `completion-check --evidence`; no parallel validator.
- **Reuse existing capture primitives**: overlap capture, DPI fallback, window/z-order checks, compose/embed/bundle; adapters may call these; do not reimplement them per software.
- **Real smoke seam**: real PyCharm+Tk single-frame overlap and VS Code+Tk single-frame overlap adapters; Code::Blocks adapter is ported and only promoted when a Code::Blocks 17 environment is available. Non-IDE software is out of scope for this round.

### 10. Acceptance and scope

- **Any Agent** (no weak/strong classification) that reads the updated SKILL must be able to execute the workflow.
- Acceptance includes an independent Agent that did not participate in authoring: it reads the SKILL and completes one full new-template flow — typography described/confirmed → fill scope → screenshot requirements/memory prompt → first adaptation or reuse → complete report → user confirmation — without extra oral hints. Record its timings and failure points.
- First acceptance adapters: PyCharm + Tk single-frame overlap, VS Code + Tk single-frame overlap. Code::Blocks migrates as `ported`; promote only after real revalidation. Non-IDE software and arbitrary software without an adapter are not claimed.
- Existing tests and gates must continue to pass; old v0.39 evidence remains invalid, and no compatibility bypass is added.

## Testing Decisions

- **Good tests** assert externally visible behavior and artifacts: CLI exit status and JSON, draft/profile state visible to callers, memory listing/matching output, generated evidence files and gate results. Do not assert private helper layout, internal function names or presentation order that is not part of the contract.
- **Primary seam tested**: the Screenshot Adapter contract, using fake/script fixture adapters that produce either valid evidence or specific failure modes. No real PyCharm/VS Code is needed for the behavioral suite.
- **Reuse existing seams for tests**: drive the public CLI with a temporary user-data/profile root; fake adapters are registered in a temporary shared/local memory root; evidence is judged by the existing `ide-run-capture` verify and lab `completion-check --evidence`.
- **Modules to test**: onboarding questions/state machine for typography, fill scope, screenshot requirements and first complete-report confirmation; profile/memory store and matching; adapter contract/runner; screenshot apply/registry; report generation and evidence gate integration; existing capture primitives regression.
- **Test cases to cover**:
  1. First learning a template: typography is inspected, described and confirmed before generation; user-selected fill scope is honored; unselected parts remain unchanged.
  2. Screenshot requirements are collected per selected part/slot; a selected non-screenshot report skips adapters without inventing screenshot needs.
  3. Same template later use: no repeated font/screenshot/memory questions, reuses binding.
  4. New template + existing software/scene memory: memory card shown with source/version/sample; user can choose reuse, adapt (new candidate, original untouched), or new; no match enters adaptation directly.
  5. Memory source precedence: builtin/shared/local candidates all visible; user selection wins; no silent auto-overwrite; stale/version-mismatch warnings shown.
  6. First complete report gate: only selected parts generated; all selected content real; required screenshots embedded; no placeholders; `verify`/`completion-check` pass; cannot finalize/mark confirmed without explicit confirmation; a `sample-preview` does not satisfy the gate.
  7. First-run confirmation record: `confirmed_at`, report SHA, confirmer, adapter revisions; rejection keeps candidate status and triggers revise/re-capture/re-adapt flow.
  8. Adapter contract: declarative and script fixtures accepted through one invocation; success, non-zero exit, malformed/incomplete output, missing evidence, and failure diagnostics/next_actions all handled without treating failure as success.
  9. Evidence gates: GUI requires single-frame overlap; horizontal concat and manually asserted overlap without auto metadata fail; exit-code observation is real; report media SHA/slot/source binding passes.
  10. Staleness: simulated version/OS/DPI/sample-hash change or last run failure marks memory stale; requires revalidation; revalidation failure does not silently fall back.
  11. Sharing/privacy: publishing to shared memory requires explicit user confirmation; absolute user paths and source data are stripped; shared/local conflicts preserve local binding; export/import round-trips.
  12. Runtime/CUA: adapted run uses adapter command only; no CUA callback is required; timings recorded in result; no hard minute assertion.
  13. Regression: existing onboarding/typography/fill-scope/profile lifecycle, screenshot capture/DPI fallback, evidence gate and single-frame overlap tests remain green.
- **Real-window tests**: retain/reuse the existing real Tk three-window overlap normalization test; add focused live smoke acceptance for PyCharm+Tk and VS Code+Tk at the acceptance layer (not the default unit suite); Code::Blocks promotion test is conditional on its environment.
- **Precedents**: existing screenshot-mode/apply tests, figure-evidence tests, profile lifecycle tests, and `ide-run-capture` overlap/verify tests define the expected level of artifact assertions and the temp-root isolation pattern.
- **Independent acceptance**: performed by an Agent that did not author the adapters, reading only the updated SKILL; outcomes and timings recorded in the first-run record/acceptance notes. This is a manual/e2e acceptance check, not a mocked unit test.

## Out Of Scope

- Non-IDE software (Excel, browser, MATLAB, etc.) in this round; arbitrary software without an adapter; "everything works without adaptation".
- Redesigning report writing, content generation, template parsing, typography defaults, DOCX renderer or general quality gates beyond the onboarding/first-run hooks described.
- Replacing the existing evidence gate with a second validator, or relaxing `ide_plus_gui` to accept side-by-side/vertical composition.
- Automatic OCR-based truth for exit codes, or auto-filling `visual_review`/`cleanup` without real observation.
- Automatic publication to shared skill repositories without user confirmation; cloud sync, team accounts, marketplace UI.
- A hard SLA/minutes cutoff for screenshots or first adaptation; distinguishing weak vs strong Agent classes or special-casing a specific model.
- Verifying the ported Code::Blocks adapter in an environment where Code::Blocks 17 is absent; non-Windows desktop support.
- Building a new CUA/virtual-desktop automation workflow; routine CUA-driven positioning remains explicitly undesirable.

## Further Notes

- **Local publishing (no external tracker configured)**: this spec is published at `docs/specs/screenshot-memory.md`; tickets will be written under `.scratch/screenshot-memory/issues/` with `ready-for-agent` status and blocking edges, per the local fallback in `to-tickets`.
- **Relevant existing references**: `docs/figure_evidence.md`, `integrations/ide-run-capture/references/screenshot_pipeline.md`, `integrations/ide-run-capture/references/ide_profile.md`, `adapters/PYCHARM_E2E.md`, and the legacy `pdsu-lab-report/scripts/capture_results.py` (Code::Blocks migration source).
- **Current baseline**: `lab-report-skill` v0.40.0 / bundled `ide-run-capture` v0.6.0 already have automatic single-frame overlap, DPI fallback and strict overlap/evidence gates. This spec adds the software-adapter/memory layer, onboarding requirements, first complete-report confirmation and memory sharing; it does not re-implement those gates.
- **Known risks to address in implementation**: adapter proliferation and naming drift; script adapters from shared memory are executable code (require verified/provenance/review); user-confirmation fatigue (batch questions, default recommendations, only ask on first learning or stale/mismatch); shared-vs-local divergence; memory drift when software versions change; false "verified" claims if promotion is not bound to real gate + user confirmation.
- **Reference ideas from public projects** (informing the already-built overlap/evidence primitives; not new runtime dependencies): pywinauto PR #1468 and trycua/cua PR #1697 for DWM extended frame bounds; trycua/cua overlay z-order handling; AutoHotkeyDocs PR #685 for UIAccess/topmost limits.
- **Next step**: `to-tickets` will split this spec into tracer-bullet vertical slices with blocking edges, present the proposed split for user approval, then publish local ticket files.
