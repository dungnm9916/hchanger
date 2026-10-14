from __future__ import annotations
import json
import sys
from pathlib import Path
from PySide6.QtCore import QThread, Signal, Qt, QTimer
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLineEdit, QLabel, QFileDialog, QTabWidget, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QMessageBox, QComboBox, QProgressBar)
from .profile import validate, randomize
from .queue import Job, JobQueue
from .service import Service
from .catalog import import_catalog


def application_root():
    return Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]


class Worker(QThread):
    message = Signal(str)
    done = Signal()
    def __init__(self, queue, service):
        super().__init__()
        self.queue, self.service = queue, service
    def run(self):
        self.service.adb.log = self.message.emit
        try: self.queue.run(self.service.execute, self.message.emit)
        except Exception as exc:
            active=self.queue.active
            self.queue.results.append({'serial':active.serial if active else 'PC','action':active.action if active else 'queue',
                'status':'failed','error':'Không thể lưu/chạy hàng đợi: '+str(exc)})
            self.message.emit('Dừng hàng đợi: '+str(exc))
        finally: self.done.emit()


from PySide6.QtWidgets import QCheckBox


class SerialChoice(QCheckBox):
    def hitButton(self, position):
        # The entire serial row is clickable, including its trailing whitespace.
        return self.rect().contains(position)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.queue = JobQueue()
        self.worker = None
        self.root = application_root()
        import uuid
        self.queue=JobQueue(self.root/'Backups'/'Queue'/(uuid.uuid4().hex+'.json'))
        self.latest_report = None
        self.remembered_serials=set()
        from .gui_design import build_ui
        build_ui(self)
        from .mirror import Mirrors
        from .adb import Adb
        self.mirrors=Mirrors(self.root/'data/scrcpy/scrcpy.exe',Adb(Path(self.adb_path.text()),self.log.appendPlainText),self.root/'Backups'/'Logs')
        self.mirror_timer=QTimer(self); self.mirror_timer.timeout.connect(self.poll_mirrors); self.mirror_timer.start(1000)

    def toggle_mirror(self, row):
        if self.worker and self.worker.isRunning(): self.failure('Đợi tác vụ đang ghi/boot hoàn tất trước khi mở mirror'); return
        serial=self.devices.item(row,1).text()
        try:
            self.mirrors.adb=self.service().adb
            if self.mirrors.running(serial): self.mirrors.stop(serial); self.log.appendPlainText('Đã tắt mirror: '+serial)
            else: self.log.appendPlainText('Đã mở mirror: '+str(self.mirrors.start(serial)))
            self.render_device_cards()
        except Exception as exc:self.failure(exc)

    def poll_mirrors(self):
        changed=False
        for serial, session in list(self.mirrors.sessions.items()):
            code=session['process'].poll()
            if code is not None:
                self.log.appendPlainText(f'Mirror {serial} đã kết thúc ({code}). Log: {session["log"]}')
                self.mirrors.stop(serial); changed=True
        if changed:self.render_device_cards()

    def show_settings(self):
        self.tabs.tabBar().setTabVisible(2, True)
        self.tabs.setCurrentIndex(2)

    def show_help(self):
        QMessageBox.information(self, 'Hướng dẫn HChanger',
            'Chọn Brand / Model, rồi dùng icon trên máy.\n'
            'Random · Change · View · Backup & Change · Restore · APK\n'
            'Information Device là hồ sơ đang chọn.\n'
            'Options → Tools → Kiểm tra thông tin để đo trên máy.\n'
            'Backup & Restore: chuột phải bản sao để khôi phục.')

    def filter_models(self, brand):
        self.catalog.blockSignals(True)
        self.catalog.clear()
        for data in self.all_catalog:
            ext=data.get('extended',{});build=data.get('build',{})
            if brand!='All' and (build.get('brand') or ext.get('hardware.brand'))!=brand:continue
            self.catalog.addItem(build.get('model') or ext.get('hardware.model') or 'Current',data)
        self.catalog.blockSignals(False)
        if self.catalog.count():self.select_catalog(0)

    def device_card_click(self, row, action):
        count=len(self.queue.jobs)
        self.device_card_action(row,action)
        if action not in (None,'mirror','restore-tab') and len(self.queue.jobs)>count:self.start_queue()

    def backup_context_menu(self, point):
        from PySide6.QtWidgets import QMenu
        index=self.backups.indexAt(point)
        if not index.isValid():return
        self.backups.selectRow(index.row())
        menu=QMenu(self)
        def execute(handler):
            count=len(self.queue.jobs);handler()
            if len(self.queue.jobs)>count:self.start_queue()
        menu.addAction('Restore',lambda:execute(self.restore_selected))
        menu.addAction('Verify',lambda:execute(self.integrity_selected))
        menu.addAction('Undo Restore',lambda:execute(self.rollback_selected))
        menu.addAction('Kiểm tra sau khôi phục',lambda:execute(self.verify_restored_selected))
        if self.backups.item(index.row(),4).data(Qt.ItemDataRole.UserRole)=='apps':
            menu.addAction('Cài APK từ backup',lambda:execute(self.install_backup_selected))
        menu.addAction('Open Folder',self.open_backup_folder)
        menu.exec(self.backups.viewport().mapToGlobal(point))

    ACTION_NAMES = {'change':'Đổi thông tin', 'backup-change':'Sao lưu app và đổi thông tin',
        'profile-backup':'Sao lưu hồ sơ', 'profile-restore':'Khôi phục hồ sơ',
        'apps-backup':'Sao lưu ứng dụng', 'apps-restore':'Khôi phục ứng dụng',
        'apps-rollback':'Hoàn tác khôi phục ứng dụng', 'backup-integrity':'Kiểm tra bản sao',
        'partitions':'Kiểm tra hỗ trợ TWRP', 'partitions-backup':'Sao lưu hệ thống',
        'partitions-restore':'Khôi phục hệ thống', 'verify':'Kiểm tra thông tin', 'install-apk':'Cài ứng dụng',
        'apps-verify':'Kiểm tra app sau khôi phục','partitions-verify':'Kiểm tra máy sau khôi phục',
        'install-backup-apk':'Cài APK từ backup'}

    def update_pending(self):
        names=[self.ACTION_NAMES.get(j.action,j.action)+' · '+j.serial for j in self.queue.jobs]
        self.pending_summary.setText('Chờ thực hiện: '+ ' | '.join(names) if names else 'Chưa có tác vụ chờ')

    def cancel_pending(self):
        if self.worker and self.worker.isRunning():
            self.queue.cancel.set()
            self.status_label.setText('Sẽ dừng sau tác vụ hiện tại')
        else:
            with self.queue.lock:self.queue.jobs.clear();self.queue._save()
            self.status_label.setText('Đã hủy tác vụ chờ')
        self.update_pending()

    def open_latest_report(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if self.latest_report and self.latest_report.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.latest_report.resolve())))

    def show_measured_result(self, folder, serial):
        path=Path(folder)/'report.json'
        if not path.exists(): return
        data=json.loads(path.read_text(encoding='utf-8')); sample=(data.get('samples') or [{}])[-1]
        build=sample.get('build',{})
        self.observed_summary.setText(f'Máy: {serial}\nModel: {build.get("model","—")} · Hãng: {build.get("brand","—")}\n'
            f'Product: {build.get("product","—")} · Android: {build.get("release","—")}\n'
            f'RAM: {sample.get("memoryTotal",0)/1024**3:.1f} GB · GPU: {sample.get("gpuRenderer","—")}\n'
            f'Màn hình: {sample.get("width","—")} × {sample.get("height","—")} · DPI: {sample.get("dpi","—")}\n'
            'Đây là kết quả đo qua API ứng dụng; xem báo cáo để đối chiếu trước/sau.')
        self.latest_report=Path(folder)/('comparison.html' if (Path(folder)/'comparison.html').exists() else 'report.html')
        self.controls['report'].setEnabled(True)

    def toggle_log(self):
        self.log_panel.setVisible(not self.log_panel.isVisible())

    def render_device_cards(self):
        from PySide6.QtWidgets import QFrame, QCheckBox, QGridLayout
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QIcon
        from .gui_design import button, label, action_icon
        while self.device_cards.count():
            item = self.device_cards.takeAt(0)
            widget = item.widget()
            if widget and widget is not self.empty_devices:
                widget.hide()
                widget.deleteLater()
        self.device_cards.addWidget(self.empty_devices)
        for row in range(self.devices.rowCount()):
            serial = self.devices.item(row, 1).text()
            state = self.devices.item(row, 2).text()
            frame = QFrame(); frame.setObjectName('deviceCard');frame.setFixedSize(300,94);layout = QVBoxLayout(frame);layout.setContentsMargins(10,10,10,10);layout.setSpacing(10)
            choice = SerialChoice(serial); choice.setChecked(self.devices.item(row, 0).checkState() == Qt.CheckState.Checked)
            choice.setObjectName('select_'+serial)
            choice.setStyleSheet('QCheckBox{color:#c3d7e6;font-size:11px;font-weight:bold;}QCheckBox::indicator{width:0;height:0;border:0;}')
            choice.toggled.connect(lambda checked, r=row, card=frame: self.set_card_selection(r, checked, card))
            title_row=QHBoxLayout();title_row.addWidget(choice,1);title_row.addWidget(label({'device':'Connected','recovery':'Recovery','unauthorized':'USB denied','offline':'Offline'}.get(state,state),'deviceStatus'));layout.addLayout(title_row)
            actions = QHBoxLayout(); actions.setSpacing(6)
            for title, action, filename in [('Random Info',None,'shuffle.svg'),('Change Info','change','change.svg'),('View Phone','mirror','mirror.svg'),('Backup & Change','backup-change','backup.svg'),('Restore','restore-tab','restore.svg'),('Install APK','install-apk','apk.svg')]:
                control = button('', lambda _, r=row, a=action: self.device_card_click(r, a), 'cardAction')
                control.setProperty('role','deviceAction')
                control.setFixedSize(40,40); control.setIcon(QIcon(str(self.root/'data/ui'/filename)));control.setIconSize(QSize(26,20)); control.setToolTip('Tắt mirror' if action=='mirror' and self.mirrors.running(serial) else title); control.setAccessibleName(title)
                control.setObjectName('device_'+str(action)+'_'+serial)
                control.setEnabled(state == 'device' if action in ('mirror','install-apk') else state in ('device','recovery'))
                if action == 'later': control.setToolTip(title + ' — thuộc giai đoạn sau')
                actions.addWidget(control)
            layout.addLayout(actions)
            frame.setProperty('selected',choice.isChecked()); self.device_cards.addWidget(frame)
        self.device_cards.addStretch()

    def set_card_selection(self, row, checked, card):
        self.devices.item(row, 0).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        serial=self.devices.item(row,1).text()
        if checked:self.remembered_serials.add(serial)
        else:self.remembered_serials.discard(serial)
        card.setProperty('selected', checked)
        card.style().unpolish(card); card.style().polish(card)

    def device_card_action(self, row, action):
        if action == 'mirror': self.toggle_mirror(row); return
        if action == 'install-apk':
            if self.worker and self.worker.isRunning(): self.failure('Đợi tác vụ hiện tại hoàn tất'); return
            name=QFileDialog.getOpenFileName(self,'Chọn APK cài lên S9','','APK (*.apk)')[0]
            if not name:return
            self.pending_apk=name
        if action is None: self.random_model(); self.random_region_choices(); self.tabs.setCurrentIndex(0); return
        if action == 'restore-tab':
            self.devices.item(row,0).setCheckState(Qt.CheckState.Checked); self.render_device_cards(); self.tabs.setCurrentIndex(1); return
        prior = [self.devices.item(r, 0).checkState() for r in range(self.devices.rowCount())]
        try:
            for r in range(self.devices.rowCount()):
                self.devices.item(r, 0).setCheckState(Qt.CheckState.Checked if r == row else Qt.CheckState.Unchecked)
            self.enqueue(action)
        finally:
            for r, value in enumerate(prior): self.devices.item(r, 0).setCheckState(value)

    def profile_to_form(self):
        try:
            data = json.loads(self.editor.toPlainText())
            if not isinstance(data, dict): return
            for (group, key), field in self.profile_fields.items():
                field.setText(str(data.get(group, {}).get(key, '')))
            ext = data.get('extended', {})
            self.gps_enabled.setChecked(ext.get('gps.enabled') == 'true')
            self.latitude.setText(ext.get('gps.latitude', ''))
            self.longitude.setText(ext.get('gps.longitude', ''))
            self.fingerprint.setText(data.get('build', {}).get('fingerprint', ''))
            self.sync_region_controls(data)
            build = data.get('build', {})
            brand=build.get('brand') or ext.get('hardware.brand')
            if brand and hasattr(self,'brand_combo'):
                self.brand_combo.blockSignals(True)
                if self.brand_combo.findText(brand)<0:self.brand_combo.addItem(brand)
                self.brand_combo.setCurrentText(brand);self.brand_combo.blockSignals(False)
            self.info_fields['Model'].setText(build.get('model') or ext.get('hardware.model') or 'Giữ nguyên')
            self.info_fields['Brand'].setText(build.get('brand') or ext.get('hardware.brand') or 'Giữ nguyên')
            self.info_fields['RAM'].setText(f'{int(ext.get("memory.totalBytes",0))/1024**3:g} GB' if ext.get('memory.enabled')=='true' else 'Giữ nguyên')
            self.info_fields['GPU'].setText(data.get('identity',{}).get('gpu.renderer') or 'Giữ nguyên')
            self.info_fields['CPU'].setText(ext.get('cpu.coreCount','—')+' lõi' if ext.get('cpu.enabled')=='true' else 'Giữ CPU thật của S9')
            self.info_fields['Display'].setText(f'{ext.get("display.width","—")} × {ext.get("display.height","—")} · DPI {ext.get("display.dpi","—")}' if ext.get('display.enabled')=='true' else 'Giữ nguyên')
            self.info_fields['Version'].setText('Current')
            self.info_fields['Product'].setText(build.get('product') or 'Giữ nguyên')
            self.info_fields['Fingerprint'].setText(build.get('fingerprint') or 'Giữ nguyên')
            self.info_fields['Serial ID'].setText(self.devices.item(0,1).text() if self.devices.rowCount()==1 else 'Current')
            for field in self.info_fields.values():
                if isinstance(field,QLineEdit):field.setCursorPosition(0);field.setToolTip(field.text())
            self.profile_summary.setText('Hồ sơ: '+data.get('name','Tùy chỉnh')+'\n'
                'Các giá trị báo cho ứng dụng có thể thay đổi. Phần cứng vẫn là S9.\n'
                'Android, định danh SIM và serial giữ nguyên. Fingerprint theo cấu hình nâng cao.')
            self.editor.setToolTip(data.get('source',''))
        except (ValueError, TypeError, AttributeError):
            self.profile_summary.setText('JSON chưa hợp lệ. Hoàn tất chỉnh sửa trước khi thêm tác vụ.')

    def form_to_profile(self, *_):
        try:
            data = json.loads(self.editor.toPlainText())
            for (group, key), field in self.profile_fields.items():
                values = data.setdefault(group, {})
                if field.text().strip(): values[key] = field.text().strip()
                else: values.pop(key, None)
            build = data.setdefault('build', {})
            if self.fingerprint.text().strip(): build['fingerprint'] = self.fingerprint.text().strip()
            else: build.pop('fingerprint', None)
            ext = data.setdefault('extended', {})
            ext['gps.enabled'] = 'true' if self.gps_enabled.isChecked() else 'false'
            for key, field in [('gps.latitude', self.latitude), ('gps.longitude', self.longitude)]:
                if field.text().strip(): ext[key] = field.text().strip()
                else: ext.pop(key, None)
            self.editor.setPlainText(json.dumps(data, ensure_ascii=False, indent=2))
        except (ValueError, TypeError, AttributeError) as exc: self.failure(exc)

    def filter_backups(self, text):
        text = text.casefold().strip()
        for row in range(self.backups.rowCount()):
            values = ' '.join(self.backups.item(row, col).text() for col in range(self.backups.columnCount()) if self.backups.item(row, col))
            self.backups.setRowHidden(row, bool(text) and text not in values.casefold())

    def open_backup_folder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        row = self.backups.currentRow()
        path = Path(self.backups.item(row, 8).text()) if row >= 0 else Path(self.backup_root.text())
        if path.is_dir(): QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))
        else: self.failure('Thư mục chưa tồn tại')

    def choose_path(self, field, title):
        value = QFileDialog.getOpenFileName(self, 'Chọn ADB', '', 'ADB (adb.exe)')[0] if title == 'ADB' else QFileDialog.getExistingDirectory(self, 'Thư mục backup')
        if value: field.setText(value)

    def service(self):
        probe = self.root/'data'/'probe'/'S9Probe.apk'
        return Service(Path(self.adb_path.text()), Path(self.backup_root.text()), probe if probe.exists() else None, self.log.appendPlainText)

    @staticmethod
    def readable_error(exc):
        message=str(exc)
        import re
        if re.search(r'device\b.*\bnot found',message.lower()):
            return 'Mất kết nối với máy. Kiểm tra cáp USB và quyền gỡ lỗi USB, rồi thử lại.'
        if any(s in message.lower() for s in ('device offline','device not found','máy chưa kết nối','cannot connect','no devices')):
            return 'Mất kết nối với máy. Kiểm tra cáp USB và quyền gỡ lỗi USB, rồi thử lại.'
        if 'CPU profile yêu cầu' in message:
            return 'Hồ sơ CPU không phù hợp với máy này. Chọn model khác hoặc tắt đổi CPU trong hồ sơ nâng cao.'
        if 'Backup lỗi toàn vẹn' in message or 'Backup chưa hoàn tất' in message:
            return 'Bản sao thiếu dữ liệu hoặc bị hỏng. Chọn bản sao khác trước khi khôi phục.'
        if 'Probe cùng tên đã có' in message:
            return 'Ứng dụng đo thông tin đã được cài sẵn. Gỡ app HChanger · Thông tin trên máy rồi kiểm tra lại.'
        return message.splitlines()[0][:400]

    def failure(self, exc):
        self.log.appendPlainText(str(exc))
        dialog=QMessageBox(self);dialog.setWindowTitle('Không thể thực hiện');dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setText(self.readable_error(exc));dialog.setDetailedText(str(exc));dialog.exec()

    def selected(self):
        values = [self.devices.item(i, 1).text() for i in range(self.devices.rowCount()) if self.devices.item(i, 0).checkState() == Qt.CheckState.Checked]
        if not values: raise ValueError('Chọn S9 trong tab Thiết bị')
        return values

    def refresh_devices(self):
        if self.worker and self.worker.isRunning(): return
        try:
            chosen={self.devices.item(i,1).text() for i in range(self.devices.rowCount()) if self.devices.item(i,0).checkState()==Qt.CheckState.Checked}
            self.remembered_serials.update(chosen)
            chosen=set(self.remembered_serials)
            rows = self.service().adb.devices(); self.devices.setRowCount(len(rows))
            self.device_count.setText(f'{len(rows):02d} thiết bị USB')
            self.empty_devices.setVisible(not rows)
            for i, row in enumerate(rows):
                check = QTableWidgetItem(); check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                check.setCheckState(Qt.CheckState.Checked if row['serial'] in chosen else Qt.CheckState.Unchecked); self.devices.setItem(i, 0, check)
                for j, key in enumerate(['serial', 'state', 'device'], 1): self.devices.setItem(i, j, QTableWidgetItem(row.get(key, '')))
            self.render_device_cards()
            if len(rows)==1:self.info_fields['Serial ID'].setText(rows[0]['serial'])
        except Exception as exc: self.failure(exc)

    def open_profile(self):
        name = QFileDialog.getOpenFileName(self, 'Hồ sơ/model JSON', '', 'JSON (*.json)')[0]
        if name:
            try:
                data = validate(json.loads(Path(name).read_text(encoding='utf-8-sig')))
                self.editor.setPlainText(json.dumps(data, ensure_ascii=False, indent=2))
            except Exception as exc: self.failure(exc)

    def select_catalog(self, index):
        data = self.catalog.itemData(index)
        if data and hasattr(self, 'editor'):
            try:previous=json.loads(self.editor.toPlainText() or '{}')
            except ValueError:previous={}
            if not isinstance(previous,dict):previous={}
            data=json.loads(json.dumps(data))
            if self.country_combo.currentData():
                for key,value in previous.get('extended',{}).items():
                    if key.startswith('gps.'):data.setdefault('extended',{})[key]=value
            for key in ('operator.name','operator.numeric'):
                if key in previous.get('identity',{}):data.setdefault('identity',{})[key]=previous['identity'][key]
            brand=data.get('build',{}).get('brand') or data.get('extended',{}).get('hardware.brand')
            if brand and hasattr(self,'brand_combo'):
                self.brand_combo.blockSignals(True);self.brand_combo.setCurrentText(brand);self.brand_combo.blockSignals(False)
            self.editor.setPlainText(json.dumps(data, ensure_ascii=False, indent=2))

    def fill_sim_presets(self, region=None):
        self.sim_combo.blockSignals(True);self.sim_combo.clear();self.sim_combo.addItem('Current',None)
        for r in ([region] if region else self.regions):
            for carrier in r['carriers']:
                self.sim_combo.addItem(carrier['name']+' · '+carrier['numeric'],carrier)
        self.sim_combo.blockSignals(False)

    def sync_region_controls(self, data):
        ext=data.get('extended',{});region=None
        if ext.get('gps.enabled')=='true':
            region=next((r for r in self.regions if r['latitude']==ext.get('gps.latitude') and r['longitude']==ext.get('gps.longitude')),None)
        self.country_combo.blockSignals(True)
        self.country_combo.setCurrentIndex(next((i for i in range(1,self.country_combo.count()) if self.country_combo.itemData(i)==region),0))
        self.country_combo.blockSignals(False);self.fill_sim_presets(region)
        identity=data.get('identity',{})
        for i in range(1,self.sim_combo.count()):
            carrier=self.sim_combo.itemData(i)
            if carrier['numeric']==identity.get('operator.numeric') and carrier['name']==identity.get('operator.name'):
                self.sim_combo.setCurrentIndex(i);break
        else:
            if identity.get('operator.name'):self.sim_combo.setEditText(identity['operator.name'])

    def country_selected(self, *_):
        try:data=validate(json.loads(self.editor.toPlainText()))
        except (ValueError,TypeError) as exc:self.failure(exc);return
        region=self.country_combo.currentData()
        ext=data.setdefault('extended',{})
        if region:
            ext.update({'gps.enabled':'true','gps.latitude':region['latitude'],'gps.longitude':region['longitude']})
            # A changed country must not silently retain a carrier from another region.
            identity=data.setdefault('identity',{})
            if not any(c['numeric']==identity.get('operator.numeric') for c in region['carriers']):
                for key in ('operator.name','operator.numeric'):identity.pop(key,None)
        else:
            ext['gps.enabled']='false'
        self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))

    def sim_selected(self, *_):
        try:data=validate(json.loads(self.editor.toPlainText()))
        except (ValueError,TypeError) as exc:self.failure(exc);return
        identity=data.setdefault('identity',{})
        carrier=self.sim_combo.currentData()
        if carrier and self.sim_combo.currentText()==self.sim_combo.itemText(self.sim_combo.currentIndex()):
            identity.update({'operator.name':carrier['name'],'operator.numeric':carrier['numeric']})
        else:
            text=self.sim_combo.currentText().strip()
            for key in ('operator.name','operator.numeric'):identity.pop(key,None)
            if text and text!='Current':identity['operator.name']=text
        self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))

    def random_region_choices(self):
        import random
        rng=random.SystemRandom()
        if self.random_country.isChecked():
            self.country_combo.setCurrentIndex(rng.randrange(1,self.country_combo.count()));self.country_selected()
        if self.random_sim.isChecked() and self.sim_combo.count()>1:
            self.sim_combo.setCurrentIndex(rng.randrange(1,self.sim_combo.count()));self.sim_selected()

    def import_catalog(self):
        name = QFileDialog.getOpenFileName(self, 'Danh mục model người dùng cung cấp', '', 'Danh mục (*.json *.properties *.jar)')[0]
        if name:
            try:
                entries = import_catalog(name)
                if not entries: raise ValueError('Danh mục trống')
                if hasattr(self,'all_catalog'):
                    self.all_catalog=entries
                    self.brand_combo.blockSignals(True);self.brand_combo.clear();self.brand_combo.addItem('All')
                    self.brand_combo.addItems(sorted({item.get('build',{}).get('brand') or item.get('extended',{}).get('hardware.brand','') for item in entries}-{''}))
                    self.brand_combo.blockSignals(False)
                self.catalog.clear()
                for item in entries:self.catalog.addItem(item.get('build',{}).get('model') or item.get('extended',{}).get('hardware.model') or item.get('name','Hồ sơ'),item)
                (self.root/'user-catalog.json').write_text(json.dumps(entries,ensure_ascii=False,indent=2),encoding='utf-8')
                self.log.appendPlainText(f'Đã nhập {len(entries)} hồ sơ. Hardware reference không tự tạo manufacturer/device/fingerprint; xem preview trước khi ghi.')
            except Exception as exc: self.failure(exc)

    def save_profile(self):
        try:
            data = validate(json.loads(self.editor.toPlainText()))
            name = QFileDialog.getSaveFileName(self, 'Lưu hồ sơ', 'profile.json', 'JSON (*.json)')[0]
            if name: Path(name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception as exc: self.failure(exc)

    def random_profile(self):
        try: self.editor.setPlainText(json.dumps(randomize(json.loads(self.editor.toPlainText())), ensure_ascii=False, indent=2))
        except Exception as exc: self.failure(exc)

    def random_model(self):
        import random
        from .selection import changeable
        choices=[i for i in range(self.catalog.count()) if changeable(self.catalog.itemData(i))]
        if choices:
            self.catalog.setCurrentIndex(random.SystemRandom().choice(choices))
            self.select_catalog(self.catalog.currentIndex())
            self.random_profile()
        else:self.failure('Không có model đủ hồ sơ để Random; chọn All hoặc hồ sơ đầy đủ.')

    def job_profile(self, base):
        from .selection import choose_profile
        models=self.all_catalog if self.random_brand.isChecked() else [self.catalog.itemData(i) for i in range(self.catalog.count())]
        region=self.country_combo.currentData()
        return choose_profile(base,models,self.regions,model=self.random_brand.isChecked() or self.random_model_choice.isChecked(),
            country=self.random_country.isChecked(),sim=self.random_sim.isChecked(),region_code=region['code'] if region else None)

    def enqueue(self, action, folder=None):
        try:
            if self.worker and self.worker.isRunning(): raise ValueError('Đợi tác vụ hiện tại hoàn tất trước khi thêm tác vụ mới')
            serials = self.selected()
            payload = {'packages': [p.strip() for p in self.packages.toPlainText().splitlines() if p.strip()],
                       'partitions': self.partitions.text().split(), 'folder': folder, 'apk': getattr(self,'pending_apk',None),'package':getattr(self,'pending_package',None)}
            if action.endswith('-restore') or action in ('apps-rollback','apps-verify','partitions-verify','install-backup-apk'):
                if len(serials)!=1:raise ValueError('Chọn đúng một máy nguồn để khôi phục/kiểm tra backup')
            if action == 'change' and self.backup_option.currentIndex() == 1: action = 'backup-change'
            if action in ('change', 'backup-change'):
                if self.catalog.isEditable() and self.catalog.currentText()!=self.catalog.itemText(self.catalog.currentIndex()):
                    raise ValueError('Chọn hồ sơ từ danh sách gợi ý trước khi đổi; gõ tên chỉ để tìm kiếm')
                payload['profile'] = validate(json.loads(self.editor.toPlainText()))
            planned=[]
            for serial in serials:
                entry=json.loads(json.dumps(payload))
                if action in ('change','backup-change') and any(c.isChecked() for c in (self.random_brand,self.random_model_choice,self.random_country,self.random_sim)):
                    entry['profile']=self.job_profile(payload['profile'])
                planned.append(Job(serial,action,entry))
            if (action=='apps-backup' or (action=='backup-change' and self.backup_option.currentIndex()==1)) and not payload['packages']:
                raise ValueError('Chọn ít nhất một ứng dụng trong tab Sao lưu & Khôi phục')
            if action=='partitions-backup' and not payload['partitions']: raise ValueError('Chọn ít nhất một phân vùng')
            if action not in ('inspect', 'apps','verify','backup-integrity'):
                message = self.ACTION_NAMES.get(action,action)+'\nMáy: '+', '.join(serials)+'\nMáy có thể khởi động lại.'
                if action == 'install-apk': message += '\nAPK: '+str(payload['apk'])+'\nAndroid kiểm tra chữ ký; có thể cập nhật app đã cài.'
                if action=='install-backup-apk':message+='\nApp: '+str(payload['package'])+'\nChỉ cài khi app chưa có; gồm base và toàn bộ APK split.'
                if action == 'apps-rollback': message += '\nThay dữ liệu app bằng safety backup của lần restore trước.\n'+str(folder)
                if action.endswith('restore'):
                    message += '\nRestore thay thế dữ liệu/phân vùng trong backup đã chọn.\n'+str(folder)
                    # The confirmation shows metadata only. Large archive hashes
                    # are checked by the worker before any restore writes.
                    manifest=json.loads((Path(folder)/'manifest.json').read_text(encoding='utf-8'))
                    if manifest.get('serial')!=serials[0] or manifest.get('status')!='complete':
                        raise ValueError('Bản sao chưa hoàn tất hoặc không thuộc máy đã chọn')
                    message += '\nNội dung: '+', '.join(str(x) for x in manifest.get('partitions',manifest.get('packages',[])))
                    if action=='apps-restore':message+='\nApp: '+', '.join(m['package'] for m in manifest.get('apps',[]))+'\nSao lưu dữ liệu hiện tại trước khi thay thế.'
                    if action=='partitions-restore':message+='\nData không bao gồm bộ nhớ dùng chung. Không thể dừng cưỡng bức khi đang ghi.'
                elif action in ('change', 'backup-change'):
                    message += '\nGhi hồ sơ đã xem trước, không Format Data.'
                    profile=planned[0].payload['profile'];identity=profile.get('identity',{});ext=profile.get('extended',{})
                    message += '\nModel: '+profile.get('build',{}).get('model',ext.get('hardware.model','Current'))
                    if identity.get('operator.name'):message += '\nSIM: '+identity['operator.name']+' / '+identity.get('operator.numeric','Current')
                    if ext.get('gps.enabled')=='true':message += '\nGPS: '+ext['gps.latitude']+', '+ext['gps.longitude']
                    if any(j.payload['profile']!=payload['profile'] for j in planned):
                        message += '\n\nHồ sơ Random sẽ ghi:'
                        for j in planned:
                            v=j.payload['profile'];e=v.get('extended',{});i=v.get('identity',{})
                            message+='\n'+j.serial+': '+v.get('build',{}).get('model','Current')+' · '+i.get('operator.name','Current')+' / '+i.get('operator.numeric','Current')
                            if e.get('gps.enabled')=='true':message+=' · GPS '+e['gps.latitude']+', '+e['gps.longitude']
                if QMessageBox.question(self, 'Xác nhận tác vụ', message) != QMessageBox.StandardButton.Yes: return
            for job in planned:self.queue.add(job)
            self.log.appendPlainText(f'Đã thêm {action}: {len(serials)} máy. Bấm Chạy hàng đợi.')
            self.status_label.setText(f'{len(self.queue.jobs)} tác vụ đang chờ')
            self.update_pending()
        except Exception as exc: self.failure(exc)

    def start_queue(self):
        if self.worker and self.worker.isRunning(): return
        if not self.queue.jobs: self.status_label.setText('Thêm tác vụ trước khi bấm Bắt đầu'); return
        try:
            self.run_result_start=len(self.queue.results)
            self.mirrors.stop_all(); self.render_device_cards()
            # Journal follows the chosen backup root, while device locks are global.
            if self.queue.journal:self.queue.move_journal(Path(self.backup_root.text())/'Queue'/self.queue.journal.name)
            self.worker = Worker(self.queue, self.service()); self.worker.message.connect(self.worker_message)
            self.worker.finished.connect(self.finished); self.progress.setRange(0, 0); self.status_label.setText('Đang thực hiện…'); self.worker.start()
            self.progress.show()
            for key,item in self.controls.items():
                if key not in ('cancel','log','help'):item.setEnabled(False)
            self.tabs.setEnabled(False);self.device_holder.setEnabled(False)
        except Exception as exc: self.failure(exc)

    def worker_message(self, message):
        self.log.appendPlainText(message)
        for token,caption in [('reboot TWRP','Đang vào chế độ bảo trì…'),
            ('Ghi + readback','Đang áp dụng và kiểm tra cấu hình…'),
            ('reboot Android','Đang khởi động lại điện thoại…'),
            ('chờ boot/Home','Đang chờ điện thoại sẵn sàng…'),
            ('Probe ','Đang đo thông tin trên máy…'),('Thu CE/DE','Đang sao lưu dữ liệu ứng dụng…')]:
            if token in message:
                self.status_label.setText(caption);break
        for token,caption in [('Khôi phục dữ liệu app','Đang khôi phục ứng dụng…'),('Khôi phục phân vùng','Đang khôi phục hệ thống. Chờ ghi xong để dừng.'),('TWRP backup','Đang sao lưu hệ thống…'),('Cold image backup','Đang sao lưu hệ thống…')]:
            if token in message:self.status_label.setText(caption);break

    def finished(self):
        import ast
        self.tabs.setEnabled(True);self.device_holder.setEnabled(True)
        for item in self.controls.values():item.setEnabled(True)
        self.controls['report'].setEnabled(bool(self.latest_report))
        self.progress.setRange(0, 1); self.progress.setValue(1)
        self.progress.hide()
        results=self.queue.results[getattr(self,'run_result_start',0):];failures=[r for r in results if r['status']=='failed']
        self.status_label.setText(f'Có {len(failures)} tác vụ chưa hoàn tất' if failures else f'Hoàn tất {len(results)} tác vụ')
        if failures:
            self.log_panel.show();self.observed_summary.setText('Chưa hoàn tất: '+self.readable_error(failures[-1]['error']))
        for result in results:
            if result['status']=='complete' and result['action'] in ('verify','change','backup-change'):
                try:
                    value=result['result'];folder=ast.literal_eval(value)['report'] if result['action']!='verify' else value
                    self.show_measured_result(folder,result['serial'])
                except (ValueError,KeyError,TypeError,OSError) as exc:self.log.appendPlainText('Không đọc được báo cáo: '+str(exc))
            if result['status']=='complete' and result['action']=='partitions':
                try:
                    layout=ast.literal_eval(result['result'])
                    self.partition_summary.setText('Đã phát hiện: '+', '.join(name.upper() if name=='efs' else name.title() for name in layout))
                    for name,control in self.partition_choices.items():
                        control.setEnabled(name in layout)
                        if name not in layout:control.setChecked(False)
                except (ValueError,SyntaxError,TypeError):pass
        self.update_pending();self.refresh_backups();self.refresh_devices()
        if self.always_view.isChecked(): QTimer.singleShot(200,self.open_finished_mirrors)

    def open_finished_mirrors(self):
        for serial in {r['serial'] for r in self.queue.results[getattr(self,'run_result_start',0):] if r['status']=='complete' and r['action']!='backup-integrity'}:
            try:
                self.mirrors.adb=self.service().adb; self.log.appendPlainText('Always View: '+str(self.mirrors.start(serial)))
            except Exception as exc:self.log.appendPlainText('Không mở mirror: '+str(exc))
        self.render_device_cards()

    def choose_apps(self):
        if self.worker and self.worker.isRunning(): self.failure('Đợi giao dịch hiện tại hoàn tất'); return
        from PySide6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QDialogButtonBox
        try:
            serial=self.selected()[0]; packages=self.service().apps.list(serial)
            chosen=set(self.packages.toPlainText().splitlines())
            dialog=QDialog(self); dialog.setWindowTitle('Chọn app backup — '+serial); dialog.resize(460,520)
            layout=QVBoxLayout(dialog); search=QLineEdit(); search.setPlaceholderText('Tìm package…');layout.addWidget(search)
            listing=QListWidget();layout.addWidget(listing)
            for package in packages:
                item=QListWidgetItem(package); item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if package in chosen else Qt.CheckState.Unchecked); listing.addItem(item)
            def filter_items(value):
                for row in range(listing.count()):listing.item(row).setHidden(value.casefold() not in listing.item(row).text().casefold())
            search.textChanged.connect(filter_items)
            controls=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            controls.accepted.connect(dialog.accept);controls.rejected.connect(dialog.reject);layout.addWidget(controls)
            if dialog.exec()==QDialog.DialogCode.Accepted:
                self.packages.setPlainText('\n'.join(listing.item(row).text() for row in range(listing.count()) if listing.item(row).checkState()==Qt.CheckState.Checked))
        except Exception as exc:self.failure(exc)

    def integrity_selected(self):
        if self.worker and self.worker.isRunning(): return
        row=self.backups.currentRow()
        if row<0:self.failure('Chọn bản backup');return
        serial=self.backups.item(row,6).text(); folder=self.backups.item(row,8).text()
        self.queue.add(Job(serial,'backup-integrity',{'folder':folder}))
        self.log.appendPlainText('Đã thêm kiểm tra SHA-256: '+folder)
        self.status_label.setText(f'{len(self.queue.jobs)} tác vụ đang chờ')
        self.update_pending()

    def rollback_selected(self):
        row=self.backups.currentRow()
        if row<0:self.failure('Chọn bản backup app đã restore để hoàn tác');return
        if self.backups.item(row,4).data(Qt.ItemDataRole.UserRole)!='apps':self.failure('Hoàn tác này dành cho restore app');return
        self.enqueue('apps-rollback',self.backups.item(row,8).text())

    def verify_restored_selected(self):
        row=self.backups.currentRow()
        if row<0:self.failure('Chọn bản backup đã khôi phục');return
        kind=self.backups.item(row,4).data(Qt.ItemDataRole.UserRole)
        self.enqueue({'apps':'apps-verify','partitions':'partitions-verify','profile':'verify'}[kind],self.backups.item(row,8).text())

    def install_backup_selected(self):
        from PySide6.QtWidgets import QInputDialog
        row=self.backups.currentRow()
        if row<0 or self.backups.item(row,4).data(Qt.ItemDataRole.UserRole)!='apps':self.failure('Chọn backup ứng dụng');return
        try:
            folder=Path(self.backups.item(row,8).text())
            record=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
            choices=[m['package'] for m in record.get('apps',[])]
            if not choices:raise ValueError('Backup không có APK')
            package,ok=QInputDialog.getItem(self,'Cài APK từ backup','Ứng dụng',choices,0,False)
            if ok:self.pending_package=package;self.enqueue('install-backup-apk',str(folder))
        except Exception as exc:self.failure(exc)

    def show_queue(self):
        from PySide6.QtWidgets import QDialog
        dialog=QDialog(self);dialog.setWindowTitle('Tác vụ');dialog.resize(680,420)
        layout=QVBoxLayout(dialog);listing=QPlainTextEdit();listing.setReadOnly(True);layout.addWidget(listing)
        rows=[]
        for job in self.queue.jobs:rows.append('Chờ · '+job.serial+' · '+self.ACTION_NAMES.get(job.action,job.action))
        for result in self.queue.results:rows.append(('Hoàn tất' if result['status']=='complete' else 'Chưa hoàn tất')+' · '+result['serial']+' · '+self.ACTION_NAMES.get(result['action'],result['action']))
        for record in JobQueue.interrupted(Path(self.backup_root.text())/'Queue'):
            if self.queue.journal and Path(record['path'])==self.queue.journal:continue
            active=record.get('active')
            if active:rows.append('Cần kiểm tra · '+active['serial']+' · '+self.ACTION_NAMES.get(active['action'],active['action'])+'\n'+record['path'])
            elif record.get('pending'):rows.append('Chưa chạy · '+str(len(record['pending']))+' tác vụ\n'+record['path'])
        listing.setPlainText('\n'.join(rows) or 'Chưa có tác vụ')
        listing.setToolTip('Tác vụ gián đoạn chỉ được ghi nhận; không tự ghi lại khi mở tool.')
        dialog.exec()

    def refresh_backups(self):
        try:
            from datetime import datetime
            rows = sorted(self.service().store.list(),key=lambda row:row['created'],reverse=True); self.backups.setRowCount(len(rows))
            def shown_time(value):
                if not value:return '—'
                try:return datetime.fromisoformat(value).astimezone().strftime('%d/%m/%Y %H:%M')
                except ValueError:return value
            for i, row in enumerate(rows):
                size = sum(f['bytes'] for f in row['files'])
                shown_size = f'{size / 1024**2:.1f} MB' if size >= 1024**2 else f'{size / 1024:.1f} KB'
                name={'profile':'Hồ sơ thiết bị','apps':'Dữ liệu ứng dụng','partitions':'Hệ thống'}.get(row['kind'],row['kind'])
                if row['kind']=='partitions':name+=' · '+', '.join(row.get('partitions',{}))
                values = [name, shown_time(row['created']), shown_time(row.get('last_restore')),
                          str(len(row.get('restores', []))), row['kind'], shown_size, row['serial'], row['status'], row['folder']]
                values[4]={'profile':'Info','apps':'App','partitions':'System'}.get(row['kind'],row['kind'])
                values[7]={'complete':'Hoàn tất','partial':'Thiếu dữ liệu','incomplete':'Chưa hoàn tất','writing':'Đang ghi'}.get(row['status'],row['status'])
                for j, value in enumerate(values): self.backups.setItem(i, j, QTableWidgetItem(value))
                self.backups.item(i,0).setToolTip(Path(row['folder']).name)
                self.backups.item(i,4).setData(Qt.ItemDataRole.UserRole,row['kind'])
                self.backups.item(i,7).setData(Qt.ItemDataRole.UserRole,row['status'])
            self.backup_count.setText(f'Tổng Số: {len(rows)}')
            self.filter_backups(self.backup_search.text())
        except Exception as exc: self.failure(exc)

    def restore_selected(self):
        i = self.backups.currentRow()
        if i < 0: self.failure('Chọn bản backup'); return
        if self.backups.item(i,7).data(Qt.ItemDataRole.UserRole)!='complete':self.failure('Bản sao chưa hoàn tất; không thể khôi phục');return
        self.enqueue(self.backups.item(i, 4).data(Qt.ItemDataRole.UserRole)+'-restore', self.backups.item(i, 8).text())

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.failure('Đợi giao dịch hiện tại hoàn tất; có thể hủy các tác vụ chưa bắt đầu.')
            event.ignore()
        else:
            self.mirrors.stop_all()
            event.accept()


def main():
    app = QApplication(sys.argv)
    font = Path('C:/Windows/Fonts/segoeui.ttf')
    if font.exists(): QFontDatabase.addApplicationFont(str(font))
    app.setFont(QFont('Segoe UI', 10))
    window = Window(); window.show(); return app.exec()


if __name__ == '__main__': raise SystemExit(main())
