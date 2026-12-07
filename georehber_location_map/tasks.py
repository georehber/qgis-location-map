import os
import traceback
from dataclasses import dataclass, field

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import Qgis, QgsClassificationJenks, QgsTask

from . import common
from .core import carto

NODATA = -32768.0
SAMPLE_SIZE = 3000
STATS_MAX_SIDE = 1500


@dataclass
class TaskInput:
    dem_path: str
    dem_band: int
    aoi_wkt: str
    target_wkt: str
    area_name: str
    gpkg_path: str
    dem_out: str
    hill_out: str
    n_classes: int


@dataclass
class TaskOutput:
    bounds: list = field(default_factory=list)
    vmin: float = 0.0
    vmax: float = 0.0
    width: int = 0
    height: int = 0


class _Cancelled(Exception):
    pass


class LocationMapTask(QgsTask):
    STEPS = [
        (0, 5, "Alan sınırı yazılıyor"),
        (5, 60, "DEM kesiliyor ve dönüştürülüyor"),
        (60, 85, "Gölgelendirme (hillshade) hesaplanıyor"),
        (85, 100, "Yükseklik sınıflandırılıyor"),
    ]

    def __init__(self, params, on_done):
        super().__init__(f"GeoRehber Lokasyon Haritası: {params.area_name}", QgsTask.Flag.CanCancel)
        self.p = params
        self.on_done = on_done
        self.out = TaskOutput()
        self.error = None
        self.step_text = ""


    def _step(self, i):
        lo, _, text = self.STEPS[i]
        self.step_text = text
        self.setProgress(lo)
        if self.isCanceled():
            raise _Cancelled()

    def _gdal_cb(self, i):
        lo, hi, _ = self.STEPS[i]

        def cb(complete, _msg, _data):
            self.setProgress(lo + (hi - lo) * complete)
            return 0 if self.isCanceled() else 1
        return cb


    def run(self):
        try:
            with gdal.ExceptionMgr(useExceptions=True), ogr.ExceptionMgr(useExceptions=True), \
                    osr.ExceptionMgr(useExceptions=True):
                self._step(0)
                self._write_area()
                self._step(1)
                self._clip()
                self._step(2)
                self._hillshade()
                self._step(3)
                self._classify()
            self.setProgress(100)
            return True
        except _Cancelled:
            return False
        except Exception as e:
            if self.isCanceled():
                return False
            self.error = str(e)
            self.trace = traceback.format_exc()
            return False

    def _write_area(self):
        for path in (self.p.gpkg_path, self.p.dem_out, self.p.hill_out):
            _remove(path)
        srs = osr.SpatialReference()
        srs.ImportFromWkt(self.p.target_wkt)
        srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        ds = ogr.GetDriverByName("GPKG").CreateDataSource(self.p.gpkg_path)
        lyr = ds.CreateLayer("alan", srs, ogr.wkbMultiPolygon)
        lyr.CreateField(ogr.FieldDefn("ad", ogr.OFTString))
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("ad", self.p.area_name)
        geom = ogr.CreateGeometryFromWkt(self.p.aoi_wkt)
        f.SetGeometry(ogr.ForceToMultiPolygon(geom))
        lyr.CreateFeature(f)
        f = None
        ds = None

    def _clip(self):
        src = gdal.Open(self.p.dem_path)
        opts = gdal.WarpOptions(
            format="GTiff",
            dstSRS=self.p.target_wkt,
            cutlineDSName=self.p.gpkg_path,
            cutlineLayer="alan",
            cropToCutline=True,
            srcBands=[self.p.dem_band],
            dstNodata=NODATA,
            outputType=gdal.GDT_Float32,
            resampleAlg="bilinear",
            multithread=True,
            creationOptions=["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"],
            callback=self._gdal_cb(1),
        )
        out = gdal.Warp(self.p.dem_out, src, options=opts)
        if self.isCanceled():
            out = None
            raise _Cancelled()
        if out is None:
            raise RuntimeError("DEM kesilemedi.")
        self.out.width, self.out.height = out.RasterXSize, out.RasterYSize
        out = None
        src = None

    def _hillshade(self):
        opts = gdal.DEMProcessingOptions(
            computeEdges=True, azimuth=315, altitude=45, zFactor=1, scale=1,
            creationOptions=["COMPRESS=DEFLATE", "TILED=YES"],
            callback=self._gdal_cb(2),
        )
        out = gdal.DEMProcessing(self.p.hill_out, self.p.dem_out, "hillshade", options=opts)
        if self.isCanceled():
            out = None
            raise _Cancelled()
        if out is None:
            raise RuntimeError("Gölgelendirme hesaplanamadı.")
        out = None

    def _classify(self):
        ds = gdal.Open(self.p.dem_out)
        band = ds.GetRasterBand(1)
        try:
            vmin, vmax = band.ComputeRasterMinMax(False)
        except RuntimeError:
            raise RuntimeError("Seçilen alanda DEM verisi yok (tüm pikseller NoData). "
                               "DEM'in alanı kapsadığından emin olun.")
        values = sample_values(band, NODATA, STATS_MAX_SIDE, SAMPLE_SIZE)
        ds = None
        if values.size == 0:
            raise RuntimeError("Seçilen alanda DEM verisi yok.")
        self.out.vmin, self.out.vmax = float(vmin), float(vmax)
        k = self.p.n_classes
        if vmax - vmin <= 0:
            self.out.bounds = [vmin, vmax + 1]
            return
        uppers = natural_breaks(values, k, vmax)
        self.out.bounds = carto.round_breaks(uppers, vmin, vmax, k)


    def finished(self, ok):
        if not ok:
            for path in (self.p.gpkg_path, self.p.dem_out, self.p.hill_out):
                _remove(path)
            if self.error:
                common.log(getattr(self, "trace", self.error), Qgis.MessageLevel.Critical)
        try:
            self.on_done(self, ok)
        except Exception:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)


def sample_values(band, nodata, max_side, size, seed=42):
    w, h = band.XSize, band.YSize
    f = max(w, h) / max_side
    bw, bh = (w, h) if f <= 1 else (max(1, int(w / f)), max(1, int(h / f)))
    arr = band.ReadAsArray(0, 0, w, h, buf_xsize=bw, buf_ysize=bh).astype(np.float64)
    valid = arr[np.isfinite(arr) & (arr != nodata)]
    if valid.size > size:
        valid = np.random.default_rng(seed).choice(valid, size, replace=False)
    return valid


def natural_breaks(values, k, vmax):
    k = max(1, min(k, int(np.unique(values).size)))
    classes = QgsClassificationJenks().classes([float(v) for v in values], k)
    uppers = [c.upperBound() for c in classes]
    if not uppers:
        return [vmax]
    uppers[-1] = max(uppers[-1], vmax)
    return uppers


def _remove(path):
    for p in (path, path + ".aux.xml"):
        if p and os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass
