import os

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDistanceArea,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProject,
)

from .common import tr
from .core import carto
from .tasks import AreaInput

BIG_PIXELS = 40_000_000
SUFFIXES = ("_alan.gpkg", "_dem.tif", "_hillshade.tif")
EXPORT_SUFFIXES = ("_lokasyon_haritasi.png", "_lokasyon_haritasi.pdf")


class UserError(Exception):
    pass


def text_value(value):
    if value is None:
        return ""
    s = str(value).strip()
    return "" if s == "NULL" else s


def list_areas(layer, field, limit):
    names = [f.name() for f in layer.fields()]
    if field not in names:
        return [], False
    others = [n for n in names if n != field][:3]
    request = QgsFeatureRequest()
    request.setFlags(Qgis.FeatureRequestFlag.NoGeometry)
    request.setSubsetOfAttributes([field] + others, layer.fields())
    request.setLimit(limit + 1)
    rows = []
    for f in layer.getFeatures(request):
        name = text_value(f[field])
        if name:
            rows.append((f.id(), name, ", ".join(v for v in (text_value(f[n]) for n in others) if v)))
    truncated = len(rows) > limit
    rows = rows[:limit]
    counts = {}
    for _, name, _ in rows:
        counts[name] = counts.get(name, 0) + 1
    return [(fid, name, f"{name}  ({extra or '#' + str(fid)})" if counts[name] > 1 else name)
            for fid, name, extra in rows], truncated


def target_crs_for(dem_layer, aoi_geom_wgs84):
    crs = dem_layer.crs()
    metric = crs.mapUnits() == Qgis.DistanceUnit.Meters and crs.authid() != "EPSG:3857"
    if metric and not crs.isGeographic():
        return crs, ""
    c = aoi_geom_wgs84.centroid().asPoint()
    utm = QgsCoordinateReferenceSystem(f"EPSG:{carto.utm_epsg(c.x(), c.y())}")
    note = tr("DEM'in koordinat sistemi ({a}) metre cinsinden ölçüme uygun değil. Gölgelendirme ve ölçek "
              "için {b} ({c}) kullanıldı.").format(a=crs.authid(), b=utm.authid(), c=utm.description())
    return utm, note


def dem_path(dem_layer):
    if dem_layer.providerType() != "gdal":
        raise UserError(tr("DEM dosya tabanlı bir raster olmalı (ör. GeoTIFF). "
                           "Web servisi veya sanal katmanlar desteklenmiyor."))
    path = dem_layer.dataProvider().dataSourceUri().split("|")[0]
    if not path:
        raise UserError(tr("DEM dosyasının yolu bulunamadı."))
    return path


def check_inputs(source_layer, dem_layer, out_dir):
    if not source_layer.crs().isValid():
        raise UserError(tr("'{n}' katmanının koordinat sistemi tanımlı değil. Katman Özellikleri > Kaynak "
                           "bölümünden tanımlayın.").format(n=source_layer.name()))
    if not dem_layer.crs().isValid():
        raise UserError(tr("'{n}' DEM katmanının koordinat sistemi tanımlı değil.").format(n=dem_layer.name()))
    if not out_dir or not os.path.isdir(out_dir):
        raise UserError(tr("Geçerli bir çıktı klasörü seçin."))
    if not os.access(out_dir, os.W_OK):
        raise UserError(tr("Çıktı klasörüne yazma izni yok."))
    dem_path(dem_layer)


def open_files():
    out = set()
    for lyr in QgsProject.instance().mapLayers().values():
        src = lyr.source().split("|")[0]
        if src:
            out.add(os.path.normcase(os.path.abspath(src)))
    return out


def _paths(out_dir, base):
    return [os.path.join(out_dir, base + s) for s in SUFFIXES]


def _locked(path):
    if not os.path.exists(path):
        return False
    try:
        with open(path, "ab"):
            return False
    except OSError:
        return True


def existing_outputs(out_dir, areas):
    found = []
    for name in areas:
        base = carto.safe_name(name)
        if any(os.path.exists(os.path.join(out_dir, base + s)) for s in SUFFIXES + EXPORT_SUFFIXES):
            found.append(name)
    return found


def output_base(out_dir, area_name, used, overwrite):
    in_project = open_files()
    taken = set(used)
    base = carto.safe_name(area_name)
    while True:
        name = carto.free_name(base, taken)
        paths = _paths(out_dir, name) + [os.path.join(out_dir, name + s) for s in EXPORT_SUFFIXES]
        busy = any(os.path.normcase(os.path.abspath(p)) in in_project or _locked(p) for p in paths)
        if not busy and (overwrite or not any(os.path.exists(p) for p in paths)):
            return name
        taken.add(name.lower())


def ellipsoidal_area(geom, crs):
    project = QgsProject.instance()
    da = QgsDistanceArea()
    da.setSourceCrs(crs, project.transformContext())
    da.setEllipsoid(crs.ellipsoidAcronym() or "EPSG:7030")
    return da.convertAreaMeasurement(da.measureArea(geom), Qgis.AreaUnit.SquareMeters)


def prepare(source_layer, fid, area_name, dem_layer, out_dir, base):
    project = QgsProject.instance()
    path = dem_path(dem_layer)
    feature = source_layer.getFeature(fid)
    geom = feature.geometry()
    if geom is None or geom.isEmpty():
        raise UserError(tr("'{n}' alanının geometrisi boş.").format(n=area_name))
    geom = geom.makeValid()

    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    g_wgs = QgsGeometry(geom)
    g_wgs.transform(QgsCoordinateTransform(source_layer.crs(), wgs, project))
    crs, note = target_crs_for(dem_layer, g_wgs)

    g_target = QgsGeometry(geom)
    g_target.transform(QgsCoordinateTransform(source_layer.crs(), crs, project))
    g_dem = QgsGeometry(geom)
    g_dem.transform(QgsCoordinateTransform(source_layer.crs(), dem_layer.crs(), project))
    if not g_dem.boundingBox().intersects(dem_layer.extent()):
        raise UserError(tr("'{n}' DEM'in kapsadığı bölgenin dışında.").format(n=area_name))

    bb = g_dem.boundingBox().intersect(dem_layer.extent())
    px = int((bb.width() / max(dem_layer.rasterUnitsPerPixelX(), 1e-12)) *
             (bb.height() / max(dem_layer.rasterUnitsPerPixelY(), 1e-12)))
    gpkg, dem_out, hill_out = _paths(out_dir, base)
    return AreaInput(
        area_name=area_name,
        dem_path=path,
        dem_band=1,
        aoi_wkt=g_target.asWkt(),
        planar_area=g_target.area(),
        area_m2=ellipsoidal_area(geom, source_layer.crs()),
        crs=crs,
        target_wkt=crs.toWkt(Qgis.CrsWktVariant.Preferred),
        base=base,
        gpkg_path=gpkg,
        dem_out=dem_out,
        hill_out=hill_out,
    ), note, px
