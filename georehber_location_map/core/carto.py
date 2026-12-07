import math
import re

HYPSO_STOPS = [
    (0.00, (74, 125, 66)),
    (0.22, (143, 178, 99)),
    (0.42, (226, 214, 143)),
    (0.62, (204, 153, 94)),
    (0.82, (141, 98, 72)),
    (1.00, (214, 208, 202)),
]

NAVY = "#1D3F8F"

_NICE = (1, 2, 2.5, 5)


def _nice_ceil(x):
    if x <= 0:
        return 0
    exp = math.floor(math.log10(x))
    for m in _NICE + (10,):
        v = m * 10 ** exp
        if v >= x - 1e-12:
            return v
    return 10 ** (exp + 1)


def _nice_floor(x, mults=_NICE):
    if x <= 0:
        return 0
    exp = math.floor(math.log10(x))
    best = 10 ** exp
    for m in mults:
        v = m * 10 ** exp
        if v <= x + 1e-12:
            best = v
    return best


def rounding_step(vmin, vmax, n_classes):
    span = max(vmax - vmin, 1e-9)
    step = _nice_floor(span / n_classes / 5, (1, 2, 5))
    return max(step, 1) if span >= n_classes else step


def round_breaks(upper_bounds, vmin, vmax, n_classes):
    if vmax - vmin < 1e-6:
        return [_clean(vmin), _clean(vmin + 1)]
    step = rounding_step(vmin, vmax, n_classes)
    lo = math.floor(vmin / step) * step if step else vmin
    hi = math.ceil(vmax / step) * step if step else vmax
    inner = [round(b / step) * step if step else b for b in upper_bounds[:-1]]
    out = [lo]
    for b in inner:
        if lo < b < hi and b > out[-1]:
            out.append(b)
    out.append(hi if hi > out[-1] else out[-1] + (step or 1))
    return [_clean(v) for v in out]


def _clean(v):
    return int(v) if float(v).is_integer() else round(v, 6)


def format_number(v):
    if float(v).is_integer():
        return f"{int(v):,}".replace(",", ".")
    s = f"{v:,.2f}".rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def class_labels(bounds, unit="m"):
    return [f"{format_number(a)} – {format_number(b)} {unit}".strip()
            for a, b in zip(bounds[:-1], bounds[1:])]


def ramp_colors(n):
    if n == 1:
        return [HYPSO_STOPS[0][1]]
    out = []
    for i in range(n):
        t = i / (n - 1)
        for (t0, c0), (t1, c1) in zip(HYPSO_STOPS, HYPSO_STOPS[1:]):
            if t0 <= t <= t1:
                f = (t - t0) / (t1 - t0) if t1 > t0 else 0
                out.append(tuple(round(a + (b - a) * f) for a, b in zip(c0, c1)))
                break
    return out


def utm_epsg(lon, lat):
    zone = int(math.floor((lon + 180) / 6)) + 1
    zone = min(max(zone, 1), 60)
    return (32600 if lat >= 0 else 32700) + zone


def scale_bar(map_width_m, map_width_mm, target_mm=40, segments=2):
    if map_width_m <= 0 or map_width_mm <= 0:
        return "m", 1, 100
    meters_per_mm = map_width_m / map_width_mm
    seg_m = _nice_floor(meters_per_mm * target_mm / segments) or 1
    if seg_m >= 1000:
        return "km", 1000, _clean(seg_m / 1000)
    return "m", 1, _clean(seg_m)


def grid_interval(span_degrees, lines=4):
    steps = [0.005, 0.01, 0.02, 0.025, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10]
    target = span_degrees / max(lines, 1)
    best = steps[0]
    for s in steps:
        if s <= target:
            best = s
    return best


def fit_extent(xmin, ymin, xmax, ymax, aspect, pad=0.06):
    w, h = xmax - xmin, ymax - ymin
    w, h = max(w, 1e-9), max(h, 1e-9)
    w *= 1 + 2 * pad
    h *= 1 + 2 * pad
    if w / h < aspect:
        w = h * aspect
    else:
        h = w / aspect
    cx, cy = (xmin + xmax) / 2, (ymin + ymax) / 2
    return cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2


_TR = str.maketrans("çğıöşüÇĞİÖŞÜâîûÂÎÛ", "cgiosuCGIOSUaiuAIU")


def safe_name(text, fallback="alan"):
    s = str(text or "").translate(_TR)
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")
    return s[:60] or fallback


def title_font_size(title):
    n = len(title or "")
    if n <= 40:
        return 20
    if n <= 60:
        return 16
    return 13
