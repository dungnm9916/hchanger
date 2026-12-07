import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from s9tool.probe import verify
from s9tool.rom import HASHES,valid_target


class ProbeMeasurementTests(unittest.TestCase):
    def test_vulkan_name_requires_complete_untampered_jni_reading(self):
        import copy
        from s9tool.probe import vulkan_device_name
        value={'status':'OBSERVED','api_domain':'VULKAN','create_result':0,'count_result':0,
            'list_result':0,'list_called':True,'instance_destroy_called':True,
            'initial_device_count':1,'returned_device_count':1,
            'devices':[{'source':'vkGetPhysicalDeviceProperties','status':'OBSERVED','result_status':'VOID_API',
                        'name_truncated':False,'name':'Mali-G78'}]}
        def sample(v):
            return {'gpuCollector':{'status':'INVOKED','bundled':True,'library_loaded':True,'jni_invoked':True,
                'raw_json':json.dumps({'schema':1,'source':'NATIVE_GPU','jni_invoked':True,'vulkan':v})},
                'gpuObservations':{'vulkan':copy.deepcopy(v)}}
        good=sample(value)
        self.assertEqual(vulkan_device_name(good),'Mali-G78')
        bad=copy.deepcopy(good);bad['gpuObservations']['vulkan']['devices'][0]['name']='Changed'
        self.assertIsNone(vulkan_device_name(bad))
        for changes in ({'status':'UNKNOWN'},{'list_result':5},{'returned_device_count':2},
                        {'instance_destroy_called':False},{'create_result':False},{'initial_device_count':True}):
            with self.subTest(changes=changes):self.assertIsNone(vulkan_device_name(sample({**value,**changes})))
        for name,expected in [('Mali-G78','match'),('Mali-G72','different')]:
            v=copy.deepcopy(value);v['devices'][0]['name']=name
            report=self.measure(sample(v),{'schema':1,'identity':{'gpu.renderer':'Mali-G78'}})
            self.assertEqual(next(c for c in report['checks'] if c['key']=='gpu.vulkan.deviceName')['status'],expected)
        report=self.measure({}, {'schema':1,'identity':{'gpu.renderer':'Mali-G78'}})
        self.assertEqual(next(c for c in report['checks'] if c['key']=='gpu.vulkan.deviceName')['status'],'unverified')

    def test_added_build_fields_and_time_units_remain_independent_from_vendor(self):
        fields={'.utc=':'1700000000','.tags=':'release-keys','.type=':'user','.user=':'builder','.host=':'host','.bootloader=':'BL'}
        sample={'build':{'timeMillis':1700000000000,'tags':'release-keys','type':'user','user':'builder','host':'host','bootloader':'BL'}}
        report=self.measure(sample,{'schema':1,'pchanger':{'main':{**fields,'.date=':'some date'},'vendor':fields}})
        checks={c['key']:c for c in report['checks']}
        for key in fields:
            self.assertEqual(checks['pchanger.main.'+key]['status'],'match')
            self.assertEqual(checks['pchanger.vendor.'+key]['status'],'unverified')
        self.assertEqual(checks['pchanger.main..date=']['status'],'unverified')
        sample['build']['timeMillis']=-1
        self.assertEqual(next(c for c in self.measure(sample,{'schema':1,'pchanger':{'main':fields}})['checks'] if c['key']=='pchanger.main..utc=')['status'],'unverified')
        sample['build']['timeMillis']=1700000001000
        self.assertEqual(next(c for c in self.measure(sample,{'schema':1,'pchanger':{'main':fields}})['checks'] if c['key']=='pchanger.main..utc=')['status'],'different')
    def test_system_matcher_uses_real_api_sample_but_vendor_and_product_do_not(self):
        profile={'schema':1,'pchanger':{'main':{'.model=':'Target','.product=':'Target'},'vendor':{'.model=':'Target'}}}
        for value,status in (('Target','match'),('Other','different'),(None,'unverified')):
            report=self.measure({'build':{'model':value}},profile)
            checks={c['key']:c for c in report['checks']}
            self.assertEqual(checks['pchanger.main..model=']['status'],status)
            self.assertEqual(checks['pchanger.vendor..model=']['status'],'unverified')
            self.assertEqual(checks['pchanger.main..product=']['status'],'unverified')
    def test_missing_display_measurement_is_unknown_not_zero_sized_mismatch(self):
        profile={'schema':1,'extended':{'display.enabled':'true','display.width':'800','display.height':'1280'}}
        for sample in ({},{'width':0,'height':0},{'width':800},{'width':True,'height':1280}):
            check=next(c for c in self.measure(sample,profile)['checks'] if c['key']=='display.size')
            self.assertEqual(check['status'],'unverified');self.assertEqual(check['observed'],[None,None])
        check=next(c for c in self.measure({'width':720,'height':1280},profile)['checks'] if c['key']=='display.size')
        self.assertEqual(check['status'],'different')

    def measure(self,sample,profile,actual_hashes=None):
        with tempfile.TemporaryDirectory() as td:
            adb=Mock();adb.inspect.return_value={'twrp':False,'api':'32'}
            def shell(serial,command,**kwargs):
                if command.startswith('sha256sum '):
                    key=command.removeprefix('sha256sum ').removeprefix('/system/').removeprefix('/')
                    return (actual_hashes or HASHES)[key]+'  file'
                if command.endswith('cat files/report.json'):return json.dumps({'schema':1,**sample})
                return ''
            adb.shell.side_effect=shell
            adb.run.side_effect=lambda args,*a,**kw: b'' if args[0]=='exec-out' else 'Success'
            result=verify(adb,'fixture','fixture.apk',Path(td)/'output',profile)
            return json.loads((result/'report.json').read_text(encoding='utf-8'))

    def test_native_api_matches_are_measured_but_denied_fields_stay_unverified(self):
        data={'schema':1,'legacy':{'values':{'IMEI':'123','SerialNo':'abc','model':'Fixture',
            'wifiName':'Test wifi','salt':'opaque','lat':'10.1'},'kernel':{'uname_r':'kernel'}},
            'extended':{}}
        report=self.measure({'imeiError':'SecurityException','serial':'abc','build':{'model':'Fixture'},
            'wifiName':'"Test wifi"','latitude':10.1,'kernelRelease':'kernel'},data)
        checks={c['key']:c for c in report['checks']}
        self.assertEqual(checks['legacy.values.IMEI']['status'],'unverified')
        self.assertEqual(checks['legacy.values.salt']['status'],'unverified')
        for key in ('SerialNo','model','wifiName','lat'):
            self.assertEqual(checks['legacy.values.'+key]['status'],'match')
        self.assertEqual(checks['legacy.kernel.uname_r']['status'],'match')

    def test_real_mismatch_is_not_hidden_by_successful_file_readback(self):
        report=self.measure({'imei':'actual'},{'schema':1,'legacy':{'values':{'IMEI':'requested'}}})
        self.assertEqual(report['checks'][0]['status'],'different')

    def test_float_location_tolerance_and_partial_cpu_samples(self):
        profile={'schema':1,'extended':{'gps.enabled':'true','gps.speed':'1.23',
            'cpu.enabled':'true','cpu.coreCount':'2','cpu.maxFrequenciesKHz':'1000,2000'}}
        report=self.measure({'speed':1.230000019,'runtimeAvailableProcessors':2,
            'cpuMaxFrequenciesKHz':['1000',None]},profile)
        checks={c['key']:c for c in report['checks']}
        self.assertEqual(checks['gps.speed']['status'],'match')
        self.assertEqual(checks['cpu.maxFrequenciesKHz']['status'],'unverified')

    def test_live_utils_inventory_rejects_windows_alias_names(self):
        for name in ('CON','nul.txt','COM1','lpt9.dat','name.','.','..'):
            self.assertFalse(valid_target('Utils/'+name),name)
        self.assertTrue(valid_target('Utils/SerialNo'))

    def test_absent_physical_sim_has_explicit_empty_expectation(self):
        report=self.measure({'simSlotStates':[1,1],'simOperator':'','simOperatorName':''},
            {'schema':1,'identity':{'operator.mode':'physical','operator.numeric':'45002','operator.name':'KT'}})
        checks={check['key']:check for check in report['checks']}
        self.assertEqual(checks['operator.numeric']['expected'],'')
        self.assertEqual(checks['operator.numeric']['requested'],'45002')
        self.assertEqual(checks['operator.numeric']['status'],'match')
        self.assertEqual(checks['operator.numeric']['policy'],'physical-sim-absent')

    def test_absent_sim_policy_is_consistent_for_legacy_operator_fields(self):
        report=self.measure({'simSlotStates':[1,1],'simOperator':'','simOperatorName':''},
            {'schema':1,'identity':{'operator.mode':'physical'},
             'legacy':{'values':{'SimOperator':'45002','SimOperatorName':'KT'}}})
        checks={check['key']:check for check in report['checks']}
        self.assertEqual(checks['legacy.values.SimOperator']['status'],'match')
        self.assertEqual(checks['legacy.values.SimOperator']['requested'],'45002')

    def test_absent_sim_never_excuses_missing_virtual_operator(self):
        report=self.measure({'simSlotStates':[1,1],'simOperator':'','simOperatorName':''},
            {'schema':1,'identity':{'operator.mode':'virtual','operator.numeric':'45002','operator.name':'KT'}})
        checks={check['key']:check for check in report['checks']}
        self.assertEqual(checks['operator.numeric']['status'],'different')
        self.assertEqual(checks['operator.name']['status'],'different')

    def test_unknown_sim_state_is_not_treated_as_absent(self):
        report=self.measure({'simSlotStates':[0,0],'simOperator':'','simOperatorName':''},
            {'schema':1,'identity':{'operator.mode':'physical','operator.numeric':'45002','operator.name':'KT'}})
        self.assertEqual(report['checks'][0]['status'],'different')

    def test_nio_success_does_not_hide_real_frequency_in_other_readers(self):
        report=self.measure({'runtimeAvailableProcessors':2,'cpuMaxFrequenciesKHz':['1000000','2000000'],
            'cpuStreamMaxFrequenciesKHz':['1794000','2704000'],'cpuRandomAccessMaxFrequenciesKHz':['1794000','2704000'],
            'cpuOsMaxFrequenciesKHz':['1794000','2704000']},
            {'schema':1,'extended':{'cpu.enabled':'true','cpu.coreCount':'2','cpu.maxFrequenciesKHz':'1000000,2000000'}})
        checks={check['key']:check for check in report['checks']}
        self.assertEqual(checks['cpu.maxFrequenciesKHz']['status'],'match')
        self.assertEqual(checks['cpu.streamMaxFrequenciesKHz']['status'],'different')
        self.assertEqual(checks['cpu.randomAccessMaxFrequenciesKHz']['status'],'different')
        self.assertEqual(checks['cpu.osMaxFrequenciesKHz']['status'],'different')

    def test_partial_runtime_pair_is_not_a_supported_rom(self):
        from s9tool.runtime_patch import patched_hashes
        hashes=dict(HASHES);hashes['framework/framework.jar']=patched_hashes()['framework/framework.jar']
        report=self.measure({},None,hashes)
        self.assertEqual(report['components']['runtime.pair']['status'],'different')


if __name__=='__main__':unittest.main()
