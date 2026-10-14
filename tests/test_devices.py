import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from s9tool.adb import Adb, DeviceError
from s9tool.locking import DeviceLease
from s9tool.apps import Apps
from s9tool.partitions import Partitions, completed
from s9tool.storage import Store


class DeviceTests(unittest.TestCase):
    def test_emulator_is_not_physical_device(self):
        adb=Adb(Path('adb.exe'));adb.run=Mock(return_value='List of devices attached\nemulator-5554 device device:emu64xa\nphone recovery device:starlte\n')
        self.assertEqual(adb.devices(),[{'serial':'phone','state':'recovery','device':'starlte'}])

    def test_wifi_mdns_device_is_not_usb(self):
        adb=Adb(Path('adb.exe')); adb.run=Mock(return_value='List of devices attached\nphone device device:starlte\nadb-other-pair._adb-tls-connect._tcp device device:b0q\n192.168.1.5:5555 device device:b0q\n')
        self.assertEqual([d['serial'] for d in adb.devices()], ['phone'])

    def test_mounted_data_does_not_call_twrp_mount(self):
        adb=Adb(Path('adb.exe'));adb.shell=Mock(side_effect=['/dev/block/by-name/USERDATA /data ext4 rw 0 0',''])
        adb.prop=Mock(return_value='unencrypted')
        adb.require_data('phone')
        self.assertNotIn('twrp mount data',[call.args[1] for call in adb.shell.call_args_list])

    def test_app_launch_waits_for_stable_pid(self):
        from unittest.mock import patch
        adb=Mock();adb.shell.side_effect=['com.test/.Main','Status: ok','','123','123']
        apps=Apps(adb,Mock(),Mock())
        with patch('s9tool.apps.time.sleep'):apps._launch('phone','com.test')
        self.assertEqual(adb.shell.call_count,5)

    def test_cpu_topology_guard_counts_ranges(self):
        from s9tool.adb import cpu_topology_count
        self.assertEqual(cpu_topology_count('0-7\n'),8)
        self.assertEqual(cpu_topology_count('0-3,6-7'),6)
        for text in ('','0-9999','7-0','ERROR'):
            with self.assertRaises(DeviceError):cpu_topology_count(text)

    def test_unauthorized_device_blocked(self):
        adb=Adb(Path('adb.exe'));adb.devices=Mock(return_value=[{'serial':'a','state':'unauthorized'}])
        with self.assertRaises(DeviceError):adb.inspect('a')

    def test_root_absence_not_bypassed(self):
        adb=Mock();adb.inspect.return_value={'twrp':'','api':'32'}
        apps=Apps(adb,Mock(),Mock());apps.list=Mock(return_value=['com.test.app'])
        adb.shell.side_effect=['0','RUNNING_LOCKED']
        with self.assertRaises(DeviceError):apps.metadata('a','com.test.app')

    def test_cross_process_style_lease(self):
        with tempfile.TemporaryDirectory() as td:
            a=DeviceLease(Path(td)/'device.lock');b=DeviceLease(Path(td)/'device.lock')
            a.acquire()
            try:
                with self.assertRaises(RuntimeError):b.acquire()
            finally:a.release()
            b.acquire();b.release()

    def test_partition_layout_detects_raw_fallback(self):
        adb=Mock();adb.shell.side_effect=['/system ext4 /dev/block/by-name/SYSTEM flags=backup=0\n/boot emmc /dev/block/by-name/BOOT','1000','2000']
        p=Partitions(adb,Mock());rows=p.discover('a')
        self.assertEqual(rows['system']['method'],'raw-gzip-in-twrp')
        self.assertEqual(rows['boot']['method'],'twrp')

    def test_wrong_serial_restore_stops_before_adb(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(td);folder,m=store.begin('a','apps',{})
            (folder/'data').write_bytes(b'x');store.finish(folder,m)
            adb=Mock();apps=Apps(adb,store,Mock())
            with self.assertRaises(ValueError):apps.restore('b',folder)
            adb.inspect.assert_not_called()

    def test_metadata_keeps_all_apk_splits(self):
        adb=Mock();apps=Apps(adb,Mock(),Mock());apps.list=Mock(return_value=['com.test.app'])
        adb.shell.side_effect=['0','RUNNING_UNLOCKED','versionCode=7 userId=10300 signatures=[abc]',
                               'package:/data/app/base.apk\npackage:/data/app/split.arm64.apk']
        adb.prop.return_value='32'
        m=apps.metadata('a','com.test.app');self.assertEqual(len(m['apk_paths']),2);self.assertEqual(m['uid'],10300)

    def test_system_app_backup_rejected(self):
        apps=Apps(Mock(),Mock(),Mock());apps.list=Mock(return_value=[])
        with self.assertRaises(DeviceError):apps.metadata('a','com.android.systemui')

    def test_twrp_actual_completion_marker_and_stale_log(self):
        marker='[RESTORE COMPLETED IN 2 SECONDS]'
        self.assertTrue(completed('',marker,'','RESTORE'))
        self.assertFalse(completed(marker,marker,'','RESTORE'))


class BootTransportTests(unittest.TestCase):
    def test_expected_recovery_reconnect_is_waited_without_reboot_retry(self):
        from s9tool.adb import TransportError
        from unittest.mock import patch
        adb=Adb(Path('adb.exe'));adb.inspect=Mock(side_effect=[{'twrp':''},TransportError('device not found'),{'twrp':'3.7'}]);adb.prop=Mock(return_value='');adb.run=Mock();adb.shell=Mock()
        with patch('s9tool.adb.time.sleep'):self.assertEqual(adb.recovery('phone')['twrp'],'3.7')
        adb.run.assert_called_once_with(['reboot','recovery'],'phone')
    def test_expected_android_reconnect_preserves_stable_home_requirement(self):
        from s9tool.adb import TransportError
        from unittest.mock import patch
        adb=Adb(Path('adb.exe'));adb.run=Mock();adb.inspect=Mock(return_value={'serial':'phone'})
        first=True
        def prop(serial,key):
            nonlocal first
            if first:first=False;raise TransportError('device not found')
            return {'ro.twrp.version':'','sys.boot_completed':'1','init.svc.bootanim':'stopped'}[key]
        adb.prop=Mock(side_effect=prop);adb.shell=Mock(return_value='mCurrentFocus=Launcher')
        with patch('s9tool.adb.time.sleep'):self.assertEqual(adb.android('phone'),{'serial':'phone'})
        adb.run.assert_called_once_with(['reboot'],'phone')
    def test_daemon_failure_not_hidden_by_recovery_wait(self):
        from s9tool.adb import InfrastructureError
        adb=Adb(Path('adb.exe'));adb.inspect=Mock(side_effect=[{'twrp':''},InfrastructureError('daemon failed')]);adb.prop=Mock(return_value='');adb.run=Mock()
        with self.assertRaises(InfrastructureError):adb.recovery('phone')

if __name__=='__main__':unittest.main()
