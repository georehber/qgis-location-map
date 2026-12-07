import argparse
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer

app = QgsApplication([], True)
app.initQgis()

from georehber_location_map import layers as L
from georehber_location_map import layout as LO
from georehber_location_map.core import carto
from georehber_location_map.runner import list_areas, prepare
from georehber_location_map.tasks import LocationMapTask

a = argparse.ArgumentParser()
a.add_argument("polygons")
a.add_argument("field")
a.add_argument("dem")
a.add_argument("out")
a.add_argument("names", nargs="+")
a.add_argument("--page", default="a4l")
a.add_argument("--palette", default="classic")
a.add_argument("--lang", default="tr")
a.add_argument("--author", default="")
a.add_argument("--classes", type=int, default=5)
a.add_argument("--kind", default="png")
args = a.parse_args()

poly = QgsVectorLayer(args.polygons, "ilceler", "ogr")
dem = QgsRasterLayer(args.dem, os.path.splitext(os.path.basename(args.dem))[0], "gdal")
QgsProject.instance().addMapLayers([poly, dem])
found = {name: fid for fid, name, _ in list_areas(poly, args.field, 100000)[0]}
areas = [prepare(poly, found[n], n, dem, args.out, carto.safe_name(n))[0] for n in args.names]
task = LocationMapTask(areas, args.classes, True, lambda *_: None)
ok = task.run()
assert ok, task.error
shared = L.add_shared(args.names, poly, args.field, LO.font_family(), True, args.lang)
for area, out in task.results():
    ml = L.add_layers(area, out, shared, len(areas) > 1, args.palette, args.lang)
    lay = LO.build_layout(ml, area.crs, LO.LayoutOptions(
        carto.resolve_title("", area.area_name, True, args.lang), area.area_name, dem.name(), args.author,
        page=args.page, lang=args.lang, area_m2=area.area_m2, vmin=out.vmin, mean=out.mean, vmax=out.vmax))
    path = os.path.join(args.out, f"{area.base}_{args.page}_{args.palette}_{args.lang}.{args.kind}")
    print(LO.export(lay, path, args.kind) or path, out.bounds, f"{out.coverage:.3f}")
QgsProject.instance().clear()
sys.stdout.flush()
os._exit(0)
