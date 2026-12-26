# 截图效率/准确率改进（v0.5.0）

对应 GitHub 调研的落地实现：Playwright 的“连续两帧稳定 + 容差/mask + 重试”思路、pixelmatch 的 ROI/变化像素预算、Airtest 的模板/图像定位、FlaUI/pywinauto 的 UIA 控件定位、windows-capture 的后端选择方向。

## 1. 连续帧稳定等待（替代固定 settle）

`gui-workflow` 默认向 `run_and_capture` 传 `--wait-stable`：

```text
两次连续 app 帧的 diff 低于阈值  →  stable，使用最后一帧作为 raw_app
超过 --stable-timeout            →  使用最后一帧并写 warning（不假装稳定）
```

默认值：`--stable-timeout 4.0`、`--stable-interval 0.15`、`--stable-threshold 0.12`、`--stable-max-diff-pixels 120`、`--stable-max-diff-ratio 0.0015`；进入稳定循环前另有 `--stable-initial-delay 0.15`，避免把尚未绘制的空白首帧当成稳定。
排障时可 `--no-wait-stable` 回到固定 `--settle`（默认 0.8s）。稳定等待的耗时/帧数/最后 diff 写入 `run.json` 的 `stability`。

## 2. ROI / ignore 容差 diff（替代整窗 SHA 判定“是否生效”）

- 原始 `raw_*.png` 的 SHA-256 与 `sha_unchanged_from_prev_shot` 继续保留（证据门禁不变）；
- 新增 `change_detection`：
  ```json
  {"method": "roi_tolerance", "changed": true, "sha_changed": true,
   "roi": [0, 60, 440, 200], "ignore": [[0, 0, 440, 30]],
   "diff": {"changed_pixels": 4131, "changed_ratio": 0.0066,
            "bbox": [420, 500, 81, 51], "diff_path": ".../diff_calc35.png"}}
  ```
- 逐像素最大通道差 > `diff_threshold`（默认 0.1）才计数；`ignore` 内忽略（caret/时钟/提示条等）；
- `changed = changed_pixels > max_diff_pixels OR changed_ratio > max_diff_ratio`；
  `gui-workflow` 每步默认 `max_diff_pixels=80`、`max_diff_ratio=0.0005`，可在 step 覆盖；
- 始终输出 `diff_<shot>.png`（灰底 + 红色变化区），方便马上看清“点到哪/变了哪”。

交互 step 的 diff 参数都在 **app 窗口图像坐标** 中（不是屏幕绝对坐标）：

```json
{
  "shot": "result",
  "label": "点击等号",
  "clicks": ["="],
  "expect_change": true,
  "roi": [0, 60, 440, 200],
  "ignore": [[0, 0, 440, 32]],
  "diff_threshold": 0.1,
  "max_diff_pixels": 80,
  "max_diff_ratio": 0.0005
}
```

手动调用 `run_and_capture.py` 时对应参数为
`--diff-roi '["x,y,w,h"]' --diff-ignore '[...]' --diff-threshold 0.1 --diff-max-pixels 80 --diff-max-ratio 0.0005 --diff-out diff.png`。

## 3. 点击目标定位链

`target_locator.py` 支持，从可靠到兜底：

```json
{"by": "uia", "name": "3 + 5", "control_type": "Button"}
{"by": "ocr", "text": "3 + 5", "roi": [0, 60, 440, 200], "min_confidence": 0.8}
{"by": "template", "path": "templates/btn_3_5.png", "threshold": 0.8}
{"by": "button", "name": "clear"}
{"try": [
  {"by": "uia", "name": "3 + 5", "control_type": "Button"},
  {"by": "ocr", "text": "3 + 5", "roi": [0, 60, 440, 200]},
  {"by": "button", "name": "clear"}
]}
```

- 旧的 string / `[x,y]` / `{"button":...}` / `{"relative":...}` / `{"absolute":...}` 全部兼容；
- UIA 用可选 `uiautomation` 包（`ControlFromHandle` 后遍历控件树，按 name/automation_id/control_type 匹配，取 BoundingRectangle 中心）；
- OCR 用可选 `rapidocr-onnxruntime`（`--requirements-locator` 里列了）；按文本匹配（默认忽略空白、contains；`match_mode:"exact"` 可精确）；
- template 用 NumPy/Pillow 的 NCC 实现（不依赖 OpenCV）；**模板必须与当前 DPI 同尺度**；
- 每个命中的目标写入 interaction 的 `targets`：`method / x / y / confidence / detail / attempts`；
- 某个后端没装/没找到会记录 attempt 失败并自动尝试链的下一个；`LocatorError` 含 attempts，便于排查。
- 装可选依赖：`pip install -r requirements-locator.txt`（uiautomation、rapidocr-onnxruntime、numpy）。

> Tkinter 通常不暴露完整 UIA 树；UIA 可能找不到 Tk 按钮。这很正常：用 `template` / `ocr` / `button_map` 回退，不要因为 UIA 失败就宣称按钮不存在。

## 4. 必须保持的边界

- `change_detection` 只用于判断“画面是否变化”；**语义是否正确**（例如 `3 + 5 = 8` 是否真有、exit code 是否为 0）仍要 `visual_review` / 人工 `--finalize` 或带置信度的 OCR 辅助，不能自动糊弄过去。
- `exit_code`、`visual_review`、`cleanup` 仍是人工字段。OCR 读取 Run 面板只能作辅助线索。
- 全图/ROI 容差可能漏掉小变化；用 `roi` 聚焦真实变化区、`diff_<shot>.png` 复核，别用宽容差掩盖失败。
- 当前 benchmark 是 synthetic（合成 900×700 PNG），不是真实窗口/DPI/IDE 实拍基准；真实耗时需目标机 `win_ui.capture_window` 测量。

## 5. v0.6.0：自动单帧重叠（不依赖 Agent 的性格）

实验5 v0.39.0 的失败不是命令报错：Agent 在“把程序窗口置前”时把记事本切到了 PyCharm 前面，之后每一帧只有「PyCharm 或程序窗口」；旧流程没有约束、没有重叠校验，`compose_evidence` 又把两张分拍悄悄横向拼接，`visual_review` 只看 `code_visible/gui_visible` 也放行。换一个更弱的 Agent，这种依赖“记得全程不切窗”的方法还会反复失效。

### 通用做法（不写死 PyCharm / Tk）

`overlap_capture.py` 只操作 Windows 窗口对象，自动完成：

1. **读真实 z-order**：`GetTopWindow` + `GetWindow(GW_HWNDNEXT)`（不是只看窗口列表顺序）；跳过 cloak 的 UWP 影子窗口；用 `DwmGetWindowAttribute(DWMWA_EXTENDED_FRAME_BOUNDS)` 取不含透明阴影的窗口矩形（失败回退 `GetWindowRect`）。GitHub 参考：[pywinauto PR #1468](https://github.com/pywinauto/pywinauto/pull/1468)、[trycua/cua PR #1697](https://github.com/trycua/cua/pull/1697/commits/27a28b8d67ab5fde7697e397045e69df01861b70)。
2. **重排 IDE→app**：`AttachThreadInput` 聚焦 IDE、再聚焦 app；如果 app 初始不在 IDE 上，用 `SetWindowPos` 平移（不缩放）进 IDE；抓完恢复原位置/原置顶状态。
3. **处理遮挡**：普通窗口被聚焦顺序压到后面；置顶窗/弹窗使用已验证的 **topmost 带**：把 app、IDE 临时设为 `HWND_TOPMOST`，`SetWindowPos(ide, app)` 放到 app 正下方，再把其它相交置顶窗插到 IDE 下方；抓完逐一恢复。此技巧来自旧 Code::Blocks 自动截图的 `place()`/`push_topmost_below()`，也见 [trycua/cua overlay z-order 注释](https://github.com/trycua/cua/blob/13adaf81af5a69e768badbd64f19d8af7ebce5b7/libs/cua-driver/rust/crates/platform-windows/src/overlay.rs)；AutoHotkey 文档也指出 UIAccess 置顶 UWP 窗可能压不住（[说明](https://github.com/AutoHotkey/AutoHotkeyDocs/pull/685)），所以本工具遇到无法消除的遮挡会失败并报 `overlap_detail`，不静默拼图。
4. **截图前硬校验**：`app_above_ide` 必须 true；`overlap_ratio = app∩IDE / app面积 >= min_ratio`（默认 0.5）；crop 区域内不得有除 IDE/app 外的可见非忽略窗口；否则 `OverlapError` + `overlap_detail`，并在 `overlap_error_<shot>.json` 留现场。**绝不回退横向拼接。**
5. **单帧产物**：只抓一次屏幕 `crop`（app 在 IDE 内时就是 IDE 的 DWM 可见矩形；否则 union(IDE,app) 并裁到虚拟屏），保存 `raw_overlap_<shot>.png` 与字节相同的 `fig_<shot>.png`；记录 `single_frame=true, composite=false, overlap_confirmed=true, source_frame, crop, overlap{...}`。

### 防弱 Agent 失误的四道闸

| 闸 | 实现 | 弱 Agent 即使做错也会怎样 |
|---|---|---|
| 采集前 | 自动 IDE→app 聚焦/平移/topmost 带/遮挡压后 | 它把 Notepad 切到前面，工具抓前会把 Notepad 压回 IDE 后面 |
| 截图前 | z-order + 几何 + `obstructions` 自动校验 | 压不住（管理员置顶/全屏/另一屏）就失败给 `next_actions`，不继续 |
| 合成 | `compose_evidence` 默认拒绝 IDE+app 拼接；`run_and_capture` 直接产出单帧图 | 没有“悄悄退回横向拼接”这个选项 |
| 验收 | `verify`/`evidence_gate` 要求单帧 + `overlap_confirmed` + 无遮挡；`visual_review.overlap_confirmed` 自动写入 | 旧横向图、缺重叠图、标记不实都 0 分；不靠 Agent 口头说“重叠了” |

### 配置

```json
"overlap": {"min_ratio": 0.5, "placement": "auto", "margin": 24,
            "ignore_titles": [], "ignore_classes": []}
```

- `placement=auto`：已有重叠就保留；不在 IDE 上则移到 IDE 内（偏左上，保留右侧/下侧输出区）。
- `placement=preserve`：绝不移动 app；重叠不足直接失败。
- `center` / `top-left` / `bottom-right`：需要时手动指定位置。
- 可用命令行 `--overlap-min-ratio/--overlap-placement/--overlap-ignore-title/--overlap-ignore-class`。

### 边界

- 全屏 app、第二屏、管理员 UIAccess 置顶窗：几何上可能无法得到合格重叠；工具会失败，不会伪造。
- 当前实机回归是 **真实三窗口 Tk harness**（IDE/app/置顶遮挡窗；`tests/test_ide_run_capture.py::OverlapCaptureTests`），证明窗口重排/裁剪/校验逻辑通用；PyCharm/Tk 全链路仍需在目标机跑一次。
- 旧 `compose_evidence.py` 只保留给非 `ide_plus_gui` 的旧版/调试用途，且必须显式 `--allow-side-by-side`；新验收不再接受。
