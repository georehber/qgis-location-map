from dataclasses import dataclass

from qgis.core import (
    QgsColorRampShader,
    QgsFillSymbol,
    QgsProject,
    QgsRasterLayer,
    QgsRasterShader,
    QgsSingleBandPseudoColorRenderer,
    QgsSingleSymbolRenderer,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor, QPainter

from .core import carto


@dataclass
class MapLayers:
    group: object
    boundary: QgsVectorLayer
    dem: QgsRasterLayer
    hillshade: QgsRasterLayer
    inset_context: QgsVectorLayer
    inset_highlight: QgsVectorLayer


def _vector(path, name):
    lyr = QgsVectorLayer(f"{path}|layername=alan", name, "ogr")
    if not lyr.isValid():
        raise RuntimeError(f"Katman açılamadı: {path}")
    return lyr


def _raster(path, name):
    lyr = QgsRasterLayer(path, name, "gdal")
    if not lyr.isValid():
        raise RuntimeError(f"Raster açılamadı: {path}")
    return lyr


def style_dem(layer, bounds):
    colors = carto.ramp_colors(len(bounds) - 1)
    labels = carto.class_labels(bounds)
    items = [QgsColorRampShader.ColorRampItem(float(b), QColor(*c), lab)
             for b, c, lab in zip(bounds[1:], colors, labels)]
    ramp = QgsColorRampShader(float(bounds[0]), float(bounds[-1]))
    ramp.setColorRampType(QgsColorRampShader.Type.Discrete)
    ramp.setColorRampItemList(items)
    shader = QgsRasterShader(float(bounds[0]), float(bounds[-1]))
    shader.setRasterShaderFunction(ramp)
    r = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    r.setClassificationMin(float(bounds[0]))
    r.setClassificationMax(float(bounds[-1]))
    layer.setRenderer(r)


def style_hillshade(layer):
    layer.setBlendMode(QPainter.CompositionMode.CompositionMode_Multiply)
    layer.renderer().setOpacity(0.55)


def style_boundary(layer):
    sym = QgsFillSymbol.createSimple({
        "color": "0,0,0,0", "style": "no",
        "outline_color": carto.NAVY, "outline_width": "0.7", "outline_width_unit": "MM",
        "joinstyle": "round",
    })
    layer.setRenderer(QgsSingleSymbolRenderer(sym))


def style_inset_context(layer):
    sym = QgsFillSymbol.createSimple({
        "color": "#D9D9D9", "outline_color": "#FFFFFF",
        "outline_width": "0.1", "outline_width_unit": "MM",
    })
    layer.setRenderer(QgsSingleSymbolRenderer(sym))


def style_inset_highlight(layer):
    sym = QgsFillSymbol.createSimple({
        "color": carto.NAVY, "outline_color": carto.NAVY,
        "outline_width": "0.2", "outline_width_unit": "MM",
    })
    layer.setRenderer(QgsSingleSymbolRenderer(sym))


def add_layers(task, area_name, source_layer):
    p = task.p
    project = QgsProject.instance()

    boundary = _vector(p.gpkg_path, f"{area_name} sınırı")
    style_boundary(boundary)
    dem = _raster(p.dem_out, "Yükseklik (m)")
    style_dem(dem, task.out.bounds)
    hill = _raster(p.hill_out, "Gölgelendirme")
    style_hillshade(hill)

    highlight = _vector(p.gpkg_path, f"{area_name} (konum)")
    style_inset_highlight(highlight)
    context = source_layer.clone()
    context.setName(f"{source_layer.name()} (konum haritası)")
    style_inset_context(context)

    root = project.layerTreeRoot()
    group_name = unique_group_name(root, f"GeoRehber – {area_name}")
    group = root.insertGroup(0, group_name)
    for lyr in (boundary, hill, dem):
        project.addMapLayer(lyr, False)
        group.addLayer(lyr)
    inset_group = group.addGroup("Konum haritası")
    for lyr in (highlight, context):
        project.addMapLayer(lyr, False)
        inset_group.addLayer(lyr)
    inset_group.setItemVisibilityChecked(False)
    inset_group.setExpanded(False)
    return MapLayers(group, boundary, dem, hill, context, highlight)


def unique_group_name(root, base):
    names = {g.name() for g in root.findGroups(True)}
    if base not in names:
        return base
    i = 2
    while f"{base} ({i})" in names:
        i += 1
    return f"{base} ({i})"
