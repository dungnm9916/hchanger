import tempfile
import unittest
from pathlib import Path
from s9tool.catalog import import_catalog, unescape


class CatalogTests(unittest.TestCase):
    def test_java_properties_escaping(self):
        self.assertEqual(unescape(r'https\://site.test/a\=b'),'https://site.test/a=b')

    def test_references_do_not_invent_build(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'models.properties';prefix='a'*64+'.'
            p.write_text('\n'.join(prefix+k+'='+v for k,v in {'brand':'samsung','model':'S9','source':'https://source.test','ram':'4 GB LPDDR4X'}.items()))
            result=import_catalog(p)
            self.assertEqual(result[0]['build'],{})
            self.assertEqual(result[0]['extended']['memory.totalBytes'],'4294967296')

    def test_cpu_availability_and_hardware_targets_are_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'models.properties';prefix='b'*64+'.'
            facts={'brand':'samsung','model':'S9','source':'https://source.test','product':'starlte','gpu.vendor':'ARM','gpu.renderer':'Mali-G72','cpu.coreCount':'1','cpu.identities':'41:d05:0:1','cpu.maxFrequenciesKHz':'1790000','cpu.referenceStatus':'synthetic-reference','cpu.procAvailable':'true','cpu.frequencyAvailable':'true'}
            p.write_text('\n'.join(prefix+k+'='+v for k,v in facts.items()))
            result=import_catalog(p)[0]['extended']
            self.assertEqual(result['cpu.procAvailable'],'true')
            self.assertEqual(result['cpu.frequencyAvailable'],'true')
            self.assertEqual(result['hardware.product'],'starlte')
            self.assertEqual(result['hardware.gpu.renderer'],'Mali-G72')

    def test_ambiguous_ram_preserves_real_memory(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'models.properties';prefix='a'*64+'.'
            p.write_text('\n'.join(prefix+k+'='+v for k,v in {'brand':'samsung','model':'S9','source':'https://source.test','ram':'4/6 GB'}.items()))
            self.assertEqual(import_catalog(p)[0]['extended']['memory.enabled'],'false')


if __name__=='__main__':unittest.main()
