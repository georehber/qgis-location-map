import os
import traceback

from qgis.core import Qgis, QgsApplication
from qgis.PyQt.QtWidgets import QAction, QInputDialog, QMessageBox

from . import common
from . import layers as L
from . import layout as LO
from .core import carto
from .dialog import EXPORT_BOTH, EXPORT_NONE, EXPORT_PDF, EXPORT_PNG, LocationMapDialog, tr
from .runner import BIG_PIXELS, UserError, find_features, prepare
from .tasks import LocationMapTask

TITLE = "GeoRehber Lokasyon Haritası"


class LocationMapPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None
        self.task = None
        self._ctx = None


    def initGui(self):
        self.action = QAction(common.icon(), tr("Lokasyon Haritası"), self.iface.mainWindow())
        self.action.setObjectName("GeoRehberLocationMapAction")
        self.action.setToolTip(tr("Seçilen alan için lokasyon haritası hazırlar"))
        self.action.triggered.connect(self.show_dialog)
        common.add_action(self.iface, self.action)

    def unload(self):
        if self.task is not None:
            try:
                self.task.on_done = lambda *_: None
                self.task.cancel()
            except RuntimeError:
                pass
            self.task = None
        if self.dialog is not None:
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None
        if self.action is not None:
            common.remove_action(self.iface, self.action)
            self.action.deleteLater()
            self.action = None


    def show_dialog(self):
        try:
            if self.dialog is None:
                self.dialog = LocationMapDialog(self.iface.mainWindow())
                self.dialog.run_button.clicked.connect(self.run)
                self.dialog.cancel_button.clicked.connect(self.cancel)
            self.dialog.show()
            self.dialog.raise_()
            self.dialog.activateWindow()
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            QMessageBox.critical(self.iface.mainWindow(), TITLE, tr("Eklenti açılamadı: {e}").format(e=e))

    def _warn(self, text):
        QMessageBox.warning(self.dialog, TITLE, text)


    def run(self):
        if self.task is not None:
            return
        d = self.dialog
        try:
            started = self._start(d)
        except UserError as e:
            self._warn(str(e))
            return
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            self._warn(tr("Beklenmeyen bir hata oluştu. Ayrıntı: Günlük Mesajları > GeoRehber.\n\n{e}")
                       .format(e=e))
            return
        if started:
            d.save_settings()

    def _start(self, d):
        poly = d.poly_layer()
        dem = d.dem_layer()
        field = d.field_combo.currentField()
        value = d.area_value()
        if poly is None or not poly.isValid():
            raise UserError(tr("Lütfen bir poligon katmanı seçin."))
        if dem is None or not dem.isValid():
            raise UserError(tr("Lütfen bir DEM (yükseklik) raster katmanı seçin."))
        if not field:
            raise UserError(tr("Lütfen alan adlarının bulunduğu sütunu seçin."))
        if not value:
            raise UserError(tr("Lütfen haritası yapılacak alanı seçin."))

        feats = find_features(poly, field, value)
        if not feats:
            raise UserError(tr("'{v}' adında bir alan bulunamadı. Listeden seçmeyi deneyin.").format(v=value))
        feature = feats[0]
        if len(feats) > 1:
            feature = self._choose(feats, poly, field)
            if feature is None:
                return False

        params, crs, notes, px = prepare(poly, feature, value, dem, d.out_dir(), d.classes_spin.value())
        if px > BIG_PIXELS:
            ans = QMessageBox.question(
                d, TITLE,
                tr("Seçilen alan DEM'de yaklaşık {n} milyon piksel kaplıyor. İşlem birkaç dakika "
                   "sürebilir, bu sırada QGIS'i kullanmaya devam edebilirsiniz. Devam edilsin mi?")
                .format(n=round(px / 1e6)))
            if ans != QMessageBox.StandardButton.Yes:
                return False
        for n in notes:
            self.iface.messageBar().pushMessage(TITLE, n, Qgis.MessageLevel.Info, 10)

        self._ctx = {
            "poly": poly, "dem_name": dem.name(), "crs": crs, "area": value,
            "opts": LO.LayoutOptions(
                title=d.title(), area_name=value, dem_name=dem.name(),
                author=d.author_edit.text().strip(), grid=d.grid_check.isChecked(),
                signature=d.sign_check.isChecked()),
            "export": d.export_mode(), "out_dir": d.out_dir(),
        }
        task = LocationMapTask(params, self._done)
        d.current_task = task
        task.progressChanged.connect(d.on_task_progress)
        self.task = task
        d.set_running(True)
        QgsApplication.taskManager().addTask(task)
        return True

    def _choose(self, feats, layer, field):
        others = [f.name() for f in layer.fields() if f.name() != field][:3]
        items = []
        for f in feats:
            extra = ", ".join(f"{n}: {f[n]}" for n in others if f[n] not in (None, ""))
            items.append(f"#{f.id()}  {extra}".strip())
        item, ok = QInputDialog.getItem(
            self.dialog, TITLE,
            tr("Bu adla {n} alan var. Hangisinin haritası yapılsın?").format(n=len(feats)),
            items, 0, False)
        if not ok:
            return None
        return feats[items.index(item)]

    def cancel(self):
        if self.task is not None:
            self.dialog.cancel_button.setEnabled(False)
            self.dialog.set_progress(self.dialog.progress.value(), tr("İptal ediliyor"))
            self.task.cancel()


    def _done(self, task, ok):
        self.task = None
        ctx, self._ctx = self._ctx, None
        if self.dialog is not None:
            self.dialog.set_running(False)
        if not ok:
            if task.error:
                self._warn(tr("Harita hazırlanamadı:\n{e}").format(e=task.error))
            else:
                self.iface.messageBar().pushMessage(TITLE, tr("İşlem iptal edildi."), Qgis.MessageLevel.Info, 5)
            return
        try:
            ml = L.add_layers(task, ctx["area"], ctx["poly"])
            layout = LO.build_layout(ml, ctx["crs"], ctx["opts"])
            exported = self._export(layout, ctx)
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            self._warn(tr("Katmanlar veya sayfa düzeni oluşturulamadı:\n{e}").format(e=e))
            return
        self.iface.openLayoutDesigner(layout)
        msg = tr("'{t}' sayfa düzeni hazır.").format(t=layout.name())
        if exported:
            msg += " " + tr("Kaydedildi: {f}").format(f=", ".join(os.path.basename(p) for p in exported))
        self.iface.messageBar().pushMessage(TITLE, msg, Qgis.MessageLevel.Success, 8)

    def _export(self, layout, ctx):
        mode = ctx["export"]
        if mode == EXPORT_NONE:
            return []
        kinds = {EXPORT_PNG: ["png"], EXPORT_PDF: ["pdf"], EXPORT_BOTH: ["png", "pdf"]}[mode]
        base = os.path.join(ctx["out_dir"], carto.safe_name(ctx["area"]) + "_lokasyon_haritasi")
        done = []
        for kind in kinds:
            path = f"{base}.{kind}"
            err = LO.export(layout, path, kind)
            if err:
                self._warn(tr("{k} dışa aktarılamadı: {e}").format(k=kind.upper(), e=err))
            else:
                done.append(path)
        return done
