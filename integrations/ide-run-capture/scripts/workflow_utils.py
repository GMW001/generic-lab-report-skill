# -*- coding: utf-8 -*-
"""Pure helper functions for gui-workflow (unit-testable without a GUI)."""


def resolve_click(entry, rect, button_map):
    """Resolve a click spec to absolute physical screen coords.

    - string: button_map[name] -> offset [dx, dy] from window rect top-left
    - [x, y]: absolute screen physical coordinates
    - {"button": name} / {"relative": [dx,dy]} / {"absolute": [x,y]}
    """
    if isinstance(entry, str):
        if entry not in button_map:
            raise KeyError("button_map 缺少按钮 %r（现有：%s）" %
                           (entry, "、".join(button_map) or "无"))
        off = button_map[entry]
        if isinstance(off, dict):
            off = off.get("relative") or off.get("offset")
        if not isinstance(off, (list, tuple)) or len(off) != 2:
            raise ValueError("button_map[%r] 必须是 [dx,dy]（相对窗口 rect 的物理像素）" % entry)
        return int(rect[0]) + int(off[0]), int(rect[1]) + int(off[1])
    if isinstance(entry, (list, tuple)) and len(entry) == 2:
        return int(entry[0]), int(entry[1])
    if isinstance(entry, dict):
        if "button" in entry:
            return resolve_click(entry["button"], rect, button_map)
        if "relative" in entry:
            off = entry["relative"]
            return int(rect[0]) + int(off[0]), int(rect[1]) + int(off[1])
        if "absolute" in entry:
            return int(entry["absolute"][0]), int(entry["absolute"][1])
    raise ValueError("无法解析 click：%r" % (entry,))
