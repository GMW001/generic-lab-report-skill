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
