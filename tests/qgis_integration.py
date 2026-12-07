import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
from osgeo import gdal, osr
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsExpression,
    QgsExpressionContext,
    QgsExpressionContextScope,
    QgsFeature,
    QgsGeometry,
    QgsLayoutItemMap,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
)
from qgis.PyQt.QtWidgets import QApplication, QHBoxLayout, QMainWindow, QMenu, QMessageBox, QToolBar, QWidget

app = QgsApplication([], True)
app.initQgis()

from georehber_location_map import classFactory, common
from georehber_location_map import layers as L
from georehber_location_map import layout as LO
from georehber_location_map.core import carto
from georehber_location_map.plugin import LocationMapPlugin
from georehber_location_map.runner import UserError, check_inputs, list_areas, prepare
from georehber_location_map.tasks import LocationMapTask

failures = []


def check(cond, label):
    print(("OK   " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


def wait_for(cond, timeout=120):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.02)
    return cond()


def make_dem(path, size=1200, nodata=-9999.0):
    x = np.linspace(-3, 3, size)
    xx, yy = np.meshgrid(x, x)
    z = 200 + 1500 * np.exp(-((xx - 0.8) ** 2 + (yy + 0.5) ** 2)) + 600 * np.exp(-((xx + 1.2) ** 2 + (yy - 1) ** 2) / 0.5)
    z += 40 * np.sin(xx * 5) * np.cos(yy * 4)
    z[:40, :40] = nodata
    ds = gdal.GetDriverByName("GTiff").Create(path, size, size, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((27.5, 1.0 / size, 0, 38.6, 0, -1.0 / size))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    b = ds.GetRasterBand(1)
    b.SetNoDataValue(nodata)
    b.WriteArray(z.astype(np.float32))
    ds = None


def make_polygons():
    lyr = QgsVectorLayer("Polygon?crs=EPSG:4326&field=ad:string&field=il:string", "ilceler", "memory")
    rows = [
        ("Merkez", "A", "POLYGON((27.6 38.0,27.9 38.0,27.9 38.3,27.6 38.3,27.6 38.0))"),
        ("Merkez", "B", "POLYGON((28.0 37.7,28.3 37.7,28.3 38.0,28.0 38.0,28.0 37.7))"),
        ("Kâhta'nın Ova", "C", "POLYGON((27.55 37.65,28.45 37.65,28.4 38.55,27.6 38.5,27.55 37.65))"),
        ("Uzak", "D", "POLYGON((40 40,41 40,41 41,40 41,40 40))"),
    ]
    feats = []
    for ad, il, wkt in rows:
        f = QgsFeature(lyr.fields())
        f.setAttributes([ad, il])
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


print("QGIS", Qgis.QGIS_VERSION)
tmp = tempfile.mkdtemp()
dem_file = os.path.join(tmp, "dem.tif")
make_dem(dem_file)
dem = QgsRasterLayer(dem_file, "test_dem", "gdal")
poly = make_polygons()
QgsProject.instance().addMapLayers([poly, dem])
poly.selectByIds([1])

common.set_ui_language("tr")
rows, cut = list_areas(poly, "ad", 100)
check(len(rows) == 4 and not cut, "all areas listed")
check(sorted(t for _, n, t in rows if n == "Merkez") == ["Merkez  (A)", "Merkez  (B)"], "same names told apart")
check(list_areas(poly, "ad", 2)[1] and not list_areas(poly, "yok", 5)[0], "limit reported, unknown field empty")
FIDS = {(n, t): fid for fid, n, t in rows}
OVA = next(fid for fid, n, _ in rows if n.startswith("Kâhta"))
FAR = next(fid for fid, n, _ in rows if n == "Uzak")
MERKEZ = [fid for fid, n, _ in rows if n == "Merkez"]

area, note, px = prepare(poly, OVA, "Kâhta'nın Ova", dem, tmp, "ova")
check(area.crs.authid() == "EPSG:32635", f"UTM chosen for geographic DEM ({area.crs.authid()})")
check(bool(note), "user is told about the CRS change")
check(abs(area.area_m2 / 1e6 - 7440) < 200, f"ellipsoidal area plausible ({area.area_m2 / 1e6:.0f} km2)")
check(0 < abs(area.planar_area / area.area_m2 - 1) < 0.002, "area is ellipsoidal, not planar")

merc_file = os.path.join(tmp, "merc.tif")
gdal.Warp(merc_file, dem_file, dstSRS="EPSG:3857", xRes=400, yRes=400)
merc = QgsRasterLayer(merc_file, "merc", "gdal")
check(prepare(poly, OVA, "m", merc, tmp, "m")[0].crs.authid() == "EPSG:32635", "Web Mercator DEM moved to UTM")


def refused(call, label):
    try:
        call()
        check(False, label)
    except UserError:
        check(True, label)


refused(lambda: prepare(poly, FAR, "Uzak", dem, tmp, "uzak"), "area outside DEM refused")
nocrs = QgsVectorLayer("Polygon?field=ad:string", "nocrs", "memory")
nocrs.setCrs(QgsCoordinateReferenceSystem())
refused(lambda: check_inputs(nocrs, dem, tmp), "layer without CRS refused")
refused(lambda: check_inputs(poly, dem, os.path.join(tmp, "yok")), "missing folder refused")


def run_task(areas, shared=True, k=5, cancel=False):
    result = {}
    t = LocationMapTask(areas, k, shared, lambda _t, ok: result.update(ok=ok))
    QgsApplication.taskManager().addTask(t)
    if cancel:
        t.cancel()
    check(wait_for(lambda: "ok" in result), "background task finished")
    return t, result.get("ok")


task, ok = run_task([area])
out = task.outputs[0]
check(ok is True, f"task succeeded (error: {task.error})")
b = out.bounds
check(len(b) >= 4 and b[0] <= out.vmin and b[-1] >= out.vmax, f"classes cover range {b}")
check(out.vmin > 0, f"NoData excluded from statistics (min {out.vmin})")
arr = gdal.Open(area.dem_out).ReadAsArray().astype(float)
arr = arr[arr != -32768]
check(abs(arr.mean() - out.mean) < 1e-3 and arr.min() == out.vmin and arr.max() == out.vmax and arr.size == out.valid,
      "statistics equal a direct count")
check(0.9 < out.coverage <= 1, f"coverage {out.coverage:.3f}")
check(all(os.path.exists(p) for p in area.paths()), "outputs written")

area2 = prepare(poly, OVA, "iptal", dem, tmp, "iptal")[0]
task2, ok2 = run_task([area2], cancel=True)
check(ok2 is False and not task2.error, "cancel reported as cancel, not error")
check(not any(os.path.exists(p) for p in area2.paths()), "cancel removed partial files")

pair = [prepare(poly, fid, "Merkez", dem, tmp, f"cift{i}")[0] for i, fid in enumerate(MERKEZ)]
task3, _ = run_task(pair)
o1, o2 = task3.outputs
check(o1.bounds == o2.bounds and o1.bounds[0] <= min(o1.vmin, o2.vmin) and o1.bounds[-1] >= max(o1.vmax, o2.vmax),
      f"shared classes cover both areas {o1.bounds}")
task4, _ = run_task(pair, shared=False)
check(task4.outputs[0].bounds != task4.outputs[1].bounds, "separate classes differ")

empty = make_polygons()
bad = prepare(poly, MERKEZ[0], "bozuk", dem, tmp, "bozuk")[0]
bad.dem_path = os.path.join(tmp, "yok.tif")
task5, ok5 = run_task([bad, pair[0]])
check(ok5 is True and len(task5.results()) == 1 and len(task5.failed()) == 1, "one bad area does not stop the rest")
check(not any(os.path.exists(p) for p in bad.paths()), "files of the failed area removed")

before_layers = set(QgsProject.instance().mapLayers())
shared = L.add_shared(["Kâhta'nın Ova"], poly, "ad", LO.font_family(), True, "tr")
ml = L.add_layers(area, out, shared)
check(poly.selectedFeatureIds() == [1], "user selection unchanged")
node = QgsProject.instance().layerTreeRoot().findLayer(dem.id())
check(node is not None and node.isVisible(), "user layers stay visible")
check(set(QgsProject.instance().mapLayers()) >= before_layers, "no user layer removed")


def main_map(lay, name):
    return next(i for i in lay.items() if isinstance(i, QgsLayoutItemMap) and i.id() == name)


for page in LO.PAGES:
    for lang, name in (("tr", "Ana harita"), ("en", "Main map")):
        lay = LO.build_layout(ml, area.crs, LO.LayoutOptions(
            "Test", "Kâhta'nın Ova", "test_dem", author="Ad", signature=True, page=page, lang=lang,
            area_m2=area.area_m2, vmin=out.vmin, mean=out.mean, vmax=out.vmax))
        size = lay.pageCollection().page(0).pageSize()
        check((size.width(), size.height()) == LO.PAGES[page][2:4], f"{page} {lang}: page size")
        m = main_map(lay, name)
        scale = m.scale()
        check(abs(scale / carto.nice_scale(scale * 0.9999) - 1) < 1e-3, f"{page} {lang}: round scale 1:{scale:.0f}")
        check(m.extent().contains(ml.boundary.extent()), f"{page} {lang}: whole area inside the map")
        for i in lay.items():
            if hasattr(i, "refresh"):
                i.refresh()
        LO.export(lay, os.path.join(tmp, "olcu.pdf"), "pdf")
        rects = {i.id(): i.mapRectToScene(i.rect()) for i in lay.items() if hasattr(i, "id") and i.id()}
        page_rect = lay.pageCollection().page(0).sceneBoundingRect()
        off = [k for k, r in rects.items() if not page_rect.adjusted(-1, -1, 1, 1).contains(r)]
        check(not off, f"{page} {lang}: items inside the page {off}")
        frame = rects.pop(LO.WORDS[lang]["frame"], None)
        check(frame is not None and all(frame.contains(r) for r in rects.values()), f"{page} {lang}: frame around all")
        names = [n for n in rects if n not in (name,)]
        hits = [(a, c) for i, a in enumerate(names) for c in names[i + 1:]
                if rects[a].adjusted(.5, .5, -.5, -.5).intersects(rects[c].adjusted(.5, .5, -.5, -.5))]
        check(not hits, f"{page} {lang}: items do not overlap {hits}")

png = os.path.join(tmp, "out.png")
check(LO.export(lay, png, "png") is None and os.path.getsize(png) > 50000, "PNG export")


def grid_text(step, number, axis, lang):
    ctx = QgsExpressionContext()
    scope = QgsExpressionContextScope()
    scope.setVariable("grid_number", number)
    scope.setVariable("grid_axis", axis)
    ctx.appendScope(scope)
    e = QgsExpression(carto.grid_expression(step, lang))
    return e.evaluate(ctx) if not e.hasParserError() else e.parserErrorString()


for args, want in (((300, 27.7, "x", "tr"), "27°42′D"), ((300, 38.4, "y", "en"), "38°24′N"),
                   ((3600, -58.0, "x", "tr"), "58°B"), ((30, 28.025, "x", "en"), "28°01′30″E"),
                   ((300, 27.999999999, "x", "tr"), "28°00′D"), ((3600, 0.0, "y", "tr"), "0°")):
    got = grid_text(*args)
    check(got == want, f"grid label {got}")


class Bar:
    def pushMessage(self, *a):
        print("   messageBar:", a[1])

    def createMessage(self, title, text):
        print("   messageBar:", text)
        w = QWidget()
        QHBoxLayout(w)
        return w

    def pushWidget(self, *a):
        pass


class FakeIface:
    def __init__(self):
        self.win = QMainWindow()
        self.help = self.win.menuBar().addMenu("Help")
        self.opened = []

    def mainWindow(self):
        return self.win

    def helpMenu(self):
        return self.help

    def addToolBar(self, name):
        return self.win.addToolBar(name)

    def messageBar(self):
        return Bar()

    def openLayoutDesigner(self, layout):
        self.opened.append(layout.name())


warnings = []
QMessageBox.warning = staticmethod(lambda *a, **k: (warnings.append(a[2]), print("   warning:", a[2])))
iface = FakeIface()
for round_ in range(2):
    p = classFactory(iface)
    p.initGui()
    check(len(iface.win.menuBar().findChildren(QMenu, common.MENU_NAME)) == 1
          and len(iface.win.findChildren(QToolBar, common.TOOLBAR_NAME)) == 1,
          f"round {round_}: one GeoRehber menu and toolbar")
    p.show_dialog()
    d = p.dialog
    d.poly_combo.setLayer(poly)
    d.field_combo.setField("ad")
    d.dem_combo.setLayer(dem)
    d.lang_combo.setCurrentIndex(d.lang_combo.findData("tr"))
    d.out_widget.setFilePath(os.path.join(tmp, f"plugin{round_}"))
    os.makedirs(d.out_dir(), exist_ok=True)
    d.export_combo.setCurrentIndex(d.export_combo.findData("png"))
    p.run()
    check(p.task is None and warnings, f"round {round_}: nothing ticked is refused")
    d.check_areas([OVA])
    check(d.title() == "Kâhta'nın Ova Lokasyon Haritası", "title follows the area")
    check(not d.shared_check.isEnabled() and not d.combined_check.isEnabled(), "batch options off for one area")
    check(not d.sign_check.isChecked(), "signature off by default")
    p.run()
    check(p.task is not None and not d.run_button.isVisible(), f"round {round_}: task started, run hidden")
    check(wait_for(lambda: p.task is None and p.job is None), f"round {round_}: done")
    check(len(iface.opened) == round_ + 1, f"round {round_}: layout designer opened")
    check(any(f.endswith(".png") for f in os.listdir(d.out_dir())), f"round {round_}: PNG exported")
    p.unload()
    app.processEvents()
    check(not iface.win.menuBar().findChildren(QMenu, common.MENU_NAME), f"round {round_}: menu removed")

p = classFactory(iface)
p.initGui()
p.show_dialog()
d = p.dialog
d.poly_combo.setLayer(poly)
d.field_combo.setField("ad")
d.dem_combo.setLayer(dem)
folder = os.path.join(tmp, "toplu")
os.makedirs(folder)
d.out_widget.setFilePath(folder)
d.export_combo.setCurrentIndex(d.export_combo.findData("pdf"))
d.take_selection()
check([f for f, _ in d.areas()] == [1], "map selection ticked")
d.search_edit.setText("merkez")
d.clear_areas()
d.all_button.click()
check(sorted(f for f, _ in d.areas()) == sorted(MERKEZ), "All ticks only the filtered areas")
d.search_edit.setText("")
d.check_areas(MERKEZ + [FAR])
check(d.title() == "{alan} Lokasyon Haritası", "title becomes a template for several areas")
check(d.combined_check.isEnabled() and d.shared_check.isEnabled(), "batch options on")
d.combined_check.setChecked(True)
opened = len(iface.opened)
warnings.clear()
p.run()
check(wait_for(lambda: p.task is None and p.job is None), "batch done")
files = sorted(os.listdir(folder))
check("Merkez_lokasyon_haritasi.pdf" in files and "Merkez_2_lokasyon_haritasi.pdf" in files, f"both maps kept {files}")
check("lokasyon_haritalari.pdf" in files, "combined PDF written")
with open(os.path.join(folder, "lokasyon_haritalari.pdf"), "rb") as f:
    pages = f.read().count(b"/Type /Page\n")
check(pages == 2, f"combined PDF has two pages ({pages})")
check(len(iface.opened) == opened, "designer windows not opened for a batch")
check(len(warnings) == 1 and "Uzak" in warnings[0], "skipped area reported")

stamp = {f: os.path.getmtime(os.path.join(folder, f)) for f in files}
for answer, label in ((None, "give up"), (False, "new name"), (True, "overwrite")):
    LocationMapPlugin._ask_existing = lambda self, names, a=answer: a
    d.check_areas([MERKEZ[0]])
    p.run()
    wait_for(lambda: p.task is None and p.job is None)
    now = sorted(os.listdir(folder))
    if answer is None:
        check(now == files, "give up writes nothing")
    else:
        check(all(os.path.getmtime(os.path.join(folder, f)) == stamp[f] for f in files) and len(now) > len(files),
              f"{label}: files open in the project are kept")

p.change_language("en")
check(wait_for(lambda: p.dialog is not d and p.dialog is not None, 5), "dialog reopened")
check(p.dialog.run_button.text() == "Run" and p.action.text() == "Location Map", "English interface")
common.set_ui_language("")
p.unload()

QgsProject.instance().clear()
shutil.rmtree(tmp, ignore_errors=True)
print("\nRESULT:", "FAIL " + str(failures) if failures else "ALL OK")
for w in QApplication.topLevelWidgets():
    w.close()
    w.deleteLater()
app.processEvents()
sys.stdout.flush()
sys.stderr.flush()
app.exitQgis()
os._exit(1 if failures else 0)
