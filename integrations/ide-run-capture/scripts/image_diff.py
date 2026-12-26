# -*- coding: utf-8 -*-
"""ROI / tolerance image comparison and frame-stability wait.

Borrowed design ideas (not code):
- Playwright toHaveScreenshot: wait for two consecutive stable screenshots,
  ignore dynamic regions, compare with tolerance instead of exact bytes.
- pixelmatch: per-pixel perceptual tolerance + changed-pixel budget + diff image.

The raw evidence SHA-256 is still kept by run_and_capture/verify; this module
only decides whether an interaction changed the picture.  All regions are
relative to the full app window image (physical pixels).
"""
import json
import time
from pathlib import Path


def _rect(value, name="rect"):
    """Parse [x, y, w, h] / {"x":..,"y":..,"w":..,"h":..} / JSON string."""
    if value is None:
        return None
    if isinstance(value, str):
        value = json.loads(value)
    if isinstance(value, dict):
        try:
            return (int(value["x"]), int(value["y"]),
                    int(value["w"]), int(value["h"]))
        except KeyError:
            raise ValueError("%s 对象必须是 {x,y,w,h}" % name)
    if isinstance(value, (list, tuple)) and len(value) == 4:
        return tuple(int(v) for v in value)
    raise ValueError("%s 必须是 [x,y,w,h] 或 {x,y,w,h}：%r" % (name, value))


def _rects(value, name="ignore"):
    if value is None:
        return []
    if isinstance(value, str):
        value = json.loads(value)
    if isinstance(value, dict):
        value = [value]
    return [_rect(item, "%s[%d]" % (name, i)) for i, item in enumerate(value)]


def _clip(x, y, w, h, width, height):
    left, top = max(0, x), max(0, y)
    right, bottom = min(width, x + w), min(height, y + h)
    if right <= left or bottom <= top:
        return None
    return left, top, right - left, bottom - top


def compare_files(before, after, roi=None, ignore=None, threshold=0.1,
                  max_diff_pixels=0, max_diff_ratio=0.0, diff_out=None):
    """Compare two PNGs with per-pixel tolerance inside an optional ROI.

    `changed` is true when changed_pixels > max_diff_pixels OR
    changed_ratio > max_diff_ratio.  `ignore` rectangles are excluded from
    the comparison (e.g. blinking caret, clock, mouse-following tooltip).
    """
    from PIL import Image, ImageChops, ImageStat

    before, after = str(before), str(after)
    with Image.open(before) as im:
        a = im.convert("RGB")
    with Image.open(after) as im:
        b = im.convert("RGB")
    W, H = a.size
    result = {
        "method": "roi_tolerance",
        "changed": False,
        "changed_pixels": 0,
        "total_pixels": W * H,
        "changed_ratio": 0.0,
        "bbox": None,
        "roi": [0, 0, W, H],
        "ignore": [],
        "threshold": float(threshold),
        "max_diff_pixels": int(max_diff_pixels),
        "max_diff_ratio": float(max_diff_ratio),
        "mean_abs_diff": 0.0,
        "before_size": [W, H],
        "after_size": list(b.size),
        "size_mismatch": False,
        "diff_path": None,
    }
    if b.size != a.size:
        # Resizing/moving the window invalidates the ROI comparison; do not
        # silently claim "no change".
        result.update({"changed": True, "size_mismatch": True,
                       "changed_pixels": None, "changed_ratio": None,
                       "bbox": [0, 0, W, H],
                       "note": "before/after 尺寸不同：无法做 ROI 比较，按 changed 处理"})
        return result

    roi = _rect(roi, "roi") if roi is not None else (0, 0, W, H)
    roi = _clip(*roi, W, H)
    if roi is None:
        raise ValueError("roi 与图像没有交集：%r (image %dx%d)" % (roi, W, H))
    rx, ry, rw, rh = roi
    a_roi = a.crop((rx, ry, rx + rw, ry + rh))
    b_roi = b.crop((rx, ry, rx + rw, ry + rh))
    diff = ImageChops.difference(a_roi, b_roi)
    red, green, blue = diff.split()
    max_channel = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    cut = max(0, min(255, int(round(float(threshold) * 255))))
    mask = max_channel.point(lambda p: 255 if p > cut else 0)

    ignores = []
    for item in _rects(ignore):
        ix, iy, iw, ih = item
        clipped = _clip(ix, iy, iw, ih, W, H)
        if clipped is None:
            continue
        ix, iy, iw, ih = clipped
        # translate full-image rect to ROI-local coordinates
        lx, ly = max(ix, rx), max(iy, ry)
        lr, lb = min(ix + iw, rx + rw), min(iy + ih, ry + rh)
        if lr > lx and lb > ly:
            mask.paste(0, (lx - rx, ly - ry, lr - rx, lb - ry))
            ignores.append([ix, iy, iw, ih])

    histogram = mask.histogram()
    changed_pixels = int(histogram[255])
    total = int(rw * rh)
    changed_ratio = (changed_pixels / total) if total else 0.0
    local_bbox = mask.getbbox()
    bbox = None
    if local_bbox:
        bbox = [rx + local_bbox[0], ry + local_bbox[1],
                local_bbox[2] - local_bbox[0], local_bbox[3] - local_bbox[1]]
    changed = (changed_pixels > int(max_diff_pixels)
               or changed_ratio > float(max_diff_ratio))
    mean_abs = (sum(ImageStat.Stat(diff).mean) / 3.0) if diff.size else 0.0
    result.update({
        "changed": bool(changed),
        "changed_pixels": changed_pixels,
        "total_pixels": total,
        "changed_ratio": round(changed_ratio, 8),
        "bbox": bbox,
        "roi": [rx, ry, rw, rh],
        "ignore": ignores,
        "mean_abs_diff": round(mean_abs, 4),
    })
    if diff_out:
        diff_path = Path(diff_out)
        diff_path.parent.mkdir(parents=True, exist_ok=True)
        base = Image.blend(a_roi, Image.new("RGB", (rw, rh), (24, 24, 24)), 0.7)
        hot = Image.new("RGB", (rw, rh), (255, 40, 40))
        base = Image.composite(hot, base, mask)
        base.save(str(diff_path))
        result["diff_path"] = str(diff_path.resolve())
    return result


def _short_diff(diff):
    keys = ("changed", "changed_pixels", "total_pixels", "changed_ratio",
            "bbox", "roi", "threshold", "max_diff_pixels", "max_diff_ratio",
            "mean_abs_diff", "size_mismatch")
    return {k: diff.get(k) for k in keys}


def wait_for_stable(capture_fn, timeout=4.0, interval=0.15, threshold=0.12,
                    max_diff_pixels=120, max_diff_ratio=0.0015,
                    clock=time.monotonic, sleep=time.sleep):
    """Capture frames until two consecutive frames are stable, or timeout.

    `capture_fn(index)` may return a path or {"path": ..., ...}.  The first
    frame is never enough; we require a second frame whose diff is within the
    tolerances.  Returns the last capture record, last diff and timings.
    """
    start = clock()
    previous = None
    last_record = None
    last_diff = None
    frames = 0
    while True:
        record = capture_fn(frames)
        frames += 1
        if isinstance(record, str):
            record = {"path": record}
        path = record.get("path")
        if not path:
            raise ValueError("capture_fn 必须返回路径或含 path 的 dict")
        if previous is not None:
            try:
                diff = compare_files(
                    previous, path, threshold=threshold,
                    max_diff_pixels=max_diff_pixels,
                    max_diff_ratio=max_diff_ratio)
            except Exception as exc:
                return {"stable": False, "frames": frames,
                        "elapsed_ms": round((clock() - start) * 1000),
                        "timeout": False, "error": str(exc),
                        "path": path, "info": record,
                        "last_diff": last_diff}
            last_diff = _short_diff(diff)
            if not diff["changed"]:
                return {"stable": True, "frames": frames,
                        "elapsed_ms": round((clock() - start) * 1000),
                        "timeout": False, "path": path, "info": record,
                        "last_diff": last_diff}
        previous = path
        last_record = record
        elapsed = clock() - start
        if elapsed >= timeout:
            return {"stable": False, "frames": frames,
                    "elapsed_ms": round(elapsed * 1000),
                    "timeout": True, "path": path, "info": record,
                    "last_diff": last_diff}
        sleep(min(interval, max(0.0, timeout - elapsed)))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="ROI 容差图像 diff（不操作窗口）")
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--roi", help="[x,y,w,h]（相对 app 窗口图像）")
    ap.add_argument("--ignore", action="append", default=[],
                    help="忽略区域 [x,y,w,h]；可重复")
    ap.add_argument("--threshold", type=float, default=0.1)
    ap.add_argument("--max-diff-pixels", type=int, default=0)
    ap.add_argument("--max-diff-ratio", type=float, default=0.0)
    ap.add_argument("--diff-out")
    args = ap.parse_args(argv)
    result = compare_files(
        args.before, args.after, roi=args.roi, ignore=args.ignore,
        threshold=args.threshold, max_diff_pixels=args.max_diff_pixels,
        max_diff_ratio=args.max_diff_ratio, diff_out=args.diff_out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
