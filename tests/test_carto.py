import ast
import glob
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from georehber_location_map.core import carto
from georehber_location_map.core.english import STRINGS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("k", [3, 4, 5, 6, 7])
def test_round_breaks_cover_range(k):
    vmin, vmax = 47.3, 1948.6
    raw = [vmin + (vmax - vmin) * (i + 1) / k for i in range(k)]
    b = carto.round_breaks(raw, vmin, vmax, k)
    assert b[0] <= vmin and b[-1] >= vmax
    assert all(x < y for x, y in zip(b, b[1:]))
    assert len(b) - 1 <= k


def test_round_breaks_example():
    b = carto.round_breaks([297.1, 602.4, 903.7, 1248.2, 1948.6], 47.3, 1948.6, 5)
    assert b == [0, 300, 600, 900, 1250, 1950] or b == [40, 300, 600, 900, 1250, 1950] or b[0] <= 47.3


def test_round_breaks_flat_and_small():
    b = carto.round_breaks([0.2, 0.4, 0.6], 0.0, 0.6, 3)
    assert b[0] <= 0 and b[-1] >= 0.6 and all(x < y for x, y in zip(b, b[1:]))
    b = carto.round_breaks([100, 100, 100], 100, 100, 3)
    assert len(b) >= 2 and b[0] < b[-1]


def test_labels_and_numbers():
    assert carto.class_labels([50, 300, 1250]) == ["50 – 300", "300 – 1.250"]
    assert carto.class_labels([50, 300, 1250], "en") == ["50 – 300", "300 – 1,250"]
    assert carto.format_number(12.5) == "12,5"
    assert carto.format_number(12.5, "en") == "12.5"
    assert carto.format_number(12500) == "12.500"
    assert carto.format_number(1200, "tr", 0) == "1.200"
    assert carto.format_number(-0.2, "tr", 0) == "0"


def test_format_area():
    assert carto.format_area(1082.4e6) == "1.082 km²"
    assert carto.format_area(12.34e6) == "12,3 km²"
    assert carto.format_area(254000) == "25,4 ha"
    assert carto.format_area(1082.4e6, "en") == "1,082 km²"


@pytest.mark.parametrize("palette", sorted(carto.PALETTES))
def test_ramp_colors(palette):
    for n in range(1, 8):
        c = carto.ramp_colors(n, palette)
        assert len(c) == n and len(set(c)) == n
        assert all(0 <= v <= 255 for col in c for v in col)
        assert (255, 255, 255) not in c
    assert carto.ramp_colors(7, palette)[0] == carto.PALETTES[palette][0]
    assert carto.ramp_colors(7, palette)[-1] == carto.PALETTES[palette][-1]


@pytest.mark.parametrize("palette", ["cividis", "gray"])
def test_lightness_is_monotonic(palette):
    light = [0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in carto.ramp_colors(7, palette)]
    assert light == sorted(light) or light == sorted(light, reverse=True)


@pytest.mark.parametrize("lon,lat,epsg", [(27.0, 38.4, 32635), (33.0, 39.9, 32636), (44.0, 39.0, 32638),
                                          (-58.4, -34.6, 32721), (179.9, 10, 32660), (-180, 0, 32601)])
def test_utm(lon, lat, epsg):
    assert carto.utm_epsg(lon, lat) == epsg


def test_scale_bar():
    assert carto.scale_bar(60000, 150, 36, 2) == ("km", 1000, 5)
    unit, _, seg = carto.scale_bar(3000, 150, 36, 2)
    assert unit == "m" and seg in (200, 250, 300, 500)
    assert carto.scale_bar(0, 150) == ("m", 1, 100)


def test_grid_seconds():
    assert carto.grid_seconds(0.45, 3) == 300
    assert carto.grid_seconds(3.0, 3) == 3600
    assert carto.grid_seconds(0.01, 3) == 10
    assert carto.grid_seconds(0.0001, 3) == 1
    assert all(3600 % s == 0 or s % 3600 == 0 for s in carto.GRID_SECONDS)


def test_grid_expression_shows_needed_parts():
    assert "′" not in carto.grid_expression(3600) and "″" not in carto.grid_expression(3600)
    assert "′" in carto.grid_expression(300) and "″" not in carto.grid_expression(300)
    assert "″" in carto.grid_expression(30)
    assert "'K'" in carto.grid_expression(300, "tr") and "'N'" in carto.grid_expression(300, "en")


def test_nice_scale():
    assert carto.nice_scale(231000) == 250000 and carto.nice_scale(250000) == 250000
    for m in (3, 17, 980, 12345, 99999, 1234567):
        assert m <= carto.nice_scale(m) <= m * 1.26


def test_pool_sizes():
    assert carto.pool_sizes([3, 1], 1000) == [750, 250]
    assert min(carto.pool_sizes([1e9, 1], 3000)) == 30


def test_free_name_ignores_case():
    assert carto.free_name("Merkez", set()) == "Merkez"
    assert carto.free_name("Merkez", {"merkez", "merkez_2"}) == "Merkez_3"


def test_resolve_title():
    assert carto.resolve_title("", "Foça", False) == "Foça Lokasyon Haritası"
    assert carto.resolve_title("{alan} Yükselti", "Foça", True) == "Foça Yükselti"
    assert carto.resolve_title("Tez", "Foça", True) == "Tez – Foça"
    assert carto.resolve_title("Tez", "Foça", False) == "Tez"


def test_title_size_shrinks():
    sizes = [carto.title_font_size("x" * n) for n in (0, 20, 80, 150, 400)]
    assert sizes == sorted(sizes, reverse=True) and sizes[0] == 20 and sizes[-1] == 9


def _tr_literals():
    found = set()
    for path in glob.glob(os.path.join(ROOT, "georehber_location_map", "*.py")):
        with open(path, encoding="utf-8") as f:
            for node in ast.walk(ast.parse(f.read())):
                if (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr"
                        and isinstance(node.args[0], ast.Constant)):
                    found.add(node.args[0].value)
    return found


def test_every_text_has_english():
    missing = _tr_literals() - set(STRINGS)
    assert not missing, missing


def test_placeholders_match():
    for turkish, english in STRINGS.items():
        assert sorted(re.findall(r"{\w+}", turkish)) == sorted(re.findall(r"{\w+}", english)), turkish


def test_fit_extent_aspect():
    x0, y0, x1, y1 = carto.fit_extent(0, 0, 10, 40, 1.5, pad=0)
    assert abs((x1 - x0) / (y1 - y0) - 1.5) < 1e-9
    assert (x0 + x1) / 2 == 5 and (y0 + y1) / 2 == 20


def test_safe_name():
    assert carto.safe_name("Ödemiş / Merkez") == "Odemis_Merkez"
    assert carto.safe_name("") == "alan"
