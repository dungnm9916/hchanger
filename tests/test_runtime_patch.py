import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from s9tool import runtime_patch as runtime
from s9tool.adb import DeviceError,quote
from s9tool.profile import validate
from s9tool.probe import cpu_identities
from s9tool.rom import targets_for, valid_target


class RuntimePatchTests(unittest.TestCase):
    def profile(self):
        return {'schema':1,'identity':{'operator.numeric':'45002','operator.name':'KT'},
            'extended':{'cpu.enabled':'true','cpu.coreCount':'2','cpu.identities':'41:d46:1:1,51:805:13:14',
                        'cpu.maxFrequenciesKHz':'2020000,2800000','cpu.referenceStatus':'fixture'}}

    def test_thermal_zones_emit_sysfs_files_and_zone_count(self):
        b=lambda s: base64.b64encode(s.encode()).decode()
        zones=b('cpu-thermal')+',45000;'+b('gpu')+',38000'
        p=self.profile();p['extended']['thermal.enabled']='true';p['extended']['thermal.zones']=zones
        data=runtime.payloads(validate(p))
        self.assertEqual(data['etc/HChangerRuntime/thermal-0-type'],b'cpu-thermal\n')
        self.assertEqual(data['etc/HChangerRuntime/thermal-0-temp'],b'45000\n')
        self.assertEqual(data['etc/HChangerRuntime/thermal-1-type'],b'gpu\n')
        self.assertEqual(data['etc/HChangerRuntime/thermal-1-temp'],b'38000\n')
        self.assertIn(b'thermal.enabled=true',data[runtime.ACTIVE])
        self.assertIn(b'thermal.zoneCount=2',data[runtime.ACTIVE])
        self.assertEqual(list(data)[-1],runtime.ACTIVE)

    def test_thermal_disabled_writes_flag_without_zone_files(self):
        p=self.profile();p['extended']['thermal.enabled']='false'
        data=runtime.payloads(validate(p))
        self.assertIn(b'thermal.enabled=false',data[runtime.ACTIVE])
        self.assertFalse(any(k.startswith('etc/HChangerRuntime/thermal-') for k in data))

    def test_thermal_rejects_bad_temp_or_shape(self):
        b=lambda s: base64.b64encode(s.encode()).decode()
        for zones in (b('x')+',999999', b('y')+',abc', b('z'), '!!!,40000'):
            p=self.profile();p['extended']['thermal.enabled']='true';p['extended']['thermal.zones']=zones
            with self.subTest(zones=zones),self.assertRaises(ValueError):runtime.payloads(validate(p))

    def test_sensor_list_passes_through_when_shape_valid(self):
        b=lambda s: base64.b64encode(s.encode()).decode()
        spec=b('LSM6DSL Acceleration Sensor')+','+b('STMicroelectronics')+',1,1,78.4532,0.0023956,0.15,10000'
        p=self.profile();p['extended']['sensor.enabled']='true';p['extended']['sensor.list']=spec
        data=runtime.payloads(validate(p))
        self.assertIn(b'sensor.enabled=true',data[runtime.ACTIVE])
        self.assertIn(('sensor.list='+spec.replace('=','\\=')).encode(),data[runtime.ACTIVE])

    def test_sensor_rejects_wrong_field_count(self):
        b=lambda s: base64.b64encode(s.encode()).decode()
        spec=b('LSM6DSL')+','+b('STM')+',1,1,78.4'
        p=self.profile();p['extended']['sensor.enabled']='true';p['extended']['sensor.list']=spec
        with self.assertRaises(ValueError):runtime.payloads(validate(p))

    def test_camera_list_passes_through_when_shape_valid(self):
        b=lambda s: base64.b64encode(s.encode()).decode()
        spec=b('0')+',1,4032,3024,5.6,4.2,4.3,1.5,50,800,'+b('4032x3024,1920x1080')
        p=self.profile();p['extended']['camera.enabled']='true';p['extended']['camera.list']=spec
        data=runtime.payloads(validate(p))
        self.assertIn(b'camera.enabled=true',data[runtime.ACTIVE])
        self.assertIn(('camera.list='+spec.replace('=','\\=')).encode(),data[runtime.ACTIVE])

    def test_camera_rejects_wrong_field_count(self):
        b=lambda s: base64.b64encode(s.encode()).decode()
        spec=b('0')+',1,4032,3024'
        p=self.profile();p['extended']['camera.enabled']='true';p['extended']['camera.list']=spec
        with self.assertRaises(ValueError):runtime.payloads(validate(p))

    def test_payload_matches_all_cpu_identities_including_decimal_variant(self):
        profile=validate(self.profile()); data=runtime.payloads(profile)
        self.assertEqual(cpu_identities(data['etc/HChangerRuntime/cpuinfo'].decode()),
                         [[0x41,0xd46,1,1],[0x51,0x805,13,14]])
        self.assertEqual(data['etc/HChangerRuntime/cpu1-maxfreq'],b'2800000\n')
        self.assertEqual(data['etc/HChangerRuntime/possible'],b'0-1\n')
        self.assertEqual(list(data)[-1],runtime.ACTIVE)
        self.assertEqual(set(data)-set(targets_for(profile)),set())

    def test_new_profile_explicitly_disables_old_runtime_view(self):
        data=runtime.payloads({'schema':1})
        self.assertEqual(set(data),{runtime.ACTIVE})
        self.assertIn(b'cpu.enabled=false',data[runtime.ACTIVE])
        self.assertIn(b'sim.mode=physical',data[runtime.ACTIVE])

    def test_restore_pre_runtime_snapshot_disables_the_new_overlay(self):
        from s9tool.rom import Rom,remote_target
        with tempfile.TemporaryDirectory() as td:
            snapshot=Path(td)/'old';snapshot.mkdir()
            entries=[{'target':'build.prop','exists':True,'metadata':'0 0 644','label':'u:object_r:system_file:s0'}]
            (snapshot/'snapshot.json').write_text(json.dumps(entries),encoding='utf-8')
            (snapshot/'build.prop').write_bytes(b'original')
            store=Mock(root=Path(td));store.load.return_value={'targets':entries}
            adb=Mock();adb.shell.return_value='yes'
            rom=Rom(adb,store);rom.mount=Mock();rom.write_file=Mock();rom.validate_target_path=Mock()
            rom.restore('fixture',snapshot,boot=False)
            self.assertTrue(any(call.args[1]=='rm -f '+quote(remote_target(runtime.ACTIVE)) for call in adb.shell.call_args_list))
            rom.validate_target_path.assert_any_call('fixture',runtime.ACTIVE)
            adb.android.assert_not_called()

    def test_invalid_frequency_stops_before_payload_creation(self):
        for text in ('0,2800000','9999999,2800000','../../x,2800000','1e6,2800000'):
            profile=self.profile();profile['extended']['cpu.maxFrequenciesKHz']=text
            with self.subTest(text=text),self.assertRaises(ValueError):runtime.payloads(profile)

    def test_runtime_paths_are_fixed_not_arbitrary_system_files(self):
        for name in (*runtime.BINARIES,*runtime.CPU_FILES,runtime.ACTIVE):self.assertTrue(valid_target(name),name)
        for name in ('etc/HChangerRuntime/../../build.prop','apex/other/lib.jar','etc/HChangerRuntime/cpu32-maxfreq'):
            self.assertFalse(valid_target(name),name)

    def test_battery_and_thermal_projection_files_are_exactly_allowlisted(self):
        self.assertEqual(len(runtime.BATTERY_FILES),4);self.assertEqual(len(runtime.THERMAL_FILES),128)
        for name in (*runtime.BATTERY_FILES,*runtime.THERMAL_FILES):self.assertTrue(valid_target(name),name)
        for name in ('etc/HChangerRuntime/thermal-64-type','etc/HChangerRuntime/thermal-01-type',
                     'etc/HChangerRuntime/thermal--1-temp','etc/HChangerRuntime/thermal-0-mode',
                     'etc/HChangerRuntime/thermal-0-type/../../../build.prop','etc/HChangerRuntime/battery-current_now',
                     'etc/HChangerRuntime/battery-temp.bak','etc/HChangerRuntime/../battery-temp','etc/battery-temp'):
            self.assertFalse(valid_target(name),name)

    def test_projection_files_do_not_widen_default_backup_set(self):
        from s9tool.rom import TARGETS
        self.assertFalse(set(TARGETS)&(set(runtime.BATTERY_FILES)|set(runtime.THERMAL_FILES)))

    def test_battery_and_max_thermal_profile_passes_backup_allowlist(self):
        # Fixture values only; they exercise the 64-zone bound, not a real device.
        b=lambda s: base64.b64encode(s.encode()).decode()
        p=self.profile();ext=p['extended']
        ext.update({'battery.enabled':'true','battery.cycleCount':'120','battery.temperatureTenths':'305',
                    'battery.voltageMv':'4100','battery.designCapacityMah':'3000','thermal.enabled':'true',
                    'thermal.zones':';'.join(b('zone%d'%i)+',40000' for i in range(64))})
        profile=validate(p);data=runtime.payloads(profile)
        self.assertEqual(sum(name.startswith('etc/HChangerRuntime/thermal-') for name in data),128)
        self.assertTrue(set(runtime.BATTERY_FILES)<=set(data))
        for shared in (False,True):
            targets=targets_for(profile,shared_snapshot=shared)
            self.assertTrue(set(data)<=set(targets))
            # Same precondition Rom.backup() enforces before any device access.
            self.assertEqual([name for name in targets if not valid_target(name)],[])

    def test_manifest_and_binaries_are_pinned(self):
        import hashlib
        for item in runtime.manifest()['files']:
            self.assertEqual(hashlib.sha256((runtime.bundle_dir()/item['file']).read_bytes()).hexdigest(),item['after_sha256'])
            self.assertEqual(runtime.accepted_hashes(item['target'],item['before_sha256']),
                             {item['before_sha256'],item['after_sha256']})
        value=runtime.manifest();value['files'][0]['after_sha256']='0'*64
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'manifest.json').write_text(json.dumps(value),encoding='utf-8')
            with patch.object(runtime,'bundle_dir',return_value=root),self.assertRaises(ValueError):runtime.manifest()

    def test_blocked_or_unvalidated_manifest_cannot_enable_installer(self):
        original=runtime.manifest()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for change in ({'status':'blocked-sdk-verifier'},{'sdk_dex_validation':'failed'},{'sdk_dex_validation':None}):
                value={**original,**change}
                (root/'manifest.json').write_text(json.dumps(value),encoding='utf-8')
                with self.subTest(change=change),patch.object(runtime,'bundle_dir',return_value=root),self.assertRaisesRegex(ValueError,'DEX'):
                    runtime.confirmation()

    def test_missing_patch_is_rejected_without_writes(self):
        adb=Mock();adb.shell.return_value='0'*64+'  file'
        with self.assertRaisesRegex(DeviceError,'Chưa ghi profile'):runtime.require_installed(adb,'fixture',self.profile())
        self.assertTrue(all(call.args[1].startswith('sha256sum ') for call in adb.shell.call_args_list))

    def test_both_patched_libraries_required_in_android_and_recovery(self):
        expected=runtime.patched_hashes();adb=Mock()
        def shell(serial,command,**kwargs):
            target=next(name for name in expected if command.endswith(name+"'") or command.endswith(name))
            return expected[target]+'  file'
        adb.shell.side_effect=shell
        for recovery in (False,True):runtime.require_installed(adb,'fixture',self.profile(),recovery=recovery)
        self.assertEqual(adb.shell.call_count,4)

    def fixture(self,root):
        rom=Mock();snapshot=root/'snapshot';snapshot.mkdir()
        entries=[{'target':name,'exists':True,'metadata':'0 0 644','label':'u:object_r:system_file:s0'}
                 for name in (*runtime.BINARIES,runtime.ACTIVE)]
        (snapshot/'snapshot.json').write_text(json.dumps(entries),encoding='utf-8')
        rom.backup.return_value=snapshot;written=set()
        def shell(serial,command,**kwargs):
            if command.startswith('sha256sum '):
                target=next(name for name in runtime.PINNED if name in command)
                return runtime.PINNED[target][1 if target in written else 0]+'  file'
            return ''
        rom.adb.shell.side_effect=shell
        rom.write_file.side_effect=lambda serial,target,*args:written.add(target)
        return rom,snapshot

    def test_install_requires_separate_confirmation_before_device_access(self):
        rom=Mock()
        with self.assertRaisesRegex(ValueError,'xác nhận riêng'):runtime.install(rom,'fixture','yes')
        self.assertFalse(rom.mock_calls)

    def test_unknown_source_stops_before_snapshot_and_write(self):
        rom=Mock();rom.adb.shell.return_value='0'*64+' file'
        with self.assertRaisesRegex(DeviceError,'khác bản nguồn'):runtime.install(rom,'fixture',runtime.confirmation())
        rom.backup.assert_not_called();rom.write_file.assert_not_called()

    def test_partial_installed_pair_is_not_replayed_automatically(self):
        with tempfile.TemporaryDirectory() as td:
            rom,_=self.fixture(Path(td));original=rom.adb.shell.side_effect
            def mixed(serial,command,**kwargs):
                if command.startswith('sha256sum ') and runtime.BINARIES[0] in command:
                    return runtime.PINNED[runtime.BINARIES[0]][1]+' file'
                return original(serial,command,**kwargs)
            rom.adb.shell.side_effect=mixed
            with self.assertRaisesRegex(DeviceError,'không đồng bộ'):runtime.install(rom,'fixture',runtime.confirmation())
            rom.backup.assert_not_called();rom.write_file.assert_not_called()

    def test_original_backup_import_never_gains_permission_to_import_boot_jars(self):
        from s9tool.pchanger_backup import profile_target
        for target in (*runtime.BINARIES,runtime.ACTIVE,*runtime.CPU_FILES):
            self.assertIsNone(profile_target('system/'+target))
        self.assertEqual(profile_target('system/Utils/SimOperator'),'Utils/SimOperator')

    def test_write_failure_restores_snapshot_and_marks_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            rom,snapshot=self.fixture(Path(td));rom.write_file.side_effect=DeviceError('lost USB')
            with self.assertRaises(DeviceError):runtime.install(rom,'fixture',runtime.confirmation())
            rom.restore.assert_called_once_with('fixture',snapshot,boot=False)
            self.assertEqual(json.loads(snapshot.with_name('snapshot.change-state.json').read_text())['stage'],'rolled-back')
            rom.adb.android.assert_not_called()

    def test_boot_failure_retains_snapshot_and_never_rewrites(self):
        with tempfile.TemporaryDirectory() as td:
            rom,snapshot=self.fixture(Path(td));rom.adb.android.side_effect=DeviceError('boot timeout')
            with self.assertRaises(DeviceError):runtime.install(rom,'fixture',runtime.confirmation())
            self.assertEqual(rom.write_file.call_count,3);rom.restore.assert_not_called()
            self.assertEqual(json.loads(snapshot.with_name('snapshot.change-state.json').read_text())['stage'],'runtime-boot-pending')

    def test_success_checks_hashes_after_boot(self):
        with tempfile.TemporaryDirectory() as td:
            rom,snapshot=self.fixture(Path(td))
            result=runtime.install(rom,'fixture',runtime.confirmation())
            self.assertEqual(result['status'],'installed')
            self.assertEqual(json.loads(snapshot.with_name('snapshot.change-state.json').read_text())['stage'],'verified')
            self.assertEqual(rom.write_file.call_args_list[0].args[1],runtime.ACTIVE)
            self.assertEqual([call.args[1] for call in rom.write_file.call_args_list[1:]],list(runtime.BINARIES))

    def test_missing_runtime_parent_is_preflighted_before_backup_or_library_write(self):
        with tempfile.TemporaryDirectory() as td:
            rom,_=self.fixture(Path(td));rom.validate_target_path.side_effect=DeviceError('unsafe parent')
            with self.assertRaisesRegex(DeviceError,'unsafe parent'):runtime.install(rom,'fixture',runtime.confirmation())
            rom.validate_target_path.assert_called_once_with('fixture',runtime.ACTIVE,allow_missing_parent=True)
            rom.backup.assert_not_called();rom.write_file.assert_not_called()

    def test_config_failure_never_starts_library_install(self):
        with tempfile.TemporaryDirectory() as td:
            rom,snapshot=self.fixture(Path(td));rom.write_file.side_effect=DeviceError('directory creation failed')
            with self.assertRaisesRegex(DeviceError,'đã được hoàn tác'):runtime.install(rom,'fixture',runtime.confirmation())
            self.assertEqual([call.args[1] for call in rom.write_file.call_args_list],[runtime.ACTIVE])
            rom.adb.android.assert_not_called()

    def test_rollback_failure_is_explicit_and_does_not_mark_rolled_back(self):
        with tempfile.TemporaryDirectory() as td:
            rom,snapshot=self.fixture(Path(td));rom.write_file.side_effect=DeviceError('write failure')
            rom.restore.side_effect=DeviceError('restore USB failure')
            with self.assertRaisesRegex(DeviceError,'khôi phục chưa hoàn tất'):runtime.install(rom,'fixture',runtime.confirmation())
            state=json.loads(snapshot.with_name('snapshot.change-state.json').read_text())
            self.assertEqual(state['stage'],'restore-required')
            self.assertIn('write failure',state['error']);self.assertIn('restore USB failure',state['rollback_error'])
            rom.adb.android.assert_not_called()

    def test_sim_mode_requires_valid_complete_operator(self):
        for identity in ({'operator.mode':'unknown'}, {'operator.mode':'virtual'},
                         {'operator.mode':'virtual','operator.numeric':'0','operator.name':'bad'}):
            with self.subTest(identity=identity),self.assertRaises(ValueError):validate({'schema':1,'identity':identity})
        validate({'schema':1,'identity':{'operator.mode':'physical'}})

    def test_malformed_or_duplicate_cpu_block_is_not_a_match(self):
        self.assertIsNone(cpu_identities('processor: 0\nCPU implementer: 0x41'))
        self.assertIsNone(cpu_identities('processor: 1\nCPU implementer: 0x41'))

    def test_recovery_allows_damaged_runtime_only_for_explicit_restore_targets(self):
        from s9tool.rom import Rom,HASHES
        adb=Mock()
        def shell(serial,command,**kwargs):
            if not command.startswith('sha256sum '):return ''
            target=next(name for name in HASHES if '/system_root/system/'+name in command)
            return '' if target in runtime.BINARIES else HASHES[target]+' file'
        adb.shell.side_effect=shell;rom=Rom(adb,Mock())
        with self.assertRaises(DeviceError):rom.mount('fixture')
        rom.mount('fixture',restoring=runtime.BINARIES)
        original=shell
        adb.shell.side_effect=lambda serial,command,**kw: '0'*64+' file' if 'lib/libpchanger_rt.so' in command else original(serial,command,**kw)
        with self.assertRaises(DeviceError):rom.mount('fixture',restoring=runtime.BINARIES)

    def test_restore_cannot_disable_other_rom_component_checks(self):
        from s9tool.rom import Rom
        adb=Mock();rom=Rom(adb,Mock())
        with self.assertRaises(ValueError):rom.mount('fixture',restoring=['lib64/libandroid_runtime.so'])
        adb.recovery.assert_not_called()

    def test_only_complete_pinned_snapshot_can_restore_damaged_runtime(self):
        import hashlib
        from s9tool.rom import Rom
        with tempfile.TemporaryDirectory() as td:
            snapshot=Path(td)/'snapshot';snapshot.mkdir()
            entries=[];pins={}
            for target in runtime.BINARIES:
                path=snapshot/target;path.parent.mkdir(parents=True,exist_ok=True)
                data=target.encode();path.write_bytes(data)
                digest=hashlib.sha256(data).hexdigest();pins[target]=(digest,'0'*64)
                entries.append({'target':target,'exists':True,'metadata':'0 0 644','label':'u:object_r:system_file:s0'})
            (snapshot/'snapshot.json').write_text(json.dumps(entries),encoding='utf-8')
            store=Mock(root=Path(td));store.load.return_value={'targets':entries};adb=Mock();adb.shell.return_value=''
            rom=Rom(adb,store);rom.mount=Mock();rom.write_file=Mock()
            with patch.dict(runtime.PINNED,pins):
                rom.restore('fixture',snapshot,boot=False)
                rom.mount.assert_called_once_with('fixture',restoring=runtime.BINARIES)
                self.assertEqual(rom.write_file.call_count,2)
                rom.mount.reset_mock();rom.write_file.reset_mock()
                (snapshot/runtime.BINARIES[0]).write_bytes(b'corrupted backup')
                with self.assertRaises(DeviceError):rom.restore('fixture',snapshot,boot=False)
                rom.mount.assert_not_called();rom.write_file.assert_not_called()

    def test_runtime_restore_uses_bytes_pinned_before_mount(self):
        import hashlib
        from s9tool.rom import Rom
        with tempfile.TemporaryDirectory() as td:
            snapshot=Path(td);entries=[];pins={};payloads={}
            for target in runtime.BINARIES:
                data=target.encode();path=snapshot/target;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
                payloads[target]=data;pins[target]=(hashlib.sha256(data).hexdigest(),'0'*64)
                entries.append({'target':target,'exists':True,'metadata':'0 0 644','label':'u:object_r:system_file:s0'})
            (snapshot/'snapshot.json').write_text(json.dumps(entries),encoding='utf-8')
            store=Mock(root=Path(td));store.load.return_value={'targets':entries};adb=Mock();adb.shell.return_value=''
            rom=Rom(adb,store);rom.write_file=Mock()
            rom.mount=Mock(side_effect=lambda *args,**kw:(snapshot/runtime.BINARIES[0]).write_bytes(b'changed after validation'))
            with patch.dict(runtime.PINNED,pins):rom.restore('fixture',snapshot,boot=False)
            self.assertEqual(rom.write_file.call_args_list[0].args[2],payloads[runtime.BINARIES[0]])

    def test_restore_never_deletes_a_boot_library(self):
        from s9tool.rom import Rom
        with tempfile.TemporaryDirectory() as td:
            snapshot=Path(td);entries=[{'target':runtime.BINARIES[0],'exists':False}]
            (snapshot/'snapshot.json').write_text(json.dumps(entries),encoding='utf-8')
            store=Mock();store.load.return_value={'targets':entries};rom=Rom(Mock(),store);rom.mount=Mock()
            with self.assertRaisesRegex(DeviceError,'xóa thư viện'):rom.restore('fixture',snapshot)
            rom.mount.assert_not_called()

    def test_runtime_directory_has_verified_permissions_and_selinux_context(self):
        from s9tool.rom import Rom
        adb=Mock();rom=Rom(adb,Mock());rom.validate_target_path=Mock()
        rom.write_file('fixture',runtime.ACTIVE,b'schema=1\n')
        command=adb.shell.call_args.args[1];directory='/system_root/system/etc/HChangerRuntime'
        self.assertIn('test ! -L '+directory,command)
        self.assertIn('chown 0:0 '+directory+'; chmod 755 '+directory,command)
        self.assertIn('chcon u:object_r:system_file:s0 '+directory,command)
        self.assertIn("ls -Zd "+directory+" | grep -Eq '(^|[[:space:]])u:object_r:system_file:s0([[:space:]]|$)'",command)
        self.assertLess(command.index('ls -Zd '+directory),command.index('cp /tmp/s9tool-payload'))

    def test_first_runtime_write_accepts_missing_parent_then_checks_created_directory(self):
        from s9tool.rom import Rom,target_path_check
        adb=Mock();rom=Rom(adb,Mock())
        def missing(serial,name,**kwargs):
            if not kwargs.get('allow_missing_parent'):raise DeviceError('readlink: missing parent')
        rom.validate_target_path=Mock(side_effect=missing)
        rom.write_file('fixture',runtime.ACTIVE,b'schema=1\n')
        rom.validate_target_path.assert_called_once_with('fixture',runtime.ACTIVE,allow_missing_parent=True)
        command=adb.shell.call_args.args[1]
        self.assertLess(command.index('mkdir -p /system_root/system/etc/HChangerRuntime'),command.index(target_path_check(runtime.ACTIVE)))
        self.assertLess(command.index(target_path_check(runtime.ACTIVE)),command.index('cp /tmp/s9tool-payload'))
        with self.assertRaises(ValueError):target_path_check('build.prop',allow_missing_parent=True)

    def test_runtime_failures_have_different_rollback_instructions(self):
        from s9tool.presentation import describe_error
        rolled_back=describe_error('Cập nhật engine đã được hoàn tác; máy còn ở TWRP. Lỗi: readlink')
        self.assertIn('đã được hoàn tác',rolled_back.title)
        failed=describe_error('Cập nhật engine lỗi, khôi phục chưa hoàn tất. Giữ máy ở TWRP. Snapshot: C:/backup')
        self.assertEqual(failed.snapshot,'C:/backup');self.assertIn('TWRP',failed.title)

    def test_file_context_uses_exact_token_independent_of_ls_column(self):
        from s9tool.rom import Rom,selinux_context_check
        adb=Mock();rom=Rom(adb,Mock());rom.validate_target_path=Mock()
        rom.write_file('fixture','build.prop',b'test=1\n')
        self.assertIn(selinux_context_check('/system_root/system/build.prop.s9tool-new','u:object_r:system_file:s0'),adb.shell.call_args.args[1])
        with self.assertRaises(ValueError):selinux_context_check('/fixture','u:object_r:system_file:s0; reboot')


if __name__=='__main__':unittest.main()
