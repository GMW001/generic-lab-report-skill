#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Legacy labelled panel composer (retained for console/overlay/debug only).

For ``ide_plus_gui`` this script must NOT be used as a silent side-by-side
fallback: pass ``--allow-side-by-side`` only for legacy/debug, and evidence
gates will reject it for GUI.  New GUI evidence comes from the automatic
single-frame overlap capture in ``run_and_capture.py`` / ``gui-workflow.py``.

Inputs remain untouched.  The output PNG and a sidecar JSON record the source
hashes, crops, labels, dimensions and whether each panel came from a raw
window capture.  Labels explicitly say 实拍 (or whatever labels you pass), so a
composite is never presented as an unmodified screenshot.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception as exc:  # pragma: no cover - dependency hint
    Image = None
    _PIL_ERROR = exc
else:
    _PIL_ERROR = None


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _parse_crop(value):
    if not value:
        return None
    parts = [int(x.strip()) for x in str(value).replace(" ", ",").split(",") if x.strip()]
    if len(parts) != 4:
        raise ValueError("crop 必须是 x,y,w,h：%r" % value)
    if parts[2] <= 0 or parts[3] <= 0:
        raise ValueError("crop 宽高必须为正：%r" % value)
    return tuple(parts)


def _find_font(explicit=None):
    candidates = [explicit] if explicit else []
    candidates += [
        r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\simsun.ttc",
        r"C:\Windows\Fonts\Deng.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for p in candidates:
        if p and Path(p).is_file():
            return str(p)
    return None


def _load(path, crop, height):
    src = Image.open(path).convert("RGB")
    if crop:
        x, y, w, h = crop
        if x < 0 or y < 0 or x + w > src.width or y + h > src.height:
            raise ValueError("crop %r 越界（原图 %dx%d）" % (crop, src.width, src.height))
        src = src.crop((x, y, x + w, y + h))
    if height and src.height != height:
        new_w = max(1, round(src.width * height / src.height))
        src = src.resize((new_w, height), Image.LANCZOS)
    return src


def _panel(img, label, font, label_h=44, pad=14, border="#111827"):
    width = img.width + pad * 2
    height = img.height + pad * 2 + label_h
    panel = Image.new("RGB", (width, height), "#f3f4f6")
    draw = ImageDraw.Draw(panel)
    draw.rectangle([0, 0, width - 1, height - 1], outline=border, width=1)
    draw.text((pad, 8), label, font=font, fill="#111827")
    panel.paste(img, (pad, label_h + pad))
    return panel


def main(argv=None):
    ap = argparse.ArgumentParser(description="裁剪/并排/标注 IDE 与真实 GUI 窗口证据图")
    ap.add_argument("--ide-image", help="IDE 原始窗口截图（代码+运行面板）")
    ap.add_argument("--app-image", help="真实 GUI 窗口原始截图")
    ap.add_argument("--ide-label", default="IDE：代码 + 运行面板（实拍）")
    ap.add_argument("--app-label", default="真实 GUI 运行窗口（实拍）")
    ap.add_argument("--ide-crop", help="x,y,w,h；裁掉无关区域")
    ap.add_argument("--app-crop", help="x,y,w,h")
    ap.add_argument("--ide-height", type=int, default=760)
    ap.add_argument("--app-height", type=int, default=760)
    ap.add_argument("--max-total-width", type=int, default=2200)
    ap.add_argument("--gap", type=int, default=24)
    ap.add_argument("--padding", type=int, default=24)
    ap.add_argument("--font", help="中文字体 TTF/TTC 路径")
    ap.add_argument("--out", required=True, help="合成图输出 PNG")
    ap.add_argument("--manifest", help="可选：run.json；追加 composites 记录")
    ap.add_argument("--out-json", help="sidecar JSON 路径（默认 <out>.json）")
    ap.add_argument("--allow-side-by-side", action="store_true",
                    help="旧版/调试：显式允许把 IDE+app 两张分拍拼成 horizontal；"
                         "ide_plus_gui 门禁不接受这种图，推荐自动单帧重叠采集")
    args = ap.parse_args(argv)

    if Image is None:
        print(json.dumps({"ok": False, "error": "需要 Pillow 才能合成：%s" % _PIL_ERROR},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    try:
        if not args.ide_image and not args.app_image:
            raise ValueError("至少提供 --ide-image 或 --app-image")
        if args.ide_image and args.app_image and not args.allow_side_by_side:
            raise ValueError(
                "ide_plus_gui 不再默认横向拼接：请用 gui-workflow / run_and_capture "
                "自动抓取『程序窗口叠在 IDE 上』的单帧重叠图；此脚本仅用于非 GUI 的"
                "旧版/调试合成，确实需要拼接请显式加 --allow-side-by-side。"
                "（旧横向拼接图不会被 verify/completion-check 接受）")
        inputs = []
        for role, path, crop, height, label in (
                ("ide", args.ide_image, args.ide_crop, args.ide_height, args.ide_label),
                ("app", args.app_image, args.app_crop, args.app_height, args.app_label)):
            if not path:
                continue
            p = Path(path)
            if not p.is_file():
                raise FileNotFoundError("图片不存在：%s" % path)
            inputs.append({"role": role, "path": str(p.resolve()),
                           "sha256": _sha256(p), "crop": list(_parse_crop(crop)) if crop else None,
                           "target_height": height, "label": label,
                           "raw_dimensions": list(Image.open(p).size)})

        font_path = _find_font(args.font)
        font = ImageFont.truetype(font_path, 20) if font_path else ImageFont.load_default()

        # Scale once to target heights, then cap the total width if needed.
        loaded = []
        for item in inputs:
            img = _load(item["path"], item["crop"], item["target_height"])
            loaded.append((item, img))
        total_w = sum(img.width + 28 for _, img in loaded) + args.gap * (len(loaded) - 1) + args.padding * 2
        if total_w > args.max_total_width:
            factor = (args.max_total_width - args.padding * 2 - args.gap * (len(loaded) - 1) - 28 * len(loaded)) / max(1, sum(img.width for _, img in loaded))
            loaded = [(item, img.resize((max(1, int(img.width * factor)),
                                         max(1, int(img.height * factor))), Image.LANCZOS))
                      for item, img in loaded]

        panels = [_panel(img, item["label"], font) for item, img in loaded]
        canvas_w = args.padding * 2 + sum(p.width for p in panels) + args.gap * (len(panels) - 1)
        canvas_h = args.padding * 2 + max(p.height for p in panels)
        canvas = Image.new("RGB", (canvas_w, canvas_h), "#ffffff")
        x = args.padding
        for p in panels:
            canvas.paste(p, (x, args.padding))
            x += p.width + args.gap
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out, "PNG")

        record = {
            "path": str(out.resolve()), "sha256": _sha256(out),
            "width": canvas.width, "height": canvas.height,
            "layout": "horizontal", "inputs": inputs,
            "composite": True,
            "note": "本图是带标注的实拍合成，不是未修改的窗口截图；原始捕获保留在 inputs 路径。",
        }
        sidecar = Path(args.out_json) if args.out_json else out.with_suffix(out.suffix + ".json")
        sidecar.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
        if args.manifest:
            mp = Path(args.manifest)
            manifest = json.loads(mp.read_text(encoding="utf-8-sig"))
            if not isinstance(manifest, dict):
                raise ValueError("manifest 必须是 JSON 对象")
            manifest.setdefault("composites", []).append(record)
            manifest.setdefault("recorded_at", None)
            mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False,
                         indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
