"""HOST_ONLY: keep-identity catalog entries, stale projection cleanup and Change undo selection."""
import hashlib
import json
import re
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from s9tool.adb import DeviceError
from s9tool.catalog import merge_catalog
from s9tool.change_state import undo_candidate
from s9tool.rom import Rom, remote_target
from s9tool.storage import Store, write_json

BATTERY = 'etc/HChangerRuntime/battery-cycle_count'
THERMAL = 'etc/HChangerRuntime/thermal-5-type'
RUNTIME_DIR = '/system_root/system/etc/HChangerRuntime'


class ProjectionADB:
    """Offline fake ADB holding /system files in memory; mount/label checks are no-ops."""
    def __init__(self):
        self.files = {}
        self.pushed = None
        for path in ('build.prop', 'system_ext/etc/build.prop'):
            self.files[remote_target(path)] = b'ro.product.model=old\nkeep=value\n'

    def log(self, message): pass
    def recovery(self, serial): pass
    def recovery_idle(self, serial): pass
    def inspect(self, serial): return {'scope': 'HOST_ONLY'}
    def android(self, serial, **kwargs): return {'boot_destination': 'home'}

    def push(self, serial, source, destination):
        assert destination == '/tmp/s9tool-payload'
        self.pushed = Path(source).read_bytes()

    def pull(self, serial, remote, local):
        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(self.files[remote])

    def shell(self, serial, command, **kwargs):
        if 'find '+RUNTIME_DIR+' ' in command:
            return '\0'.join(name for name in self.files if name.startswith(RUNTIME_DIR+'/'))+'\0'
        if command.startswith('if test -f '):
            return 'yes' if shlex.split(command)[3].rstrip(';') in self.files else ''
        if command.startswith('if test -e '):
            return 'yes' if shlex.split(command)[3] in self.files else ''
        if command.startswith('toybox stat -c '): return '0 0 644'
        if command.startswith('ls -Zd '): return 'u:object_r:system_file:s0'
        if command.startswith('rm -f '):
            self.files.pop(shlex.split(command.split(';')[0])[-1], None)
            return ''
        if command.startswith('test ! -e '):
            if shlex.split(command)[3] in self.files: raise DeviceError('still present')
            return ''
        if 'cp /tmp/s9tool-payload ' in command:
            match = re.search(r"mv ('[^']+'|[^ ;]+) ('[^']+'|[^ ;]+); sync;", command)
            self.files[shlex.split(match.group(2))[0]] = self.pushed
            return ''
        if command.startswith('test "$(sha256sum '):
            path = shlex.split(re.search(r"sha256sum ('[^']+'|[^ )]+)", command).group(1))[0]
            expected = shlex.split(command.rsplit(' = ', 1)[1])[0]
            data = self.files.get(path)
            if data is None or hashlib.sha256(data).hexdigest() != expected:
                raise DeviceError('sha mismatch '+path)
            return ''
        return ''


class KeepIdentityCatalogTests(unittest.TestCase):
    def test_profiles_without_device_identity_are_all_kept(self):
        keep = [{'schema': 1, 'name': name, 'extended': {}, 'identity': {}, 'build': {}} for name in ('A', 'B', 'C')]
        device = {'schema': 1, 'name': 'D', 'build': {'brand': 'b', 'model': 'm', 'product': 'p'}}
        result = merge_catalog([*keep, device], [dict(device, name='D2')])
        self.assertEqual([p['name'] for p in result], ['A', 'B', 'C', 'D'])


class StaleProjectionTests(unittest.TestCase):
    def test_change_without_battery_removes_and_snapshots_earlier_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            adb = ProjectionADB()
            adb.files[remote_target(BATTERY)] = b'4321\n'
            adb.files[remote_target(THERMAL)] = b'BIG\n'
            adb.files[RUNTIME_DIR+'/snapshot.properties'] = b'mode=profile\n'
            rom = Rom(adb, Store(directory))
            with patch.object(rom, 'mount'), patch('s9tool.runtime_patch.require_installed'):
                folder = rom.apply('host', {'schema': 1, 'name': 'HOST_ONLY'}, shared_snapshot=True)
            self.assertNotIn(remote_target(BATTERY), adb.files)
            self.assertNotIn(remote_target(THERMAL), adb.files)
            entries = {e['target']: e for e in json.loads((folder/'snapshot.json').read_text())}
            self.assertTrue(entries[BATTERY]['exists'])
            self.assertEqual((folder/BATTERY).read_bytes(), b'4321\n')
            state = json.loads(folder.with_name(folder.name+'.change-state.json').read_text())
            self.assertIn(BATTERY, state['cleared_targets'])

    def test_projection_emitted_by_profile_is_rewritten_not_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            adb = ProjectionADB()
            adb.files[remote_target(BATTERY)] = b'1\n'
            rom = Rom(adb, Store(directory))
            profile = {'schema': 1, 'name': 'HOST_ONLY', 'extended': {
                'battery.enabled': 'true', 'battery.cycleCount': '4321', 'battery.temperatureTenths': '432',
                'battery.voltageMv': '4321', 'battery.designCapacityMah': '4321'}}
            with patch.object(rom, 'mount'), patch('s9tool.runtime_patch.require_installed'):
                folder = rom.apply('host', profile, shared_snapshot=True)
            self.assertEqual(adb.files[remote_target(BATTERY)], b'4321\n')
            state = json.loads(folder.with_name(folder.name+'.change-state.json').read_text())
            self.assertNotIn(BATTERY, state['cleared_targets'])


class UndoRestoreGuardTests(unittest.TestCase):
    def test_restore_refuses_before_any_write_when_device_differs_from_the_change(self):
        with tempfile.TemporaryDirectory() as directory:
            adb = ProjectionADB()
            rom = Rom(adb, Store(directory))
            profile = {'schema': 1, 'name': 'HOST_ONLY', 'extended': {
                'battery.enabled': 'true', 'battery.cycleCount': '4321', 'battery.temperatureTenths': '432',
                'battery.voltageMv': '4321', 'battery.designCapacityMah': '4321'}}
            with patch.object(rom, 'mount'), patch('s9tool.runtime_patch.require_installed'):
                folder = rom.apply('host', profile, shared_snapshot=True)
            state = json.loads(folder.with_name(folder.name+'.change-state.json').read_text())
            expected = {**state['payload_sha256'], **{name: None for name in state['cleared_targets']}}
            adb.files[remote_target(BATTERY)] = b'9\n'
            before = dict(adb.files)
            with patch.object(rom, 'mount'), self.assertRaises(DeviceError):
                rom.restore('host', folder, boot=False, shared_snapshot=True, expect_current=expected)
            self.assertEqual(adb.files, before)
            adb.files[remote_target(BATTERY)] = b'4321\n'
            with patch.object(rom, 'mount'):
                rom.restore('host', folder, boot=False, shared_snapshot=True, expect_current=expected)
            self.assertNotIn(remote_target(BATTERY), adb.files)


class UndoConfirmationTests(unittest.TestCase):
    def test_undo_dialog_names_the_change_and_does_not_promise_a_safety_snapshot(self):
        from s9tool.backup_ui import confirmation
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)/'SERIAL'/'20261203T041130Z-a'
            folder.mkdir(parents=True)
            write_json(folder/'manifest.json', {'schema': 1, 'kind': 'profile', 'serial': 'SERIAL', 'status': 'complete',
                                               'created': '2026-12-03T04:11:30+00:00', 'files': []})
            _, undo = confirmation('profile-restore', ['SERIAL'], {'folder': str(folder), 'undo_change': True}, directory)
            _, plain = confirmation('profile-restore', ['SERIAL'], {'folder': str(folder)}, directory)
        self.assertIn('HOÀN TÁC CHANGE lúc 2026-12-03T04:11:30+00:00', undo)
        self.assertNotIn('snapshot an toàn', undo)
        self.assertIn('CHỈ KHÔI PHỤC INFO', plain)


class UndoCandidateTests(unittest.TestCase):
    def change(self, root, name, stage, **extra):
        folder = root/name
        folder.mkdir(parents=True)
        write_json(folder/'manifest.json', {'schema': 1})
        state = {'serial': root.name, 'backup': str(folder), 'stage': stage,
                 'profile_sha256': 'a'*64, 'payload_sha256': {'build.prop': 'b'*64}, 'cleared_targets': [], **extra}
        write_json(folder.with_name(name+'.change-state.json'), state)
        return folder

    def test_newest_applied_change_skipping_undone_ones(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'SERIAL'
            older = self.change(root, '20261201T000000Z-a', 'applied', boot_home_confirmed=True, profile_written=True)
            self.change(root, '20261202T000000Z-b', 'restored')
            self.change(root, '20261203T000000Z-c', 'rolled-back')
            folder, state = undo_candidate(root)
            self.assertEqual(folder, older)
            self.assertEqual(state['stage'], 'applied')

    def test_refuses_unfinished_or_non_change_or_empty(self):
        cases = [('writing', {}), ('runtime-installing', {'operation': 'runtime-install'}),
                 ('boot-home-verified', {'operation': 'region-sync'})]
        for stage, extra in cases:
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)/'SERIAL'
                self.change(root, '20261201T000000Z-a', 'boot-home-verified')
                self.change(root, '20261202T000000Z-b', stage, **extra)
                with self.assertRaises(ValueError):
                    undo_candidate(root)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                undo_candidate(Path(directory)/'SERIAL')

    def test_refuses_checkpoint_bound_to_another_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'SERIAL'
            folder = self.change(root, '20261201T000000Z-a', 'boot-home-verified')
            path = folder.with_name(folder.name+'.change-state.json')
            state = json.loads(path.read_text())
            state['backup'] = str(root/'elsewhere')
            write_json(path, state)
            with self.assertRaises(ValueError):
                undo_candidate(root)


if __name__ == '__main__':
    unittest.main()
