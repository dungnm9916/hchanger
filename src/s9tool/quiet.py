"""Android quiet settings for an explicitly queued Change, with a PC-side undo.

No bootloader, kernel, recovery, sound assets or volume levels are modified.
"""
from __future__ import annotations
import json
import time
from pathlib import Path
from .adb import DeviceError, identifier
from .storage import write_json

# Android user 0; optional ROM intensity switches are used only if present.
SETTINGS = (
    ('system', 'vibrate_when_ringing', False),
    ('system', 'haptic_feedback_enabled', False),
    ('system', 'sound_effects_enabled', False),
    ('system', 'lockscreen_sounds_enabled', False),
    ('system', 'ring_vibration_intensity', True),
    ('system', 'notification_vibration_intensity', True),
    ('system', 'haptic_feedback_intensity', True),
    ('secure', 'charging_sounds_enabled', True),
    ('secure', 'charging_vibration_enabled', True),
)
MODES = {'0': 'off', '1': 'priority', '2': 'on', '3': 'alarms'}


class QuietChange:
    def __init__(self, adb, serial, root):
        self.adb, self.serial = adb, identifier(serial)
        root=Path(root).resolve()
        self.path = (root / serial / 'quiet-state.json').resolve()
        if serial in ('.','..') or not self.path.is_relative_to(root):
            raise ValueError('Đường dẫn bản lưu âm/rung không hợp lệ')

    def _device(self):
        info = self.adb.inspect(self.serial)
        if info.get('twrp') or info.get('api') != '32':
            raise DeviceError('Thiết lập âm/rung cần S9 đang ở Android API 32')
        if self.adb.shell(self.serial, 'am get-current-user') != '0':
            raise DeviceError('Thiết lập âm/rung hiện chỉ hỗ trợ người dùng chính (user 0)')
        physical = info.get('physical_serial')
        if not physical or physical != self.serial:
            raise DeviceError('Không khớp serial vật lý khi thiết lập âm/rung')

    def _get(self, namespace, key):
        value = self.adb.shell(self.serial, f'settings --user 0 get {namespace} {key}')
        if value == 'null': return None
        if not isinstance(value, str) or value not in ('0', '1', '2', '3'):
            raise DeviceError('Không đọc được thiết lập âm/rung: ' + key)
        return value

    def _expect(self, namespace, key, expected):
        for attempt in range(5):
            if self._get(namespace, key) == expected: return
            if attempt < 4: time.sleep(0.1)
        raise DeviceError('Thiết lập âm/rung chưa đạt: ' + key)

    def _load(self):
        if self.path.stat().st_size > 65536: raise ValueError('Bản lưu âm/rung quá lớn')
        state = json.loads(self.path.read_text(encoding='utf-8'))
        expected = {namespace + '.' + key for namespace, key, _ in SETTINGS}
        if (not isinstance(state, dict) or state.get('schema') != 1 or
                state.get('physical_serial') != self.serial or state.get('user') != 0 or
                state.get('stage') not in ('saved', 'quiet', 'failed', 'restoring', 'restored') or
                not isinstance(state.get('before'), dict) or set(state['before']) != expected or
                not isinstance(state.get('zen'),str) or state['zen'] not in MODES or
                any(value is not None and (not isinstance(value, str) or value not in MODES)
                    for value in state['before'].values())):
            raise ValueError('Bản lưu âm/rung không hợp lệ hoặc thuộc máy khác; chưa ghi')
        return state

    def _capture(self):
        if self.path.exists():
            state = self._load()
            if state['stage'] != 'restored': return state
        before = {ns + '.' + key: self._get(ns, key) for ns, key, _ in SETTINGS}
        zen = self._get('global', 'zen_mode')
        if zen not in MODES: raise DeviceError('Không đọc được chế độ Không làm phiền')
        state = {'schema': 1, 'physical_serial': self.serial, 'user': 0,
                 'before': before, 'zen': zen, 'stage': 'saved'}
        # Complete baseline is durable before the first Android setting write.
        self.path.parent.mkdir(parents=True,exist_ok=True)
        write_json(self.path, state)
        return state

    def apply(self, phase):
        self._device()
        state = self._capture()
        try:
            self.adb.shell(self.serial, 'cmd notification set_dnd on')
            self._expect('global', 'zen_mode', '2')
            for ns, key, optional in SETTINGS:
                # Capture again after a data cleanup: ROM switches can disappear.
                if optional and self._get(ns, key) is None: continue
                self.adb.shell(self.serial, f'settings --user 0 put {ns} {key} 0')
                self._expect(ns, key, '0')
            state.update(stage='quiet', phase=phase)
            state.pop('error', None)
            write_json(self.path, state)
            self.adb.log('Đã tắt âm và rung trong Android · ' + phase)
            return {'status': 'quiet', 'phase': phase, 'undo': str(self.path)}
        except Exception as exc:
            state.update(stage='failed', phase=phase, error=str(exc))
            write_json(self.path, state)
            raise DeviceError('Không thể tắt âm/rung; dùng Options → Khôi phục âm và rung trước Change. ' + str(exc)) from exc

    def restore(self):
        self._device()
        if not self.path.exists(): raise ValueError('Chưa có trạng thái âm/rung trước Change để khôi phục')
        state = self._load()
        if state['stage'] == 'restored': return {'status': 'already-restored'}
        state['stage'] = 'restoring'; write_json(self.path, state)
        try:
            for ns, key, _ in SETTINGS:
                value = state['before'][ns + '.' + key]
                command = (f'settings --user 0 delete {ns} {key}' if value is None else
                           f'settings --user 0 put {ns} {key} {value}')
                self.adb.shell(self.serial, command)
                self._expect(ns, key, value)
            # Restore interruption mode last, after all other settings succeeded.
            self.adb.shell(self.serial, 'cmd notification set_dnd ' + MODES[state['zen']])
            self._expect('global', 'zen_mode', state['zen'])
            state['stage'] = 'restored'; state.pop('error', None)
            write_json(self.path, state)
            return {'status': 'restored', 'scope': 'Android sound/haptic settings'}
        except Exception as exc:
            state.update(stage='failed', error=str(exc)); write_json(self.path, state)
            raise
