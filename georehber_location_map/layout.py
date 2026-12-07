import os
from dataclasses import dataclass

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFillSymbol,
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

from .common import ICON_DIR, log
from .core import carto

MM = Qgis.LayoutUnit.Millimeters
PAGE_W, PAGE_H, MARGIN = 297.0, 210.0, 10.0
GAP = 6.0
SIDE_W = 66.0
TITLE_H = 12.0
FOOTER_H = 7.0
GRID_PAD = 5.0
FONT = "Segoe UI"

NORTH_SVG = os.path.join(ICON_DIR, "north_arrow.svg")
LOGO_SVG = os.path.join(ICON_DIR, "logo.svg")


@dataclass
class LayoutOptions:
    title: str
    area_name: str
    dem_name: str
    author: str = ""
    grid: bool = True
    signature: bool = False


def _fmt(size, bold=False, color="#202020"):
    f = QgsTextFormat()
    font = QFont(FONT)
    font.setBold(bold)
    f.setFont(font)
    f.setSize(size)
    f.setSizeUnit(Qgis.RenderUnit.Points)
    f.setColor(QColor(color))
    return f


def _place(item, x, y, w, h):
    item.attemptMove(QgsLayoutPoint(x, y, MM))
    item.attemptResize(QgsLayoutSize(w, h, MM))


def _label(layout, text, x, y, w, h, fmt, halign=Qt.AlignmentFlag.AlignLeft,
           valign=Qt.AlignmentFlag.AlignVCenter):
    lab = QgsLayoutItemLabel(layout)
    lab.setText(text)
    lab.setTextFormat(fmt)
    lab.setHAlign(halign)
    lab.setVAlign(valign)
    lab.setMarginX(0)
    lab.setMarginY(0)
    layout.addLayoutItem(lab)
    _place(lab, x, y, w, h)
    return lab


def _fit(rect, aspect, pad):
    x0, y0, x1, y1 = carto.fit_extent(rect.xMinimum(), rect.yMinimum(),
                                      rect.xMaximum(), rect.yMaximum(), aspect, pad)
    return QgsRectangle(x0, y0, x1, y1)


def build_layout(layers, crs, opts):
    project = QgsProject.instance()
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    manager = project.layoutManager()
    name = opts.title
    existing = {lay.name() for lay in manager.printLayouts()}
    i = 2
    while name in existing:
        name = f"{opts.title} ({i})"
        i += 1
    layout.setName(name)
    layout.pageCollection().page(0).setPageSize("A4", QgsLayoutItemPage.Orientation.Landscape)

    top = MARGIN + TITLE_H + 2
    bottom = PAGE_H - MARGIN - FOOTER_H - 2
    side_x = PAGE_W - MARGIN - SIDE_W
    pad = GRID_PAD if opts.grid else 0
    map_x = MARGIN + pad
    map_w = side_x - GAP - map_x
    map_h = bottom - top - pad

    _label(layout, opts.title, MARGIN, MARGIN, PAGE_W - 2 * MARGIN, TITLE_H,
           _fmt(carto.title_font_size(opts.title), True, carto.NAVY))

    main = QgsLayoutItemMap(layout)
    main.setId("Ana harita")
    layout.addLayoutItem(main)
    _place(main, map_x, top, map_w, map_h)
    main.setCrs(crs)
    main.setLayers([layers.boundary, layers.hillshade, layers.dem])
    main.setKeepLayerSet(True)
    main.setFrameEnabled(True)
    main.setFrameStrokeColor(QColor("#404040"))
    main.setFrameStrokeWidth(QgsLayoutMeasurement(0.3, MM))
    main.setBackgroundColor(QColor("#FFFFFF"))
    extent = _fit(layers.boundary.extent(), map_w / map_h, 0.05)
    main.setExtent(extent)
    if opts.grid:
        _add_grid(main, crs, extent)

    legend = QgsLayoutItemLegend(layout)
    legend.setId("Lejant")
    legend.setTitle("Lejant")
    layout.addLayoutItem(legend)
    legend.setLinkedMap(main)
    legend.setAutoUpdateModel(False)
    root = legend.model().rootGroup()
    root.removeAllChildren()
    dem_node = root.addLayer(layers.dem)
    root.addLayer(layers.boundary)
    _only_class_items(legend, dem_node, layers.dem)
    legend.setResizeToContents(True)
    for kind, fmt in ((QgsLegendStyle.Style.Title, _fmt(11, True)),
                      (QgsLegendStyle.Style.Subgroup, _fmt(9, True)),
                      (QgsLegendStyle.Style.SymbolLabel, _fmt(8.5))):
        st = legend.style(kind)
        st.setTextFormat(fmt)
        legend.setStyle(kind, st)
    legend.setSymbolWidth(6)
    legend.setSymbolHeight(4)
    legend.setWrapString("")
    legend.updateLegend()
    legend.attemptMove(QgsLayoutPoint(side_x, top, MM))

    inset_h = 58.0
    inset_y = bottom - inset_h
    tools_h = 18.0
    tools_y = inset_y - tools_h - 9

    north = QgsLayoutItemPicture(layout)
    north.setId("Yön oku")
    north.setPicturePath(NORTH_SVG, Qgis.PictureFormat.SVG)
    north.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    north.setLinkedMap(main)
    layout.addLayoutItem(north)
    _place(north, side_x, tools_y, 10, tools_h)

    sb = QgsLayoutItemScaleBar(layout)
    sb.setId("Ölçek")
    layout.addLayoutItem(sb)
    sb.setLinkedMap(main)
    sb.setStyle("Single Box")
    map_width_m = extent.width()
    unit, per_unit, seg = carto.scale_bar(map_width_m, map_w, target_mm=36, segments=2)
    sb.setUnits(Qgis.DistanceUnit.Kilometers if unit == "km" else Qgis.DistanceUnit.Meters)
    sb.setUnitLabel(f" {unit}")
    sb.setSegmentSizeMode(Qgis.ScaleBarSegmentSizeMode.Fixed)
    sb.setUnitsPerSegment(seg)
    sb.setNumberOfSegments(2)
    sb.setNumberOfSegmentsLeft(0)
    sb.setHeight(2.0)
    sb.setTextFormat(_fmt(8))
    sb.update()
    sb.attemptMove(QgsLayoutPoint(side_x + 14, tools_y + tools_h - 9, MM))

    inset = QgsLayoutItemMap(layout)
    inset.setId("Konum haritası")
    layout.addLayoutItem(inset)
    _place(inset, side_x, inset_y, SIDE_W, inset_h)
    inset.setCrs(crs)
    inset.setLayers([layers.inset_highlight, layers.inset_context])
    inset.setKeepLayerSet(True)
    inset.setFrameEnabled(True)
    inset.setFrameStrokeColor(QColor("#404040"))
    inset.setFrameStrokeWidth(QgsLayoutMeasurement(0.3, MM))
    ctx = layers.inset_context
    tr = QgsCoordinateTransform(ctx.crs(), crs, project)
    try:
        ctx_extent = tr.transformBoundingBox(ctx.extent())
    except Exception:
        ctx_extent = layers.boundary.extent()
    inset.setExtent(_fit(ctx_extent, SIDE_W / inset_h, 0.04))
    ov = inset.overview()
    ov.setLinkedMap(main)
    ov.setFrameSymbol(QgsFillSymbol.createSimple({
        "color": "0,0,0,0", "style": "no", "outline_color": "#E4572E",
        "outline_width": "0.5", "outline_width_unit": "MM"}))

    _label(layout, "Konum", side_x, inset_y - 4.5, SIDE_W, 4, _fmt(8, True, "#404040"))

    fy = PAGE_H - MARGIN - FOOTER_H
    line = QgsLayoutItemShape(layout)
    line.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
    line.setSymbol(QgsFillSymbol.createSimple({"color": carto.NAVY, "outline_style": "no"}))
    layout.addLayoutItem(line)
    _place(line, MARGIN, fy, PAGE_W - 2 * MARGIN, 0.4)
    parts = [f"Veri: {opts.dem_name}",
             f"Koordinat sistemi: {crs.authid()} {crs.description()}".strip()]
    if opts.author:
        parts.append(f"Hazırlayan: {opts.author}")
    sig_w = 44 if opts.signature else 0
    _label(layout, "  ·  ".join(parts), MARGIN, fy + 1.5, PAGE_W - 2 * MARGIN - sig_w, FOOTER_H - 1.5,
           _fmt(7.5, False, "#404040"))
    if opts.signature:
        logo = QgsLayoutItemPicture(layout)
        logo.setPicturePath(LOGO_SVG, Qgis.PictureFormat.SVG)
        logo.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
        layout.addLayoutItem(logo)
        _place(logo, PAGE_W - MARGIN - sig_w, fy + 1.2, 5.5, 5.5)
        _label(layout, "GeoRehber · georehber.com", PAGE_W - MARGIN - sig_w + 6.5, fy + 1.5,
               sig_w - 6.5, FOOTER_H - 1.5, _fmt(7.5, True, carto.NAVY))

    manager.addLayout(layout)
    return layout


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
        log(f"Lejant sırası ayarlanamadı: {e}", Qgis.MessageLevel.Warning)


def _add_grid(main, crs, extent):
    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    tr = QgsCoordinateTransform(crs, wgs, QgsProject.instance())
    geo = tr.transformBoundingBox(extent)
    step = carto.grid_interval(min(geo.width(), geo.height()), lines=3)
    g = QgsLayoutItemMapGrid("Koordinat ızgarası", main)
    main.grids().addGrid(g)
    g.setCrs(wgs)
    g.setIntervalX(step)
    g.setIntervalY(step)
    g.setStyle(QgsLayoutItemMapGrid.GridStyle.Solid)
    g.setGridLineColor(QColor(80, 80, 80, 110))
    g.setGridLineWidth(0.1)
    g.setFrameStyle(QgsLayoutItemMapGrid.FrameStyle.ExteriorTicks)
    g.setFrameWidth(1.2)
    g.setFramePenSize(0.2)
    g.setAnnotationEnabled(True)
    g.setAnnotationFormat(QgsLayoutItemMapGrid.AnnotationFormat.DegreeMinute)
    g.setAnnotationPrecision(0)
    g.setAnnotationTextFormat(_fmt(6.5, False, "#404040"))
    g.setAnnotationFrameDistance(0.8)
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


def _frame_flag(side):
    S = QgsLayoutItemMapGrid.BorderSide
    F = QgsLayoutItemMapGrid.FrameSideFlag
    return {S.Left: F.FrameLeft, S.Right: F.FrameRight, S.Top: F.FrameTop, S.Bottom: F.FrameBottom}[side]


def export(layout, path, kind):
    exporter = QgsLayoutExporter(layout)
    if kind == "png":
        s = QgsLayoutExporter.ImageExportSettings()
        s.dpi = 300
        res = exporter.exportToImage(path, s)
    else:
        s = QgsLayoutExporter.PdfExportSettings()
        s.dpi = 300
        res = exporter.exportToPdf(path, s)
    if res != QgsLayoutExporter.ExportResult.Success:
        return exporter.errorMessage() or f"Dışa aktarma başarısız ({res})"
    return None
