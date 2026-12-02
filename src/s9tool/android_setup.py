"""Shared Android provisioning and locale operations, without root or a probe."""
import json
from pathlib import Path
import re
from .adb import DeviceError,quote
from .storage import sha256

MARKER='HCHANGER_SETUP_HOME_OK'
SETUP_SCRIPT='''set -e
[ -z "$(getprop ro.twrp.version)" ]
[ "$(getprop sys.boot_completed)" = 1 ]
[ "$(am get-current-user)" = 0 ]
settings --user 0 put secure user_setup_complete 1
settings put global device_provisioned 1
am force-stop com.google.android.setupwizard
am force-stop com.google.android.pixel.setupwizard
am force-stop com.sec.android.app.SecSetupWizard
am force-stop com.android.setupwizard
am force-stop com.android.provision
[ "$(settings --user 0 get secure user_setup_complete)" = 1 ]
[ "$(settings get global device_provisioned)" = 1 ]
am start -W -a android.intent.action.MAIN -c android.intent.category.HOME
echo HCHANGER_SETUP_HOME_OK
'''


def finish_setup(adb,serial):
    if adb.prop(serial,'ro.twrp.version') or adb.prop(serial,'sys.boot_completed')!='1':
        raise DeviceError('Hoàn tất thiết lập yêu cầu Android đã khởi động')
    if adb.shell(serial,'am get-current-user')!='0':
        raise DeviceError('Hoàn tất thiết lập chỉ hỗ trợ người dùng chính (user 0)')
    before={'user_setup_complete':adb.shell(serial,'settings --user 0 get secure user_setup_complete'),
            'device_provisioned':adb.shell(serial,'settings get global device_provisioned')}
    if all(value=='1' for value in before.values()):
        # A wizard can still be resumed after the two flags have been set.
        adb.shell(serial,'am start -W -a android.intent.action.MAIN -c android.intent.category.HOME',timeout=30)
        return {'status':'already-complete','before':before}
    output=adb.shell(serial,SETUP_SCRIPT,timeout=45)
    if MARKER not in output.splitlines() or re.search(r'Error:|SecurityException|Exception occurred',output):
        raise DeviceError('Chưa hoàn tất thiết lập Android hoặc mở Home: '+output[:500])
    after={'user_setup_complete':adb.shell(serial,'settings --user 0 get secure user_setup_complete'),
           'device_provisioned':adb.shell(serial,'settings get global device_provisioned')}
    if any(value!='1' for value in after.values()):raise DeviceError('Cờ thiết lập Android chưa được lưu')
    adb.log('Đã hoàn tất thiết lập Android và gửi lệnh mở Home')
    return {'status':'complete','before':before,'after':after}


def bridge_asset():
    import sys
    root=Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
    folder=root/'data/setup';jar=folder/'LocaleBridge.jar'
    manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    if (manifest.get('schema')!=1 or manifest.get('api')!=32 or
        manifest.get('main')!='vn.local.hchanger.config.SetLocale' or
        not re.fullmatch('[0-9a-f]{64}',manifest.get('sha256','')) or sha256(jar)!=manifest['sha256']):
        raise ValueError('LocaleBridge thiếu hoặc không khớp SHA-256; chưa đổi ngôn ngữ')
    return jar,manifest['sha256']


def apply_locale(adb,serial,locale):
    if not re.fullmatch(r'[a-z]{2,3}-[A-Z]{2}',locale):raise ValueError('Locale không hợp lệ')
    jar,digest=bridge_asset()
    remote='/data/local/tmp/hchanger-locale-'+digest[:16]+'.jar'
    adb.push(serial,jar,remote)
    try:
        actual=adb.shell(serial,'sha256sum '+quote(remote)).split()
        if not actual or actual[0]!=digest:raise DeviceError('LocaleBridge trên máy không khớp hash')
        output=adb.shell(serial,'CLASSPATH='+quote(remote)+' app_process /system/bin vn.local.hchanger.config.SetLocale '+quote(locale),timeout=45)
        if 'HCHANGER_LOCALE_OK='+locale not in output.splitlines():
            raise DeviceError('Android chưa xác nhận ngôn ngữ: '+output[:500])
        return output
    finally:
        try:adb.shell(serial,'rm -f -- '+quote(remote),check=False)
        except DeviceError:adb.log('Chưa xóa được file tạm LocaleBridge; không chạy lại cập nhật cấu hình')


def sync_rom_settings(adb,serial):
    """Restore Android's region to the active Pchanger ROM profile after boot."""
    locale=adb.prop(serial,'ro.pchanger.lang')
    zone=adb.prop(serial,'ro.pchanger.timezone')
    config={}
    if isinstance(locale,str) and re.fullmatch('[a-z]{2,3}-[A-Z]{2}',locale):config['locale']=locale
    if isinstance(zone,str) and re.fullmatch(r'[A-Za-z_]+(?:/[A-Za-z0-9_+.-]+)+',zone):config['timezone']=zone
    if not config:return []
    from .workflow import execute_workflow
    return execute_workflow(adb,serial,config,lambda _:None,continue_on_error=True)
