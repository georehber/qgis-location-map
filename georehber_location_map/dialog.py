from qgis.core import Qgis, QgsFieldProxyModel, QgsRasterLayer, QgsSettings, QgsVectorLayer
from qgis.gui import QgsFieldComboBox, QgsFileWidget, QgsMapLayerComboBox
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPixmap
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from . import common
from .common import tr
from .core import carto
from .core.normalize import fold
from .runner import list_areas
from .widgets import ComboBox, IntSpin

SETTINGS = "georehber/location_map/"
MAX_AREAS = 20000
FID = Qt.ItemDataRole.UserRole
NAME = Qt.ItemDataRole.UserRole + 1
KEY = Qt.ItemDataRole.UserRole + 2

EXPORT_NONE, EXPORT_PNG, EXPORT_PDF, EXPORT_BOTH = "none", "png", "pdf", "both"

NAME_GUESSES = ["ad", "adi", "isim", "name", "ilce", "ilceadi", "ilce_adi", "il", "iladi", "il_adi",
                "name_2", "name2", "name_1", "name1", "adm2_tr", "adm1_tr", "mahalle", "koy"]


def palette_icon(palette):
    pix = QPixmap(60, 14)
    p = QPainter(pix)
    colors = carto.ramp_colors(6, palette)
    for i, c in enumerate(colors):
        p.fillRect(i * 10, 0, 10, 14, QColor(*c))
    p.end()
    return QIcon(pix)


class LocationMapDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("GeoRehber Lokasyon Haritası"))
        self._title_edited = False
        self._press_state = None
        self.current_task = None
        s = QgsSettings()

        root = QVBoxLayout(self)
        root.addWidget(common.header(
            tr("GeoRehber Lokasyon Haritası"),
            tr("Seçtiğiniz her alan için yükseklik sınıfları, gölgelendirme ve baskıya hazır harita sayfası "
               "hazırlar.")))
        columns = QGridLayout()
        columns.setHorizontalSpacing(12)
        columns.setColumnStretch(0, 1)
        columns.setColumnStretch(1, 1)
        columns.setRowStretch(2, 1)
        root.addLayout(columns, 1)
        columns.addWidget(self._input_group(), 0, 0, 3, 1)
        columns.addWidget(self._map_group(s), 0, 1)
        columns.addWidget(self._output_group(s), 1, 1)

        self.status_label = QLabel()
        self.status_label.setVisible(False)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        root.addWidget(self.status_label)
        root.addWidget(self.progress)

        bottom = QHBoxLayout()
        bottom.addWidget(common.help_link(tr("Yardım")))
        self.language_box = QHBoxLayout()
        bottom.addSpacing(8)
        bottom.addLayout(self.language_box)
        bottom.addStretch(1)
        self.run_button = QPushButton(tr("Çalıştır"))
        self.run_button.setDefault(True)
        self.cancel_button = QPushButton(tr("İptal"))
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.setVisible(False)
        self.close_button = QPushButton(tr("Kapat"))
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.close)
        bottom.addWidget(self.run_button)
        bottom.addWidget(self.cancel_button)
        bottom.addWidget(self.close_button)
        root.addLayout(bottom)
        self.resize(820, 540)

        self.poly_combo.layerChanged.connect(self._poly_changed)
        self.field_combo.fieldChanged.connect(self.fill_areas)
        self._poly_changed(self.poly_combo.currentLayer())

    def _input_group(self):
        group = QGroupBox(tr("1. Girdi"))
        box = QVBoxLayout(group)
        form = QFormLayout()
        self.poly_combo = QgsMapLayerComboBox()
        self.poly_combo.setFilters(Qgis.LayerFilter.PolygonLayer)
        self.field_combo = QgsFieldComboBox()
        self.field_combo.setFilters(QgsFieldProxyModel.Filter.String | QgsFieldProxyModel.Filter.Numeric)
        self.dem_combo = QgsMapLayerComboBox()
        self.dem_combo.setFilters(Qgis.LayerFilter.RasterLayer)
        form.addRow(tr("DEM (yükseklik):"), self.dem_combo)
        form.addRow(tr("Poligon katmanı:"), self.poly_combo)
        form.addRow(tr("Ad alanı:"), self.field_combo)
        box.addLayout(form)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("Alan ara"))
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._filter)
        box.addWidget(self.search_edit)
        self.area_list = QListWidget()
        self.area_list.setMinimumHeight(150)
        self.area_list.setUniformItemSizes(True)
        self.area_list.itemPressed.connect(self._pressed)
        self.area_list.itemClicked.connect(self._clicked)
        self.area_list.itemChanged.connect(self._selection_changed)
        box.addWidget(self.area_list, 1)
        row = QHBoxLayout()
        self.count_label = QLabel()
        self.count_label.setWordWrap(True)
        row.addWidget(self.count_label, 1)
        self.selection_button = QPushButton(tr("Haritadaki seçimi al"))
        self.selection_button.setToolTip(tr("Poligon katmanında seçili olan objeleri işaretler."))
        self.selection_button.clicked.connect(self.take_selection)
        self.all_button = QPushButton(tr("Tümü"))
        self.all_button.setToolTip(tr("Listede görünen bütün alanları işaretler."))
        self.all_button.clicked.connect(lambda: self._set_visible(True))
        self.none_button = QPushButton(tr("Temizle"))
        self.none_button.clicked.connect(self.clear_areas)
        for b in (self.selection_button, self.all_button, self.none_button):
            b.setAutoDefault(False)
            row.addWidget(b)
        box.addLayout(row)
        return group

    def _map_group(self, s):
        group = QGroupBox(tr("2. Harita"))
        form = QFormLayout(group)
        self.title_edit = QLineEdit()
        self.title_edit.textEdited.connect(self._on_title_edited)
        self.title_edit.setToolTip(tr("{alan} yazan yere her haritada o alanın adı gelir."))
        self.page_combo = self._combo((
            (tr("A4 yatay"), "a4l"), (tr("A4 dikey"), "a4p"), (tr("A3 yatay"), "a3l"), (tr("A3 dikey"), "a3p"),
        ), s.value(SETTINGS + "page", "a4l"))
        self.palette_combo = self._combo((
            (tr("Klasik yükselti"), "classic"), (tr("Renk körlüğüne uygun"), "cividis"),
            (tr("Siyah beyaz baskı"), "gray"),
        ), s.value(SETTINGS + "palette", "classic"))
        self.palette_combo.setIconSize(QSize(60, 14))
        for i in range(self.palette_combo.count()):
            self.palette_combo.setItemIcon(i, palette_icon(self.palette_combo.itemData(i)))
        self.classes_spin = IntSpin()
        self.classes_spin.setRange(3, 7)
        self.classes_spin.setValue(int(s.value(SETTINGS + "classes", 5)))
        self.shared_check = QCheckBox(tr("Bütün haritalarda aynı sınıflar"))
        self.shared_check.setToolTip(tr("Haritaların birbiriyle karşılaştırılabilmesi için sınıf sınırları ve "
                                        "renkler ortak olur."))
        self.shared_check.setChecked(_bool(s.value(SETTINGS + "shared", True)))
        self.lang_combo = self._combo(((tr("Türkçe"), "tr"), (tr("İngilizce"), "en")),
                                      s.value(SETTINGS + "map_language", "") or common.ui_language())
        self.lang_combo.currentIndexChanged.connect(self._update_title)
        self.author_edit = QLineEdit(s.value(SETTINGS + "author", "") or "")
        self.author_edit.setPlaceholderText(tr("İsteğe bağlı"))
        self.info_check = QCheckBox(tr("Alan bilgisi"))
        self.info_check.setToolTip(tr("Yüzölçümü ile en düşük, ortalama ve en yüksek yükseklik."))
        self.info_check.setChecked(_bool(s.value(SETTINGS + "info", True)))
        self.neighbor_check = QCheckBox(tr("Komşu alanlar"))
        self.neighbor_check.setToolTip(tr("Poligon katmanındaki diğer alanları adlarıyla soluk gösterir."))
        self.neighbor_check.setChecked(_bool(s.value(SETTINGS + "neighbors", True)))
        self.grid_check = QCheckBox(tr("Koordinat ızgarası"))
        self.grid_check.setChecked(_bool(s.value(SETTINGS + "grid", True)))
        self.frame_check = QCheckBox(tr("Dış çerçeve"))
        self.frame_check.setToolTip(tr("Sayfanın çevresine çerçeve çizgisi ekler."))
        self.frame_check.setChecked(_bool(s.value(SETTINGS + "frame", True)))
        self.sign_check = QCheckBox(tr("GeoRehber imzası"))
        self.sign_check.setChecked(_bool(s.value(SETTINGS + "signature", False)))
        classes = QHBoxLayout()
        classes.addWidget(self.classes_spin)
        classes.addWidget(self.shared_check, 1)
        checks = QGridLayout()
        checks.addWidget(self.info_check, 0, 0)
        checks.addWidget(self.neighbor_check, 0, 1)
        checks.addWidget(self.grid_check, 1, 0)
        checks.addWidget(self.frame_check, 1, 1)
        checks.addWidget(self.sign_check, 2, 0)
        form.addRow(tr("Başlık:"), self.title_edit)
        form.addRow(tr("Sayfa:"), self.page_combo)
        form.addRow(tr("Renkler:"), self.palette_combo)
        form.addRow(tr("Sınıf sayısı:"), classes)
        form.addRow(tr("Harita dili:"), self.lang_combo)
        form.addRow(tr("Hazırlayan:"), self.author_edit)
        form.addRow(tr("Göster:"), checks)
        return group

    def _output_group(self, s):
        group = QGroupBox(tr("3. Çıktı"))
        form = QFormLayout(group)
        self.out_widget = QgsFileWidget()
        self.out_widget.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.out_widget.setFilePath(s.value(SETTINGS + "out_dir", "") or "")
        self.export_combo = self._combo((
            (tr("Yok, yalnızca sayfa düzeni"), EXPORT_NONE), (tr("PNG (300 dpi)"), EXPORT_PNG),
            (tr("PDF"), EXPORT_PDF), (tr("PNG ve PDF"), EXPORT_BOTH),
        ), s.value(SETTINGS + "export", EXPORT_NONE))
        self.export_combo.currentIndexChanged.connect(self._update_state)
        self.combined_check = QCheckBox(tr("Bütün haritaları tek PDF'te de topla"))
        self.combined_check.setChecked(_bool(s.value(SETTINGS + "combined", True)))
        form.addRow(tr("Klasör:"), self.out_widget)
        form.addRow(tr("Dışa aktar:"), self.export_combo)
        form.addRow("", self.combined_check)
        return group

    @staticmethod
    def _combo(items, current):
        combo = ComboBox()
        for text, data in items:
            combo.addItem(text, data)
        combo.setCurrentIndex(max(combo.findData(current), 0))
        return combo

    def _poly_changed(self, layer):
        self.field_combo.blockSignals(True)
        self.field_combo.setLayer(layer)
        guess = _guess_name_field(layer)
        if guess:
            self.field_combo.setField(guess)
        self.field_combo.blockSignals(False)
        self.fill_areas()

    def fill_areas(self, *_):
        layer = self.poly_layer()
        field = self.field_combo.currentField()
        rows, self._truncated = ([], False)
        if layer is not None and field:
            rows, self._truncated = list_areas(layer, field, MAX_AREAS)
        checked = {fid for fid, _ in self.areas()} if getattr(self, "_listed", None) == self._source() else set()
        self._listed = self._source()
        self.area_list.blockSignals(True)
        self.area_list.clear()
        for fid, name, text in sorted(rows, key=lambda r: fold(r[2])):
            item = QListWidgetItem(text)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            item.setCheckState(Qt.CheckState.Checked if fid in checked else Qt.CheckState.Unchecked)
            item.setData(FID, fid)
            item.setData(NAME, name)
            item.setData(KEY, fold(text))
            self.area_list.addItem(item)
        self.area_list.blockSignals(False)
        self._filter(self.search_edit.text())
        self._selection_changed()

    def _source(self):
        layer = self.poly_layer()
        return layer.id() if layer is not None else ""

    def _items(self):
        return [self.area_list.item(i) for i in range(self.area_list.count())]

    def _filter(self, text):
        key = fold(text)
        for item in self._items():
            item.setHidden(bool(key) and key not in item.data(KEY))

    def _pressed(self, item):
        self._press_state = (item, item.checkState())

    def _clicked(self, item):
        if self._press_state == (item, item.checkState()):
            checked = item.checkState() == Qt.CheckState.Checked
            item.setCheckState(Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked)
        self._press_state = None

    def _check(self, predicate):
        self.area_list.blockSignals(True)
        for item in self._items():
            state = predicate(item)
            if state is not None:
                item.setCheckState(Qt.CheckState.Checked if state else Qt.CheckState.Unchecked)
        self.area_list.blockSignals(False)
        self._selection_changed()

    def _set_visible(self, state):
        self._check(lambda item: None if item.isHidden() else state)

    def clear_areas(self):
        self._check(lambda item: False)

    def check_areas(self, fids):
        wanted = set(fids)
        self._check(lambda item: item.data(FID) in wanted)

    def take_selection(self):
        layer = self.poly_layer()
        selected = layer.selectedFeatureIds() if layer is not None else []
        if not selected:
            self.count_label.setText(tr("Katmanda seçili obje yok."))
            return
        self.search_edit.clear()
        self.check_areas(selected)

    def _selection_changed(self, *_):
        n = len(self.areas())
        text = tr("{n} alan seçildi").format(n=n) if n else tr("Alan seçilmedi")
        if getattr(self, "_truncated", False):
            text += ". " + tr("Yalnızca ilk {n} alan listelendi.").format(n=MAX_AREAS)
        self.count_label.setText(text)
        self._update_state()
        self._update_title()

    def _update_state(self, *_):
        many = len(self.areas()) > 1
        self.shared_check.setEnabled(many)
        self.combined_check.setEnabled(many and self.export_mode() in (EXPORT_PDF, EXPORT_BOTH))

    def _on_title_edited(self, text):
        self._title_edited = bool(text.strip())

    def _update_title(self, *_):
        if not self._title_edited:
            areas = self.areas()
            template = carto.DEFAULT_TITLE[self.map_language()]
            self.title_edit.setText(template.replace(carto.AREA_MARK, areas[0][1]) if len(areas) == 1 else template)

    def areas(self):
        return [(i.data(FID), i.data(NAME)) for i in self._items() if i.checkState() == Qt.CheckState.Checked]

    def poly_layer(self):
        lyr = self.poly_combo.currentLayer()
        return lyr if isinstance(lyr, QgsVectorLayer) else None

    def dem_layer(self):
        lyr = self.dem_combo.currentLayer()
        return lyr if isinstance(lyr, QgsRasterLayer) else None

    def title(self):
        return self.title_edit.text().strip()

    def map_language(self):
        return self.lang_combo.currentData()

    def export_mode(self):
        return self.export_combo.currentData()

    def out_dir(self):
        return self.out_widget.filePath().strip()

    def save_settings(self):
        s = QgsSettings()
        for key, value in (
            ("classes", self.classes_spin.value()), ("author", self.author_edit.text().strip()),
            ("grid", self.grid_check.isChecked()), ("signature", self.sign_check.isChecked()),
            ("out_dir", self.out_dir()), ("export", self.export_mode()),
            ("page", self.page_combo.currentData()), ("palette", self.palette_combo.currentData()),
            ("shared", self.shared_check.isChecked()), ("map_language", self.map_language()),
            ("info", self.info_check.isChecked()), ("neighbors", self.neighbor_check.isChecked()),
            ("combined", self.combined_check.isChecked()), ("frame", self.frame_check.isChecked()),
        ):
            s.setValue(SETTINGS + key, value)

    def set_running(self, running):
        for w in (self.run_button, self.close_button):
            w.setVisible(not running)
        self.cancel_button.setVisible(running)
        self.cancel_button.setEnabled(running)
        self.progress.setVisible(running)
        self.status_label.setVisible(running)
        for g in self.findChildren(QGroupBox):
            g.setEnabled(not running)
        if running:
            self.progress.setValue(0)
        else:
            self._update_state()

    def on_task_progress(self, value):
        task = getattr(self, "current_task", None)
        self.set_progress(value, task.step_text if task is not None else "")

    def set_progress(self, value, text=""):
        self.progress.setValue(int(value))
        if text:
            self.status_label.setText(text + "…")


def _guess_name_field(layer):
    if layer is None:
        return ""
    names = {fold(f.name()): f.name() for f in layer.fields()}
    for g in NAME_GUESSES:
        if fold(g) in names:
            return names[fold(g)]
    return ""


def _bool(v):
    if isinstance(v, bool):
        return v
    return str(v).lower() in ("true", "1", "yes")
