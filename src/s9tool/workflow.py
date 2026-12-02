"""Explicit, journaled post-boot settings and APK installation.

Nothing is applied merely by importing a profile; Service executes the saved
plan only after profile verification. Clear/Format are separate capabilities.
"""
from __future__ import annotations
import re
import zipfile
from pathlib import Path
from .adb import DeviceError, InfrastructureError, quote
from .storage import sha256

GOOGLE_PACKAGES = ('com.android.vending', 'com.google.android.gms', 'com.google.android.googlequicksearchbox')
PCHANGER_POST_BOOT = {'wifi':False, 'mobile_data':True, 'brightness':0,
                     'auto_rotate':False, 'navigation':'three-button',
                     'do_not_disturb':True, 'restrict_background':True}
BOOL_SETTINGS = {'wifi', 'mobile_data', 'auto_rotate', 'do_not_disturb', 'restrict_background'}
COUNTRIES = {'VN': ('vi-VN', 'Asia/Ho_Chi_Minh'), 'TH': ('th-TH', 'Asia/Bangkok'),
             'US': ('en-US', 'America/New_York'), 'GB': ('en-GB', 'Europe/London'),
             'JP': ('ja-JP', 'Asia/Tokyo'), 'KR': ('ko-KR', 'Asia/Seoul'),
             'SG': ('en-SG', 'Asia/Singapore'), 'DE': ('de-DE', 'Europe/Berlin')}


def validate_workflow(config):
    allowed = BOOL_SETTINGS | {'brightness', 'google', 'install_apks', 'locale', 'timezone', 'navigation'}
    if not isinstance(config, dict) or set(config) - allowed:
        raise ValueError('Workflow có tác vụ chưa hỗ trợ; Clear/Format không nằm trong Change hiện tại')
    for key in BOOL_SETTINGS:
        if key in config and type(config[key]) is not bool:
            raise ValueError(key + ' phải là boolean')
    if 'brightness' in config and (type(config['brightness']) is not int or not 0 <= config['brightness'] <= 255):
        raise ValueError('brightness phải từ 0 đến 255')
    if config.get('google', 'keep') not in ('keep', 'disable', 'enable'):
        raise ValueError('google phải là keep/disable/enable')
    if config.get('navigation', 'keep') not in ('keep', 'three-button'):
        raise ValueError('navigation chưa hỗ trợ')
    if 'locale' in config and not isinstance(config['locale'], str):
        raise ValueError('locale phải là chuỗi')
    if 'locale' in config and not re.fullmatch(r'[a-z]{2,3}-[A-Z]{2}', config['locale']):
        raise ValueError('locale phải có dạng vi-VN')
    if 'timezone' in config and (not isinstance(config['timezone'], str) or not re.fullmatch(r'[A-Za-z_]+(?:/[A-Za-z0-9_+.-]+)+', config['timezone'])):
        raise ValueError('Timezone không hợp lệ')
    apks = config.get('install_apks', [])
    if not isinstance(apks, list) or len(apks) > 100:
        raise ValueError('install_apks phải là danh sách tối đa 100 APK')
    for entry in apks:
        if not isinstance(entry, dict) or set(entry) != {'path', 'sha256'}:
            raise ValueError('APK tự cài cần path và sha256 đã cố định')
        if not isinstance(entry['path'], str) or not isinstance(entry['sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', entry['sha256']):
            raise ValueError('Đường dẫn/hash APK không hợp lệ')
    return config


def pin_apks(paths):
    result = []
    for path in paths:
        path = Path(path).resolve()
        from .apk import inspect_package
        inspect_package(path)
        result.append({'path': str(path), 'sha256': sha256(path)})
    return result


def preflight_apks(config):
    for entry in config.get('install_apks', []):
        path = Path(entry['path'])
        if not path.is_absolute() or not path.is_file() or sha256(path) != entry['sha256']:
            raise ValueError('APK đã đổi hoặc không tồn tại; chưa ghi cấu hình: ' + str(path))
        from .apk import inspect_package
        inspect_package(path)


def country_workflow(profile, code):
    """Use an explicit country default; countries can have multiple time zones."""
    if code in COUNTRIES:
        locale, zone = COUNTRIES[code]
        profile.setdefault('workflow', {}).update({'locale': locale, 'timezone': zone})
    return profile


def workflow_warnings(steps):
    from .presentation import normalize_warnings
    warnings=[]
    for step in steps or []:
        if step.get('status')=='failed':
            warnings.append({'action':step['action'],'error':step.get('error','')})
        result=step.get('result')
        if isinstance(result,dict):
            for warning in normalize_warnings(result.get('warnings',[])):
                if warning not in warnings:warnings.append(warning)
    return warnings


def execute_workflow(adb, serial, config, journal, *, continue_on_error=False):
    validate_workflow(config)
    preflight_apks(config)
    results = []

    def execute(name, command, read=None, expected=None):
        entry = {'action': name, 'status': 'running'}
        results.append(entry); journal(results)
        try:
            if read: entry['before'] = adb.shell(serial, read)
            if name=='locale' and read and entry['before']==expected:
                entry['output']='already-current'
            else:entry['output'] = command() if callable(command) else adb.shell(serial, command, timeout=180)
            if read:
                entry['after'] = adb.shell(serial, read)
                if expected is not None and entry['after'] != expected:
                    raise DeviceError('Thiết lập chưa đạt: ' + name)
            entry['status'] = 'complete'
        except Exception as exc:
            entry.update(status='failed', error=str(exc)); journal(results)
            if not continue_on_error or isinstance(exc,(InfrastructureError,OSError)):raise
        journal(results)

    if 'locale' in config:
        from .android_setup import apply_locale
        execute('locale',lambda:apply_locale(adb,serial,config['locale']),
                'settings --user 0 get system system_locales',config['locale'])
    if 'timezone' in config:
        # The ROM's read-only ro.pchanger.timezone must also be aligned before
        # boot. SET_TIME_ZONE is granted to shell; manual suggestions are not.
        execute('auto-timezone','settings put global auto_time_zone 0',
                'settings get global auto_time_zone','0')
        execute('timezone','cmd alarm set-timezone '+quote(config['timezone']),
                'getprop persist.sys.timezone',config['timezone'])
    if 'wifi' in config:
        execute('wifi', 'svc wifi ' + ('enable' if config['wifi'] else 'disable'))
    for key, namespace, setting in (('brightness', 'system', 'screen_brightness'),
                                     ('auto_rotate', 'system', 'accelerometer_rotation')):
        if key in config:
            value = str(int(config[key]))
            execute(key, f'settings put {namespace} {setting} {value}', f'settings get {namespace} {setting}', value)
    if 'mobile_data' in config:
        execute('mobile_data', 'svc data ' + ('enable' if config['mobile_data'] else 'disable'))
    if config.get('navigation') == 'three-button':
        execute('navigation', 'cmd overlay enable --user 0 com.android.internal.systemui.navbar.threebutton && '
                'cmd overlay disable --user 0 com.android.internal.systemui.navbar.gestural')
    if 'do_not_disturb' in config:
        execute('do_not_disturb','cmd notification set_dnd '+('on' if config['do_not_disturb'] else 'off'),
                'settings get global zen_mode','2' if config['do_not_disturb'] else '0')
    if 'restrict_background' in config:
        execute('restrict_background', 'cmd netpolicy set restrict-background ' + str(config['restrict_background']).lower())
    google = config.get('google', 'keep')
    if google != 'keep':
        for package in GOOGLE_PACKAGES:
            entry={'action':'google:'+package,'requested':google,'status':'running'}
            results.append(entry);journal(results)
            try:
                entry['before']=adb.shell(serial,'pm path --user 0 '+package,check=False)
                if google=='disable' and not entry['before']:
                    entry['status']='already-absent'
                else:
                    command=('pm uninstall -k --user 0 ' if google=='disable' else 'cmd package install-existing --user 0 ')+package
                    entry['output']=adb.shell(serial,command,timeout=180)
                    entry['after']=adb.shell(serial,'pm path --user 0 '+package,check=False)
                    if bool(entry['after']) != (google=='enable'):
                        raise DeviceError('Trạng thái Google package chưa đạt: '+package)
                    entry['status']='complete'
            except Exception as exc:
                entry.update(status='failed',error=str(exc));journal(results)
                if not continue_on_error or isinstance(exc,(InfrastructureError,OSError)):raise
            journal(results)
    from .apk import install_apk
    for apk in config.get('install_apks', []):
        entry = {'action': 'install-apk', **apk, 'status': 'running'}
        results.append(entry); journal(results)
        try:
            # Check again immediately before installation, even after other steps.
            preflight_apks({'install_apks': [apk]})
            entry['result'] = install_apk(adb, serial, apk['path']); entry['status'] = 'complete'
        except Exception as exc:
            entry.update(status='failed', error=str(exc)); journal(results)
            if not continue_on_error or isinstance(exc,(InfrastructureError,OSError)):raise
        journal(results)
    return results
