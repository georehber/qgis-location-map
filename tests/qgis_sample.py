import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject,
                       QgsRasterLayer, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()

from georehber_location_map import layers as L
from georehber_location_map import layout as LO
from georehber_location_map.runner import find_features, prepare
from georehber_location_map.tasks import LocationMapTask

poly_path, field, value, dem_file, out_dir = sys.argv[1:6]
epsg = sys.argv[6] if len(sys.argv) > 6 else None
print("QGIS", Qgis.QGIS_VERSION)
poly = QgsVectorLayer(poly_path, "ilceler", "ogr")
if epsg and not poly.crs().isValid():
    poly.setCrs(QgsCoordinateReferenceSystem(f"EPSG:{epsg}"))
dem = QgsRasterLayer(dem_file, os.path.splitext(os.path.basename(dem_file))[0], "gdal")
QgsProject.instance().addMapLayers([poly, dem])
feats = find_features(poly, field, value)
assert len(feats) == 1, feats
params, crs, notes, px = prepare(poly, feats[0], value, dem, out_dir, 5)
print("target", crs.authid(), "| notes:", notes, "| px estimate", f"{px:,}")

done = {}
task = LocationMapTask(params, lambda t, ok: done.update(ok=ok))
t0 = time.time()
ok = task.run()
task.finished(ok)
print("task ok", ok, f"{time.time() - t0:.1f}s", "error:", task.error, "| bounds", task.out.bounds,
      "| size", task.out.width, task.out.height)
assert ok
ml = L.add_layers(task, value, poly)
opts = LO.LayoutOptions(title=f"{value} Lokasyon Haritası", area_name=value, dem_name=dem.name(),
                        author="Mehmet Ali Yanmaz")
lay = LO.build_layout(ml, crs, opts)
png = os.path.join(out_dir, f"ornek_{value}.png")
err = LO.export(lay, png, "png")
print("export", err or "ok", png)
pdf = os.path.join(out_dir, f"ornek_{value}.pdf")
print("pdf", LO.export(lay, pdf, "pdf") or "ok")
QgsProject.instance().clear()
app.exitQgis()
