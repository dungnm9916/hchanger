import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QMessageBox,QCheckBox,QTableWidgetItem
from s9tool.gui import Window
from s9tool.queue import Job

class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.w=Window();self.w.show();self.app.processEvents()
        self.w.queue.journal=None
        self.errors=[];self.w.failure=self.errors.append
        self.confirm=patch('s9tool.gui.QMessageBox.question',return_value=QMessageBox.StandardButton.Yes);self.confirm.start()
        self.service=Mock();self.service.adb.devices.return_value=[{'serial':'fixture','state':'device','device':'starlte'}];self.service.store.list.return_value=[]
        self.service.store.load.return_value={'partitions':[],'packages':[]}
        self.service_patch=patch.object(self.w,'service',return_value=self.service);self.service_patch.start()
        self.w.refresh_devices();self.w.devices.item(0,0).setCheckState(Qt.CheckState.Checked)
    def tearDown(self):self.w.close();self.app.processEvents();self.service_patch.stop();self.confirm.stop()
    def click(self,key):
        b=self.w.controls[key];QTest.mouseClick(b,Qt.MouseButton.LeftButton);self.app.processEvents()
    def test_selected_profile_matches_preview_at_start(self):
        self.assertEqual(json.loads(self.w.editor.toPlainText()),self.w.catalog.currentData())
    def test_refresh_keeps_selection(self):
        self.click('refresh_devices');self.assertEqual(self.w.selected(),['fixture'])
    def test_serial_choice_entire_row_is_clickable(self):
        from PySide6.QtCore import QPoint
        checkbox=self.w.findChild(QCheckBox,'select_fixture')
        checkbox.setChecked(False)
        QTest.mouseClick(checkbox,Qt.MouseButton.LeftButton,pos=QPoint(checkbox.width()-3,checkbox.height()//2))
        self.assertEqual(self.w.selected(),['fixture'])
    def test_reconnected_selected_serial_remains_selected(self):
        self.click('refresh_devices')
        self.service.adb.devices.return_value=[];self.click('refresh_devices')
        self.service.adb.devices.return_value=[{'serial':'fixture','state':'device'},{'serial':'other','state':'device'}]
        self.click('refresh_devices');self.assertEqual(self.w.selected(),['fixture'])
    def test_refresh_never_leaves_visible_stale_device_cards(self):
        from PySide6.QtWidgets import QFrame
        for _ in range(3):self.w.render_device_cards()
        self.app.processEvents()
        cards=[f for f in self.w.findChildren(QFrame) if f.objectName()=='deviceCard' and not f.isHidden()]
        self.assertEqual(len(cards),self.w.devices.rowCount())
    def test_pchanger_reference_geometry_and_two_default_tabs(self):
        self.assertEqual((self.w.width(),self.w.height()),(1069,651))
        self.assertEqual(self.w.tabs.x(),340)
        self.assertEqual(self.w.tabs.tabText(0),'Change')
        self.assertEqual(self.w.tabs.tabText(1),'Backup && Restore')
        self.assertFalse(self.w.tabs.tabBar().isTabVisible(2))
        self.assertEqual(self.w.catalog.geometry().getRect(),(120,57,150,30))
    def test_device_icons_are_one_row_in_original_order(self):
        from PySide6.QtWidgets import QPushButton
        buttons=[self.w.findChild(QPushButton,'device_'+a+'_fixture') for a in ('None','change','mirror','backup-change','restore-tab','install-apk')]
        self.assertTrue(all(buttons));self.assertEqual(len({b.y() for b in buttons}),1)
        self.assertEqual([b.width() for b in buttons],[40]*6)
    def test_card_click_auto_runs_after_confirmation_only(self):
        with patch.object(self.w,'start_queue') as run:
            self.w.device_card_click(0,'change');run.assert_called_once()
        self.w.queue.jobs.clear()
        with patch('s9tool.gui.QMessageBox.question',return_value=QMessageBox.StandardButton.No),patch.object(self.w,'start_queue') as run:
            self.w.device_card_click(0,'change');run.assert_not_called();self.assertFalse(self.w.queue.jobs)
    def test_brand_filter_keeps_matching_whole_profiles(self):
        self.w.brand_combo.setCurrentText('google')
        self.assertTrue(self.w.catalog.count())
        for i in range(self.w.catalog.count()):
            data=self.w.catalog.itemData(i);self.assertEqual(data.get('build',{}).get('brand') or data['extended']['hardware.brand'],'google')
    def test_change_requires_real_selection_and_queues_profile(self):
        self.click('change');self.assertEqual(self.w.queue.jobs[-1].action,'change');self.assertIn('profile',self.w.queue.jobs[-1].payload)
        self.w.catalog.setEditText('unselected-query');self.click('change');self.assertEqual(len(self.w.queue.jobs),1);self.assertTrue(self.errors)
    def test_verify_and_profile_backup_buttons(self):
        self.click('verify');self.click('backup_profile');self.assertEqual([j.action for j in self.w.queue.jobs],['verify','profile-backup'])
    def test_backup_change_requires_apps(self):
        self.w.backup_option.setCurrentIndex(1);self.click('change');self.assertFalse(self.w.queue.jobs)
        self.w.packages.setPlainText('com.example.fixture');self.click('change');self.assertEqual(self.w.queue.jobs[-1].action,'backup-change')
    def test_cancel_idle_removes_pending_jobs(self):
        self.click('verify');self.click('cancel');self.assertFalse(self.w.queue.jobs)
    def test_run_empty_does_not_start_worker(self):
        self.click('run');self.assertIsNone(self.w.worker)
    def test_worker_blocks_mutations(self):
        self.w.worker=Mock();self.w.worker.isRunning.return_value=True;self.click('change');self.assertFalse(self.w.queue.jobs);self.assertTrue(self.errors)
        self.click('cancel');self.assertTrue(self.w.queue.cancel.is_set());self.w.worker=None
    def test_random_and_advanced(self):
        self.click('random_model');self.assertEqual(json.loads(self.w.editor.toPlainText())['name'],self.w.catalog.currentData()['name'])
        self.click('random_profile');self.click('advanced');self.assertTrue(self.w.details.isVisible())
    def test_country_and_sim_random_are_clickable_and_consistent(self):
        QTest.mouseClick(self.w.random_country,Qt.MouseButton.LeftButton)
        QTest.mouseClick(self.w.random_sim,Qt.MouseButton.LeftButton)
        self.assertTrue(self.w.random_country.isChecked());self.assertTrue(self.w.random_sim.isChecked())
        for _ in range(15):
            self.w.random_region_choices();data=json.loads(self.w.editor.toPlainText())
            region=self.w.country_combo.currentData();carrier=self.w.sim_combo.currentData()
            self.assertIn(carrier,region['carriers'])
            self.assertEqual(data['extended']['gps.latitude'],region['latitude'])
            self.assertEqual(data['identity']['operator.numeric'],carrier['numeric'])
    def test_region_selection_survives_model_change_and_is_queued(self):
        self.w.country_combo.setCurrentIndex(1);self.w.country_selected()
        self.w.sim_combo.setCurrentIndex(1);self.w.sim_selected()
        before=json.loads(self.w.editor.toPlainText())
        self.w.random_model();self.click('change');profile=self.w.queue.jobs[-1].payload['profile']
        self.assertEqual(profile['identity']['operator.numeric'],before['identity']['operator.numeric'])
        self.assertEqual(profile['extended']['gps.latitude'],before['extended']['gps.latitude'])
    def test_custom_sim_name_does_not_retain_preset_numeric(self):
        self.w.sim_combo.setCurrentIndex(1);self.w.sim_selected()
        self.w.sim_combo.setEditText('Custom test operator');self.w.sim_selected()
        identity=json.loads(self.w.editor.toPlainText())['identity']
        self.assertEqual(identity['operator.name'],'Custom test operator');self.assertNotIn('operator.numeric',identity)
    def test_country_current_disables_gps_and_advanced_syncs_sim(self):
        self.w.country_combo.setCurrentIndex(1);self.w.country_selected()
        self.w.country_combo.setCurrentIndex(0);self.w.country_selected()
        self.assertEqual(json.loads(self.w.editor.toPlainText())['extended']['gps.enabled'],'false')
        self.w.profile_fields[('identity','operator.name')].setText('Advanced name');self.w.form_to_profile()
        self.assertEqual(self.w.sim_combo.currentText(),'Advanced name')
    def test_random_many_devices_gets_independent_payloads(self):
        self.service.adb.devices.return_value=[{'serial':'a','state':'device','device':'starlte'},{'serial':'b','state':'device','device':'starlte'}]
        self.w.refresh_devices()
        for row in range(2):self.w.devices.item(row,0).setCheckState(Qt.CheckState.Checked)
        self.w.random_brand.setChecked(True);self.w.random_country.setChecked(True);self.w.random_sim.setChecked(True)
        self.click('change');jobs=list(self.w.queue.jobs)
        self.assertEqual([j.serial for j in jobs],['a','b'])
        self.assertNotEqual(jobs[0].payload['profile']['seed'],jobs[1].payload['profile']['seed'])
        self.assertIsNot(jobs[0].payload,jobs[1].payload)
    def test_random_confirmation_cancel_never_queues(self):
        self.w.random_country.setChecked(True);self.w.random_sim.setChecked(True)
        with patch('s9tool.gui.QMessageBox.question',return_value=QMessageBox.StandardButton.No):self.click('change')
        self.assertFalse(self.w.queue.jobs)
    def test_invalid_json_country_sim_callbacks_show_error(self):
        self.w.editor.setPlainText('invalid JSON');self.w.country_selected();self.w.sim_selected()
        self.assertEqual(len(self.errors),2);self.assertFalse(self.w.queue.jobs)
    def test_restore_rejects_multiple_devices_before_queueing(self):
        self.service.adb.devices.return_value=[{'serial':'a','state':'device'},{'serial':'b','state':'device'}];self.w.refresh_devices()
        for row in range(2):self.w.devices.item(row,0).setCheckState(Qt.CheckState.Checked)
        self.w.enqueue('apps-restore','fixture-folder');self.assertFalse(self.w.queue.jobs)
        self.assertIn('một máy',str(self.errors[-1]))
    def test_user_readable_usb_error_and_system_progress(self):
        self.assertIn('Mất kết nối',self.w.readable_error('device offline'))
        self.w.worker_message('Khôi phục phân vùng image: system')
        self.assertIn('Chờ ghi xong',self.w.status_label.text())
    def test_new_resume_action_and_apk_backup_are_reachable(self):
        self.w.backups.setRowCount(1)
        for col,text in enumerate(['App','date','-', '0','App','1 KB','fixture','Hoàn tất','fixture-folder']):self.w.backups.setItem(0,col,QTableWidgetItem(text))
        self.w.backups.item(0,4).setData(Qt.ItemDataRole.UserRole,'apps');self.w.backups.selectRow(0)
        self.w.verify_restored_selected();self.assertEqual(self.w.queue.jobs[-1].action,'apps-verify')
        with patch('pathlib.Path.read_text',return_value='{"apps":[{"package":"com.test.app"}]}'),patch('PySide6.QtWidgets.QInputDialog.getItem',return_value=('com.test.app',True)):
            self.w.install_backup_selected()
        self.assertEqual(self.w.queue.jobs[-1].action,'install-backup-apk');self.assertEqual(self.w.queue.jobs[-1].payload['package'],'com.test.app')
    def test_app_and_partition_actions(self):
        self.w.tabs.setCurrentIndex(1);self.click('backup_apps');self.assertFalse(self.w.queue.jobs)
        self.w.packages.setPlainText('com.example.fixture');self.click('backup_apps');self.click('discover_partitions');self.click('backup_partitions')
        self.assertEqual([j.action for j in self.w.queue.jobs],['apps-backup','partitions','partitions-backup'])
        for c in self.w.partition_choices.values():c.setChecked(False)
        self.assertEqual(self.w.partitions.text(),'');self.click('backup_partitions');self.assertEqual(len(self.w.queue.jobs),3)
    def test_restore_uses_kind_metadata(self):
        self.manifest_read=patch('pathlib.Path.read_text',return_value=json.dumps({'serial':'fixture','status':'complete','partitions':[]}))
        self.w.tabs.setCurrentIndex(1);self.w.backups.setRowCount(1)
        for col,text in enumerate(['name','date','-', '0','Hồ sơ','1 KB','fixture','Hoàn tất','fixture-folder']):self.w.backups.setItem(0,col,QTableWidgetItem(text))
        self.w.backups.item(0,4).setData(Qt.ItemDataRole.UserRole,'profile');self.w.backups.item(0,7).setData(Qt.ItemDataRole.UserRole,'complete');self.w.backups.selectRow(0)
        with self.manifest_read:self.click('restore')
        self.assertEqual(self.w.queue.jobs[-1].action,'profile-restore')
        self.w.backups.item(0,7).setData(Qt.ItemDataRole.UserRole,'partial');self.click('restore');self.assertEqual(len(self.w.queue.jobs),1)
        self.click('integrity');self.assertEqual(self.w.queue.jobs[-1].action,'backup-integrity')
        self.click('rollback');self.assertTrue(self.errors)
    def test_finished_reports_failure_and_reenables(self):
        self.w.queue.results.append({'action':'change','serial':'fixture','status':'failed','error':'USB disconnected'})
        self.w.finished();self.assertIn('chưa hoàn tất',self.w.status_label.text());self.assertIn('USB',self.w.observed_summary.text())
    def test_report_missing_is_not_opened(self):
        with patch('PySide6.QtGui.QDesktopServices.openUrl') as opening:
            self.w.open_latest_report();opening.assert_not_called()
    def test_settings_log_navigation(self):
        self.click('settings');self.assertEqual(self.w.tabs.currentIndex(),2)
        self.click('log');self.assertTrue(self.w.log_panel.isVisible());self.w.log.setPlainText('test');self.click('clear_log');self.assertEqual(self.w.log.toPlainText(),'')
    def test_card_mirror_dispatch_and_restore_navigation(self):
        with patch.object(self.w,'toggle_mirror') as mirror:
            button=self.w.findChild(__import__('PySide6.QtWidgets',fromlist=['QPushButton']).QPushButton,'device_mirror_fixture')
            QTest.mouseClick(button,Qt.MouseButton.LeftButton);mirror.assert_called_once_with(0)
        self.w.device_card_action(0,'restore-tab');self.assertEqual(self.w.tabs.currentIndex(),1)
    def test_safe_cancel_does_not_interrupt_running_worker(self):
        self.w.worker=Mock();self.w.worker.isRunning.return_value=True;self.click('cancel');self.w.worker.terminate.assert_not_called();self.w.worker=None

    def test_profile_open_save_and_import_dialogs(self):
        with tempfile.TemporaryDirectory() as td:
            source=Path(td)/'profile.json';saved=Path(td)/'saved.json'
            profile=json.loads(self.w.editor.toPlainText());source.write_text(json.dumps(profile),encoding='utf-8')
            with patch('s9tool.gui.QFileDialog.getOpenFileName',return_value=(str(source),'')):self.click('open_profile')
            with patch('s9tool.gui.QFileDialog.getSaveFileName',return_value=(str(saved),'')):self.click('save_profile')
            self.assertEqual(json.loads(saved.read_text(encoding='utf-8')),profile)
            # Import cancelled must not replace the user's catalogue.
            count=self.w.catalog.count()
            with patch('s9tool.gui.QFileDialog.getOpenFileName',return_value=('','')):self.w.import_catalog()
            self.assertEqual(self.w.catalog.count(),count)

    def test_apk_icon_queues_selected_file(self):
        with patch('s9tool.gui.QFileDialog.getOpenFileName',return_value=('fixture.apk','')):
            self.w.device_card_action(0,'install-apk')
        self.assertEqual(self.w.queue.jobs[-1].payload['apk'],'fixture.apk')
        self.assertEqual(self.w.queue.jobs[-1].action,'install-apk')

    def test_worker_routes_real_signals_and_does_not_hide_failed_job(self):
        import time
        self.service.execute.side_effect=RuntimeError('readback failed')
        self.click('verify');self.click('run')
        self.assertFalse(self.w.controls['change'].isEnabled())
        deadline=time.monotonic()+5
        while self.w.worker.isRunning() and time.monotonic()<deadline:QTest.qWait(10)
        QTest.qWait(30)
        self.assertIn('readback failed',self.w.observed_summary.text())
        self.assertTrue(self.w.controls['change'].isEnabled())

    def test_settings_folder_picker_and_help(self):
        with patch('s9tool.gui.QFileDialog.getExistingDirectory',return_value='fixture-backups'):
            self.w.choose_path(self.w.backup_root,'Lưu backup')
        self.assertEqual(self.w.backup_root.text(),'fixture-backups')
        with patch('s9tool.gui.QMessageBox.information') as help_dialog:self.click('help');help_dialog.assert_called_once()

    def test_backup_search_and_open_folder(self):
        with tempfile.TemporaryDirectory() as td:
            self.w.backup_root.setText(td)
            with patch('PySide6.QtGui.QDesktopServices.openUrl') as opening:
                self.w.open_backup_folder();opening.assert_called_once()
        self.w.backups.setRowCount(1);self.w.backups.setItem(0,0,QTableWidgetItem('needle'))
        self.w.backup_search.setText('missing');self.assertTrue(self.w.backups.isRowHidden(0))
        self.w.backup_search.setText('needle');self.assertFalse(self.w.backups.isRowHidden(0))

if __name__=='__main__':unittest.main()
