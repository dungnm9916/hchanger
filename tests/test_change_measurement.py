import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from s9tool.service import Service
from s9tool.queue import Job

class ChangeMeasurementTests(unittest.TestCase):
    def test_reference_without_consistent_build_aborts_before_adb(self):
        with tempfile.TemporaryDirectory() as td:
            service=Service(Path(td)/'adb.exe',Path(td)/'backups',Path(td)/'probe.apk',lambda *_:None)
            service.adb=Mock();service.rom=Mock()
            profile={'schema':1,'extended':{'hardware.bound':'true','hardware.model':'Pixel 6','hardware.product':'oriole'}}
            with self.assertRaisesRegex(ValueError,'Chưa ghi lên máy'):service.execute(Job('fixture','change',{'profile':profile}))
            service.adb.inspect.assert_not_called();service.rom.apply.assert_not_called()
    def test_incomplete_before_measurement_aborts_before_write(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);out=root/'before';out.mkdir();(out/'report.json').write_text(json.dumps({'status':'partial'}),encoding='utf-8')
            service=Service(root/'adb.exe',root/'backups',root/'probe.apk',lambda *_:None)
            service.adb=Mock();service.rom=Mock()
            with patch('s9tool.service.verify',return_value=out):
                with self.assertRaisesRegex(RuntimeError,'chưa ghi cấu hình'):
                    service.execute(Job('fixture','change',{'profile':{'schema':1,'extended':{}},'packages':[]}))
            service.rom.apply.assert_not_called()
    def test_discovery_returns_android_without_partition_write(self):
        with tempfile.TemporaryDirectory() as td:
            service=Service(Path(td)/'adb.exe',Path(td)/'backups',log=lambda *_:None)
            service.adb=Mock();service.partitions=Mock();service.partitions.discover.return_value={'boot':{'bytes':1024}}
            result=service.execute(Job('fixture','partitions',{}))
            self.assertIn('boot',result);service.adb.android.assert_called_once_with('fixture')
            service.partitions.restore.assert_not_called()
