import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from georehber_location_map.core import carto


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


def test_labels_turkish_format():
    assert carto.class_labels([50, 300, 1250]) == ["50 – 300 m", "300 – 1.250 m"]
    assert carto.format_number(12.5) == "12,5"
    assert carto.format_number(12500) == "12.500"


def test_ramp_colors():
    for n in range(1, 8):
        c = carto.ramp_colors(n)
        assert len(c) == n
        assert all(0 <= v <= 255 for col in c for v in col)
        assert (255, 255, 255) not in c


@pytest.mark.parametrize("lon,lat,epsg", [(27.0, 38.4, 32635), (33.0, 39.9, 32636), (44.0, 39.0, 32638),
                                          (-58.4, -34.6, 32721), (179.9, 10, 32660), (-180, 0, 32601)])
def test_utm(lon, lat, epsg):
    assert carto.utm_epsg(lon, lat) == epsg


def test_scale_bar():
    assert carto.scale_bar(60000, 150, 36, 2) == ("km", 1000, 5)
    unit, _, seg = carto.scale_bar(3000, 150, 36, 2)
    assert unit == "m" and seg in (200, 250, 300, 500)
    assert carto.scale_bar(0, 150) == ("m", 1, 100)


def test_grid_interval():
    assert carto.grid_interval(0.45, 3) == 0.1
    assert carto.grid_interval(3.0, 3) == 1
    assert carto.grid_interval(0.01, 3) == 0.0025 or carto.grid_interval(0.01, 3) == 0.005


def test_fit_extent_aspect():
    x0, y0, x1, y1 = carto.fit_extent(0, 0, 10, 40, 1.5, pad=0)
    assert abs((x1 - x0) / (y1 - y0) - 1.5) < 1e-9
    assert (x0 + x1) / 2 == 5 and (y0 + y1) / 2 == 20


def test_safe_name():
    assert carto.safe_name("Ödemiş / Merkez") == "Odemis_Merkez"
    assert carto.safe_name("") == "alan"
