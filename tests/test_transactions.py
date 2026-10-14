import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from s9tool.rom import Rom
from s9tool.storage import Store


class Transactions(unittest.TestCase):
    def test_write_failure_rolls_back(self):
        with tempfile.TemporaryDirectory() as td:
            adb=Mock();rom=Rom(adb,Store(td));rom.mount=Mock();rom.backup=Mock(return_value=Path(td)/'snapshot')
            rom.write_file=Mock(side_effect=RuntimeError('lost USB'));rom.restore=Mock()
            with self.assertRaises(RuntimeError):rom.apply('a',{'schema':1,'extended':{}})
            rom.restore.assert_called_once_with('a',Path(td)/'snapshot',boot=False)
            adb.android.assert_not_called()

    def test_boot_failure_never_rewrites(self):
        with tempfile.TemporaryDirectory() as td:
            adb=Mock();adb.android.side_effect=RuntimeError('timeout')
            rom=Rom(adb,Store(td));rom.mount=Mock();rom.backup=Mock(return_value=Path(td)/'snapshot');rom.write_file=Mock();rom.restore=Mock()
            with self.assertRaises(RuntimeError):rom.apply('a',{'schema':1,'extended':{}})
            self.assertEqual(rom.write_file.call_count,2);rom.restore.assert_not_called()


if __name__=='__main__':unittest.main()


class BuildWriterTests(unittest.TestCase):
    def test_base_props_are_added_and_partition_props_updated(self):
        from s9tool.rom import build_properties
        result=build_properties('ro.product.system.model=OLD\nro.product.system.name=aosp\nro.build.version.sdk=32\nro.product.cpu.abi=arm64-v8a\n',{'model':'NEW','product':'newproduct'})
        self.assertIn('ro.product.model=NEW\n',result)
        self.assertIn('ro.product.name=newproduct\n',result)
        self.assertIn('ro.product.system.model=NEW\n',result)
        self.assertIn('ro.build.version.sdk=32\n',result)
        self.assertIn('ro.product.cpu.abi=arm64-v8a\n',result)
        self.assertEqual(build_properties(result,{'model':'NEW','product':'newproduct'}),result)
