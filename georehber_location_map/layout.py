import os
from dataclasses import dataclass

from qgis.core import (
    Qgis,
    QgsAbstractLayoutIterator,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsExpressionContextUtils,
    QgsFillSymbol,
    QgsFontUtils,
    QgsLayoutExporter,
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemMapGrid,
    QgsLayoutItemPage,
    QgsLayoutItemPicture,
    QgsLayoutItemScaleBar,
    QgsLayoutItemShape,
    QgsLayoutMeasurement,
    QgsLayoutPoint,
    QgsLayoutSize,
    QgsLegendStyle,
    QgsMapLayerLegendUtils,
    QgsPrintLayout,
    QgsProject,
    QgsRectangle,
    QgsTextFormat,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFont

from .common import ICON_DIR, log, tr
from .core import carto

MM = Qgis.LayoutUnit.Millimeters
FONTS = ("Segoe UI", "Open Sans", "Noto Sans", "DejaVu Sans", "Arial", "Helvetica")
LOGO_SVG = os.path.join(ICON_DIR, "logo.svg")
NORTH_SVG = {"tr": "north_arrow_tr.svg", "en": "north_arrow.svg"}

PAGES = {
    "a4l": ("A4", True, 297.0, 210.0, 1.0),
    "a4p": ("A4", False, 210.0, 297.0, 1.0),
    "a3l": ("A3", True, 420.0, 297.0, 1.25),
    "a3p": ("A3", False, 297.0, 420.0, 1.25),
}

WORDS = {
    "tr": {"legend": "Lejant", "location": "Konum", "info": "Alan bilgisi", "area": "Yüzölçümü",
           "min": "En düşük", "mean": "Ortalama", "max": "En yüksek", "scale": "Ölçek", "data": "Veri",
           "crs": "Koordinat sistemi", "author": "Hazırlayan", "map": "Ana harita", "inset": "Konum haritası",
           "north": "Yön oku", "bar": "Ölçek çubuğu", "grid": "Koordinat ızgarası", "frame": "Dış çerçeve"},
    "en": {"legend": "Legend", "location": "Location", "info": "Area facts", "area": "Area",
           "min": "Lowest", "mean": "Mean", "max": "Highest", "scale": "Scale", "data": "Data",
           "crs": "Coordinate system", "author": "Prepared by", "map": "Main map", "inset": "Location map",
           "north": "North arrow", "bar": "Scale bar", "grid": "Coordinate grid", "frame": "Outer frame"},
}


@dataclass
class LayoutOptions:
    title: str
    area_name: str
    dem_name: str
    author: str = ""
    grid: bool = True
    signature: bool = False
    info: bool = True
    frame: bool = True
    page: str = "a4l"
    lang: str = "tr"
    area_m2: float = 0.0
    vmin: float = 0.0
    mean: float = 0.0
    vmax: float = 0.0


def font_family():
    for name in FONTS:
        if QgsFontUtils.fontFamilyOnSystem(name):
            return name
    return QFont().family()


class _Builder:
    def __init__(self, opts):
        self.o = opts
        self.w = WORDS[opts.lang]
        size, landscape, self.pw, self.ph, self.k = PAGES[opts.page]
        self.landscape = landscape
        self.font = font_family()
        self.project = QgsProject.instance()
        self.layout = QgsPrintLayout(self.project)
        self.layout.initializeDefaults()
        self.layout.setName(self._free_name(opts.title))
        orientation = QgsLayoutItemPage.Orientation
        self.layout.pageCollection().page(0).setPageSize(
            size, orientation.Landscape if landscape else orientation.Portrait)

    def _free_name(self, title):
        existing = {lay.name() for lay in self.project.layoutManager().printLayouts()}
        name, i = title, 2
        while name in existing:
            name = f"{title} ({i})"
            i += 1
        return name

    def fmt(self, size, bold=False, color="#202020"):
        f = QgsTextFormat()
        font = QFont(self.font)
        font.setBold(bold)
        f.setFont(font)
        f.setSize(size * self.k)
        f.setSizeUnit(Qgis.RenderUnit.Points)
        f.setColor(QColor(color))
        return f

    @staticmethod
    def place(item, x, y, w, h):
        item.attemptMove(QgsLayoutPoint(x, y, MM))
        item.attemptResize(QgsLayoutSize(w, h, MM))

    def label(self, text, x, y, w, h, fmt, halign=Qt.AlignmentFlag.AlignLeft,
              valign=Qt.AlignmentFlag.AlignVCenter):
        lab = QgsLayoutItemLabel(self.layout)
        lab.setText(text)
        lab.setTextFormat(fmt)
        lab.setHAlign(halign)
        lab.setVAlign(valign)
        lab.setMarginX(0)
        lab.setMarginY(0)
        self.layout.addLayoutItem(lab)
        self.place(lab, x, y, w, h)
        return lab

    def map_item(self, name, layers, crs, x, y, w, h):
        item = QgsLayoutItemMap(self.layout)
        item.setId(name)
        self.layout.addLayoutItem(item)
        self.place(item, x, y, w, h)
        item.setCrs(crs)
        item.setLayers(layers)
        item.setKeepLayerSet(True)
        item.setFrameEnabled(True)
        item.setFrameStrokeColor(QColor("#404040"))
        item.setFrameStrokeWidth(QgsLayoutMeasurement(0.3, MM))
        item.setBackgroundColor(QColor("#FFFFFF"))
        return item

    def build(self, layers, crs):
        k, o = self.k, self.o
        margin, title_h, footer_h = 10.0 * k, 11.0 * k, 7.0 * k
        gap, pad = 6.0 * k, (5.0 * k if o.grid else 0.0)
        top = margin + title_h + 2 * k
        bottom = self.ph - margin - footer_h - 2 * k
        QgsExpressionContextUtils.setLayoutVariable(self.layout, "alan_adi", o.area_name)

        if o.frame:
            self.frame(5.0 * k)
        self.label(o.title, margin, margin, self.pw - 2 * margin, title_h,
                   self.fmt(carto.title_font_size(o.title, (self.pw - 2 * margin) / k), True, carto.NAVY))

        if self.landscape:
            side_w = 66.0 * k
            side_x = self.pw - margin - side_w
            map_w, map_h = side_x - gap - margin - pad, bottom - top - pad
        else:
            band_h = 62.0 * k
            map_w, map_h = self.pw - 2 * margin - pad, bottom - top - pad - band_h - gap
        shown = [layers.boundary, layers.hillshade, layers.dem]
        if layers.neighbors is not None:
            shown.append(layers.neighbors)
        main = self.map_item(self.w["map"], shown, crs, margin + pad, top, map_w, map_h)
        extent = fit_to_scale(layers.boundary.extent(), map_w, map_h)
        main.setExtent(extent)
        if o.grid:
            self.grid(main, crs, extent)

        inset_label_h = 4.5 * k
        info_h = 24.0 * k if o.info else 0.0
        if self.landscape:
            inset_h = 48.0 * k
            inset_y = bottom - inset_h
            tools_y = inset_y - inset_label_h - 22.0 * k
            self.legend(layers, main, side_x, top)
            if o.info:
                self.info(side_x, tools_y - info_h - 1.0 * k, side_w)
            self.tools(main, extent, map_w, side_x, tools_y)
            self.inset(layers, crs, main, side_x, inset_y, side_w, inset_h)
        else:
            band_y = bottom - band_h
            total = self.pw - 2 * margin
            col = (total - 2 * gap) / 3
            self.legend(layers, main, margin, band_y)
            x2 = margin + col + gap
            if o.info:
                self.info(x2, band_y, col)
            self.tools(main, extent, map_w, x2, band_y + info_h + 8.0 * k if o.info else band_y)
            x3 = margin + 2 * (col + gap)
            self.inset(layers, crs, main, x3, band_y + inset_label_h, col, band_h - inset_label_h)

        self.footer(crs, margin, self.ph - margin - footer_h, footer_h)
        self.project.layoutManager().addLayout(self.layout)
        return self.layout

    def frame(self, inset):
        shape = QgsLayoutItemShape(self.layout)
        shape.setId(self.w["frame"])
        shape.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
        shape.setSymbol(QgsFillSymbol.createSimple({
            "color": "0,0,0,0", "style": "no", "outline_color": "#404040",
            "outline_width": "0.5", "outline_width_unit": "MM", "joinstyle": "miter"}))
        self.layout.addLayoutItem(shape)
        self.place(shape, inset, inset, self.pw - 2 * inset, self.ph - 2 * inset)
        shape.setLocked(True)

    def legend(self, layers, main, x, y):
        legend = QgsLayoutItemLegend(self.layout)
        legend.setId(self.w["legend"])
        legend.setTitle(self.w["legend"])
        self.layout.addLayoutItem(legend)
        legend.setLinkedMap(main)
        legend.setAutoUpdateModel(False)
        root = legend.model().rootGroup()
        root.removeAllChildren()
        dem_node = root.addLayer(layers.dem)
        root.addLayer(layers.boundary)
        _only_class_items(legend, dem_node, layers.dem)
        legend.setResizeToContents(True)
        for kind, fmt in ((QgsLegendStyle.Style.Title, self.fmt(11, True)),
                          (QgsLegendStyle.Style.Subgroup, self.fmt(8.5, True)),
                          (QgsLegendStyle.Style.SymbolLabel, self.fmt(8.5))):
            st = legend.style(kind)
            st.setTextFormat(fmt)
            legend.setStyle(kind, st)
        legend.setBoxSpace(0)
        legend.setSymbolWidth(6 * self.k)
        legend.setSymbolHeight(3.6 * self.k)
        legend.setStyleMargin(QgsLegendStyle.Style.Symbol, QgsLegendStyle.Side.Top, 1.5 * self.k)
        legend.setStyleMargin(QgsLegendStyle.Style.Subgroup, QgsLegendStyle.Side.Top, 2.0 * self.k)
        legend.setStyleMargin(QgsLegendStyle.Style.Title, QgsLegendStyle.Side.Bottom, 1.0 * self.k)
        legend.setWrapString("")
        legend.updateLegend()
        legend.attemptMove(QgsLayoutPoint(x, y, MM))
        return legend

    def info(self, x, y, w):
        o, k = self.o, self.k
        meters = [f"{carto.format_number(v, o.lang, 0)} m" for v in (o.vmin, o.mean, o.vmax)]
        names = [self.w[n] for n in ("area", "min", "mean", "max")]
        values = [carto.format_area(o.area_m2, o.lang)] + meters
        self.label(self.w["info"], x, y, w, 5 * k, self.fmt(8.5, True)).setId(self.w["info"])
        top = Qt.AlignmentFlag.AlignTop
        self.label("\n".join(names), x, y + 5.5 * k, w * 0.38, 18 * k, self.fmt(8.5, False, "#505050"), valign=top)
        self.label("\n".join(values), x + w * 0.38, y + 5.5 * k, w * 0.62, 18 * k, self.fmt(8.5), valign=top)

    def tools(self, main, extent, map_w, x, y):
        k, o = self.k, self.o
        north = QgsLayoutItemPicture(self.layout)
        north.setId(self.w["north"])
        north.setPicturePath(os.path.join(ICON_DIR, NORTH_SVG[o.lang]), Qgis.PictureFormat.SVG)
        north.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
        north.setLinkedMap(main)
        self.layout.addLayoutItem(north)
        self.place(north, x, y, 9 * k, 16.5 * k)

        name = self.w["map"]
        self.label(f"{self.w['scale']} 1:[% format_number(map_get(item_variables('{name}'), 'map_scale'), 0, "
                   f"'{o.lang}') %]", x + 14 * k, y, 46 * k, 5 * k, self.fmt(8.5, True)).setId(self.w["scale"])

        sb = QgsLayoutItemScaleBar(self.layout)
        sb.setId(self.w["bar"])
        self.layout.addLayoutItem(sb)
        sb.setLinkedMap(main)
        sb.setStyle("Single Box")
        unit, _, seg = carto.scale_bar(extent.width(), map_w, target_mm=34 * k, segments=2)
        sb.setUnits(Qgis.DistanceUnit.Kilometers if unit == "km" else Qgis.DistanceUnit.Meters)
        sb.setUnitLabel(f" {unit}")
        sb.setSegmentSizeMode(Qgis.ScaleBarSegmentSizeMode.Fixed)
        sb.setUnitsPerSegment(seg)
        sb.setNumberOfSegments(2)
        sb.setNumberOfSegmentsLeft(0)
        sb.setHeight(1.8 * k)
        sb.setLabelBarSpace(1.2 * k)
        sb.setBoxContentSpace(0)
        sb.setTextFormat(self.fmt(8))
        sb.update()
        sb.attemptMove(QgsLayoutPoint(x + 14 * k, y + 7.5 * k, MM))

    def inset(self, layers, crs, main, x, y, w, h):
        self.label(self.w["location"], x, y - 4.5 * self.k, w, 4 * self.k, self.fmt(8.5, True))
        inset = self.map_item(self.w["inset"], [layers.inset_highlight, layers.inset_context], crs, x, y, w, h)
        ctx = layers.inset_context
        transform = QgsCoordinateTransform(ctx.crs(), crs, self.project)
        try:
            extent = transform.transformBoundingBox(ctx.extent())
        except Exception:
            extent = layers.boundary.extent()
        inset.setExtent(_fit(extent, w / h, 0.04))
        ov = inset.overview()
        ov.setLinkedMap(main)
        ov.setFrameSymbol(QgsFillSymbol.createSimple({
            "color": "0,0,0,0", "style": "no", "outline_color": "#E4572E",
            "outline_width": "0.5", "outline_width_unit": "MM"}))

    def footer(self, crs, margin, y, h):
        k, o = self.k, self.o
        width = self.pw - 2 * margin
        line = QgsLayoutItemShape(self.layout)
        line.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
        line.setSymbol(QgsFillSymbol.createSimple({"color": carto.NAVY, "outline_style": "no"}))
        self.layout.addLayoutItem(line)
        self.place(line, margin, y, width, 0.4)
        parts = [f"{self.w['data']}: {o.dem_name}",
                 f"{self.w['crs']}: {crs.authid()} {crs.description()}".strip()]
        if o.author:
            parts.append(f"{self.w['author']}: {o.author}")
        sig_w = 44 * k if o.signature else 0
        text = "  ·  ".join(parts)
        size = max(5.0, min(7.5, (width - sig_w) / k / (len(text) * 0.185)))
        self.label(text, margin, y + 1.5 * k, width - sig_w, h - 1.5 * k, self.fmt(size, False, "#404040"))
        if o.signature:
            logo = QgsLayoutItemPicture(self.layout)
            logo.setPicturePath(LOGO_SVG, Qgis.PictureFormat.SVG)
            logo.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
            self.layout.addLayoutItem(logo)
            x = margin + width - sig_w
            self.place(logo, x, y + 1.2 * k, 5.5 * k, 5.5 * k)
            self.label("GeoRehber · georehber.com", x + 6.5 * k, y + 1.5 * k, sig_w - 6.5 * k, h - 1.5 * k,
                       self.fmt(7.5, True, carto.NAVY))

    def grid(self, main, crs, extent):
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        geo = QgsCoordinateTransform(crs, wgs, self.project).transformBoundingBox(extent)
        seconds = carto.grid_seconds(min(geo.width(), geo.height()), lines=3)
        g = QgsLayoutItemMapGrid(self.w["grid"], main)
        main.grids().addGrid(g)
        g.setCrs(wgs)
        g.setIntervalX(seconds / 3600)
        g.setIntervalY(seconds / 3600)
        g.setStyle(QgsLayoutItemMapGrid.GridStyle.Solid)
        g.setGridLineColor(QColor(80, 80, 80, 110))
        g.setGridLineWidth(0.1)
        g.setFrameStyle(QgsLayoutItemMapGrid.FrameStyle.ExteriorTicks)
        g.setFrameWidth(1.2 * self.k)
        g.setFramePenSize(0.2)
        g.setAnnotationEnabled(True)
        g.setAnnotationFormat(QgsLayoutItemMapGrid.AnnotationFormat.CustomFormat)
        g.setAnnotationExpression(carto.grid_expression(seconds, self.o.lang))
        g.setAnnotationTextFormat(self.fmt(6.5, False, "#404040"))
        g.setAnnotationFrameDistance(0.8 * self.k)
        S = QgsLayoutItemMapGrid.BorderSide
        D = QgsLayoutItemMapGrid.DisplayMode
        for side in (S.Top, S.Right):
            g.setAnnotationDisplay(D.HideAll, side)
            g.setFrameSideFlag(_frame_flag(side), False)
        g.setAnnotationDisplay(D.LatitudeOnly, S.Left)
        g.setAnnotationDisplay(D.LongitudeOnly, S.Bottom)
        for side in (S.Left, S.Bottom):
            g.setAnnotationPosition(QgsLayoutItemMapGrid.AnnotationPosition.OutsideMapFrame, side)
        g.setAnnotationDirection(QgsLayoutItemMapGrid.AnnotationDirection.Vertical, S.Left)
        g.setAnnotationDirection(QgsLayoutItemMapGrid.AnnotationDirection.Horizontal, S.Bottom)


def build_layout(layers, crs, opts):
    return _Builder(opts).build(layers, crs)


def fit_to_scale(rect, width_mm, height_mm, pad=0.04):
    needed = max(rect.width() * (1 + 2 * pad) / width_mm, rect.height() * (1 + 2 * pad) / height_mm) * 1000
    scale = carto.nice_scale(needed)
    w, h = scale * width_mm / 1000, scale * height_mm / 1000
    c = rect.center()
    return QgsRectangle(c.x() - w / 2, c.y() - h / 2, c.x() + w / 2, c.y() + h / 2)


def _fit(rect, aspect, pad):
    return QgsRectangle(*carto.fit_extent(rect.xMinimum(), rect.yMinimum(),
                                          rect.xMaximum(), rect.yMaximum(), aspect, pad))


def _only_class_items(legend, node, dem_layer):
    try:
        items = dem_layer.renderer().shader().rasterShaderFunction().colorRampItemList()
        wanted = {i.label for i in items}
        model = legend.model()
        nodes = model.layerLegendNodes(node)
        order = [i for i, n in enumerate(nodes)
                 if n.data(Qt.ItemDataRole.DisplayRole) in wanted]
        if order and len(order) < len(nodes):
            QgsMapLayerLegendUtils.setLegendNodeOrder(node, order)
            model.refreshLayerLegend(node)
    except Exception as e:
        log(f"Legend: {e}", Qgis.MessageLevel.Warning)


def _frame_flag(side):
    S = QgsLayoutItemMapGrid.BorderSide
    F = QgsLayoutItemMapGrid.FrameSideFlag
    return {S.Left: F.FrameLeft, S.Right: F.FrameRight, S.Top: F.FrameTop, S.Bottom: F.FrameBottom}[side]


def _pdf_settings():
    s = QgsLayoutExporter.PdfExportSettings()
    s.dpi = 300
    return s


def export(layout, path, kind):
    exporter = QgsLayoutExporter(layout)
    if kind == "png":
        s = QgsLayoutExporter.ImageExportSettings()
        s.dpi = 300
        res = exporter.exportToImage(path, s)
    else:
        res = exporter.exportToPdf(path, _pdf_settings())
    if res != QgsLayoutExporter.ExportResult.Success:
        return exporter.errorMessage() or tr("Dışa aktarma başarısız ({r})").format(r=res)
    return None


class _Pages(QgsAbstractLayoutIterator):
    def __init__(self, layouts, on_page):
        super().__init__()
        self.layouts = layouts
        self.on_page = on_page
        self.i = -1

    def layout(self):
        return self.layouts[self.i]

    def beginRender(self):
        return True

    def endRender(self):
        return True

    def count(self):
        return len(self.layouts)

    def next(self):
        self.i += 1
        if self.i >= len(self.layouts):
            return False
        if self.on_page is not None:
            self.on_page(self.i)
        return True

    def filePath(self, base, extension):
        return f"{base}_{self.i + 1}.{extension}"


def export_combined(layouts, path, on_page=None):
    res, error = QgsLayoutExporter.exportToPdf(_Pages(layouts, on_page), path, _pdf_settings())
    if res != QgsLayoutExporter.ExportResult.Success:
        return error or tr("Dışa aktarma başarısız ({r})").format(r=res)
    return None
