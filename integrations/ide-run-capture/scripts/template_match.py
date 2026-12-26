# -*- coding: utf-8 -*-
"""Pure NumPy/Pillow normalized cross-correlation template matching.

No OpenCV dependency.  Good for locating a button/window region from a
reference crop taken at the same DPI/scale.  Returns the match center in
full app-image coordinates.
"""
import json


def _gray(rgb):
    return (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2])


def _rect(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = json.loads(value)
    if isinstance(value, dict):
        return (int(value["x"]), int(value["y"]),
                int(value["w"]), int(value["h"]))
    if isinstance(value, (list, tuple)) and len(value) == 4:
        return tuple(int(v) for v in value)
    raise ValueError("roi 必须是 [x,y,w,h]：%r" % (value,))


def match(image_path, template_path, roi=None, threshold=0.8):
    """Find template in image (optionally inside roi) with NCC in [-1, 1].

    Note: template scale must match the capture; DPI/window scaling changes
    require a new template (or a future multi-scale matcher).
    """
    import numpy as np
    from PIL import Image

    img = Image.open(str(image_path)).convert("RGB")
    full_w, full_h = img.size
    roi = _rect(roi) if roi is not None else (0, 0, full_w, full_h)
    rx, ry, rw, rh = roi
    rx, ry = max(0, rx), max(0, ry)
    rw, rh = min(rw, full_w - rx), min(rh, full_h - ry)
    if rw <= 0 or rh <= 0:
        raise ValueError("roi 无效：%r (image %dx%d)" % (roi, full_w, full_h))
    crop = img.crop((rx, ry, rx + rw, ry + rh))
    I = _gray(np.asarray(crop, dtype=np.float64))
    T = _gray(np.asarray(Image.open(str(template_path)).convert("RGB"),
                         dtype=np.float64))
    h, w = T.shape
    H, W = I.shape
    if h > H or w > W:
        raise ValueError("模板 %dx%d 大于搜索区域 %dx%d" % (w, h, W, H))
    T0 = T - T.mean()
    t_energy = float(np.sum(T0 * T0))
    if t_energy < 1e-9:
        raise ValueError("模板是纯色/无纹理，模板匹配不可靠")

    # Cross-correlation via FFT: irfft(rfft(I) * conj(rfft(T0))).
    shape = (H + h - 1, W + w - 1)
    corr = np.fft.irfft2(
        np.fft.rfft2(I, shape) * np.conj(np.fft.rfft2(T0, shape)), shape
    )[:H - h + 1, :W - w + 1]

    # Local sums / sums of squares through integral images.
    def _integral(a):
        s = np.zeros((a.shape[0] + 1, a.shape[1] + 1), dtype=np.float64)
        s[1:, 1:] = a.cumsum(0).cumsum(1)
        return s

    S = _integral(I)
    S2 = _integral(I * I)
    sum_i = S[h:, w:] - S[:-h, w:] - S[h:, :-w] + S[:-h, :-w]
    sum_i2 = S2[h:, w:] - S2[:-h, w:] - S2[h:, :-w] + S2[:-h, :-w]
    n = float(h * w)
    var = sum_i2 - (sum_i * sum_i) / n
    denom = np.sqrt(np.maximum(var, 1e-12) * t_energy)
    ncc = np.clip(corr / denom, -1.0, 1.0)
    iy, ix = np.unravel_index(int(np.argmax(ncc)), ncc.shape)
    score = float(ncc[iy, ix])
    if score < float(threshold):
        raise ValueError(
            "模板未达到阈值：best=%.3f < %.3f (position %d,%d)" %
            (score, float(threshold), ix, iy))
    bbox = [rx + int(ix), ry + int(iy), w, h]
    return {
        "method": "template",
        "score": round(score, 6),
        "bbox": bbox,
        "center": [rx + int(ix) + w // 2, ry + int(iy) + h // 2],
        "threshold": float(threshold),
    }
