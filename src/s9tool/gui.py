from __future__ import annotations
import json
import sys
from pathlib import Path
from PySide6.QtCore import QThread, Signal, Qt, QTimer
from PySide6.QtGui import QFont, QFontDatabase, QAction
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLineEdit, QLabel, QFileDialog, QTabWidget, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QMessageBox, QComboBox, QProgressBar, QMenu)
from .profile import validate, randomize
from .queue import Job, JobQueue
from .service import Service
from .catalog import import_catalog
from .dialogs import MessageDialogs as QMessageBox
from .presentation import describe_error,workflow_text,plan_text,model_label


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
        try: self.queue.run(self.service.execute, self.message.emit,reset_cancel=False)
        except Exception as exc:
            active=self.queue.active
            self.queue.results.append({'serial':active.serial if active else 'PC','action':active.action if active else 'queue',
                'status':'failed','error':'Không thể lưu/chạy hàng đợi: '+str(exc)})
            self.message.emit('Dừng hàng đợi: '+str(exc))
        finally:
            with self.queue.lock:self.queue.active=None
            self.done.emit()


from PySide6.QtWidgets import QCheckBox


class SerialChoice(QCheckBox):
    def hitButton(self, position):
        # The entire serial row is clickable, including its trailing whitespace.
        return self.rect().contains(position)


class Window(QMainWindow):
    def __init__(self, *, auto_connect=True):
        super().__init__()
        self._closing=False
        self._close_requested=False
        self.queue = JobQueue()
        self.worker = None
        self.root = application_root()
        import uuid
        self.queue=JobQueue(self.root/'Backups'/'Queue'/(uuid.uuid4().hex+'.json'))
        self.latest_report = None
        self.remembered_serials=set()
        self.device_profiles = {}
        import os
        self.auto_connect=auto_connect and os.environ.get('HCHANGER_NO_DEVICE_SCAN')!='1'
        self.device_snapshots={};self.device_reader=None;self.active_serial=None;self.recovery_folder=None;self.recovery_serial=None
        self.probe_retry_serials=set()
        self.selection_touched=False;self.last_scan_error=None
        self.remembered_physical=set();self.physical_transports={}
        from .gui_design import build_ui
        build_ui(self)
        self.shared_snapshot=QAction('ROM HChanger',self)
        self.shared_snapshot.setCheckable(True);self.shared_snapshot.setChecked(False)
        self.shared_snapshot.setToolTip('Change và Backup/Restore hồ sơ trên đúng bộ ROM được hỗ trợ; cần khởi động lại và kiểm tra kết quả.')
        self.quiet_change.parent().insertAction(self.quiet_change,self.shared_snapshot)
        from .app_preferences import package_selection,backup_mode
        self.packages.setPlainText('\n'.join(package_selection(self.root)))
        self.backup_option.setCurrentText(backup_mode(self.root))
        self.backup_option.currentTextChanged.connect(self.backup_mode_changed)
        if self.auto_connect:
            from .gui_preferences import restore,FLAGS,CHOICES
            try:restore(self)
            except (OSError,ValueError):self.log.appendPlainText('Chưa áp dụng đủ tùy chọn đã lưu; kiểm tra các lựa chọn trước khi chạy.')
            for key in FLAGS:getattr(self,key).toggled.connect(self.save_general_options)
            for key in CHOICES:getattr(self,key).currentIndexChanged.connect(self.save_general_options)
            self.clear_option.currentIndexChanged.connect(self.save_general_options)
        from .mirror import Mirrors
        from .adb import Adb
        self.mirrors=Mirrors(self.root/'data/scrcpy/scrcpy.exe',Adb(Path(self.adb_path.text()),self.log.appendPlainText),Path(self.backup_root.text())/'Logs',settings_root=self.root)
        self.mirror_timer=QTimer(self); self.mirror_timer.timeout.connect(self.poll_mirrors); self.mirror_timer.start(1000)
        self.discovery_timer=QTimer(self);self.discovery_timer.setInterval(5000)
        self.discovery_timer.timeout.connect(self.request_device_scan)
        if self.auto_connect:
            self.discovery_timer.start();QTimer.singleShot(250,self.request_device_scan)

    def toggle_mirror(self, row):
        if self.guard_busy():return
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

    def configure_sim_mode(self):
        from PySide6.QtWidgets import QInputDialog
        try:
            profile=validate(json.loads(self.editor.toPlainText()))
            choices=['Định danh nhà mạng ảo — áp dụng cả khi không lắp SIM',
                     'Theo trạng thái SIM của ROM — để trống khi khe không có SIM']
            from .runtime_patch import sim_mode
            choice,ok=QInputDialog.getItem(self,'Chế độ nhà mạng','Quy tắc áp dụng và kiểm tra:',
                choices,0 if sim_mode(profile)=='virtual' else 1,False)
            if not ok:return
            mode='virtual' if choice==choices[0] else 'physical'
            if mode=='virtual' and not profile.get('identity',{}).get('operator.numeric'):
                raise ValueError('Chọn nhà mạng và Random Info trước khi bật định danh nhà mạng ảo')
            profile.setdefault('identity',{})['operator.mode']=mode
            if mode=='physical':self.random_sim.setChecked(False)
            self.editor.setPlainText(json.dumps(validate(profile),ensure_ascii=False,indent=2))
            self.device_profiles.clear();self.profile_to_form()
            self.log.appendPlainText('Đã đổi chế độ nhà mạng. Random Info lại trước khi Change nếu đang bật Random.')
        except Exception as exc:self.failure(exc)

    def update_runtime(self):
        try:
            if self.guard_busy(pending=True):return
            serials=self.selected()
            if len(serials)!=1:raise ValueError('Chọn đúng một S9 để cập nhật engine SIM/CPU')
            serial=serials[0];problem=self.unfinished_change(serial)
            if problem:
                self.present_problem(problem,serial=serial)
                if problem.action!='progress':QMessageBox.error(self,problem)
                return
            from .runtime_patch import manifest,confirmation
            patch=manifest()
            message=('Máy: '+serial+'\n\nCập nhật hai thư viện Android để áp dụng nhà mạng ảo và đọc CPU qua NIO/stream.\n'
                +'\n'.join('/system/'+item['target'] for item in patch['files'])
                +'\n\nHChanger kiểm tra hash nguồn, tạo snapshot hai thư viện và cấu hình trước khi ghi, rồi khởi động lại.'
                +'\nBản vá này chưa được xác minh khởi động và API trên thiết bị.'
                +'\nNếu máy không vào Android, cần vào TWRP để khôi phục snapshot.'
                +'\n\nDữ liệu ứng dụng không nằm trong phạm vi cập nhật này.')
            if QMessageBox.question(self,'Cập nhật engine SIM/CPU',message)!=QMessageBox.StandardButton.Yes:return
            self.queue.add(Job(serial,'runtime-install',{'runtime_confirmation':confirmation()}))
            self.update_pending();self.start_queue()
        except Exception as exc:self.failure(exc)

    def save_user_paths(self):
        try:
            from .app_preferences import save_backup_root
            save_backup_root(self.root,self.backup_root.text())
        except Exception as exc:self.log.appendPlainText('Chưa lưu được thư mục sao lưu: '+str(exc))

    def save_quiet_preference(self, checked):
        try:
            from .app_preferences import save_quiet_change
            save_quiet_change(self.root,checked)
        except Exception as exc:self.log.appendPlainText('Chưa lưu được tùy chọn âm/rung: '+str(exc))

    def run_installer(self, mode):
        from PySide6.QtWidgets import QInputDialog
        from .installer import InstallerBundle, MODE_LABELS
        try:
            if self.guard_busy(pending=True):return
            serials = [] if mode == 'Validate' else self.selected()
            if mode != 'Validate' and len(serials) != 1:
                raise ValueError('Chọn đúng một S9; bộ cài yêu cầu chỉ kết nối một máy USB')
            chosen = QFileDialog.getExistingDirectory(self, 'Chọn bộ cài EXP1 chứa BoCai và SHA256SUMS.json',
                str(getattr(self, 'installer_bundle', self.root.parent.parent)))
            if not chosen:
                return
            bundle = InstallerBundle(chosen)
            bundle.preflight()
            payload = {'bundle': str(bundle.root), 'mode': mode}
            if mode in ('CleanInstall', 'ResumeInstall'):
                message = ('Cài sạch sẽ xóa ứng dụng, cấu hình, ảnh và toàn bộ bộ nhớ trong.\n'
                           if mode == 'CleanInstall' else
                           'Chỉ tiếp tục checkpoint Format Data thành công, chưa flash. Không format lại.\n')
                text, ok = QInputDialog.getText(self, MODE_LABELS[mode], message +
                    'Máy: ' + serials[0] + '\nNhập CAI-EXP1 để xác nhận cài ROM:')
                if not ok:
                    return
                if text != 'CAI-EXP1':
                    raise ValueError('Chưa nhập đúng CAI-EXP1; chưa chạy bộ cài')
                payload['install_confirmation'] = text
                if mode == 'CleanInstall':
                    text, ok = QInputDialog.getText(self, 'Xác nhận XÓA DỮ LIỆU',
                        'Máy: ' + serials[0] + '\nĐã sao lưu dữ liệu cần giữ. Nhập FORMAT-DATA:')
                    if not ok:
                        return
                    if text != 'FORMAT-DATA':
                        raise ValueError('Chưa nhập đúng FORMAT-DATA; chưa chạy bộ cài')
                    payload['format_confirmation'] = text
            elif mode != 'Validate':
                message = MODE_LABELS[mode] + '\nMáy: ' + serials[0]
                if mode == 'Home':
                    message += '\nSửa trạng thái thiết lập, tắt Setup Wizard user 0 và mở Launcher.'
                if QMessageBox.question(self, 'Bộ cài ROM EXP1', message) != QMessageBox.StandardButton.Yes:
                    return
            self.installer_bundle = bundle.root
            self.queue.add(Job(serials[0] if serials else 'bundle-validation', 'rom-installer', payload))
            self.log_panel.show()
            self.start_queue()
        except Exception as exc:
            self.failure(exc)

    def show_help(self):
        QMessageBox.information(self, 'Hướng dẫn HChanger',
            'Chọn Brand / Model, rồi dùng icon trên máy.\n'
            'Random · Change · View · Backup & Change · Restore · APK\n'
            'Máy đang kết nối: thông tin đọc qua ADB.\nThông tin sẽ áp dụng: hồ sơ đang xem trước.\n'
            'Options → Tools → Kiểm tra thông tin để đo trên máy.\n'
            'Backup & Restore: chuột phải bản sao để khôi phục.')

    def filter_models(self, brand):
        self.catalog.blockSignals(True)
        self.catalog.clear()
        for data in self.all_catalog:
            ext=data.get('extended',{});build=data.get('build',{})
            if brand not in ('All','Tất cả') and (build.get('brand') or ext.get('hardware.brand'))!=brand:continue
            self.catalog.addItem(model_label(data),data)
        self.catalog.blockSignals(False)
        if self.catalog.count():self.select_catalog(0)

    def device_card_click(self, row, action):
        if action not in (None,'mirror') and not self.can_run_immediately():return
        count=len(self.queue.jobs)
        self.device_card_action(row,action)
        if action not in (None,'mirror') and len(self.queue.jobs)>count:self.start_queue()

    def new_backup(self):
        from PySide6.QtWidgets import QInputDialog
        if not self.can_run_immediately():return
        try:
            self.selected()
            labels=['Chỉ Info / hồ sơ máy','Ứng dụng đã chọn (APK + dữ liệu riêng)','Data qua TWRP (không gồm ảnh / bộ nhớ chung)']
            choice,ok=QInputDialog.getItem(self,'Tạo bản sao','Chọn phạm vi sao lưu:',labels,0,False)
            if not ok:return
            action=['profile-backup','apps-backup','partitions-backup'][labels.index(choice)]
            if action=='apps-backup' and not self.choose_apps():return
            if action=='partitions-backup':
                choice,ok=QInputDialog.getItem(self,'Sao lưu phân vùng','Chọn phạm vi:',
                    ['Data','Các phân vùng đã chọn trong Settings'],0,False)
                if not ok:return
                if choice=='Data':
                    for name,check in self.partition_choices.items():check.setChecked(name=='data')
            self.run_now(action)
        except Exception as exc:self.failure(exc)

    def restore_now(self):
        if not self.can_run_immediately():return
        count=len(self.queue.jobs);self.restore_selected()
        if len(self.queue.jobs)>count:self.start_queue()

    def sync_menu_controls(self):
        for action,button in self.menu_controls:action.setEnabled(button.isEnabled())

    def invalidate_random_preview(self,*_):
        self.device_profiles.clear()
        if hasattr(self,'preview_state'):self.preview_state.setText('Lựa chọn đã đổi · bấm Random Info để tạo lại')

    def tab_changed(self,index):
        if index==1:self.refresh_backups()
        self.refresh_context_actions()

    def refresh_context_actions(self):
        row=self.backups.currentRow()
        item=self.backups.item(row,7) if row>=0 else None
        restorable=bool(item and item.data(Qt.ItemDataRole.UserRole)=='complete')
        if 'restore_now' in self.controls:self.controls['restore_now'].setEnabled(restorable)
        if hasattr(self,'mirrors'):self.render_device_cards()

    def reflow_device_actions(self):
        from PySide6.QtWidgets import QGridLayout
        for layout in self.device_holder.findChildren(QGridLayout):
            if layout.objectName()!='deviceActions':continue
            card=layout.parentWidget()
            columns=6 if card and card.width()>=286 else 3
            buttons=[]
            while layout.count():buttons.append(layout.takeAt(0).widget())
            for index,button in enumerate(buttons):layout.addWidget(button,index//columns,index%columns)

    def backup_context_menu(self, point):
        from PySide6.QtWidgets import QMenu
        index=self.backups.indexAt(point)
        if not index.isValid():return
        self.backups.selectRow(index.row())
        menu=QMenu(self)
        def execute(handler):
            if not self.can_run_immediately():return
            count=len(self.queue.jobs);handler()
            if len(self.queue.jobs)>count:self.start_queue()
        status=self.backups.item(index.row(),7)
        complete=bool(status and status.data(Qt.ItemDataRole.UserRole)=='complete')
        menu.addAction('Restore',lambda:execute(self.restore_selected)).setEnabled(complete)
        menu.addAction('Verify',lambda:execute(self.integrity_selected))
        kind=self.backups.item(index.row(),4).data(Qt.ItemDataRole.UserRole)
        if complete and kind in ('apps','profile','partitions'):
            if kind=='apps':menu.addAction('Undo Restore',lambda:execute(self.rollback_selected))
            menu.addAction('Kiểm tra sau khôi phục',lambda:execute(self.verify_restored_selected))
        if complete and kind=='apps':
            menu.addAction('Cài APK từ backup',lambda:execute(self.install_backup_selected))
        if kind=='session':
            try:
                from .session_recovery import eligible
                eligible(self.backups.item(index.row(),8).text())
                menu.addAction('Tiếp tục sau lỗi kiểm tra Restore',lambda:execute(lambda:self.enqueue('session-resume',self.backups.item(self.backups.currentRow(),8).text())))
            except (OSError,ValueError):pass
            try:
                from .session_recovery import safety_info
                safety_info(self.backups.item(index.row(),8).text())
                menu.addAction('Khôi phục bản an toàn trước Restore',lambda:execute(lambda:self.enqueue('session-undo',self.backups.item(self.backups.currentRow(),8).text())))
            except (OSError,ValueError):pass
            menu.addAction('Đổi tên',self.rename_backup_selected)
            menu.addAction('Xóa tạm thời',lambda:self.delete_backup_selected(False))
            menu.addAction('Vĩnh viễn',lambda:self.delete_backup_selected(True))
        menu.addAction('Open Folder',self.open_backup_folder)
        menu.exec(self.backups.viewport().mapToGlobal(point))

    ACTION_NAMES = {'quality-check':'Kiểm tra kết quả','wifi-settings':'Cài đặt Wi-Fi Android','wifi-connect':'Kết nối Wi-Fi','session-resume':'Tiếp tục kiểm tra Restore','session-undo':'Khôi phục bản an toàn trước Restore','post-boot':'Hoàn tất thiết lập Android, ngôn ngữ và múi giờ','quiet-restore':'Khôi phục âm và rung trước Change',
                    'change':'Đổi thông tin', 'backup-change':'Backup & Change',
        'runtime-install':'Cập nhật engine SIM/CPU',
        'pchanger-import':'Nhập backup Pchanger trên PC',
        'profile-backup':'Sao lưu hồ sơ', 'profile-restore':'Khôi phục hồ sơ',
        'apps-backup':'Sao lưu ứng dụng', 'apps-restore':'Khôi phục ứng dụng', 'session-restore':'Khôi phục bản sao',
        'apps-rollback':'Hoàn tác khôi phục ứng dụng', 'backup-integrity':'Kiểm tra bản sao',
        'partitions':'Kiểm tra hỗ trợ TWRP', 'partitions-backup':'Sao lưu hệ thống',
        'partitions-restore':'Khôi phục hệ thống', 'verify':'Kiểm tra thông tin', 'install-apk':'Cài ứng dụng',
        'apps-verify':'Kiểm tra app sau khôi phục','partitions-verify':'Kiểm tra máy sau khôi phục',
        'install-backup-apk':'Cài APK từ backup', 'rom-installer':'Bộ cài ROM EXP1'}

    def update_pending(self):
        names=[self.ACTION_NAMES.get(j.action,j.action)+' · '+j.serial for j in self.queue.jobs]
        self.pending_summary.setText(str(len(names))+' tác vụ chờ' if names else 'Hàng đợi trống')
        if hasattr(self,'responsive_shell'):self.controls['run'].setVisible(bool(names))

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
        if self.latest_report:
            try:
                from .report_html import readable_report_path
                path=readable_report_path(self.latest_report)
                if path.is_file():QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))
            except (OSError,ValueError,TypeError,KeyError) as exc:self.failure(exc)

    def show_measured_result(self, folder, serial):
        path=Path(folder)/'report.json'
        if not path.exists(): return
        data=json.loads(path.read_text(encoding='utf-8')); sample=(data.get('samples') or [{}])[-1]
        if data.get('status')=='complete' and all(c.get('status')=='match' for c in data.get('checks',[])):
            if (self.physical_serial(serial) in self.probe_retry_serials and
                    self.notice_title.text()=='Chưa đo xong bằng Probe'):
                self.notice.hide()
            self.probe_retry_serials.discard(self.physical_serial(serial))
            self.current_probe_button.setText('Kiểm tra bằng Probe')
        build=sample.get('build',{})
        self.observed_summary.setText(f'Máy: {serial}\nModel: {build.get("model","—")} · Hãng: {build.get("brand","—")}\n'
            f'Product: {build.get("product","—")} · Android: {build.get("release","—")}\n'
            f'RAM: {sample.get("memoryTotal",0)/1024**3:.1f} GB · GPU: {sample.get("gpuRenderer","—")}\n'
            f'Màn hình: {sample.get("width","—")} × {sample.get("height","—")} · DPI: {sample.get("dpi","—")}\n'
            'Đây là kết quả đo qua API ứng dụng; xem báo cáo để đối chiếu trước/sau.')
        self.latest_report=Path(folder)/('comparison.html' if (Path(folder)/'comparison.html').exists() else 'report.html')
        self.controls['report'].setEnabled(True)
        if serial in self.device_snapshots:
            self.device_snapshots[serial].update(model=build.get('model','—'),brand=build.get('brand','—'),
                product=build.get('product','—'),fingerprint=build.get('fingerprint','—'),version='Android '+build.get('release','—'))
            self.update_connected_panel()

    def toggle_log(self):
        if self.log_panel.isVisible():self.log_panel.hide()
        else:self.show_log()

    def show_log(self):
        from .window_placement import fit_window
        self.log_panel.show();fit_window(self.log_panel,owner=self)
        self.log_panel.raise_();self.log_panel.activateWindow()

    def open_logs_folder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        try:
            folder=Path(self.backup_root.text()).resolve()/'Logs';folder.mkdir(parents=True,exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                raise OSError('Chưa mở được thư mục log. Đường dẫn: '+str(folder))
        except (ValueError,OSError) as exc:self.failure(exc)

    def export_log(self):
        name=QFileDialog.getSaveFileName(self,'Lưu log phiên hiện tại','HChanger-log.txt','Log (*.txt *.log)')[0]
        if not name:return
        try:
            Path(name).write_text(self.log.toPlainText()+'\n',encoding='utf-8')
            self.log.appendPlainText('Đã lưu log phiên hiện tại: '+name)
        except (ValueError,OSError) as exc:self.failure(exc)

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
                # Keep Qt ownership until DeferredDelete. Detaching a card that
                # owns Python signal closures can race native widget teardown.
                widget.deleteLater()
        self.device_cards.addWidget(self.empty_devices)
        for row in range(self.devices.rowCount()):
            serial = self.devices.item(row, 1).text()
            state = self.devices.item(row, 2).text()
            frame = QFrame(); frame.setObjectName('deviceCard');frame.setMinimumHeight(112);layout = QVBoxLayout(frame);layout.setContentsMargins(12,12,12,12);layout.setSpacing(8)
            snapshot=self.device_snapshots.get(serial,{})
            choice = SerialChoice(snapshot.get('device_key') or serial); choice.setChecked(self.devices.item(row, 0).checkState() == Qt.CheckState.Checked)
            choice.setToolTip('Key Pchanger: '+snapshot.get('device_key','—')+'\nADB hiện tại: '+serial+'\nSerial recovery gốc: '+snapshot.get('recovery_serial','—'))
            choice.setObjectName('select_'+serial)
            choice.setStyleSheet('QCheckBox{color:#dbe4fa;font-size:12px;font-weight:600;}')
            choice.toggled.connect(lambda checked, r=row, card=frame: self.set_card_selection(r, checked, card))
            title_row=QHBoxLayout();title_row.addWidget(choice,1);title_row.addWidget(label({'device':'Đã kết nối','recovery':'TWRP','unauthorized':'Chờ cho phép','offline':'Mất kết nối'}.get(state,state),'deviceStatus'));layout.addLayout(title_row)
            snapshot=self.device_snapshots.get(serial,{})
            model=label(snapshot.get('model') or self.devices.item(row,3).text() or 'Đang đọc thông tin…','muted')
            model.setWordWrap(True);layout.addWidget(model)
            actions = QGridLayout();actions.setObjectName('deviceActions');actions.setSpacing(6)
            for title, action, filename in [('Random Info',None,'shuffle.svg'),('Change Info','change','change.svg'),('View Phone','mirror','mirror.svg'),('Backup & Change','backup-change','backup.svg'),('Restore','restore-tab','restore.svg'),('Install APK / XAPK','install-apk','apk.svg'),('Wi-Fi · bấm phải để cấu hình','wifi-connect','wifi.svg')]:
                control = button('', lambda _, r=row, a=action: self.device_card_click(r, a), 'cardAction')
                control.setProperty('role','deviceAction')
                control.setFixedSize(40,40); control.setIcon(QIcon(str(self.root/'data/ui'/filename)));control.setIconSize(QSize(22,20)); control.setToolTip('Tắt mirror' if action=='mirror' and self.mirrors.running(serial) else title); control.setAccessibleName(title)
                control.setObjectName('device_'+str(action)+'_'+serial)
                control.setEnabled(state == 'device' if action in ('mirror','install-apk','wifi-connect') else state in ('device','recovery'))
                if action=='wifi-connect':
                    control.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                    control.customContextMenuRequested.connect(lambda _,s=serial:self.wifi_menu(s))
                if snapshot.get('emulator') or snapshot.get('supported') is False:
                    from .device_identity import change_disabled_reason
                    control.setEnabled(False);control.setToolTip(change_disabled_reason(snapshot))
                if action in (None,'change') and self.tabs.currentIndex()!=0:control.setEnabled(False)
                if action=='restore-tab':
                    selected_row=self.backups.currentRow()
                    selected_item=self.backups.item(selected_row,7) if selected_row>=0 else None
                    control.setEnabled(bool(state in ('device','recovery') and self.tabs.currentIndex()==1 and selected_item and selected_item.data(Qt.ItemDataRole.UserRole)=='complete' and not snapshot.get('emulator') and snapshot.get('supported') is not False))
                if action == 'later': control.setToolTip(title + ' — thuộc giai đoạn sau')
                index=actions.count();columns=6 if self.device_holder.width()>=306 else 3
                actions.addWidget(control,index//columns,index%columns)
            layout.addLayout(actions)
            frame.setProperty('selected',choice.isChecked()); self.device_cards.addWidget(frame)
        self.device_cards.addStretch()

    def set_card_selection(self, row, checked, card):
        self.selection_touched=True
        self.devices.item(row, 0).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        serial=self.devices.item(row,1).text()
        physical=self.device_snapshots.get(serial,{}).get('physical_serial')
        if checked:self.remembered_serials.add(serial)
        else:self.remembered_serials.discard(serial)
        if physical:
            if checked:self.remembered_physical.add(physical)
            else:
                self.remembered_physical.discard(physical)
                self.remembered_serials.difference_update(self.physical_transports.get(physical,set()))
        card.setProperty('selected', checked)
        card.style().unpolish(card); card.style().polish(card)
        if checked:self.active_serial=serial
        elif self.active_serial==serial:self.active_serial=None
        self.update_connected_panel()

    def device_card_action(self, row, action):
        if action == 'mirror': self.toggle_mirror(row); return
        if action=='wifi-connect':
            from .wifi_store import WifiStore
            physical=self.device_snapshots.get(self.devices.item(row,1).text(),{}).get('physical_serial') or self.devices.item(row,1).text()
            try:saved=WifiStore(self.root).load(physical)
            except (ValueError,OSError) as exc:
                self.failure(exc);return
            if not saved:
                if not self.configure_wifi(self.devices.item(row,1).text()):return
                if getattr(self,'wifi_connect_requested',False):return
        if action == 'install-apk':
            if self.guard_busy():return
            name=QFileDialog.getOpenFileName(self,'Chọn APK / XAPK cài lên S9','','Ứng dụng (*.apk *.xapk)')[0]
            if not name:return
            self.pending_apk=name
        if action is None:
            self.random_info([self.devices.item(row,1).text()]); self.tabs.setCurrentIndex(0); return
        if action == 'restore-tab':
            if self.tabs.currentIndex()!=1:
                self.devices.item(row,0).setCheckState(Qt.CheckState.Checked);self.tabs.setCurrentIndex(1);return
            prior=[self.devices.item(r,0).checkState() for r in range(self.devices.rowCount())]
            try:
                for r in range(self.devices.rowCount()):self.devices.item(r,0).setCheckState(Qt.CheckState.Checked if r==row else Qt.CheckState.Unchecked)
                self.restore_selected()
            finally:
                for r,value in enumerate(prior):self.devices.item(r,0).setCheckState(value)
            return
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
            if hasattr(self,'cookie_export_action'):
                self.cookie_export_action.blockSignals(True);self.cookie_export_action.setChecked(bool(data.get('cookies')));self.cookie_export_action.blockSignals(False)
            if hasattr(self,'clear_option'):
                self.clear_option.blockSignals(True)
                self.clear_option.setCurrentIndex(max(0,self.clear_option.findData(data.get('cleanup',{}).get('mode','none'))))
                self.clear_option.blockSignals(False)
            for attr, checked in (('google_toggle',data.get('workflow',{}).get('google')=='disable'),
                                  ('auto_install',bool(data.get('workflow',{}).get('install_apks')))):
                control=getattr(self,attr,None)
                if control:
                    control.blockSignals(True);control.setChecked(checked);control.blockSignals(False)
            self.gps_enabled.setChecked(ext.get('gps.enabled') == 'true')
            self.latitude.setText(ext.get('gps.latitude', ''))
            self.longitude.setText(ext.get('gps.longitude', ''))
            if hasattr(self,'province_combo'):
                self.province_combo.blockSignals(True)
                self.province_combo.setCurrentIndex(max(0,self.province_combo.findData(ext.get('gps.province'))))
                self.province_combo.blockSignals(False)
            self.fingerprint.setText(data.get('build', {}).get('fingerprint', ''))
            self.sync_region_controls(data)
            build = data.get('build', {})
            brand=build.get('brand') or ext.get('hardware.brand')
            if brand and hasattr(self,'brand_combo'):
                self.brand_combo.blockSignals(True)
                if self.brand_combo.findText(brand)<0:self.brand_combo.addItem(brand)
                self.brand_combo.setCurrentText(brand);self.brand_combo.blockSignals(False)
            model=build.get('model') or ext.get('hardware.model')
            if brand and model:
                matches=[p for p in self.all_catalog if (p.get('build',{}).get('brand') or p.get('extended',{}).get('hardware.brand'))==brand]
                index=next((i for i,p in enumerate(matches) if (p.get('build',{}).get('model') or p.get('extended',{}).get('hardware.model'))==model),None)
                if index is None:index=len(matches);matches.append(data)
                self.catalog.blockSignals(True);self.catalog.clear()
                for profile in matches:self.catalog.addItem(model_label(profile),profile)
                self.catalog.setCurrentIndex(index);self.catalog.blockSignals(False)
            self.catalog.setToolTip(self.catalog.currentText())
            if self.catalog.lineEdit():self.catalog.lineEdit().setCursorPosition(0)
            self.info_fields['Model'].setText(build.get('model') or ext.get('hardware.model') or 'Giữ nguyên')
            self.info_fields['Brand'].setText(build.get('brand') or ext.get('hardware.brand') or 'Giữ nguyên')
            self.info_fields['RAM'].setText(f'{int(ext.get("memory.totalBytes",0))/1024**3:g} GB' if ext.get('memory.enabled')=='true' else 'Giữ nguyên')
            self.info_fields['GPU'].setText(data.get('identity',{}).get('gpu.renderer') or 'Giữ nguyên')
            self.info_fields['CPU'].setText(ext.get('cpu.coreCount','—')+' lõi' if ext.get('cpu.enabled')=='true' else 'Giữ CPU thật của S9')
            self.info_fields['Display'].setText(f'{ext.get("display.width","—")} × {ext.get("display.height","—")} · DPI {ext.get("display.dpi","—")}' if ext.get('display.enabled')=='true' else 'Giữ nguyên')
            self.info_fields['Version'].setText(data.get('pchanger',{}).get('main',{}).get('.release=') or 'Giữ nguyên')
            self.info_fields['Product'].setText(build.get('product') or 'Giữ nguyên')
            self.info_fields['Fingerprint'].setText(build.get('fingerprint') or 'Giữ nguyên')
            self.info_fields['Serial ID'].setText(data.get('legacy',{}).get('values',{}).get('SerialNo') or 'Giữ serial hiện tại')
            for field in self.info_fields.values():
                if isinstance(field,QLineEdit):field.setCursorPosition(0);field.setToolTip(field.text())
            self.profile_summary.setText('Hồ sơ: '+data.get('name','Tùy chỉnh')+'\n'
                'Các giá trị báo cho ứng dụng có thể thay đổi. Phần cứng vẫn là S9.\n'+
                ('Định danh native/serial theo preview Pchanger gốc.' if data.get('legacy',{}).get('values') else
                 'Định danh native giữ nguyên. Fingerprint theo cấu hình nâng cao.'))
            self.editor.setToolTip(data.get('source',''))
            if hasattr(self,'preview_state'):
                reference=ext.get('hardware.model') if not build else None
                self.preview_state.setText(('Tham khảo · '+reference+' · thiếu nhóm Build để Change') if reference else 'Xem trước · '+(build.get('model') or 'Giữ thông tin hiện tại'))
        except (ValueError, TypeError, AttributeError):
            self.profile_summary.setText('JSON chưa hợp lệ. Hoàn tất chỉnh sửa trước khi thêm tác vụ.')

    def form_to_profile(self, *_):
        try:
            data = json.loads(self.editor.toPlainText())
            old_gps={key:data.get('extended',{}).get(key) for key in ('gps.latitude','gps.longitude')}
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
            if any(ext.get(key)!=value for key,value in old_gps.items()):ext.pop('gps.province',None)
            if data.get('legacy',{}).get('generator') and any(ext.get(key)!=value for key,value in old_gps.items()):
                data['legacy']['location_mode']='profile'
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
        if value:
            field.setText(value)
            if field is self.backup_root:self.save_user_paths()

    def service(self):
        probe = self.root/'data'/'probe'/'S9Probe.apk'
        return Service(Path(self.adb_path.text()), Path(self.backup_root.text()), probe if probe.exists() else None, self.log.appendPlainText,settings_root=self.root)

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
        problem=describe_error(exc)
        self.log.appendPlainText(problem.title+': '+problem.body)
        try:
            from datetime import datetime
            folder=Path(self.backup_root.text())/'Logs';folder.mkdir(parents=True,exist_ok=True)
            with (folder/'ui-errors.log').open('a',encoding='utf-8') as stream:
                stream.write(datetime.now().isoformat()+' '+str(exc)+'\n')
        except OSError:pass
        self.present_problem(problem)
        QMessageBox.error(self,problem)

    def present_problem(self,problem,*,serial=None):
        if problem.action=='progress':
            self.recovery_folder=None;self.recovery_serial=None;self.notice.hide()
            self.status_label.setText(problem.title)
            return
        if problem.action=='probe' and serial:
            physical=self.physical_serial(serial)
            self.probe_retry_serials.add(physical)
            if self.active_serial and self.physical_serial(self.active_serial)==physical:
                self.current_probe_button.setText('Đo lại bằng Probe')
        self.notice_title.setText(problem.title);self.notice_body.setText(problem.body+'\n'+problem.next_step)
        self.notice.setToolTip(problem.body+'\n'+problem.next_step)
        self.recovery_folder=problem.snapshot
        self.recovery_serial=serial if problem.snapshot else None
        self.recovery_button.setToolTip('Khôi phục bản an toàn cho máy '+serial if serial and problem.snapshot else 'Khôi phục bản an toàn đã lưu')
        self.recovery_button.setVisible(bool(problem.snapshot))
        self.notice_report.setVisible(bool(problem.report))
        if problem.report:
            self.latest_report=Path(problem.report)/'report.html';self.controls['report'].setEnabled(True)
        self.notice.show();self.status_label.setText(problem.title)

    def recover_interrupted(self):
        if not self.recovery_folder:return
        if self.recovery_serial:
            try:chosen=self.selected()
            except ValueError:chosen=[]
            from .recovery_target import matches_target
            if not matches_target(self.recovery_serial,chosen,self.recovery_folder,self.device_snapshots):
                from .presentation import Problem
                problem=Problem('Chọn đúng máy cần khôi phục',
                    'Bản an toàn thuộc tác vụ của máy '+self.recovery_serial+'. Máy đang chọn chưa khớp hoặc có nhiều máy cùng nhận dạng.',
                    'Chọn đúng một máy nguồn. Nếu serial đã đổi, Reload Devices để đọc nhận dạng vật lý; không chọn máy khác để thử.')
                QMessageBox.error(self,problem);return
            problem=self.unfinished_change(chosen[0])
            if not problem or problem.snapshot!=self.recovery_folder:
                self.recovery_folder=None;self.recovery_serial=None;self.notice.hide()
                if problem:self.present_problem(problem,serial=self.physical_serial(chosen[0]))
                return
        count=len(self.queue.jobs);self.enqueue('profile-restore',self.recovery_folder)
        if len(self.queue.jobs)>count:self.start_queue()

    def show_completion_notice(self,title,body):
        """A post-completion warning must not retain an earlier failure's body/actions."""
        self.recovery_folder=None;self.recovery_serial=None
        self.notice_title.setText(title);self.notice_body.setText(body)
        self.notice.setToolTip(body)
        self.recovery_button.hide();self.notice_report.hide();self.notice.show()

    def show_notice_details(self):
        from .dialogs import MessageDialog
        MessageDialog(self,self.notice_title.text() or 'Chi tiết tác vụ',
                      self.notice_body.text() or 'Xem Log để biết chi tiết.',primary='Đóng').exec()

    def change_now(self):
        self.run_now('change')

    def guard_busy(self,*,pending=False):
        if self.worker and self.worker.isRunning():
            self.status_label.setText('Đang thực hiện tác vụ; thao tác mới sẽ sẵn sàng khi tác vụ kết thúc.');return True
        if self._close_requested:
            self.status_label.setText('Đang hoàn tất yêu cầu đóng HChanger.');return True
        if pending and self.queue.jobs:
            self.status_label.setText('Hàng đợi còn tác vụ chờ; chạy hoặc hủy trước khi dùng thao tác này.');return True
        return False

    def can_run_immediately(self):
        return not self.guard_busy(pending=True)

    def run_now(self,action):
        if not self.can_run_immediately():return
        count=len(self.queue.jobs);self.enqueue(action)
        if len(self.queue.jobs)>count:self.start_queue()

    def request_device_scan(self):
        if self.worker and self.worker.isRunning():return
        if self.device_reader and self.device_reader.isRunning():return
        try:
            from .device_discovery import DeviceDiscovery
            self.device_reader=DeviceDiscovery(self.service().adb,self)
            self.device_reader.discovered.connect(self.apply_device_scan)
            self.device_reader.failed.connect(self.discovery_failed)
            reader=self.device_reader
            reader.finished.connect(lambda:self.discovery_done(reader))
            self.device_reader.start()
        except Exception as exc:self.discovery_failed(str(exc))

    def discovery_done(self,reader):
        if self.device_reader is reader:self.device_reader=None
        reader.deleteLater()

    def discovery_failed(self,error):
        self.device_source.setText('Không đọc được kết nối. Kiểm tra đường dẫn ADB trong Cài đặt rồi làm mới.')
        self.live_badge.setText('Chưa đọc được ADB')
        if error!=self.last_scan_error:self.log.appendPlainText('Không đọc được thiết bị: '+str(error))
        self.last_scan_error=error

    def apply_device_scan(self,rows):
        if self.worker and self.worker.isRunning():return
        self.last_scan_error=None
        selected={self.devices.item(r,1).text() for r in range(self.devices.rowCount()) if self.devices.item(r,0).checkState()==Qt.CheckState.Checked}
        self.remembered_serials.update(selected)
        candidates=[r for r in rows if not r.get('emulator') and r['state'] in ('device','recovery','unauthorized','offline')]
        auto_pick=candidates[0]['serial'] if len(candidates)==1 and not self.remembered_serials and self.active_serial is None and not self.selection_touched else None
        self.device_snapshots={r['serial']:r for r in rows};self.devices.setRowCount(len(rows))
        for row,data in enumerate(rows):
            physical=data.get('physical_serial')
            if physical:self.physical_transports.setdefault(physical,set()).add(data['serial'])
            choice=QTableWidgetItem();choice.setFlags(choice.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            chosen=data['serial'] in self.remembered_serials or data['serial']==auto_pick or bool(physical and physical in self.remembered_physical and not data.get('emulator'))
            choice.setCheckState(Qt.CheckState.Checked if chosen else Qt.CheckState.Unchecked);self.devices.setItem(row,0,choice)
            if chosen:
                self.remembered_serials.add(data['serial'])
                if physical:self.remembered_physical.add(physical)
            for col,key in enumerate(('serial','state','device'),1):self.devices.setItem(row,col,QTableWidgetItem(data.get(key,'')))
        if auto_pick:self.active_serial=auto_pick
        self.device_count.setText(str(len(rows))+' máy');self.empty_devices.setText('Chưa thấy điện thoại\nCắm cáp USB và bật gỡ lỗi USB.')
        self.empty_devices.setVisible(not rows);self.render_device_cards();self.update_connected_panel()
        self.maybe_auto_wifi(rows)

    def maybe_auto_wifi(self,rows):
        if not self.auto_connect or self.queue.jobs or self.worker and self.worker.isRunning():return
        from .wifi_store import WifiStore
        present={r.get('physical_serial') or r['serial'] for r in rows if r.get('state')=='device'}
        self.auto_wifi_seen=getattr(self,'auto_wifi_seen',set()) & present
        for row in rows:
            key=row.get('physical_serial') or row['serial']
            if row.get('state')!='device' or not row.get('supported') or key in self.auto_wifi_seen:continue
            try:profile=WifiStore(self.root).load(key)
            except (OSError,ValueError):
                self.auto_wifi_seen.add(key)
                self.log.appendPlainText('Chưa đọc được Wi-Fi tự kết nối cho '+row['serial']+'. Mở menu Wi-Fi để kiểm tra cấu hình.')
                continue
            if not profile or not profile['automatic']:continue
            self.auto_wifi_seen.add(key)
            job=Job(row['serial'],'wifi-connect',{})
            try:self.queue.add(job)
            except (OSError,ValueError):
                self.log.appendPlainText('Chưa lưu được tác vụ Wi-Fi tự động cho '+row['serial']+'. Kiểm tra quyền ghi/dung lượng PC rồi kết nối Wi-Fi thủ công.');return
            self.confirmed_jobs=getattr(self,'confirmed_jobs',set())|{job.id}
            self.start_queue();break

    def update_connected_panel(self):
        if not hasattr(self,'connected_fields'):return
        selected=[self.devices.item(r,1).text() for r in range(self.devices.rowCount()) if self.devices.item(r,0).checkState()==Qt.CheckState.Checked]
        serial=self.active_serial if self.active_serial in selected else selected[0] if selected else None
        data=self.device_snapshots.get(serial,{}) if serial else {}
        mapping={'Model':'model','Android / chế độ':'version','Hãng':'brand','Product':'product','Serial USB':'serial','Fingerprint':'fingerprint'}
        for caption,key in mapping.items():
            field=self.connected_fields[caption];field.setText(str(data.get(key,'—')));field.setToolTip(field.text());field.setCursorPosition(0)
        status=data.get('state')
        self.live_badge.setText({'device':'Đã kết nối','recovery':'Chế độ TWRP','unauthorized':'Chờ cho phép USB','offline':'Thiết bị offline'}.get(status,'Chưa chọn thiết bị'))
        if status=='unauthorized':self.device_source.setText('Mở khóa điện thoại và chọn “Cho phép gỡ lỗi USB”.')
        elif status=='recovery':self.device_source.setText('Đang ở TWRP. Phiên bản ở trên là của recovery, không phải ROM Android đã cài.')
        elif data:
            from datetime import datetime
            self.device_source.setText('Qua ADB · Cập nhật '+datetime.now().strftime('%H:%M:%S'))
        else:self.device_source.setText('Chọn một điện thoại trong danh sách bên trái để xem thông tin.')
        from .device_identity import change_disabled_reason
        blocked=change_disabled_reason(data)
        if 'apply_now' in self.controls:
            self.controls['apply_now'].setEnabled(not blocked)
            self.controls['apply_now'].setToolTip(blocked or 'Áp dụng bản xem trước cho máy đã chọn')
        if blocked:
            self.live_badge.setText('Change chưa sẵn sàng')
            self.device_source.setText(blocked)
        elif data.get('support_reason'):
            self.device_source.setText(self.device_source.text()+' · '+data['support_reason'])
        self.current_probe_button.setEnabled(bool(data.get('supported') and status=='device'))
        self.current_probe_button.setText('Đo lại bằng Probe' if serial and
            self.physical_serial(serial) in self.probe_retry_serials else 'Kiểm tra bằng Probe')
        if serial:
            problem=self.unfinished_change(serial)
            if problem:
                self.present_problem(problem,serial=self.physical_serial(serial))
                if problem.action=='progress':
                    self.current_probe_button.setEnabled(False)
                    if 'apply_now' in self.controls:self.controls['apply_now'].setEnabled(False)
            elif self.status_label.text()=='Đang xử lý điện thoại…':
                self.status_label.setText(self.live_badge.text())
            elif ((self.recovery_folder and (not self.recovery_serial or self.recovery_serial==self.physical_serial(serial)))
                  or self.notice_title.text() in ('Chưa xác nhận trạng thái ghi',
                                                 'Đã ghi thông tin; đang thiếu kết quả khởi động')):
                previous_title=self.notice_title.text()
                self.recovery_folder=None;self.recovery_serial=None;self.notice.hide()
                if self.status_label.text()==previous_title:self.status_label.setText(self.live_badge.text())

    def physical_serial(self,serial):
        from .adb import identifier
        return identifier(self.device_snapshots.get(serial,{}).get('physical_serial') or serial)

    def unfinished_change(self,serial):
        from .locking import DeviceLease
        from .presentation import Problem
        serial=self.physical_serial(serial)
        if DeviceLease.for_serial(serial).held():
            return Problem('Đang xử lý điện thoại…','','',action='progress')
        for checkpoint in sorted((Path(self.backup_root.text())/serial).glob('*.change-state.json')):
            try:
                if checkpoint.stat().st_size>2*1024**2:raise ValueError('Checkpoint quá lớn')
                state=json.loads(checkpoint.read_text(encoding='utf-8'))
                from .change_state import needs_restore,restore_snapshot
                if needs_restore(state,checkpoint):
                    snapshot=restore_snapshot(state,checkpoint)
                    if snapshot:
                        return Problem('Cần khôi phục bản an toàn',
                            'Nhật ký xác nhận phần ghi bị gián đoạn.',
                            'Chọn đúng điện thoại để khôi phục bản an toàn.',snapshot)
                    if state.get('readback_verified') is True:
                        return Problem('Đã ghi thông tin; đang thiếu kết quả khởi động',
                            'Các tệp đã được ghi và đọc lại thành công.',
                            'Khi điện thoại đã vào Android, chọn kiểm tra bằng Probe.')
                    return describe_error('Giao dịch chưa kết thúc; chưa xác nhận trạng thái ghi')
            except (OSError,ValueError,TypeError,AttributeError):
                return describe_error('Chưa đọc được trạng thái giao dịch trước. Kiểm tra bản sao trước khi đổi tiếp.')
        return None

    def selected(self):
        values = [self.devices.item(i, 1).text() for i in range(self.devices.rowCount()) if self.devices.item(i, 0).checkState() == Qt.CheckState.Checked]
        if not values: raise ValueError('Chọn S9 trong danh sách thiết bị bên trái')
        return values

    def refresh_devices(self):
        if self.worker and self.worker.isRunning(): return
        if self.auto_connect:return self.request_device_scan()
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
            from .selection import inherit_preview
            data=inherit_preview(data,previous)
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
        self.sim_combo.blockSignals(True);self.sim_combo.clear();self.sim_combo.addItem('Giữ nguyên',None)
        for r in ([region] if region else self.regions):
            for carrier in r['carriers']:
                self.sim_combo.addItem(carrier['name']+' · '+carrier['numeric'],carrier)
        self.sim_combo.blockSignals(False)

    def sync_region_controls(self, data):
        ext=data.get('extended',{});region=None
        if ext.get('gps.enabled')=='true':
            region=next((r for r in self.regions if r['latitude']==ext.get('gps.latitude') and r['longitude']==ext.get('gps.longitude')),None)
            if region is None:
                code=data.get('legacy',{}).get('region',{}).get('code') or data.get('legacy',{}).get('generator',{}).get('country')
                workflow=data.get('workflow',{})
                region=next((r for r in self.regions if r['code']==code or workflow.get('locale')==r.get('locale') and workflow.get('timezone') in r.get('timezones',[])),None)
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
            from .regions import apply_region
            apply_region(data,region)
        else:
            ext['gps.enabled']='false'
            for key in ('locale','timezone'): data.get('workflow',{}).pop(key,None)
            for key in ('.locale=','.lang=','pchanger.timezone='):data.get('pchanger',{}).get('main',{}).pop(key,None)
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
            if text and text not in ('Current','Giữ nguyên'):identity['operator.name']=text
        self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))

    def random_region_choices(self):
        import random
        rng=random.SystemRandom()
        if self.random_country.isChecked():
            choices=[i for i in range(1,self.country_combo.count()) if not self.random_sim.isChecked() or self.country_combo.itemData(i)['carriers']]
            if not choices:raise ValueError('Không có country đủ dữ liệu nhà mạng để Random')
            self.country_combo.setCurrentIndex(rng.choice(choices));self.country_selected()
        if self.random_sim.isChecked() and self.sim_combo.count()>1:
            self.sim_combo.setCurrentIndex(rng.randrange(1,self.sim_combo.count()));self.sim_selected()

    def workflow_google_changed(self, checked):
        try:
            data=validate(json.loads(self.editor.toPlainText()))
            workflow=data.setdefault('workflow',{})
            if checked: workflow['google']='disable'
            else: workflow.pop('google',None)
            self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
        except Exception as exc:self.failure(exc)

    def cleanup_mode_changed(self,*_):
        from PySide6.QtWidgets import QInputDialog
        try:
            data=validate(json.loads(self.editor.toPlainText()))
            mode=self.clear_option.currentData()
            config={'mode':mode}
            if mode=='apps':
                text,ok=QInputDialog.getMultiLineText(self,'Clear App','Mỗi dòng một package cần xóa dữ liệu:',
                    self.packages.toPlainText() or '\n'.join(data.get('cleanup',{}).get('packages',[])))
                if not ok:self.profile_to_form();return
                config['packages']=[line.strip() for line in text.splitlines() if line.strip()]
                self.packages.setPlainText('\n'.join(config['packages']))
            if mode=='format-data':
                # Resolve the local PC's authorization only in the worker.
                # Portable profiles must not contain another PC's key path.
                config.pop('adb_public_key',None)
            if mode=='gmail-apps':
                from .app_preferences import uninstall_selection
                config.update(packages=self.packages.toPlainText().splitlines(),uninstall=uninstall_selection(self.root))
            data['cleanup']=config;validate(data)
            self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
        except Exception as exc:self.profile_to_form();self.failure(exc)

    def show_cleanup_packages(self):
        from PySide6.QtWidgets import QDialog,QDialogButtonBox
        try:
            data=validate(json.loads(self.editor.toPlainText()))
            config=data.get('cleanup',{'mode':'none'})
            dialog=QDialog(self);dialog.setWindowTitle('Clear & Backup / Uninstall');dialog.resize(570,430)
            layout=QVBoxLayout(dialog)
            layout.addWidget(QLabel('Clear & Backup — mỗi dòng một package'))
            wipe=QPlainTextEdit(self.packages.toPlainText() or '\n'.join(config.get('packages',[])));layout.addWidget(wipe)
            layout.addWidget(QLabel('Uninstall — áp dụng Clear Gmail & Apps và Restore Gmail'))
            from .app_preferences import uninstall_selection
            uninstall=QPlainTextEdit('\n'.join(config.get('uninstall',uninstall_selection(self.root))));layout.addWidget(uninstall)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            if dialog.exec()!=QDialog.DialogCode.Accepted:return
            config={**config,'packages':[s.strip() for s in wipe.toPlainText().splitlines() if s.strip()],
                    'uninstall':[s.strip() for s in uninstall.toPlainText().splitlines() if s.strip()]}
            from .adb import package_name
            for package in config['packages']:package_name(package)
            self.packages.setPlainText('\n'.join(config['packages']))
            from .app_preferences import save_package_policy
            save_package_policy(self.root,config['packages'],config['uninstall'])
            if config.get('mode','none')=='none':config={'mode':'none'}
            elif config.get('mode')!='gmail-apps':config.pop('uninstall',None)
            data['cleanup']=config;validate(data);self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
        except Exception as exc:self.failure(exc)

    def show_change_plan(self):
        from .dialogs import MessageDialog
        try:
            from .change_plan import plan_change
            plan=plan_change(json.loads(self.editor.toPlainText()))
            MessageDialog(self,'Kế hoạch đổi thông tin',plan_text(plan),primary='Đóng kế hoạch').exec()
        except Exception as exc:self.failure(exc)

    def import_pchanger_backup(self):
        from PySide6.QtWidgets import QInputDialog
        from .pchanger_backup import read_note
        from .adb import identifier
        try:
            if self.guard_busy(pending=True):return
            folder=QFileDialog.getExistingDirectory(self,'Chọn thư mục backup Pchanger chứa note và file')
            if not folder:return
            note=read_note(folder)
            from .backup_ui import import_options
            choices=import_options(note)
            label,ok=QInputDialog.getItem(self,'Phạm vi nhập backup',
                'Backup: '+note['name']+'\nLoại trong note: '+note['type']+'\nChọn thành phần muốn nhập:',
                [label for _,label in choices],0,False)
            if not ok:return
            scope=next(scope for scope,title in choices if title==label)
            serial,ok=QInputDialog.getText(self,'Máy nguồn của backup Pchanger',
                'Backup: '+note['name']+'\nNhập serial BOOT VẬT LÝ máy nguồn đã biết, không dùng serial giả.\n'
                'Bản gốc không lưu serial này. Tool không thể xác minh serial nguồn chỉ từ note:')
            if not ok:return
            serial=identifier(serial.strip())
            self.queue.add(Job(serial,'pchanger-import',{'folder':folder,'scope':scope}))
            self.log_panel.show();self.start_queue()
        except Exception as exc:self.failure(exc)

    def cookie_export_changed(self,checked):
        try:
            data=validate(json.loads(self.editor.toPlainText()))
            if checked:data['cookies']=['shopee','tiktok']
            else:data.pop('cookies',None)
            self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
        except Exception as exc:self.failure(exc)

    def use_pchanger_post_boot(self):
        try:
            from .workflow import PCHANGER_POST_BOOT
            data=validate(json.loads(self.editor.toPlainText()))
            data.setdefault('workflow',{}).update(PCHANGER_POST_BOOT)
            self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
            self.log.appendPlainText('Đã thêm các thiết lập sau boot của Pchanger vào preview. Chưa tác động thiết bị.')
        except Exception as exc:self.failure(exc)

    def backup_mode_changed(self,value):
        try:
            from .app_preferences import save_backup_mode
            save_backup_mode(self.root,value)
        except Exception as exc:self.failure(exc)

    def configure_wifi(self,serial=None):
        if not self.can_run_immediately():return False
        try:
            from .wifi_dialog import configure
            key=self.device_snapshots.get(serial,{}).get('physical_serial') or serial
            if configure(self,key):
                getattr(self,'auto_wifi_seen',set()).discard(key)
                self.log.appendPlainText('Đã lưu cấu hình Wi-Fi mã hóa portable.')
                if getattr(self,'wifi_connect_requested',False):
                    self.connect_saved_wifi(serial if self.wifi_saved_key is not None else None)
                return True
        except Exception as exc:self.failure(exc)
        return False

    def configure_view(self):
        try:
            from .mirror_options import configure
            if configure(self):self.log.appendPlainText('Đã lưu cấu hình View; áp dụng ở lần mở View tiếp theo.')
        except (ValueError,OSError) as exc:self.failure(exc)

    def connect_saved_wifi(self,serial=None):
        if not self.can_run_immediately():return
        from .wifi_store import WifiStore
        store=WifiStore(self.root);jobs=[]
        try:
            for current,row in self.device_snapshots.items():
                if serial is not None and current!=serial:continue
                if row.get('state')!='device' or not row.get('supported'):continue
                key=row.get('physical_serial') or current
                if serial is None and store.has_override(key):continue
                if store.load(key):jobs.append(Job(current,'wifi-connect',{}))
        except (ValueError,OSError) as exc:
            self.failure(exc);return
        try:self.queue.add_many(jobs)
        except (OSError,ValueError) as exc:self.failure(exc);return
        self.confirmed_jobs=getattr(self,'confirmed_jobs',set())|{job.id for job in jobs}
        if jobs:self.start_queue()
        else:self.log.appendPlainText('Đã lưu Wi-Fi; chưa có máy Android phù hợp đang kết nối để áp dụng.')

    def wifi_menu(self,serial):
        if not self.can_run_immediately():return
        from .wifi_store import WifiStore
        from PySide6.QtGui import QCursor
        menu=QMenu(self)
        menu.addAction('Wi-Fi chung cho mọi máy…',lambda:self.configure_wifi())
        menu.addAction('Wi-Fi riêng cho máy này…',lambda:self.configure_wifi(serial))
        def common():
            try:
                key=self.device_snapshots.get(serial,{}).get('physical_serial') or serial
                WifiStore(self.root).use_default(key)
                getattr(self,'auto_wifi_seen',set()).discard(key)
                self.log.appendPlainText('Máy đã chuyển sang dùng Wi-Fi chung. Chưa gửi lệnh kết nối.')
            except Exception as exc:self.failure(exc)
        menu.addAction('Dùng Wi-Fi chung',common)
        menu.addSeparator()
        menu.addAction('Cài đặt Wi-Fi Android',lambda:self.open_wifi_settings(serial))
        menu.exec(QCursor.pos())

    def open_wifi_settings(self,serial):
        if not self.can_run_immediately():return
        row=self.device_snapshots.get(serial,{})
        if row.get('state')!='device' or not row.get('supported'):
            self.failure('Cài đặt Wi-Fi chỉ mở trên S9 đã kết nối và đang ở Android.');return
        job=Job(serial,'wifi-settings',{})
        try:self.queue.add(job)
        except (OSError,ValueError) as exc:self.failure(exc);return
        self.confirmed_jobs=getattr(self,'confirmed_jobs',set())|{job.id}
        self.start_queue()

    def save_general_options(self,*_):
        try:
            from .gui_preferences import save
            save(self)
        except (OSError,ValueError):self.log.appendPlainText('Chưa lưu được lựa chọn giao diện. Kiểm tra quyền ghi thư mục HChanger-Data.')

    def choose_install_folder(self):
        from .app_preferences import load_preferences,save_apk_folder
        folder=QFileDialog.getExistingDirectory(self,'Thư mục APK / XAPK dùng cho Change và Restore App',load_preferences(self.root).get('apk_folder',''))
        if not folder:return
        try:
            from .install_catalog import folder_plan
            entries=folder_plan(folder);save_apk_folder(self.root,folder)
            self.log.appendPlainText('Đã chọn thư mục ứng dụng: '+str(len(entries))+' APK / XAPK. Chưa cài lên thiết bị.')
        except Exception as exc:self.failure(exc)

    def workflow_apks_changed(self, checked):
        try:
            data=validate(json.loads(self.editor.toPlainText()))
            workflow=data.setdefault('workflow',{})
            if checked:
                from .app_preferences import load_preferences
                from .install_catalog import folder_plan
                configured=load_preferences(self.root).get('apk_folder')
                files=[entry['path'] for entry in folder_plan(configured)] if configured else QFileDialog.getOpenFileNames(self,'Chọn APK / XAPK tự cài sau Change','','Ứng dụng (*.apk *.xapk)')[0]
                if not files:
                    self.auto_install.blockSignals(True);self.auto_install.setChecked(False);self.auto_install.blockSignals(False)
                    return
                from .workflow import pin_apks
                workflow['install_apks']=pin_apks(files)
            else: workflow.pop('install_apks',None)
            self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
        except Exception as exc:
            self.auto_install.blockSignals(True);self.auto_install.setChecked(False);self.auto_install.blockSignals(False)
            self.failure(exc)

    def import_catalog(self):
        name = QFileDialog.getOpenFileName(self, 'Danh mục model người dùng cung cấp', '', 'Danh mục (*.json *.properties *.jar)')[0]
        if name:
            try:
                entries = import_catalog(name)
                if not entries: raise ValueError('Danh mục trống')
                from .catalog_store import save_models,models
                save_models(self.root,entries)
                imported_count=len(entries);entries=models(self.root)
                if hasattr(self,'all_catalog'):
                    self.all_catalog=entries
                    self.brand_combo.blockSignals(True);self.brand_combo.clear();self.brand_combo.addItem('Tất cả')
                    self.brand_combo.addItems(sorted({item.get('build',{}).get('brand') or item.get('extended',{}).get('hardware.brand','') for item in entries}-{''}))
                    self.brand_combo.blockSignals(False)
                self.catalog.clear()
                for item in entries:self.catalog.addItem(model_label(item),item)
                self.device_profiles.clear()
                self.log.appendPlainText(f'Đã nhập {imported_count} hồ sơ; tổng danh mục {len(entries)}. Đã lưu dùng chung qua các bản. Hardware reference thiếu Build vẫn cần bổ sung. Xem preview trước khi ghi.')
            except Exception as exc: self.failure(exc)

    def import_region_catalog(self):
        from .regions import import_regions
        from .storage import write_json
        country=QFileDialog.getOpenFileName(self,'Chọn locationCountry.json của Pchanger','','JSON (*.json)')[0]
        if not country:return
        carrier=QFileDialog.getOpenFileName(self,'Chọn carrier export đã giải mã (name/carrier/phone)','','JSON (*.json)')[0]
        if not carrier:return
        try:
            regions=import_regions(country,carrier)
            from .catalog_store import save_regions,regions as load_regions
            save_regions(self.root,regions)
            self.regions=load_regions(self.root,self.regions);self.country_combo.blockSignals(True)
            self.country_combo.clear();self.country_combo.addItem('Giữ nguyên',None)
            for region in self.regions:self.country_combo.addItem(region['name'],region)
            self.country_combo.blockSignals(False);self.fill_sim_presets()
            self.device_profiles.clear()
            self.log.appendPlainText(f'Đã nhập {len(regions)} country và '+str(sum(len(r['carriers']) for r in regions))+' nhà mạng. Chọn country/SIM rồi Random Info để tạo preview mới.')
        except Exception as exc:self.failure(exc)

    def save_profile(self):
        try:
            data = validate(json.loads(self.editor.toPlainText()))
            name = QFileDialog.getSaveFileName(self, 'Lưu hồ sơ', 'profile.json', 'JSON (*.json)')[0]
            if name: Path(name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception as exc: self.failure(exc)

    def random_profile(self):
        try: self.editor.setPlainText(json.dumps(randomize(json.loads(self.editor.toPlainText())), ensure_ascii=False, indent=2))
        except Exception as exc: self.failure(exc)

    def random_pchanger_build(self):
        try:
            data=validate(json.loads(self.editor.toPlainText()))
            data.setdefault('pchanger',{})['randomize_build']=True
            data=randomize(data)
            self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
            self.device_profiles.clear()
            self.log.appendPlainText('Đã tạo thông tin ngẫu nhiên. Xem bản xem trước hoặc kế hoạch đổi thông tin để kiểm tra.')
        except Exception as exc:self.failure(exc)

    def configure_original_random(self):
        """Configure the local original data provider without accessing a phone."""
        from PySide6.QtWidgets import QInputDialog
        from .legacy_codec import LegacyCodec
        try:
            data=validate(json.loads(self.editor.toPlainText()))
            legacy=data.get('legacy',{});codec=legacy.get('codec',{});gen=legacy.get('generator',{})
            from .legacy_codec import bundled_config
            try:portable=bundled_config()
            except ValueError:portable=None
            if portable:bundle=portable['bundle'];java=portable['java']
            else:
                bundle=QFileDialog.getExistingDirectory(self,'Chọn thư mục chứa Pchanger-4.4.jar',codec.get('bundle',''))
                if not bundle:return
                java=QFileDialog.getOpenFileName(self,'Chọn Java 64-bit java.exe',codec.get('java',''),'Java (java.exe)')[0]
                if not java:return
            model=data.get('build',{}).get('model')
            if not model:raise ValueError('Chọn hồ sơ Build đầy đủ trước')
            tac,ok=QInputDialog.getText(self,'IMEI/TAC của '+model,
                'Để trống để dùng TAC ngẫu nhiên đúng helper Pchanger gốc.\nHoặc nhập 8 số TAC tham chiếu cho model này:',
                text='' if gen.get('tac')=='original' else gen.get('tac',''))
            if not ok:return
            board,ok=QInputDialog.getText(self,'Board của '+model,'Nhập board tham chiếu:',text=data.get('model_reference',{}).get('board',gen.get('board','')))
            if not ok:return
            codes=[r['code'] for r in self.regions if r['carriers']]
            if not codes:raise ValueError('Nhập country/carrier export trước khi cấu hình native Random')
            country,ok=QInputDialog.getItem(self,'Quốc gia','Chọn quốc gia phù hợp nhà mạng đang chọn:',
                codes,codes.index(gen['country']) if gen.get('country') in codes else 0,False)
            if not ok:return
            data['legacy']={'codec':{'bundle':bundle,'java':java},
                'generator':{'model':model,'tac':tac.strip() or 'original','board':board.strip(),'country':country}}
            data['legacy']['region']=next(r for r in self.regions if r['code']==country)
            validate(data);LegacyCodec(bundle,java).preflight()
            data=randomize(data)
            self.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2));self.device_profiles.clear()
            self.log.appendPlainText('Đã Random bằng bộ sinh dữ liệu Pchanger gốc và lưu preview. Chưa gọi ADB. Lưu hồ sơ để giữ cấu hình.')
        except Exception as exc:self.failure(exc)

    def random_info(self, serials=None):
        """Create each device's preview once; Change never rolls it again."""
        from .change_plan import freeze_profile, plan_change
        try:
            base = validate(json.loads(self.editor.toPlainText()))
            if isinstance(serials,bool): serials = None
            if serials is None:
                serials = [self.devices.item(i,1).text() for i in range(self.devices.rowCount())
                           if self.devices.item(i,0).checkState() == Qt.CheckState.Checked]
            profiles = [(serial, self.job_profile(base)) for serial in serials]
            preview = profiles[0][1] if profiles else self.job_profile(base)
            # Record the displayed editor hash after all synchronous form signals.
            self.editor.setPlainText(json.dumps(preview,ensure_ascii=False,indent=2))
            _, editor_hash = freeze_profile(json.loads(self.editor.toPlainText()))
            for serial, profile in profiles:
                plan = plan_change(profile)
                self.device_profiles[serial] = {'profile':plan['profile'],
                    'profile_sha256':plan['profile_sha256'],'editor_sha256':editor_hash}
                self.log.appendPlainText('Random đã cố định: '+serial+' · '+
                    profile.get('build',{}).get('model','Current')+' · '+plan['profile_sha256'][:12])
            self.status_label.setText('Đã tạo thông tin ngẫu nhiên · xem lại rồi Change Info')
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
        if not (self.random_brand.isChecked() or self.random_model_choice.isChecked()) and not base.get('build') and base.get('extended',{}).get('hardware.bound')=='true':
            raise ValueError('Mục này chỉ có thông số phần cứng từ Pchanger, chưa có nhóm Build đầy đủ để Change model. Chọn hồ sơ không có nhãn “Tham khảo”, hoặc nhập catalog model gốc có đủ Build. Chưa ghi gì lên máy.')
        models=self.all_catalog if self.random_brand.isChecked() else [self.catalog.itemData(i) for i in range(self.catalog.count())]
        region=self.country_combo.currentData()
        return choose_profile(base,models,self.regions,brand=self.random_brand.isChecked(),model=self.random_model_choice.isChecked(),
            country=self.random_country.isChecked(),sim=self.random_sim.isChecked(),region_code=region['code'] if region else None)

    def undo_last_change(self):
        try:
            if self.guard_busy(pending=True):return
            serials=self.selected()
            if len(serials)!=1:raise ValueError('Chọn đúng một máy để hoàn tác Change')
            from .change_state import undo_candidate
            folder,_=undo_candidate(Path(self.backup_root.text())/self.physical_serial(serials[0]))
        except Exception as exc:
            self.failure(exc);return
        self.enqueue('profile-restore',str(folder),undo_change=True)

    def enqueue(self, action, folder=None, *, undo_change=False):
        try:
            if self.guard_busy():return
            serials = self.selected()
            if action in ('change','backup-change'):
                for serial in serials:
                    problem=self.unfinished_change(serial)
                    if problem:
                        self.present_problem(problem,serial=self.physical_serial(serial))
                        if problem.action!='progress':QMessageBox.error(self,problem)
                        return
            payload = {'packages': [p.strip() for p in self.packages.toPlainText().splitlines() if p.strip()],
                       'partitions': self.partitions.text().split(), 'folder': folder, 'apk': getattr(self,'pending_apk',None),'package':getattr(self,'pending_package',None)}
            if undo_change:
                if action!='profile-restore':raise ValueError('Hoàn tác chỉ dành cho Change hồ sơ')
                payload['undo_change']=True
            if action.endswith('-restore') or action in ('session-resume','session-undo','apps-rollback','apps-verify','partitions-verify','install-backup-apk'):
                if len(serials)!=1:raise ValueError('Chọn đúng một máy nguồn để khôi phục/kiểm tra backup')
            if action=='backup-change':
                payload['backup_mode']=self.backup_option.currentText()
            if action=='session-restore':
                record=json.loads((Path(folder)/'manifest.json').read_text(encoding='utf-8'))
                if record.get('backup_mode')=='App':
                    from .app_preferences import load_preferences
                    from .install_catalog import folder_plan
                    payload['restore_install_apks']=folder_plan(load_preferences(self.root).get('apk_folder'))
                elif record.get('backup_mode')=='Gmail':
                    from .app_preferences import uninstall_selection
                    payload['restore_cleanup']={'mode':'gmail-apps','packages':payload['packages'],
                        'uninstall':uninstall_selection(self.root),'shared':False,'relocate_google':False}
            if action=='post-boot':
                payload['profile']=validate(json.loads(self.editor.toPlainText()))
                payload['sync_rom']=True
            if action in ('change', 'backup-change'):
                if self.catalog.isEditable() and self.catalog.currentText()!=self.catalog.itemText(self.catalog.currentIndex()):
                    raise ValueError('Chọn hồ sơ từ danh sách gợi ý trước khi đổi; gõ tên chỉ để tìm kiếm')
                payload['profile'] = validate(json.loads(self.editor.toPlainText()))
                payload['quiet_change'] = self.quiet_change.isChecked()
                payload['verify_after_change']=self.verify_after_change.isChecked()
                payload['verify_after_reboot']=self.verify_after_reboot.isChecked()
            if action in ('change','backup-change','profile-backup','profile-restore') and self.shared_snapshot.isChecked():
                payload['shared_snapshot']=True
            if action=='quality-check':
                payload['verify_after_reboot']=self.verify_after_reboot.isChecked()
                if self.quality_manual_evidence.isChecked():
                    filename=QFileDialog.getOpenFileName(self,'Chọn JSON quan sát thủ công đã điền','','JSON (*.json)')[0]
                    if not filename:return
                    if Path(filename).stat().st_size>8192:raise ValueError('Bằng chứng thủ công quá lớn')
                    evidence=json.loads(Path(filename).read_text(encoding='utf-8'))
                    if not isinstance(evidence,dict):raise ValueError('Bằng chứng thủ công phải là object JSON')
                    payload['manual_evidence']=evidence
            planned=[]
            from .change_plan import plan_change, freeze_profile
            current_hash = freeze_profile(payload['profile'])[1] if action in ('change','backup-change') else None
            for serial in serials:
                entry=json.loads(json.dumps(payload))
                if action in ('change','backup-change'):
                    frozen = self.device_profiles.get(serial)
                    if frozen and frozen['editor_sha256'] == current_hash:
                        entry['profile'] = json.loads(json.dumps(frozen['profile']))
                    elif any(c.isChecked() for c in (self.random_brand,self.random_model_choice,self.random_country,self.random_sim)):
                        raise ValueError('Bấm Random Info cho máy đã chọn để xem và cố định hồ sơ trước Change. Thay đổi preview cần Random lại.')
                    if entry['profile'].get('cleanup',{}).get('mode')=='format-data':
                        entry['profile']['cleanup'].pop('adb_public_key',None)
                        entry['automatic_adb_key']=True
                    plan = plan_change(entry['profile'])
                    entry['profile'] = plan['profile']; entry['profile_sha256'] = plan['profile_sha256']
                if action=='backup-change':
                    from PySide6.QtWidgets import QInputDialog
                    name,ok=QInputDialog.getText(self,'Tên backup','Tên bản sao trước Change · '+serial)
                    if not ok:return
                    from .session_archive import display_name
                    entry['backup_name']=display_name(name)
                planned.append(Job(serial,action,entry))
            if action=='apps-backup' and not payload['packages']:
                raise ValueError('Chọn ít nhất một ứng dụng trong tab Sao lưu & Khôi phục')
            if action=='partitions-backup' and not payload['partitions']: raise ValueError('Chọn ít nhất một phân vùng')
            if action not in ('inspect', 'apps','verify','backup-integrity'):
                message = self.ACTION_NAMES.get(action,action)+'\nMáy: '+', '.join(serials)
                if action=='quiet-restore':
                    message+='\nKhôi phục cài đặt âm/rung và Không làm phiền đã lưu trước Change. Máy cần ở Android.'
                elif action=='post-boot':
                    message+='\nHoàn tất setup và áp dụng ngôn ngữ/múi giờ trong bản xem trước. Nếu thuộc tính quốc gia trong ROM còn khác, máy sẽ qua TWRP để đồng bộ rồi khởi động lại. Không chạy lại Change hoặc xóa dữ liệu.'
                else:message+='\nMáy có thể khởi động lại.'
                if action=='quality-check' or action in ('change','backup-change') and payload.get('verify_after_change'):
                    message+='\nĐo qua ứng dụng: lấy hai mẫu bằng Probe đã xác minh. Giữ ứng dụng có sẵn; nếu cần cài tạm thì gỡ sau khi đo. Lưu báo cáo cục bộ.'
                    if payload.get('verify_after_reboot'):message+='\nSẽ reboot thêm một lần và đo lại. Không tự Change lại hoặc Clear/Format để sửa mục chưa đạt.'
                if action == 'install-apk': message += '\nAPK: '+str(payload['apk'])+'\nAndroid kiểm tra chữ ký; có thể cập nhật app đã cài.'
                if action=='install-backup-apk':message+='\nApp: '+str(payload['package'])+'\nChỉ cài khi app chưa có; gồm base và toàn bộ APK split.'
                if action == 'apps-rollback': message += '\nThay dữ liệu app bằng safety backup của lần restore trước.\n'+str(folder)
                if action.endswith('restore') and action!='quiet-restore':
                    message += '\nRestore thay thế dữ liệu/phân vùng trong backup đã chọn.\n'+str(folder)
                    # The confirmation shows metadata only. Large archive hashes
                    # are checked by the worker before any restore writes.
                    manifest=json.loads((Path(folder)/'manifest.json').read_text(encoding='utf-8'))
                    if manifest.get('status')!='complete':
                        raise ValueError('Bản sao chưa hoàn tất')
                    if manifest.get('serial')!=serials[0]:
                        message+='\nSerial backup khác transport hiện tại; backend phải xác minh serial boot vật lý trước ghi.'
                    message += '\nNội dung: '+', '.join(str(x) for x in manifest.get('partitions',manifest.get('packages',[])))
                    if manifest.get('imported_from')=='pchanger-4.4':
                        message+='\nPchanger import: CHỈ INFO. Không khôi phục data app, Full Data hoặc serial seal.\nSerial nguồn do người dùng khai báo; sẽ kiểm đúng serial vật lý máy đích và tạo safety snapshot trước ghi.'
                    if action=='apps-restore':message+='\nApp: '+', '.join(m['package'] for m in manifest.get('apps',[]))+'\nSao lưu dữ liệu hiện tại trước khi thay thế.'
                    if action=='session-restore':
                        mode=manifest.get('backup_mode');message+='\nKhôi phục Info và dữ liệu '+str(mode)+' cùng trạng thái hệ thống.'
                        if mode=='Full Data':
                            message+='\nXÓA DỮ LIỆU: Format Data rồi khôi phục TWRP Data; ảnh/Download hiện tại sẽ bị xóa, không nằm trong backup Data.'
                            for job in planned:job.payload['allow_format']=True
                    if action=='partitions-restore':message+='\nData không bao gồm bộ nhớ dùng chung. Không thể dừng cưỡng bức khi đang ghi.'
                elif action in ('change', 'backup-change'):
                    message += '\nGhi hồ sơ đã xem trước.'
                    if payload['quiet_change']:
                        message+='\nTắt âm và rung: Bật. Giữ im lặng sau Change, gồm chặn chuông/báo thức/media bằng Không làm phiền.'
                        message+='\nKhôi phục cài đặt cũ tại Options → Khôi phục âm và rung trước Change.'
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
                    for j in planned:
                        if j.payload['profile'].get('cookies'):
                            message+='\n\nXuất cookie cục bộ trước Change · '+j.serial+': '+', '.join(j.payload['profile']['cookies'])
                        cleanup=plan_change(j.payload['profile'])['cleanup']
                        if cleanup['mode']!='none':
                            message+='\n\nXÓA DỮ LIỆU · '+j.serial+' · '+cleanup['mode']
                            from .presentation import cleanup_scope_text
                            message+='\n'+cleanup_scope_text(cleanup)
                        workflow=dict(j.payload['profile'].get('workflow',{}))
                        if j.payload['quiet_change']:workflow.pop('do_not_disturb',None)
                        if workflow:
                            message+='\n\nSau khởi động · '+j.serial+':\n'+workflow_text(workflow)
                from .backup_ui import confirmation
                scope=confirmation(action,serials,payload,self.backup_root.text())
                title='Xác nhận tác vụ'
                if scope:title,message=scope
                if action in ('change','backup-change','profile-backup','profile-restore') and payload.get('shared_snapshot'):
                    message+='\nROM HChanger: cần khởi động lại và kiểm tra kết quả sau khi ghi hồ sơ.'
                if action=='backup-change':
                    mode=payload['backup_mode']
                    message+='\n\nBACKUP & CHANGE · '+mode+'\nSao lưu trạng thái hiện tại trước; chỉ Change khi bản sao hoàn tất.'
                    for j in planned:message+='\n'+j.serial+' · '+j.payload['backup_name']
                    if mode=='App':message+='\nLưu Info, dữ liệu app trong danh sách Clear & Backup, dữ liệu dùng chung của app và trạng thái hệ thống.'
                    elif mode=='Gmail':message+='\nLưu Info, dữ liệu nhóm Google/Gmail và trạng thái hệ thống theo Pchanger.'
                    else:message+='\nLưu Info và TWRP Data. Data không bao gồm ảnh/Download trong /data/media.'
                if action=='install-apk':
                    from .apk import inspect_package
                    package_plan=inspect_package(payload['apk'])
                    if package_plan['kind']=='xapk':message+='\nXAPK: '+str(len(package_plan['apks']))+' APK / split, '+str(len(package_plan['obb']))+' OBB. OBB cùng tên sẽ bị thay thế; nếu lỗi sau khi cài APK, tool báo riêng phần chưa hoàn tất.'
                if QMessageBox.question(self, title, message) != QMessageBox.StandardButton.Yes: return
            if action in ('change','backup-change'):
                from PySide6.QtWidgets import QInputDialog
                for j in planned:
                    cleanup=plan_change(j.payload['profile'])['cleanup']
                    if cleanup['mode']!='none':
                        phrase=cleanup['confirmation']+' '+j.serial
                        if cleanup['format_data']:
                            # The task dialog above already confirmed this device
                            # and full Data wipe. Keep the worker's bound token.
                            j.payload['clear_confirmation']=phrase
                            continue
                        text,ok=QInputDialog.getText(self,'Xác nhận xóa dữ liệu',
                            'Máy: '+j.serial+'\nNhập '+phrase+' để cho phép đúng phạm vi xóa đã xem:')
                        if not ok:return
                        if text!=phrase:raise ValueError('Xác nhận xóa không khớp; chưa thêm tác vụ')
                        j.payload['clear_confirmation']=text
            if action=='session-resume':
                for job in planned:job.payload['resume_confirmation']='RESUME-READBACK '+job.serial
            if action=='session-undo':
                from .session_recovery import safety_info
                _,_,_,safe_record=safety_info(folder)
                for job in planned:job.payload['allow_format']=safe_record['backup_mode']=='Full Data'
            self.queue.add_many(planned)
            self.confirmed_jobs=getattr(self,'confirmed_jobs',set())|{job.id for job in planned}
            self.log.appendPlainText(f'Đã thêm {action}: {len(serials)} máy. Bấm Chạy hàng đợi.')
            self.status_label.setText(f'{len(self.queue.jobs)} tác vụ đang chờ')
            self.update_pending()
        except Exception as exc: self.failure(exc)

    def start_queue(self):
        if self._close_requested:return
        if self.worker and self.worker.isRunning(): return
        if not self.queue.jobs: self.status_label.setText('Thêm tác vụ trước khi bấm Bắt đầu'); return
        try:
            from .backup_ui import confirmation
            self.confirmed_jobs=getattr(self,'confirmed_jobs',set())
            for job in self.queue.jobs:
                if job.id in self.confirmed_jobs:continue
                scope=confirmation(job.action,[job.serial],job.payload,self.backup_root.text())
                if scope and QMessageBox.question(self,*scope)!=QMessageBox.StandardButton.Yes:return
                self.confirmed_jobs.add(job.id)
            self.run_result_start=len(self.queue.results)
            self.mirrors.stop_all(); self.render_device_cards()
            # Journal follows the chosen backup root, while device locks are global.
            if self.queue.journal:self.queue.move_journal(Path(self.backup_root.text())/'Queue'/self.queue.journal.name)
            self.queue.cancel.clear()
            self.worker = Worker(self.queue, self.service()); self.worker.message.connect(self.worker_message)
            if any(job.action in ('change','backup-change') for job in self.queue.jobs):
                self.recovery_folder=None;self.recovery_serial=None;self.notice.hide()
            self.worker.finished.connect(self.worker_finished); self.progress.setRange(0, 0); self.status_label.setText('Đang thực hiện…'); self.worker.start()
            self.progress.show()
            for key,item in self.controls.items():
                if key not in ('cancel','log','help'):item.setEnabled(False)
            self.tabs.setEnabled(False);self.device_holder.setEnabled(False)
        except Exception as exc:
            if not self.worker or not self.worker.isRunning():
                self.worker=None;self.restore_idle_controls()
            self.failure(exc)

    def worker_message(self, message):
        self.log.appendPlainText(message)
        if any(token in message for token in ('Checking every packaged', 'Formatting data',
                'Pushing EXP1', 'Installing EXP1', 'Waiting up to', 'SUCCESS:', 'STOP:')):
            self.status_label.setText(message)
        for token,caption in [('reboot TWRP','Đang vào chế độ bảo trì…'),
            ('Ghi + readback','Đang áp dụng và kiểm tra cấu hình…'),
            ('reboot Android','Đang khởi động lại điện thoại…'),
            ('chờ boot/Home','Đang chờ điện thoại sẵn sàng…'),
            ('Probe ','Đang đo thông tin trên máy…'),('Thu CE/DE','Đang sao lưu dữ liệu ứng dụng…')]:
            if token in message:
                self.status_label.setText(caption);break
        for token,caption in [('Khôi phục dữ liệu app','Đang khôi phục ứng dụng…'),('Khôi phục phân vùng','Đang khôi phục hệ thống. Chờ ghi xong để dừng.'),('TWRP backup','Đang sao lưu hệ thống…'),('Cold image backup','Đang sao lưu hệ thống…')]:
            if token in message:self.status_label.setText(caption);break
        for token in ('Đang tạo bản sao','Bản sao đã hoàn tất','Đang khôi phục bản sao','Đã khôi phục dữ liệu; đang cài'):
            if token in message:self.status_label.setText(message);break

    def restore_idle_controls(self):
        self.tabs.setEnabled(True);self.device_holder.setEnabled(True)
        for item in self.controls.values():item.setEnabled(True)
        self.controls['report'].setEnabled(bool(self.latest_report))
        self.progress.setRange(0,1);self.progress.hide()

    def worker_finished(self):
        worker=self.worker
        if worker and worker.isRunning():return
        self.worker=None
        try:self.finished()
        except Exception as exc:
            self.log.appendPlainText('Tác vụ đã kết thúc; lỗi cập nhật giao diện: '+str(exc))
            self.status_label.setText('Tác vụ đã kết thúc · xem Log để kiểm tra lỗi giao diện')
        finally:
            self.restore_idle_controls()
            if worker:worker.deleteLater()
            if self._close_requested:QTimer.singleShot(0,self.close)

    def finished(self):
        import ast
        from .presentation import change_operation_warnings, post_change_text, task_completion_text
        change_actions = ('change', 'backup-change')
        self.tabs.setEnabled(True);self.device_holder.setEnabled(True)
        for item in self.controls.values():item.setEnabled(True)
        self.controls['report'].setEnabled(bool(self.latest_report))
        self.progress.setRange(0, 1); self.progress.setValue(1)
        self.progress.hide()
        results=self.queue.results[getattr(self,'run_result_start',0):];failures=[r for r in results if r['status']=='failed']
        gaps=[r for r in results if r['action'] not in change_actions and r.get('verification')=='verified-with-gaps']
        self.status_label.setText(f'Có {len(failures)} tác vụ chưa hoàn tất' if failures else
            f'Hoàn tất {len(results)} tác vụ; {len(gaps)} còn trường chưa xác minh' if gaps else f'Hoàn tất {len(results)} tác vụ')
        for result in results:
            if result['status']=='complete' and result['action'] in ('profile-backup','apps-backup','partitions-backup','session-restore','session-resume','session-undo','profile-restore','apps-restore','apps-rollback','partitions-restore') and not failures:
                caption=task_completion_text(result['action'],result.get('warnings',[]))
                self.status_label.setText(result['serial']+' · '+caption)
            if result['status']=='complete' and result['action']=='wifi-connect' and not failures:
                self.status_label.setText(result['serial']+' · Đã kết nối Wi-Fi')
            if result['status']=='complete' and result['action']=='post-boot':
                from .presentation import post_boot_warning_names
                names=post_boot_warning_names(result.get('warnings',[]))
                self.recovery_folder=None;self.recovery_serial=None;self.notice.hide()
                if names:
                    text='Chưa hoàn tất: '+', '.join(names)
                    from .presentation import completion_warning_text
                    self.show_completion_notice(text,completion_warning_text(result.get('warnings',[])))
                else:text='Đã hoàn tất thiết lập Android, ngôn ngữ và múi giờ'
                self.status_label.setText(text);self.observed_summary.setText(text)
            if result['status']=='complete' and result['action']=='verify':
                try:
                    value=result['result'];folder=ast.literal_eval(value)['report'] if result['action']!='verify' else value
                    self.show_measured_result(folder,result['serial'])
                except (ValueError,KeyError,TypeError,OSError) as exc:self.log.appendPlainText('Không đọc được báo cáo: '+str(exc))
            if result['status']=='complete' and result['action'] in change_actions:
                self.recovery_folder=None;self.recovery_serial=None;self.notice.hide()
                self.recovery_button.hide()
                acceptance=result.get('acceptance') or {}
                self.observed_summary.setText(post_change_text(result.get('warnings', []),acceptance=acceptance))
                if len(results) == 1:
                    caption = task_completion_text(result['action'],acceptance=acceptance)
                    self.status_label.setText(result['serial'] + ' · ' + caption)
                report = next((summary['report'] for summary in
                               (result.get('acceptance'), result.get('property_verification'))
                               if isinstance(summary, dict) and summary.get('report')), None)
                self.latest_report = Path(report) if report else None
                self.controls['report'].setEnabled(bool(self.latest_report))
                measurement=result.get('completion',{}).get('api_verification')
                if acceptance.get('status')!='failed' and measurement in ('verification-failed','unverified'):
                    problem=describe_error('Đã ghi thông tin; Probe chưa hoàn tất:')
                    self.present_problem(problem,serial=result['serial'])
                    self.observed_summary.setText('Đã ghi thông tin. Chọn “Đo lại bằng Probe”.')
                else:self.probe_retry_serials.discard(self.physical_serial(result['serial']))
            if result['status']=='complete' and result['action']=='quality-check':
                acceptance=result.get('acceptance',{})
                if acceptance.get('report'):
                    self.latest_report=Path(acceptance['report']);self.controls['report'].setEnabled(True)
                    state={'accepted':'đạt các mục trong báo cáo','pending':'còn mục chưa đo','failed':'có mục không đạt'}.get(acceptance.get('status'),'chưa có kết quả')
                    self.observed_summary.setText('Kiểm tra kết quả: '+state+' · mở Báo cáo để xem từng mục')
            if result['status']=='complete' and result['action']=='partitions':
                try:
                    layout=ast.literal_eval(result['result'])
                    self.partition_summary.setText('Đã phát hiện: '+', '.join(name.upper() if name=='efs' else name.title() for name in layout))
                    for name,control in self.partition_choices.items():
                        control.setEnabled(name in layout)
                        if name not in layout:control.setChecked(False)
                except (ValueError,SyntaxError,TypeError):pass
        completed_warnings=[]
        for result in results:
            warnings = result.get('warnings', [])
            if result['action'] in change_actions:
                warnings = change_operation_warnings(warnings)
            if result['status'] == 'complete' and warnings:
                completed_warnings.append((result, warnings))
        if completed_warnings and not failures:
            from .presentation import completion_warning_text,post_boot_warning_names
            message='\n\n'.join(r['serial']+' · '+self.ACTION_NAMES.get(r['action'],r['action'])+'\n'+
                (post_change_text(warnings,acceptance=r.get('acceptance')) if r['action'] in change_actions
                 else completion_warning_text(warnings)) for r,warnings in completed_warnings)
            names=post_boot_warning_names([w for _,warnings in completed_warnings for w in warnings])
            self.show_completion_notice('Còn mục cần xem lại: '+', '.join(names),message)
            self.observed_summary.setText(message)
            self.status_label.setText(f'Hoàn tất {len(results)} tác vụ · {len(completed_warnings)} tác vụ có cảnh báo')
        awaiting=[r for r in results if r['action'] not in change_actions and isinstance(r.get('acceptance'),dict) and
                  (r['acceptance'].get('status')=='failed' or r.get('warnings'))]
        if awaiting and not failures:
            self.status_label.setText(f'Đã thực hiện tác vụ · {len(awaiting)} máy còn cần kiểm tra kết quả')
        if failures:
            # Apply failure presentation last: another device's successful
            # Change/post-boot must not hide the error or its recovery action.
            failed=failures[-1];problem=describe_error(failed['error'])
            if failed['action'] in change_actions:
                problem=self.unfinished_change(failed['serial']) or problem
            self.present_problem(problem,serial=failed['serial'])
            self.observed_summary.setText(failed['serial']+' · '+problem.body+'\n'+problem.next_step)
            self.status_label.setText(f'Có {len(failures)} tác vụ chưa hoàn tất · '+failed['serial']+' · '+problem.title)
        self.update_pending();self.refresh_backups()
        if not results or any(row['action']!='pchanger-import' for row in results):self.refresh_devices()
        if self.always_view.isChecked() and not self._closing and not self._close_requested:
            if not hasattr(self,'finished_mirror_timer'):
                self.finished_mirror_timer=QTimer(self);self.finished_mirror_timer.setSingleShot(True)
                self.finished_mirror_timer.timeout.connect(self.open_finished_mirrors)
            self.finished_mirror_timer.start(200)

    def open_finished_mirrors(self):
        for serial in {r.get('transport_serial',r['serial']) for r in self.queue.results[getattr(self,'run_result_start',0):] if r['status']=='complete' and r['action'] not in ('backup-integrity','rom-installer','pchanger-import')}:
            try:
                self.mirrors.adb=self.service().adb; self.log.appendPlainText('Always View: '+str(self.mirrors.start(serial)))
            except Exception as exc:self.log.appendPlainText('Không mở mirror: '+str(exc))
        self.render_device_cards()

    def choose_apps(self):
        if self.guard_busy():return
        from PySide6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QDialogButtonBox
        from .window_placement import fit_window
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
            fit_window(dialog, owner=self, center=True)
            if dialog.exec()==QDialog.DialogCode.Accepted:
                self.packages.setPlainText('\n'.join(listing.item(row).text() for row in range(listing.count()) if listing.item(row).checkState()==Qt.CheckState.Checked))
                from .app_preferences import save_package_selection
                save_package_selection(self.root,self.packages.toPlainText().splitlines())
                return True
            return False
        except Exception as exc:self.failure(exc);return False

    def integrity_selected(self):
        if self.worker and self.worker.isRunning(): return
        row=self.backups.currentRow()
        if row<0:self.failure('Chọn bản backup');return
        serial=self.backups.item(row,6).text(); folder=self.backups.item(row,8).text()
        try:self.queue.add(Job(serial,'backup-integrity',{'folder':folder}))
        except (OSError,ValueError) as exc:self.failure(exc);return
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
        dialog=QDialog(self);dialog.setWindowTitle('Tác vụ và lịch sử kết quả');dialog.resize(760,480)
        layout=QVBoxLayout(dialog);listing=QPlainTextEdit();listing.setReadOnly(True);layout.addWidget(listing)
        rows=[]
        for job in self.queue.jobs:rows.append('Chờ · '+job.serial+' · '+self.ACTION_NAMES.get(job.action,job.action))
        from .task_history import result_text,read_history
        rows.extend(result_text(result,self.ACTION_NAMES) for result in self.queue.results)
        rows.extend(read_history(Path(self.backup_root.text())/'Queue',self.ACTION_NAMES,exclude=self.queue.journal))
        listing.setPlainText('\n\n'.join(rows) or 'Chưa có tác vụ')
        listing.setToolTip('Tác vụ gián đoạn chỉ được ghi nhận; không tự ghi lại khi mở tool.')
        dialog.exec()

    def rename_backup_selected(self):
        from PySide6.QtWidgets import QInputDialog
        if not self.can_run_immediately():return
        row=self.backups.currentRow()
        if row<0:return
        name,ok=QInputDialog.getText(self,'Đổi tên backup','Tên mới:',text=self.backups.item(row,0).text())
        if not ok:return
        try:
            from .backup_table import rename
            rename(Path(self.backup_root.text()),self.backups.item(row,8).text(),name);self.refresh_backups()
        except Exception as exc:self.failure(exc)

    def backup_name_edited(self,item):
        if item.column()!=0:return
        row=item.row()
        if not self.backups.item(row,4) or self.backups.item(row,4).data(Qt.ItemDataRole.UserRole)!='session':return
        try:
            if not self.can_run_immediately():self.refresh_backups();return
            from .backup_table import rename
            rename(Path(self.backup_root.text()),self.backups.item(row,8).text(),item.text());self.refresh_backups()
        except Exception as exc:self.failure(exc);self.refresh_backups()

    def delete_backup_selected(self,permanent=False):
        if not self.can_run_immediately():return
        row=self.backups.currentRow()
        if row<0:return
        name=self.backups.item(row,0).text()
        message=('XÓA DỮ LIỆU BACKUP VĨNH VIỄN: ' if permanent else 'Chuyển backup sang thư mục old: ')+name
        if QMessageBox.question(self,'Xóa backup',message)!=QMessageBox.StandardButton.Yes:return
        try:
            from .backup_table import delete
            delete(Path(self.backup_root.text()),self.backups.item(row,8).text(),permanent=permanent);self.refresh_backups()
        except Exception as exc:self.failure(exc)

    def refresh_backups(self):
        blocker=None
        try:
            from PySide6.QtCore import QSignalBlocker
            blocker=QSignalBlocker(self.backups)
            from datetime import datetime
            store=self.service().store
            rows = sorted(store.list(),key=lambda row:row['created'],reverse=True); self.backups.setRowCount(len(rows))
            def shown_time(value):
                if not value:return '—'
                try:return datetime.fromisoformat(value).astimezone().strftime('%d/%m/%Y %H:%M')
                except ValueError:return value
            for i, row in enumerate(rows):
                size = sum(f['bytes'] for f in row['files'])
                shown_size = f'{size / 1024**2:.1f} MB' if size >= 1024**2 else f'{size / 1024:.1f} KB'
                name=row.get('name') or {'profile':'Hồ sơ thiết bị','apps':'Dữ liệu ứng dụng','partitions':'Hệ thống'}.get(row['kind'],row['kind'])
                if row.get('imported_from')=='pchanger-4.4':name+=' · Pchanger Info'
                if row['kind']=='partitions':name+=' · '+', '.join(row.get('partitions',{}))
                source_note=row.get('source_note',{})
                values = [name, shown_time(source_note.get('date_created') or row['created']), shown_time(row.get('last_restore') or source_note.get('last_restore')),
                          str(row.get('restore_base_count',0)+len(row.get('restores', []))), row['kind'], shown_size, row['serial'], row['status'], row['folder']]
                values[4]=row.get('backup_mode') or {'profile':'Info','apps':'App','partitions':'System'}.get(row['kind'],row['kind'])
                values[7]={'complete':'Hoàn tất','partial':'Thiếu dữ liệu','incomplete':'Chưa hoàn tất','writing':'Đang ghi'}.get(row['status'],row['status'])
                from .backup_status import restore_status
                restore_label,restore_hint=restore_status(row['folder']) if row['kind']=='session' else ('','')
                if row['kind']=='session':values[7]='Backup '+values[7].lower()
                if restore_label:values[7]+=' · '+restore_label
                for j,value in enumerate(values):
                    item=QTableWidgetItem(value)
                    if j!=0 or row['kind']!='session':item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self.backups.setItem(i,j,item)
                from .backup_ui import imported_scope_text
                source_scope=imported_scope_text(row)
                self.backups.item(i,0).setToolTip(Path(row['folder']).name+('\n'+source_scope if source_scope else ''))
                if source_scope:self.backups.item(i,6).setToolTip('Serial nguồn do người nhập khai báo; chưa xác minh từ backup gốc.')
                self.backups.item(i,4).setData(Qt.ItemDataRole.UserRole,row['kind'])
                self.backups.item(i,7).setData(Qt.ItemDataRole.UserRole,row['status'])
                self.backups.item(i,7).setToolTip('Trạng thái bản sao: '+row['status']+
                    ('\n'+restore_hint if restore_hint else '\nChưa có kết quả Restore được ghi nhận tại bản sao này.'))
            invalid=getattr(store,'list_errors',[])
            self.backup_count.setText(f'Tổng Số: {len(rows)}'+(f' · {len(invalid)} bản ghi lỗi' if invalid else ''))
            self.backup_count.setToolTip('Các manifest chưa đọc được (không tự sửa/xóa):\n'+'\n'.join(invalid) if invalid else '')
            self.filter_backups(self.backup_search.text())
            blocker.unblock();blocker.dismiss()
        except Exception as exc:
            # An error retained by a callback can retain this frame/traceback.
            # A live QSignalBlocker must not outlive its table widget.
            if blocker is not None:blocker.unblock();blocker.dismiss()
            self.failure(exc)

    def restore_selected(self):
        i = self.backups.currentRow()
        if i < 0: self.failure('Chọn bản backup'); return
        if self.backups.item(i,7).data(Qt.ItemDataRole.UserRole)!='complete':self.failure('Bản sao chưa hoàn tất; không thể khôi phục');return
        self.enqueue(self.backups.item(i, 4).data(Qt.ItemDataRole.UserRole)+'-restore', self.backups.item(i, 8).text())

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self._close_requested=True;self.queue.cancel.set()
            self.status_label.setText('Đang hoàn tất tác vụ hiện tại rồi đóng; các tác vụ chưa bắt đầu sẽ được hủy.')
            event.ignore()
        elif self.device_reader and self.device_reader.isRunning():
            self.discovery_timer.stop();self.device_reader.requestInterruption()
            self.device_reader.finished.connect(self.close);event.ignore()
        else:
            self._closing=True
            for timer in self.findChildren(QTimer):timer.stop()
            self.mirrors.stop_all()
            event.accept()


def main():
    app = QApplication(sys.argv)
    font = Path('C:/Windows/Fonts/segoeui.ttf')
    if font.exists(): QFontDatabase.addApplicationFont(str(font))
    app.setFont(QFont('Segoe UI', 10))
    window = Window()
    from .window_placement import fit_window
    window.show();fit_window(window,center=True)
    return app.exec()


if __name__ == '__main__': raise SystemExit(main())
