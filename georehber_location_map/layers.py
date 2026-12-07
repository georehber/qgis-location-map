from dataclasses import dataclass

from qgis.core import (
    QgsColorRampShader,
    QgsExpression,
    QgsFillSymbol,
    QgsPalLayerSettings,
    QgsProject,
    QgsRasterLayer,
    QgsRasterShader,
    QgsSingleBandPseudoColorRenderer,
    QgsSingleSymbolRenderer,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtGui import QColor, QFont, QPainter

from .common import tr
from .core import carto

WORDS = {
    "tr": {"boundary": "{n} sınırı", "dem": "Yükseklik (m)", "hillshade": "Gölgelendirme",
           "place": "{n} (konum)", "inset": "Konum haritası", "neighbors": "Komşu alanlar"},
    "en": {"boundary": "{n} boundary", "dem": "Elevation (m)", "hillshade": "Hillshade",
           "place": "{n} (location)", "inset": "Location map", "neighbors": "Neighbouring areas"},
}


@dataclass
class SharedLayers:
    parent: object
    context: QgsVectorLayer
    neighbors: QgsVectorLayer = None


@dataclass
class MapLayers:
    group: object
    boundary: QgsVectorLayer
    dem: QgsRasterLayer
    hillshade: QgsRasterLayer
    inset_context: QgsVectorLayer
    inset_highlight: QgsVectorLayer
    neighbors: QgsVectorLayer = None


def _vector(path, name):
    lyr = QgsVectorLayer(f"{path}|layername=alan", name, "ogr")
    if not lyr.isValid():
        raise RuntimeError(tr("Katman açılamadı: {p}").format(p=path))
    return lyr


def _raster(path, name):
    lyr = QgsRasterLayer(path, name, "gdal")
    if not lyr.isValid():
        raise RuntimeError(tr("Raster açılamadı: {p}").format(p=path))
    return lyr


def style_dem(layer, bounds, palette="classic", lang="tr"):
    colors = carto.ramp_colors(len(bounds) - 1, palette)
    labels = carto.class_labels(bounds, lang)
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


def style_hillshade(layer, palette="classic"):
    layer.setBlendMode(QPainter.CompositionMode.CompositionMode_Multiply)
    layer.renderer().setOpacity(carto.HILLSHADE_OPACITY[palette])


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


def style_neighbors(layer, field, font):
    layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({
        "color": "#F4F4F1", "outline_color": "#B9B9B2",
        "outline_width": "0.2", "outline_width_unit": "MM",
    })))
    column = QgsExpression.quotedColumnRef(field)
    fmt = QgsTextFormat()
    fmt.setFont(QFont(font))
    fmt.setSize(7)
    fmt.setColor(QColor("#77776F"))
    buffer = QgsTextBufferSettings()
    buffer.setEnabled(True)
    buffer.setSize(0.6)
    buffer.setColor(QColor("#F4F4F1"))
    fmt.setBuffer(buffer)
    pal = QgsPalLayerSettings()
    pal.isExpression = True
    pal.fieldName = f"if(to_string({column}) = @alan_adi, '', to_string({column}))"
    pal.fitInPolygonOnly = True
    pal.setFormat(fmt)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(pal))
    layer.setLabelsEnabled(True)


def _hidden_group(parent, name, layers):
    project = QgsProject.instance()
    group = parent.addGroup(name)
    for lyr in layers:
        project.addMapLayer(lyr, False)
        group.addLayer(lyr)
    group.setItemVisibilityChecked(False)
    group.setExpanded(False)
    return group


def add_shared(names, source_layer, field, font, neighbors=True, lang="tr"):
    words = WORDS[lang]
    root = QgsProject.instance().layerTreeRoot()
    label = names[0] if len(names) == 1 else f"{names[0]} +{len(names) - 1}"
    parent = root.insertGroup(0, unique_group_name(root, f"GeoRehber – {label}"))
    context = source_layer.clone()
    context.setSubsetString(source_layer.subsetString())
    context.setLabelsEnabled(False)
    context.setName(f"{source_layer.name()} ({words['inset'].lower()})")
    style_inset_context(context)
    extra = [context]
    near = None
    if neighbors:
        near = source_layer.clone()
        near.setSubsetString(source_layer.subsetString())
        near.setName(words["neighbors"])
        style_neighbors(near, field, font)
        extra.append(near)
    for lyr in extra:
        lyr.setScaleBasedVisibility(False)
    _hidden_group(parent, words["inset"], extra)
    return SharedLayers(parent, context, near)


def add_layers(area, output, shared, many=False, palette="classic", lang="tr"):
    words = WORDS[lang]
    project = QgsProject.instance()
    boundary = _vector(area.gpkg_path, words["boundary"].format(n=area.area_name))
    style_boundary(boundary)
    dem = _raster(area.dem_out, words["dem"])
    style_dem(dem, output.bounds, palette, lang)
    hill = _raster(area.hill_out, words["hillshade"])
    style_hillshade(hill, palette)
    highlight = _vector(area.gpkg_path, words["place"].format(n=area.area_name))
    style_inset_highlight(highlight)

    group = shared.parent
    if many:
        group = shared.parent.insertGroup(max(len(shared.parent.children()) - 1, 0), area.area_name)
        group.setExpanded(False)
    for i, lyr in enumerate((boundary, hill, dem)):
        project.addMapLayer(lyr, False)
        group.insertLayer(i, lyr)
    hidden = shared.parent.children()[-1]
    project.addMapLayer(highlight, False)
    hidden.insertLayer(0, highlight)
    return MapLayers(group, boundary, dem, hill, shared.context, highlight, shared.neighbors)


def unique_group_name(root, base):
    names = {g.name() for g in root.findGroups(True)}
    if base not in names:
        return base
    i = 2
    while f"{base} ({i})" in names:
        i += 1
    return f"{base} ({i})"
