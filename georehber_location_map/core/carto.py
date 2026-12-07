import math
import re

PALETTES = {
    "classic": ((74, 125, 66), (143, 178, 99), (226, 214, 143), (204, 153, 94), (141, 98, 72), (214, 208, 202)),
    "cividis": ((0, 32, 77), (36, 62, 108), (87, 92, 109), (125, 124, 120), (167, 158, 117), (213, 194, 100),
                (255, 234, 70)),
    "gray": ((247, 247, 247), (99, 99, 99)),
}
PALETTE_POSITIONS = {"classic": (0.00, 0.22, 0.42, 0.62, 0.82, 1.00)}
HILLSHADE_OPACITY = {"classic": 0.55, "cividis": 0.4, "gray": 0.35}

NAVY = "#1D3F8F"
AREA_MARK = "{alan}"
DEFAULT_TITLE = {"tr": "{alan} Lokasyon Haritası", "en": "{alan} Location Map"}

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


def format_number(v, lang="tr", decimals=2):
    s = f"{v:,.{decimals}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s == "-0":
        s = "0"
    if lang == "tr":
        s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return s


def format_area(m2, lang="tr"):
    km2 = m2 / 1e6
    if km2 >= 100:
        return f"{format_number(km2, lang, 0)} km²"
    if km2 >= 1:
        return f"{format_number(km2, lang, 1)} km²"
    return f"{format_number(m2 / 1e4, lang, 1)} ha"


def class_labels(bounds, lang="tr"):
    return [f"{format_number(a, lang)} – {format_number(b, lang)}" for a, b in zip(bounds[:-1], bounds[1:])]


def ramp_colors(n, palette="classic"):
    colors = PALETTES[palette]
    stops = PALETTE_POSITIONS.get(palette) or [i / (len(colors) - 1) for i in range(len(colors))]
    if n == 1:
        return [colors[0]]
    out = []
    for i in range(n):
        t = i / (n - 1)
        for t0, c0, t1, c1 in zip(stops, colors, stops[1:], colors[1:]):
            if t0 <= t <= t1 + 1e-12:
                f = (t - t0) / (t1 - t0)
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
    seg_m = _nice_floor(meters_per_mm * target_mm / segments, (1, 2, 5)) or 1
    if seg_m >= 1000:
        return "km", 1000, _clean(seg_m / 1000)
    return "m", 1, _clean(seg_m)


GRID_SECONDS = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1200, 1800, 3600, 7200, 18000, 36000)


def grid_seconds(span_degrees, lines=4):
    target = span_degrees * 3600 / max(lines, 1)
    best = GRID_SECONDS[0]
    for s in GRID_SECONDS:
        if s <= target + 1e-9:
            best = s
    return best


def grid_expression(step_seconds, lang="tr"):
    north, south, east, west = ("K", "G", "D", "B") if lang == "tr" else ("N", "S", "E", "W")
    text = "to_string(floor(@s / 3600)) || '°'"
    if step_seconds % 3600:
        text += " || lpad(to_string(floor((@s % 3600) / 60)), 2, '0') || '′'"
    if step_seconds % 60:
        text += " || lpad(to_string(@s % 60), 2, '0') || '″'"
    side = (f"if(@grid_number = 0, '', if(@grid_axis = 'x', if(@grid_number > 0, '{east}', '{west}'), "
            f"if(@grid_number > 0, '{north}', '{south}')))")
    return f"with_variable('s', round(abs(@grid_number) * 3600), {text} || {side})"


NICE_SCALES = (1, 1.25, 1.5, 1.75, 2, 2.25, 2.5, 3, 3.5, 4, 4.5, 5, 6, 7, 7.5, 8, 9, 10)


def nice_scale(minimum):
    if minimum <= 1:
        return 1
    exp = 10 ** math.floor(math.log10(minimum))
    for m in NICE_SCALES:
        if m * exp >= minimum * (1 - 1e-9):
            return round(m * exp)
    return round(10 * exp)


def pool_sizes(weights, size, minimum=30):
    total = sum(weights)
    if total <= 0:
        return [0 for _ in weights]
    return [max(minimum, round(size * w / total)) for w in weights]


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


def free_name(base, taken):
    if base.lower() not in taken:
        return base
    i = 2
    while f"{base}_{i}".lower() in taken:
        i += 1
    return f"{base}_{i}"


def resolve_title(template, area, many, lang="tr"):
    text = (template or "").strip() or DEFAULT_TITLE[lang]
    if AREA_MARK in text:
        return text.replace(AREA_MARK, area)
    return f"{text} – {area}" if many else text


def title_font_size(title, width_mm=277.0):
    n = max(len(title or ""), 1)
    return max(9.0, min(20.0, round(width_mm / (n * 0.21), 1)))
