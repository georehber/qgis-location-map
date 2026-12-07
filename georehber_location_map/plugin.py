import os
import traceback

from qgis.core import Qgis, QgsApplication
from qgis.PyQt.QtCore import QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QAction, QMessageBox, QPushButton

from . import common
from . import layers as L
from . import layout as LO
from .common import tr
from .core import carto
from .dialog import EXPORT_BOTH, EXPORT_NONE, EXPORT_PDF, EXPORT_PNG, LocationMapDialog
from .runner import BIG_PIXELS, UserError, check_inputs, existing_outputs, output_base, prepare
from .tasks import LocationMapTask

LOW_COVERAGE = 0.97
KINDS = {EXPORT_NONE: (), EXPORT_PNG: ("png",), EXPORT_PDF: ("pdf",), EXPORT_BOTH: ("png", "pdf")}


class LocationMapPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None
        self.task = None
        self.job = None

    def initGui(self):
        self.action = QAction(common.icon(), "", self.iface.mainWindow())
        self.action.setObjectName("GeoRehberLocationMapAction")
        self.action.triggered.connect(self.show_dialog)
        self._translate_action()
        common.add_action(self.iface, self.action)

    def _translate_action(self):
        self.action.setText(tr("Lokasyon Haritası"))
        self.action.setToolTip(tr("Seçilen alanlar için lokasyon haritası hazırlar"))

    def unload(self):
        self.job = None
        if self.task is not None:
            try:
                self.task.on_done = lambda *_: None
                self.task.cancel()
            except RuntimeError:
                pass
            self.task = None
        self._drop_dialog()
        if self.action is not None:
            common.remove_action(self.iface, self.action)
            self.action.deleteLater()
            self.action = None

    def _drop_dialog(self):
        if self.dialog is not None:
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None

    def show_dialog(self):
        try:
            if self.dialog is None:
                self.dialog = LocationMapDialog(self.iface.mainWindow())
                self.dialog.run_button.clicked.connect(self.run)
                self.dialog.cancel_button.clicked.connect(self.cancel)
                self.dialog.language_box.addWidget(common.language_link(self.change_language))
            elif self.task is None and self.job is None:
                self.dialog.fill_areas()
            self.dialog.show()
            self.dialog.raise_()
            self.dialog.activateWindow()
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            QMessageBox.critical(self.iface.mainWindow(), self.name(), tr("Eklenti açılamadı: {e}").format(e=e))

    def change_language(self, language):
        if self.task is not None or self.job is not None:
            return
        common.set_ui_language(language)
        self._translate_action()
        QTimer.singleShot(0, self._reopen)

    def _reopen(self):
        self._drop_dialog()
        self.show_dialog()

    @staticmethod
    def name():
        return tr("GeoRehber Lokasyon Haritası")

    def _warn(self, text):
        QMessageBox.warning(self.dialog, self.name(), text)

    def _notify(self, text, level, seconds):
        self.iface.messageBar().pushMessage(self.name(), text, level, seconds)

    def run(self):
        if self.task is not None or self.job is not None:
            return
        try:
            if self._start(self.dialog):
                self.dialog.save_settings()
        except UserError as e:
            self._warn(str(e))
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            self._warn(tr("Beklenmeyen bir hata oluştu. Ayrıntı: Günlük Mesajları > GeoRehber.\n\n{e}").format(e=e))

    def _start(self, d):
        poly, dem = d.poly_layer(), d.dem_layer()
        field, selected, out_dir = d.field_combo.currentField(), d.areas(), d.out_dir()
        if dem is None or not dem.isValid():
            raise UserError(tr("Lütfen bir DEM (yükseklik) raster katmanı seçin."))
        if poly is None or not poly.isValid():
            raise UserError(tr("Lütfen bir poligon katmanı seçin."))
        if not field:
            raise UserError(tr("Lütfen alan adlarının bulunduğu sütunu seçin."))
        if not selected:
            raise UserError(tr("Listeden en az bir alan işaretleyin."))
        check_inputs(poly, dem, out_dir)
        many = len(selected) > 1

        overwrite = False
        existing = existing_outputs(out_dir, [n for _, n in selected])
        if existing:
            overwrite = self._ask_existing(existing)
            if overwrite is None:
                return False

        areas, notes, skipped, used, pixels = [], [], [], set(), 0
        for fid, area_name in selected:
            base = output_base(out_dir, area_name, used, overwrite)
            try:
                area, note, px = prepare(poly, fid, area_name, dem, out_dir, base)
            except UserError as e:
                if not many:
                    raise
                skipped.append(str(e))
                continue
            used.add(base.lower())
            areas.append(area)
            pixels += px
            if note and note not in notes:
                notes.append(note)
        if not areas:
            raise UserError("\n".join(skipped[:10]))
        if pixels > BIG_PIXELS and not self._ask(
                tr("Seçilen alanlar DEM'de yaklaşık {n} milyon piksel kaplıyor. İşlem uzun sürebilir, bu sırada "
                   "QGIS'i kullanmaya devam edebilirsiniz. Devam edilsin mi?").format(n=round(pixels / 1e6))):
            return False
        for n in notes:
            self._notify(n, Qgis.MessageLevel.Info, 10)

        ctx = {
            "poly": poly, "field": field, "dem_name": dem.name(), "out_dir": out_dir, "many": many,
            "title": d.title(), "author": d.author_edit.text().strip(), "grid": d.grid_check.isChecked(),
            "signature": d.sign_check.isChecked(), "info": d.info_check.isChecked(), "frame": d.frame_check.isChecked(),
            "neighbors": d.neighbor_check.isChecked(), "page": d.page_combo.currentData(),
            "palette": d.palette_combo.currentData(), "lang": d.map_language(),
            "kinds": KINDS[d.export_mode()],
            "combined": many and d.combined_check.isChecked() and "pdf" in KINDS[d.export_mode()],
            "problems": skipped,
        }
        task = LocationMapTask(areas, d.classes_spin.value(), d.shared_check.isChecked(),
                               lambda t, ok: self._done(t, ok, ctx))
        d.current_task = task
        task.progressChanged.connect(d.on_task_progress)
        self.task = task
        d.set_running(True)
        QgsApplication.taskManager().addTask(task)
        return True

    def _ask(self, text):
        return QMessageBox.question(self.dialog, self.name(), text) == QMessageBox.StandardButton.Yes

    def _ask_existing(self, names):
        shown = ", ".join(names[:5]) + ("…" if len(names) > 5 else "")
        box = QMessageBox(self.dialog)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self.name())
        box.setText(tr("Çıktı klasöründe şu alanların dosyaları zaten var: {n}").format(n=shown))
        box.setInformativeText(tr("QGIS'te veya başka bir programda açık olan dosyalar her durumda korunur ve "
                                  "yeni adla kaydedilir."))
        rename = box.addButton(tr("Yeni adla kaydet"), QMessageBox.ButtonRole.AcceptRole)
        replace = box.addButton(tr("Üzerine yaz"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Vazgeç"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(rename)
        box.exec()
        if box.clickedButton() == rename:
            return False
        if box.clickedButton() == replace:
            return True
        return None

    def cancel(self):
        self.dialog.cancel_button.setEnabled(False)
        self.dialog.set_progress(self.dialog.progress.value(), tr("İptal ediliyor"))
        if self.task is not None:
            self.task.cancel()
        elif self.job is not None:
            self.job["cancelled"] = True

    def _done(self, task, ok, ctx):
        self.task = None
        if not ok:
            if self.dialog is not None:
                self.dialog.set_running(False)
            if task.error:
                self._warn(tr("Harita hazırlanamadı:\n{e}").format(e=task.error))
            else:
                self._notify(tr("İşlem iptal edildi."), Qgis.MessageLevel.Info, 5)
            return
        results = task.results()
        ctx["problems"] += [f"{a.area_name}: {o.error}" for a, o in task.failed()]
        self.job = dict(ctx, results=results, index=0, shared=None, layouts=[], files=[], cancelled=False)
        QTimer.singleShot(0, self._next_map)

    def _next_map(self):
        job = self.job
        if job is None or self.dialog is None:
            return
        total = len(job["results"])
        if job["cancelled"] or job["index"] >= total:
            self._finish(job)
            return
        area, output = job["results"][job["index"]]
        self.dialog.set_progress(100 * job["index"] / total,
                                 tr("Harita sayfası hazırlanıyor") + f" {job['index'] + 1}/{total}")
        self.dialog.repaint()
        try:
            self._make_map(job, area, output)
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            job["problems"].append(f"{area.area_name}: {e}")
        job["index"] += 1
        QTimer.singleShot(0, self._next_map)

    def _make_map(self, job, area, output):
        lang = job["lang"]
        if job["shared"] is None:
            names = [a.area_name for a, _ in job["results"]]
            job["shared"] = L.add_shared(names, job["poly"], job["field"], LO.font_family(), job["neighbors"], lang)
        many = len(job["results"]) > 1
        ml = L.add_layers(area, output, job["shared"], many, job["palette"], lang)
        layout = LO.build_layout(ml, area.crs, LO.LayoutOptions(
            title=carto.resolve_title(job["title"], area.area_name, job["many"], lang),
            area_name=area.area_name, dem_name=job["dem_name"], author=job["author"], grid=job["grid"],
            signature=job["signature"], info=job["info"], frame=job["frame"], page=job["page"], lang=lang,
            area_m2=area.area_m2, vmin=output.vmin, mean=output.mean, vmax=output.vmax))
        job["layouts"].append(layout)
        if output.coverage < LOW_COVERAGE:
            job["problems"].append(tr("{n}: DEM alanın yalnızca %{p} kadarını kapsıyor.").format(
                n=area.area_name, p=int(output.coverage * 100)))
        for kind in job["kinds"]:
            path = os.path.join(job["out_dir"], f"{area.base}_lokasyon_haritasi.{kind}")
            error = LO.export(layout, path, kind)
            if error:
                job["problems"].append(f"{os.path.basename(path)}: {error}")
            else:
                job["files"].append(path)

    def _finish(self, job):
        layouts = job["layouts"]
        if job["combined"] and len(layouts) > 1 and not job["cancelled"]:
            self.dialog.set_progress(100, tr("Tek PDF hazırlanıyor"))
            self.dialog.repaint()
            taken = {os.path.splitext(f)[0].lower() for f in os.listdir(job["out_dir"])}
            path = os.path.join(job["out_dir"], carto.free_name("lokasyon_haritalari", taken) + ".pdf")
            error = LO.export_combined(layouts, path)
            if error:
                job["problems"].append(f"{os.path.basename(path)}: {error}")
            else:
                job["files"].append(path)
        self.job = None
        self.dialog.set_running(False)
        if len(layouts) == 1:
            self.iface.openLayoutDesigner(layouts[0])
            text = tr("'{t}' sayfa düzeni hazır.").format(t=layouts[0].name())
        else:
            text = tr("{n} harita hazır. Sayfa düzenleri Proje menüsünden açılır.").format(n=len(layouts))
        if job["cancelled"]:
            text = tr("İşlem iptal edildi.") + " " + text
        if layouts:
            self._ready(text, job["out_dir"] if job["files"] else None)
        if job["problems"]:
            for p in job["problems"]:
                common.log(p, Qgis.MessageLevel.Warning)
            shown = "\n".join(job["problems"][:12])
            if len(job["problems"]) > 12:
                shown += "\n…"
            self._warn(tr("Şu noktalara dikkat edin:") + "\n\n" + shown)

    def _ready(self, text, folder):
        bar = self.iface.messageBar()
        if folder is None:
            bar.pushMessage(self.name(), text, Qgis.MessageLevel.Success, 10)
            return
        item = bar.createMessage(self.name(), text)
        button = QPushButton(tr("Klasörü aç"), item)
        button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(folder)))
        item.layout().addWidget(button)
        bar.pushWidget(item, Qgis.MessageLevel.Success, 15)
