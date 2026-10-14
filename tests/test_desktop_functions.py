import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock,patch
from s9tool.mirror import Mirrors
from s9tool.apk import install_apk
from s9tool.adb import DeviceError

class DesktopFunctions(unittest.TestCase):
    def test_mirror_requires_android_before_spawn(self):
        adb=Mock();adb.inspect.return_value={'twrp':'3.7','api':'32'}
        m=Mirrors('scrcpy.exe',adb,'logs')
        with patch('s9tool.mirror.subprocess.Popen') as spawn:
            with self.assertRaises(DeviceError):m.start('phone')
            spawn.assert_not_called()

    def test_mirror_serial_env_idempotent_and_owned_shutdown(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'scrcpy.exe').touch();(root/'scrcpy-server').touch()
            adb=Mock();adb.exe=str(root/'adb.exe');adb.inspect.return_value={'twrp':'','api':'32'}
            proc=Mock();proc.poll.return_value=None
            m=Mirrors(root/'scrcpy.exe',adb,root/'logs')
            with patch('s9tool.mirror.subprocess.Popen',return_value=proc) as spawn:
                first=m.start('phone');self.assertEqual(m.start('phone'),first)
                self.assertEqual(spawn.call_count,1)
                args,kw=spawn.call_args
                self.assertEqual(args[0][1:3],['--serial','phone'])
                self.assertEqual(kw['env']['ADB'],adb.exe)
                m.stop_all();proc.terminate.assert_called_once();proc.wait.assert_called_once()
                self.assertEqual(m.sessions,{})

    def test_bad_apk_fails_before_adb(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'bad.apk'
            with zipfile.ZipFile(p,'w') as z:z.writestr('bad.txt','x')
            adb=Mock()
            with self.assertRaises(ValueError):install_apk(adb,'phone',p)
            adb.inspect.assert_not_called()

    def test_apk_android_install_failure_not_reported_success(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'app.apk'
            with zipfile.ZipFile(p,'w') as z:z.writestr('AndroidManifest.xml','test')
            adb=Mock();adb.inspect.return_value={'twrp':'','api':'32'};adb.run.return_value='Failure [SIGNATURE_MISMATCH]'
            with self.assertRaises(DeviceError):install_apk(adb,'phone',p)
            self.assertNotIn('-d',adb.run.call_args.args[0])
