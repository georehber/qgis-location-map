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
    QgsFeature,
    QgsGeometry,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
)
from qgis.PyQt.QtWidgets import QApplication, QMainWindow, QMenu, QMessageBox, QToolBar

app = QgsApplication([], True)
app.initQgis()

from georehber_location_map import classFactory, common
from georehber_location_map import layers as L
from georehber_location_map import layout as LO
from georehber_location_map.runner import UserError, find_features, prepare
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

check(len(find_features(poly, "ad", "Merkez")) == 2, "exact match finds both 'Merkez'")
check(len(find_features(poly, "ad", "erke")) == 0, "no partial match")
check(len(find_features(poly, "ad", "Kâhta'nın Ova")) == 1, "quote in value is safe")

area = find_features(poly, "ad", "Kâhta'nın Ova")[0]
params, crs, notes, px = prepare(poly, area, "Kâhta'nın Ova", dem, tmp, 5)
check(crs.authid() == "EPSG:32635", f"UTM chosen for geographic DEM ({crs.authid()})")
check(bool(notes), "user is told about the CRS change")

far = find_features(poly, "ad", "Uzak")[0]
try:
    prepare(poly, far, "Uzak", dem, tmp, 5)
    check(False, "area outside DEM refused")
except UserError:
    check(True, "area outside DEM refused")

nocrs = QgsVectorLayer("Polygon?field=ad:string", "nocrs", "memory")
nocrs.setCrs(QgsCoordinateReferenceSystem())
try:
    prepare(nocrs, area, "x", dem, tmp, 5)
    check(False, "layer without CRS refused")
except UserError:
    check(True, "layer without CRS refused")

result = {}
task = LocationMapTask(params, lambda t, ok: result.update(ok=ok))
QgsApplication.taskManager().addTask(task)
check(wait_for(lambda: "ok" in result), "background task finished")
check(result.get("ok") is True, f"task succeeded (error: {task.error})")
b = task.out.bounds
check(len(b) >= 4 and b[0] <= task.out.vmin and b[-1] >= task.out.vmax, f"classes cover range {b}")
check(task.out.vmin > 0, f"NoData excluded from statistics (min {task.out.vmin})")
check(all(os.path.exists(p) for p in (params.gpkg_path, params.dem_out, params.hill_out)), "outputs written")

params2, *_ = prepare(poly, area, "iptal", dem, tmp, 5)
result2 = {}
task2 = LocationMapTask(params2, lambda t, ok: result2.update(ok=ok))
QgsApplication.taskManager().addTask(task2)
task2.cancel()
check(wait_for(lambda: "ok" in result2), "cancelled task finished")
check(result2.get("ok") is False and not task2.error, "cancel reported as cancel, not error")
check(not any(os.path.exists(p) for p in (params2.gpkg_path, params2.dem_out, params2.hill_out)),
      "cancel removed partial files")

before_layers = set(QgsProject.instance().mapLayers())
ml = L.add_layers(task, "Kâhta'nın Ova", poly)
check(poly.selectedFeatureIds() == [1], "user selection unchanged")
node = QgsProject.instance().layerTreeRoot().findLayer(dem.id())
check(node is not None and node.isVisible(), "user layers stay visible")
check(set(QgsProject.instance().mapLayers()) >= before_layers, "no user layer removed")
lay = LO.build_layout(ml, crs, LO.LayoutOptions("Test Haritası", "Kâhta'nın Ova", "test_dem", grid=True))
png = os.path.join(tmp, "out.png")
check(LO.export(lay, png, "png") is None and os.path.getsize(png) > 50000, "PNG export")
pdf = os.path.join(tmp, "out.pdf")
check(LO.export(lay, pdf, "pdf") is None and os.path.getsize(pdf) > 10000, "PDF export")

try:
    prepare(poly, area, "Kâhta'nın Ova", dem, tmp, 5)
    check(False, "outputs open in project refused")
except UserError:
    check(True, "outputs open in project refused")


class Bar:
    def pushMessage(self, *a):
        print("   messageBar:", a[1])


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


QMessageBox.warning = staticmethod(lambda *a, **k: print("   warning:", a[2] if len(a) > 2 else a))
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
    d.value_combo.setEditText("Kâhta'nın Ova")
    d.dem_combo.setLayer(dem)
    d.out_widget.setFilePath(os.path.join(tmp, f"plugin{round_}"))
    os.makedirs(d.out_dir(), exist_ok=True)
    d.export_combo.setCurrentIndex(d.export_combo.findData("png"))
    check(d.title() == "Kâhta'nın Ova Lokasyon Haritası", "title follows the area")
    check(not d.sign_check.isChecked(), "signature off by default")
    p.run()
    check(p.task is not None and not d.run_button.isVisible(), f"round {round_}: task started, run hidden")
    check(wait_for(lambda: p.task is None), f"round {round_}: task done")
    check(len(iface.opened) == round_ + 1, f"round {round_}: layout designer opened")
    check(any(f.endswith(".png") for f in os.listdir(d.out_dir())), f"round {round_}: PNG exported")
    p.unload()
    app.processEvents()
    check(not iface.win.menuBar().findChildren(QMenu, common.MENU_NAME), f"round {round_}: menu removed")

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
