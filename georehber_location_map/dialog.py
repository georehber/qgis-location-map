from qgis.core import Qgis, QgsFieldProxyModel, QgsRasterLayer, QgsSettings, QgsVectorLayer
from qgis.gui import QgsFieldComboBox, QgsFileWidget, QgsMapLayerComboBox
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from . import common
from .core.normalize import fold

CTX = "GeoRehberLocationMap"
SETTINGS = "georehber/location_map/"
MAX_VALUES = 5000

EXPORT_NONE, EXPORT_PNG, EXPORT_PDF, EXPORT_BOTH = "none", "png", "pdf", "both"


def tr(text):
    return common.tr(text, CTX)


class LocationMapDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("GeoRehber Lokasyon Haritası"))
        self.setMinimumWidth(500)
        self._title_edited = False
        self.current_task = None
        s = QgsSettings()

        root = QVBoxLayout(self)
        root.addWidget(common.header(
            tr("GeoRehber Lokasyon Haritası"),
            tr("Seçtiğiniz alan için yükseklik sınıfları, gölgelendirme ve A4 harita sayfası hazırlar.")))

        g1 = QGroupBox(tr("1. Girdi"))
        f1 = QFormLayout(g1)
        self.poly_combo = QgsMapLayerComboBox()
        self.poly_combo.setFilters(Qgis.LayerFilter.PolygonLayer)
        self.field_combo = QgsFieldComboBox()
        self.field_combo.setFilters(QgsFieldProxyModel.Filter.String | QgsFieldProxyModel.Filter.Numeric)
        self.value_combo = QComboBox()
        self.value_combo.setEditable(True)
        self.value_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.value_combo.lineEdit().setPlaceholderText(tr("Alan adını yazın veya listeden seçin"))
        self.dem_combo = QgsMapLayerComboBox()
        self.dem_combo.setFilters(Qgis.LayerFilter.RasterLayer)
        f1.addRow(tr("Poligon katmanı:"), self.poly_combo)
        f1.addRow(tr("Ad alanı:"), self.field_combo)
        f1.addRow(tr("Alan:"), self.value_combo)
        f1.addRow(tr("DEM (yükseklik):"), self.dem_combo)
        root.addWidget(g1)

        g2 = QGroupBox(tr("2. Ayarlar"))
        f2 = QFormLayout(g2)
        self.title_edit = QLineEdit()
        self.title_edit.textEdited.connect(self._on_title_edited)
        self.classes_spin = QSpinBox()
        self.classes_spin.setRange(3, 7)
        self.classes_spin.setValue(int(s.value(SETTINGS + "classes", 5)))
        self.author_edit = QLineEdit(s.value(SETTINGS + "author", "") or "")
        self.author_edit.setPlaceholderText(tr("İsteğe bağlı"))
        self.grid_check = QCheckBox(tr("Koordinat ızgarası"))
        self.grid_check.setChecked(_bool(s.value(SETTINGS + "grid", True)))
        self.sign_check = QCheckBox(tr("GeoRehber imzası"))
        self.sign_check.setChecked(_bool(s.value(SETTINGS + "signature", False)))
        checks = QHBoxLayout()
        checks.addWidget(self.grid_check)
        checks.addWidget(self.sign_check)
        checks.addStretch(1)
        f2.addRow(tr("Başlık:"), self.title_edit)
        f2.addRow(tr("Sınıf sayısı:"), self.classes_spin)
        f2.addRow(tr("Hazırlayan:"), self.author_edit)
        f2.addRow("", checks)
        root.addWidget(g2)

        g3 = QGroupBox(tr("3. Çıktı"))
        f3 = QFormLayout(g3)
        self.out_widget = QgsFileWidget()
        self.out_widget.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.out_widget.setFilePath(s.value(SETTINGS + "out_dir", "") or "")
        self.export_combo = QComboBox()
        self.export_combo.addItem(tr("Dışa aktarma yok (sadece sayfa düzeni)"), EXPORT_NONE)
        self.export_combo.addItem(tr("PNG (300 dpi)"), EXPORT_PNG)
        self.export_combo.addItem(tr("PDF"), EXPORT_PDF)
        self.export_combo.addItem(tr("PNG ve PDF"), EXPORT_BOTH)
        idx = self.export_combo.findData(s.value(SETTINGS + "export", EXPORT_NONE))
        self.export_combo.setCurrentIndex(max(idx, 0))
        f3.addRow(tr("Çıktı klasörü:"), self.out_widget)
        f3.addRow(tr("Dışa aktar:"), self.export_combo)
        root.addWidget(g3)

        root.addStretch(1)

        self.status_label = QLabel()
        self.status_label.setVisible(False)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        root.addWidget(self.status_label)
        root.addWidget(self.progress)

        bottom = QHBoxLayout()
        bottom.addWidget(common.help_link())
        bottom.addStretch(1)
        self.run_button = QPushButton(tr("Çalıştır"))
        self.run_button.setDefault(True)
        self.cancel_button = QPushButton(tr("İptal"))
        self.cancel_button.setVisible(False)
        self.close_button = QPushButton(tr("Kapat"))
        self.close_button.clicked.connect(self.close)
        bottom.addWidget(self.run_button)
        bottom.addWidget(self.cancel_button)
        bottom.addWidget(self.close_button)
        root.addLayout(bottom)

        self.poly_combo.layerChanged.connect(self._poly_changed)
        self.field_combo.fieldChanged.connect(self._fill_values)
        self.value_combo.currentTextChanged.connect(self._update_title)
        self._poly_changed(self.poly_combo.currentLayer())


    def _poly_changed(self, layer):
        self.field_combo.setLayer(layer)
        guess = _guess_name_field(layer)
        if guess:
            self.field_combo.setField(guess)
        self._fill_values()

    def _fill_values(self, *_):
        layer = self.poly_layer()
        field = self.field_combo.currentField()
        current = self.value_combo.currentText()
        self.value_combo.blockSignals(True)
        self.value_combo.clear()
        values = []
        if layer is not None and field:
            idx = layer.fields().indexFromName(field)
            if idx >= 0:
                raw = layer.uniqueValues(idx, MAX_VALUES)
                values = sorted({str(v) for v in raw if v is not None and str(v) not in ("", "NULL")},
                                key=fold)
        self.value_combo.addItems(values)
        comp = QCompleter(values, self.value_combo)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.value_combo.setCompleter(comp)
        self.value_combo.setEditText(current if current in values else "")
        self.value_combo.blockSignals(False)
        self._update_title()

    def _on_title_edited(self, text):
        self._title_edited = bool(text.strip())

    def _update_title(self, *_):
        if not self._title_edited:
            name = self.area_value()
            self.title_edit.setText(f"{name} Lokasyon Haritası" if name else "")


    def poly_layer(self):
        lyr = self.poly_combo.currentLayer()
        return lyr if isinstance(lyr, QgsVectorLayer) else None

    def dem_layer(self):
        lyr = self.dem_combo.currentLayer()
        return lyr if isinstance(lyr, QgsRasterLayer) else None

    def area_value(self):
        return self.value_combo.currentText().strip()

    def title(self):
        return self.title_edit.text().strip() or f"{self.area_value()} Lokasyon Haritası"

    def export_mode(self):
        return self.export_combo.currentData()

    def out_dir(self):
        return self.out_widget.filePath().strip()

    def save_settings(self):
        s = QgsSettings()
        s.setValue(SETTINGS + "classes", self.classes_spin.value())
        s.setValue(SETTINGS + "author", self.author_edit.text().strip())
        s.setValue(SETTINGS + "grid", self.grid_check.isChecked())
        s.setValue(SETTINGS + "signature", self.sign_check.isChecked())
        s.setValue(SETTINGS + "out_dir", self.out_dir())
        s.setValue(SETTINGS + "export", self.export_mode())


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

    def on_task_progress(self, value):
        task = getattr(self, "current_task", None)
        self.set_progress(value, tr(task.step_text) if task is not None else "")

    def set_progress(self, value, text=""):
        self.progress.setValue(int(value))
        if text:
            self.status_label.setText(text + "…")


NAME_GUESSES = ["ad", "adi", "isim", "name", "ilce", "ilceadi", "ilce_adi", "il", "iladi", "il_adi",
                "name_2", "name2", "name_1", "name1", "adm2_tr", "adm1_tr", "mahalle", "koy"]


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
