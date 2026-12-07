import os

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsExpression,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProject,
)

from .core import carto
from .tasks import TaskInput

BIG_PIXELS = 40_000_000


class UserError(Exception):
    pass


def find_features(layer, field, value):
    expr = QgsExpression.createFieldEqualityExpression(field, value)
    return list(layer.getFeatures(QgsFeatureRequest(QgsExpression(expr))))


def target_crs_for(dem_layer, aoi_geom_wgs84):
    crs = dem_layer.crs()
    if not crs.isGeographic():
        return crs, ""
    c = aoi_geom_wgs84.centroid().asPoint()
    epsg = carto.utm_epsg(c.x(), c.y())
    utm = QgsCoordinateReferenceSystem(f"EPSG:{epsg}")
    note = (f"DEM coğrafi koordinat sisteminde ({crs.authid()}). Eğim, gölgelendirme ve ölçek "
            f"metre gerektirdiği için {utm.authid()} ({utm.description()}) kullanıldı.")
    return utm, note


def dem_path(dem_layer):
    if dem_layer.providerType() != "gdal":
        raise UserError("DEM dosya tabanlı bir raster olmalı (ör. GeoTIFF). "
                        "Web servisi veya sanal katmanlar desteklenmiyor.")
    path = dem_layer.dataProvider().dataSourceUri().split("|")[0]
    if not path:
        raise UserError("DEM dosyasının yolu bulunamadı.")
    return path


def open_in_project(paths):
    norm = {os.path.normcase(os.path.abspath(p)) for p in paths}
    for lyr in QgsProject.instance().mapLayers().values():
        src = lyr.source().split("|")[0]
        if src and os.path.normcase(os.path.abspath(src)) in norm:
            return lyr.name()
    return None


def prepare(source_layer, feature, area_name, dem_layer, out_dir, n_classes):
    project = QgsProject.instance()
    if not source_layer.crs().isValid():
        raise UserError(f"'{source_layer.name()}' katmanının koordinat sistemi tanımlı değil. "
                        "Katman Özellikleri > Kaynak bölümünden tanımlayın.")
    if not dem_layer.crs().isValid():
        raise UserError(f"'{dem_layer.name()}' DEM katmanının koordinat sistemi tanımlı değil.")
    if not out_dir or not os.path.isdir(out_dir):
        raise UserError("Geçerli bir çıktı klasörü seçin.")
    if not os.access(out_dir, os.W_OK):
        raise UserError("Çıktı klasörüne yazma izni yok.")
    path = dem_path(dem_layer)

    geom = feature.geometry()
    if geom is None or geom.isEmpty():
        raise UserError("Seçilen objenin geometrisi boş.")
    geom = geom.makeValid()

    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    g_wgs = QgsGeometry(geom)
    g_wgs.transform(QgsCoordinateTransform(source_layer.crs(), wgs, project))
    crs, note = target_crs_for(dem_layer, g_wgs)
    notes = [note] if note else []

    g_target = QgsGeometry(geom)
    g_target.transform(QgsCoordinateTransform(source_layer.crs(), crs, project))
    g_dem = QgsGeometry(geom)
    g_dem.transform(QgsCoordinateTransform(source_layer.crs(), dem_layer.crs(), project))
    if not g_dem.boundingBox().intersects(dem_layer.extent()):
        raise UserError("Seçilen alan DEM'in kapsadığı bölgenin dışında.")

    bb = g_dem.boundingBox().intersect(dem_layer.extent())
    px = int((bb.width() / max(dem_layer.rasterUnitsPerPixelX(), 1e-12)) *
             (bb.height() / max(dem_layer.rasterUnitsPerPixelY(), 1e-12)))

    base = carto.safe_name(area_name)
    gpkg = os.path.join(out_dir, f"{base}_alan.gpkg")
    dem_out = os.path.join(out_dir, f"{base}_dem.tif")
    hill_out = os.path.join(out_dir, f"{base}_hillshade.tif")
    busy = open_in_project([gpkg, dem_out, hill_out])
    if busy:
        raise UserError(f"Çıktı dosyalarından biri QGIS'te açık ('{busy}'). Önce o katmanı "
                        "projeden kaldırın veya başka bir çıktı klasörü seçin.")
    for p in (gpkg, dem_out, hill_out):
        if os.path.exists(p):
            try:
                with open(p, "ab"):
                    pass
            except OSError:
                raise UserError(f"'{os.path.basename(p)}' başka bir programda açık. "
                                "Kapatıp tekrar deneyin.")

    params = TaskInput(
        dem_path=path,
        dem_band=1,
        aoi_wkt=g_target.asWkt(),
        target_wkt=crs.toWkt(Qgis.CrsWktVariant.Preferred),
        area_name=area_name,
        gpkg_path=gpkg,
        dem_out=dem_out,
        hill_out=hill_out,
        n_classes=int(n_classes),
    )
    return params, crs, notes, px
