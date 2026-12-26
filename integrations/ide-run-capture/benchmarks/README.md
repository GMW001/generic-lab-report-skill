# Screenshot pipeline benchmark（synthetic）

`benchmark_screenshot_pipeline.py` 只测合成 900×700 PNG 的 `image_diff` / `wait_for_stable` / template 匹配；**不打开 IDE、不抓真实窗口**。真实截图耗时（PrintWindow/GDI/WGC、窗口切换、DPI）必须在目标机另测。

```powershell
python benchmarks\benchmark_screenshot_pipeline.py --iterations 3 `
  --out benchmarks\synthetic_results.json
```

2026-12-26 本机本轮结果（Python 3.12 / Pillow / NumPy，synthetic）：

| 指标 | 结果 |
|---|---:|
| SHA-256 读文件（baseline） | 0.24 ms |
| image_diff 全图（900×700） | 9.04 ms |
| image_diff ROI（120×75） | 5.04 ms |
| template NCC（120×75，Pillow+NumPy） | 101.67 ms |
| `wait_for_stable` 3 帧模拟（1 个变化帧 → 2 个相同帧，含 2×10ms interval） | 47 ms（wall 38 ms） |
| 旧固定 `settle`（默认） | 800 ms |
| 仅 cursor/caret 的 51 像素变化，`max_diff_pixels=80` | 被判为未变化（不误报） |

注意：

- 这些数字只是算法层 synthetic；没有包含真实窗口截图耗时，不能当成“整体提速 17×”的实测结论；
- 实际 `run_and_capture --wait-stable` 还会先等 `--stable-initial-delay 0.15s` 防止空白首帧，故快速程序约 0.2s 起（仍少于旧 0.8s 固定 settle，但实际差值受截图后端/窗口数量影响）；
- 准确率收益来自：容差/ignore 避免 caret/抗锯齿误报，ROI 限定真正要看的区域，`wait_for_stable` 避免尚未稳定时抓帧；
- 真实实机 benchmark 需要 `win_ui.capture_window` + 目标 IDE/Tk 窗口，待目标机恢复后补测。
