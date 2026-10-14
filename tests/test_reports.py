import json
import tempfile
import unittest
from pathlib import Path
from s9tool.reports import comparison

class ComparisonTests(unittest.TestCase):
    def report(self,path,samples):
        path.mkdir();(path/'report.json').write_text(json.dumps({'samples':samples,'device':{'serial':'test'}}),encoding='utf-8')
    def test_before_after_two_samples_and_html_escape(self):
        with tempfile.TemporaryDirectory() as td:
            a,b=Path(td)/'before',Path(td)/'after'
            self.report(a,[{'build':{'model':'S9','api':32}}]*2)
            self.report(b,[{'build':{'model':'<Pixel>','api':32}}]*2)
            rows={r['key']:r for r in comparison(a,b)}
            self.assertEqual(rows['build.model']['status'],'Đã thay đổi')
            self.assertEqual(rows['build.api']['status'],'Giữ nguyên')
            self.assertEqual(rows['memoryTotal']['status'],'Chưa đo đủ')
            self.assertIn('&lt;Pixel&gt;',(b/'comparison.html').read_text(encoding='utf-8'))
    def test_unstable_readings_never_reported_changed(self):
        with tempfile.TemporaryDirectory() as td:
            a,b=Path(td)/'before',Path(td)/'after'
            self.report(a,[{'dpi':420},{'dpi':480}]);self.report(b,[{'dpi':420}]*2)
            rows={r['key']:r for r in comparison(a,b)}
            self.assertEqual(rows['dpi']['status'],'Không ổn định')
