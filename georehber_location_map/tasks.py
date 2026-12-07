import os
import traceback
from dataclasses import dataclass, field

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import Qgis, QgsClassificationJenks, QgsTask

from . import common
from .common import tr
from .core import carto

NODATA = -32768.0
SAMPLE_SIZE = 3000
STATS_MAX_SIDE = 1500


@dataclass
class AreaInput:
    area_name: str
    dem_path: str
    dem_band: int
    aoi_wkt: str
    planar_area: float
    area_m2: float
    crs: object
    target_wkt: str
    base: str
    gpkg_path: str
    dem_out: str
    hill_out: str

    def paths(self):
        return self.gpkg_path, self.dem_out, self.hill_out


@dataclass
class AreaOutput:
    bounds: list = field(default_factory=list)
    vmin: float = 0.0
    vmax: float = 0.0
    mean: float = 0.0
    valid: int = 0
    coverage: float = 1.0
    width: int = 0
    height: int = 0
    error: str = ""


class _Cancelled(Exception):
    pass


class LocationMapTask(QgsTask):
    STEPS = [
        (0, 5, "Alan sınırı yazılıyor"),
        (5, 60, "DEM kesiliyor ve dönüştürülüyor"),
        (60, 85, "Gölgelendirme (hillshade) hesaplanıyor"),
        (85, 100, "Yükseklik okunuyor"),
    ]

    def __init__(self, areas, n_classes, shared_classes, on_done):
        title = areas[0].area_name if len(areas) == 1 else str(len(areas))
        super().__init__(f"GeoRehber: {title}", QgsTask.Flag.CanCancel)
        self.areas = areas
        self.n_classes = int(n_classes)
        self.shared_classes = bool(shared_classes)
        self.on_done = on_done
        self.outputs = [AreaOutput() for _ in areas]
        self.error = None
        self.trace = ""
        self.step_text = ""
        self._i = 0

    def results(self):
        return [(a, o) for a, o in zip(self.areas, self.outputs) if not o.error]

    def failed(self):
        return [(a, o) for a, o in zip(self.areas, self.outputs) if o.error]

    def _overall(self, percent):
        return 98.0 * (self._i + percent / 100.0) / len(self.areas)

    def _step(self, i):
        text = tr(self.STEPS[i][2])
        if len(self.areas) > 1:
            text = f"{self._i + 1}/{len(self.areas)} {self.areas[self._i].area_name}: {text}"
        self.step_text = text
        self.setProgress(self._overall(self.STEPS[i][0]))
        if self.isCanceled():
            raise _Cancelled()

    def _gdal_cb(self, i):
        lo, hi, _ = self.STEPS[i]

        def cb(complete, _msg, _data):
            self.setProgress(self._overall(lo + (hi - lo) * complete))
            return 0 if self.isCanceled() else 1
        return cb

    def run(self):
        samples = []
        try:
            with gdal.ExceptionMgr(useExceptions=True), ogr.ExceptionMgr(useExceptions=True), \
                    osr.ExceptionMgr(useExceptions=True):
                for i, (area, out) in enumerate(zip(self.areas, self.outputs)):
                    self._i = i
                    try:
                        samples.append(self._process(area, out))
                    except _Cancelled:
                        raise
                    except Exception as e:
                        if self.isCanceled():
                            raise _Cancelled()
                        out.error = str(e)
                        self.trace += traceback.format_exc()
                        samples.append(None)
                        _remove_all(area)
                self._classify(samples)
            if not self.results():
                self.error = "\n".join(f"{a.area_name}: {o.error}" for a, o in self.failed())
                return False
            self.setProgress(100)
            return True
        except _Cancelled:
            return False
        except Exception as e:
            self.error = str(e)
            self.trace += traceback.format_exc()
            return False

    def _process(self, area, out):
        self._step(0)
        write_area(area)
        self._step(1)
        self._clip(area, out)
        self._step(2)
        self._hillshade(area)
        self._step(3)
        return self._read(area, out)

    def _clip(self, area, result):
        src = gdal.Open(area.dem_path)
        opts = gdal.WarpOptions(
            format="GTiff",
            dstSRS=area.target_wkt,
            cutlineDSName=area.gpkg_path,
            cutlineLayer="alan",
            cropToCutline=True,
            srcBands=[area.dem_band],
            dstNodata=NODATA,
            outputType=gdal.GDT_Float32,
            resampleAlg="bilinear",
            multithread=True,
            creationOptions=["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"],
            callback=self._gdal_cb(1),
        )
        out = gdal.Warp(area.dem_out, src, options=opts)
        if self.isCanceled():
            out = None
            raise _Cancelled()
        if out is None:
            raise RuntimeError(tr("DEM kesilemedi."))
        result.width, result.height = out.RasterXSize, out.RasterYSize
        out = None
        src = None

    def _hillshade(self, area):
        opts = gdal.DEMProcessingOptions(
            computeEdges=True, azimuth=315, altitude=45, zFactor=1, scale=1,
            creationOptions=["COMPRESS=DEFLATE", "TILED=YES"],
            callback=self._gdal_cb(2),
        )
        out = gdal.DEMProcessing(area.hill_out, area.dem_out, "hillshade", options=opts)
        if self.isCanceled():
            out = None
            raise _Cancelled()
        if out is None:
            raise RuntimeError(tr("Gölgelendirme hesaplanamadı."))
        out = None

    def _read(self, area, out):
        ds = gdal.Open(area.dem_out)
        band = ds.GetRasterBand(1)
        gt = ds.GetGeoTransform()
        out.vmin, out.vmax, out.mean, out.valid = exact_stats(band, NODATA, self.isCanceled)
        if self.isCanceled():
            raise _Cancelled()
        if not out.valid:
            raise RuntimeError(tr("Seçilen alanda DEM verisi yok."))
        if area.planar_area > 0:
            out.coverage = min(1.0, out.valid * abs(gt[1] * gt[5]) / area.planar_area)
        values = sample_values(band, NODATA, STATS_MAX_SIDE, SAMPLE_SIZE)
        ds = None
        return values

    def _classify(self, samples):
        good = [(o, s) for o, s in zip(self.outputs, samples) if not o.error]
        if not good:
            return
        if self.isCanceled():
            raise _Cancelled()
        if self.shared_classes and len(good) > 1:
            sizes = carto.pool_sizes([a.planar_area for a, o in self.results()], SAMPLE_SIZE)
            rng = np.random.default_rng(42)
            pooled = np.concatenate([s if s.size <= n else rng.choice(s, n, replace=False)
                                     for (_, s), n in zip(good, sizes)])
            bounds = class_bounds(pooled, min(o.vmin for o, _ in good), max(o.vmax for o, _ in good),
                                  self.n_classes)
            for o, _ in good:
                o.bounds = list(bounds)
            return
        for o, s in good:
            o.bounds = class_bounds(s, o.vmin, o.vmax, self.n_classes)

    def finished(self, ok):
        if not ok:
            for area in self.areas:
                _remove_all(area)
        if self.trace:
            common.log(self.trace, Qgis.MessageLevel.Critical)
        try:
            self.on_done(self, ok)
        except Exception:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)


def write_area(area):
    _remove_all(area)
    srs = osr.SpatialReference()
    srs.ImportFromWkt(area.target_wkt)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(area.gpkg_path)
    lyr = ds.CreateLayer("alan", srs, ogr.wkbMultiPolygon)
    lyr.CreateField(ogr.FieldDefn("ad", ogr.OFTString))
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetField("ad", area.area_name)
    f.SetGeometry(ogr.ForceToMultiPolygon(ogr.CreateGeometryFromWkt(area.aoi_wkt)))
    lyr.CreateFeature(f)
    f = None
    ds = None


def exact_stats(band, nodata, cancelled=lambda: False):
    w, h = band.XSize, band.YSize
    rows = max(1, min(h, 4_000_000 // max(w, 1)))
    vmin, vmax, total, count = np.inf, -np.inf, 0.0, 0
    for y in range(0, h, rows):
        if cancelled():
            break
        arr = band.ReadAsArray(0, y, w, min(rows, h - y))
        valid = arr[np.isfinite(arr) & (arr != nodata)]
        if valid.size:
            vmin = min(vmin, float(valid.min()))
            vmax = max(vmax, float(valid.max()))
            total += float(valid.sum(dtype=np.float64))
            count += int(valid.size)
    if not count:
        return 0.0, 0.0, 0.0, 0
    return vmin, vmax, total / count, count


def sample_values(band, nodata, max_side, size, seed=42):
    w, h = band.XSize, band.YSize
    f = max(w, h) / max_side
    bw, bh = (w, h) if f <= 1 else (max(1, int(w / f)), max(1, int(h / f)))
    arr = band.ReadAsArray(0, 0, w, h, buf_xsize=bw, buf_ysize=bh).astype(np.float64)
    valid = arr[np.isfinite(arr) & (arr != nodata)]
    if valid.size > size:
        valid = np.random.default_rng(seed).choice(valid, size, replace=False)
    return valid


def class_bounds(values, vmin, vmax, k):
    if vmax - vmin <= 0 or values.size == 0:
        return [vmin, vmax + 1]
    return carto.round_breaks(natural_breaks(values, k, vmax), vmin, vmax, k)


def natural_breaks(values, k, vmax):
    k = max(1, min(k, int(np.unique(values).size)))
    classes = QgsClassificationJenks().classes([float(v) for v in values], k)
    uppers = [c.upperBound() for c in classes]
    if not uppers:
        return [vmax]
    uppers[-1] = max(uppers[-1], vmax)
    return uppers


def _remove_all(area):
    for path in area.paths():
        for p in (path, path + ".aux.xml"):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
