"""Pchanger data cleanup with an explicit scope and transaction journal.

All command templates are fixed here. User package names are validated. The
default is no cleanup; destructive modes require a serial-bound confirmation
outside the reusable profile. Profile rollback cannot restore deleted app data.
"""
from __future__ import annotations
import base64
import hashlib
import os
import re
from pathlib import Path
from .adb import DeviceError, package_name, quote
from .storage import sha256

MODES = ('none', 'apps', 'gmail-apps', 'format-data')
PHRASES = {'apps':'CLEAR-APP', 'gmail-apps':'CLEAR-GMAIL', 'format-data':'FORMAT-DATA'}
GOOGLE_DATA = ('com.android.vending', 'com.google.android.gms', 'com.android.chrome',
    'com.google.android.gm', 'com.google.android.youtube', 'com.google.android.apps.books',
    'com.google.android.gsf', 'com.google.android.gsf.login', 'com.google.android.ext.services',
    'com.google.android.googlequicksearchbox', 'com.google.android.onetimeinitializer',
    'com.google.android.ext.shared', 'com.google.android.webview', 'com.android.webview',
    'com.google.android.gms.location.history', 'com.google.android.syncadapters.contacts',
    'com.google.android.ims', 'com.google.android.calendar')
PROTECTED = {'android', 'com.android.systemui', 'com.android.settings',
    'com.android.permissioncontroller', 'com.google.android.permissioncontroller',
    'com.android.packageinstaller', 'com.google.android.packageinstaller',
    'com.android.launcher3', 'com.google.android.apps.nexuslauncher', 'vn.local.s9probe'}
APP_PATHS = ('/sdcard/Android/data/{p}', '/data/data/{p}', '/data/user_de/0/{p}',
    '/data/user/0/{p}', '/sdcard/Android/data/{p}', '/data/misc/profiles/ref/{p}',
    '/data/misc/profiles/cur/0/{p}', '/data_mirror/ref_profiles/{p}',
    '/data_mirror/data_de/null/0/{p}', '/data_mirror/data_ce/null/0/{p}', '/data_mirror/cur_profiles/0/{p}')
GMAIL_PATHS = APP_PATHS[1:4] + APP_PATHS[4:]
APP_SYSTEM = ('/data/system/users/0/settings_ssaid*','/data/system/users/0/settings_system*',
              '/data/system_de/*','/data/system_ce/*')
ACCOUNT_PATHS = ('/data/system_ce/0/accounts*','/data/system_ce/0/recent*',
    '/data/system_ce/0/launch_params','/data/system_de/0/accounts*','/data/system_de/0/persisted_taskIds.txt')
COMMON = ('/data/system/graphicsstats/*','/data/system/dropbox/*','/data/system/netstats/*',
    '/data/system/procstats/*','/data/system/usagestats/*','/data/system/syncmanager-log/*',
    '/data/system/log-files.xml','/data/system/last-header.txt','/data/system/last-fstrim',
    '/data/system/entropy.dat','/data/system/appops.xml','/data/system/cachequota.xml',
    '/data/system/device_policies.xml','/data/system/diskstats_cache.json','/data/system/job',
    '/data/system/notification_log*','/data/system/profiles.xml','/data/system/recoverablekeystore*',
    '/data/system/slice','/data/system/sync','/data/system/watchlist*','/data/system/uiderrors.txt',
    '/data/system/netpolicy.xml','/data/system/users/0/settings_ssaid.xml',
    '/data/system/users/0/registered_services','/data/system/users/0/runtime-permissions.xml',
    '/data/system/package_cache/*','/data/local/tmp/*','/data/drm','/data/anr','/data/cache',
    '/data/backup','/data/tombstones')


def validate_cleanup(config):
    if not isinstance(config,dict) or set(config)-{'mode','packages','uninstall','shared','adb_public_key','relocate_google'}:
        raise ValueError('Cấu hình cleanup không hợp lệ')
    mode=config.get('mode','none')
    if mode not in MODES:raise ValueError('Mode cleanup không hỗ trợ')
    for key in ('packages','uninstall'):
        values=config.get(key,[])
        if not isinstance(values,list) or len(values)>500 or any(not isinstance(v,str) for v in values) or len(values)!=len(set(values)):
            raise ValueError('Danh sách '+key+' phải duy nhất và tối đa 500 package')
        for value in values:
            if not isinstance(value,str):raise ValueError('Package phải là chuỗi')
            package_name(value)
            if value in PROTECTED:raise ValueError('Không xóa package thiết yếu: '+value)
    if config.get('uninstall') and mode!='gmail-apps':
        raise ValueError('Uninstall chỉ áp dụng mode gmail-apps')
    if 'shared' in config and type(config['shared']) is not bool:raise ValueError('shared phải là boolean')
    if 'relocate_google' in config and (mode!='gmail-apps' or type(config['relocate_google']) is not bool):
        raise ValueError('relocate_google chỉ nhận boolean trong Gmail & Apps')
    if mode=='none' and (config.get('packages') or config.get('uninstall') or config.get('shared')):
        raise ValueError('Mode none không được chứa lệnh xóa')
    if mode=='apps' and not config.get('packages'):raise ValueError('Clear App cần danh sách package rõ ràng')
    if 'adb_public_key' in config:
        entry=config['adb_public_key']
        if mode!='format-data' or not isinstance(entry,dict) or set(entry)!={'path','sha256'}:
            raise ValueError('ADB public key chỉ dành cho Format Data')
        if not isinstance(entry['path'],str) or not isinstance(entry['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',entry['sha256']):
            raise ValueError('ADB public key cần path và SHA-256')
    return config


def pin_public_key(path):
    path=Path(path).resolve()
    if path.suffix.lower()!='.pub' or not path.is_file():raise ValueError('Cần ADB public key .pub, không dùng private key')
    raw=path.read_bytes()
    _public_key_token(raw)
    return {'path':str(path),'sha256':sha256(path)}


def _public_key_token(raw):
    if not raw or len(raw)>16384:raise ValueError('ADB public key không hợp lệ')
    try:
        token=raw.decode('ascii').strip().split()[0]
        decoded=base64.b64decode(token,validate=True)
        if len(decoded)!=524:raise ValueError('ADB RSA public key phải có 524 byte')
        modulus=int.from_bytes(decoded[8:264],'little')
        if int.from_bytes(decoded[:4],'little')!=64 or modulus.bit_length()!=2048 or not modulus&1:
            raise ValueError('ADB RSA modulus không hợp lệ')
        if int.from_bytes(decoded[-4:],'little') not in (3,65537):raise ValueError('ADB RSA exponent không hợp lệ')
        if (int.from_bytes(decoded[4:8],'little')*(modulus&0xffffffff))&0xffffffff != 0xffffffff:
            raise ValueError('ADB RSA Montgomery inverse không khớp')
        if int.from_bytes(decoded[264:520],'little')!=pow(2,4096,modulus):
            raise ValueError('ADB RSA Montgomery parameter không khớp')
    except (UnicodeError,IndexError,ValueError) as exc:raise ValueError('ADB public key sai định dạng') from exc
    return token


def automatic_public_key(adb,cache,*,home=None):
    """Export only the public half of this user's existing default ADB key.

    Never replace/generate private keys or ship one in the application. Derive
    from the private key so a stale adbkey.pub cannot authorize a different PC.
    """
    if os.environ.get('ADB_VENDOR_KEYS'):
        raise ValueError('ADB đang dùng cấu hình key tùy chỉnh; cần xác định key của ADB server trước Format Data')
    directory=Path(os.environ.get('ANDROID_USER_HOME') or (Path(home or Path.home())/'.android'))
    private=directory/'adbkey'
    if not private.is_file():
        # A fresh PC initializes its own key through standard ADB. Nothing is
        # copied from the developer's PC or required from the user.
        adb.run(['start-server'],timeout=30)
    if not private.is_file():
        raise ValueError('ADB chưa khởi tạo được kết nối trên PC. Reload Devices và cho phép gỡ lỗi USB trên S9')
    public=adb.run(['pubkey',str(private)],timeout=30)
    if not isinstance(public,str):raise ValueError('Không đọc được public key của ADB trên PC')
    raw=(public.strip()+'\n').encode('ascii')
    _public_key_token(raw)
    cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
    target=cache/('adbkey-'+hashlib.sha256(raw).hexdigest()+'.pub')
    if not target.exists() or target.read_bytes()!=raw:target.write_bytes(raw)
    return pin_public_key(target)


def plan_cleanup(config):
    validate_cleanup(config)
    mode=config.get('mode','none')
    paths=[]
    if mode=='apps':
        for package in config['packages']:paths.extend(t.format(p=package) for t in APP_PATHS)
        paths.extend(APP_SYSTEM)
    elif mode=='gmail-apps':
        for package in dict.fromkeys((*GOOGLE_DATA,*config.get('packages',[]))):
            paths.extend(t.format(p=package)+'/*' for t in GMAIL_PATHS)
        paths.extend(ACCOUNT_PATHS)
    # Formatting the partition already removes shared storage and app data.
    # Never run Android's old directory layout cleanup on the fresh filesystem.
    if mode in ('apps','gmail-apps'):paths.extend(COMMON)
    return {'mode':mode,'data_paths':paths,'format_data':mode=='format-data',
            'shared_cleanup':mode in ('apps','gmail-apps') and config.get('shared',True),
            'shared_keep_test':'substring in RomInstall,timezone,Backup',
            'uninstall':config.get('uninstall',[]),'confirmation':PHRASES.get(mode),
            'profile_restore_undoes_cleanup':False,
            'relocate_google':mode=='gmail-apps' and config.get('relocate_google',True),
            'apk_packages':['com.google.android.gms','com.android.vending','com.android.webview'] if mode=='gmail-apps' and config.get('relocate_google',True) else [],
            'deviations':['Uninstall runs after Android boots, user 0; APK relocation verifies hashes/metadata before deleting old paths'] if mode=='gmail-apps' else []}


def preflight_cleanup(config,serial,confirmation):
    plan=plan_cleanup(config)
    if plan['mode']=='none':return plan
    if confirmation!=plan['confirmation']+' '+serial:
        raise ValueError('Cần xác nhận đúng phạm vi xóa: '+plan['confirmation']+' '+serial)
    if plan['format_data']:
        entry=config.get('adb_public_key')
        if not entry or pin_public_key(entry['path'])!=entry:
            raise ValueError('Cần ADB public key đã ghim hash trước Format Data')
    return plan


def rm_pattern(path):
    # Only the fixed allowlisted templates above may contain an expanding '*'.
    return 'rm -rf -- '+(quote(path[:-1])+'*' if path.endswith('*') else quote(path))


def execute_cleanup(adb,serial,config,confirmation,journal):
    plan=preflight_cleanup(config,serial,confirmation)
    if plan['mode']=='none':return []
    if not adb.inspect(serial).get('twrp'):raise DeviceError('Cleanup chỉ chạy trong TWRP')
    adb.recovery_idle(serial)
    adb.require_data(serial)
    steps=[]
    def run(name,command,timeout=180):
        row={'action':name,'status':'running','command':command};steps.append(row);journal(steps)
        try:
            row['output']=adb.shell(serial,command,timeout=timeout);row['status']='complete'
        except Exception as exc:
            row.update(status='failed',error=str(exc));journal(steps);raise
        journal(steps);return row
    if plan['relocate_google']:
        from .google_apks import relocate_google
        def mapping(stage,move):
            steps.append({'action':stage,'status':'complete',**move});journal(steps)
        relocate_google(adb,serial,run,mapping)
    if plan['format_data']:
        # Stage the public key before the irreversible command, then verify it.
        entry=config['adb_public_key'];adb.push(serial,entry['path'],'/tmp/hchanger-host-adbkey.pub')
        adb.shell(serial,'test "$(sha256sum /tmp/hchanger-host-adbkey.pub | cut -d\' \' -f1)" = '+entry['sha256'])
        try:
            return _format_data(entry,run,journal,steps)
        except Exception as exc:
            completed=any(row['action']=='format-data' and row['status']=='complete' for row in steps)
            prefix='Format Data đã hoàn tất' if completed else 'Format Data đã bắt đầu nhưng chưa xác minh hoàn tất'
            raise DeviceError(prefix+'; tác vụ dừng, không tự format lại. '
                'Restore profile không khôi phục dữ liệu đã xóa. Chi tiết: '+str(exc)) from exc
    if plan['shared_cleanup']:
        # TWRP may bind-mount /sdcard instead of making it a symlink. Work on
        # the validated data-media directory, never guess from that alias.
        run('verify-shared-root','test -d /data/media/0 && test "$(readlink -f /data/media/0)" = /data/media/0')
        listing=run('list-shared','find /data/media/0/ -mindepth 1 -maxdepth 1 -print0')['output']
        for target in listing.split('\0'):
            if not target:continue
            name=target.removeprefix('/data/media/0/')
            if target!='/data/media/0/'+name or not name or name in ('.','..') or '/' in name:
                raise DeviceError('Danh sách bộ nhớ trong không hợp lệ; dừng cleanup')
            if name not in 'RomInstall,timezone,Backup':run('shared:'+name,'rm -rf -- '+quote(target))
    for index,path in enumerate(plan['data_paths']):run('delete:'+str(index),rm_pattern(path))
    return steps


def _format_data(entry,run,journal,steps):
    row=run('format-data','twrp format data',timeout=900)
    if re.search(r'error|failed|unable|cannot',row['output'],re.I) or not (
            ('Formatting Data using mke2fs' in row['output'] and 'Done processing script file' in row['output']) or
            re.search(r'Data Format Complete',row['output'],re.I)):
        row.update(status='unverified',error='Không có marker Format Data mới');journal(steps)
        raise DeviceError('Format Data chưa được xác nhận; không tự chạy lại')
    run('mount-fresh-data','twrp mount data')
    run('verify-data-mount',"awk '$2==\"/data\" && $1 ~ /^\\/dev\\/block\\// {found=1} END {exit !found}' /proc/mounts")
    return _prepare_adb_after_data(entry,run,journal,steps)


def _prepare_adb_after_data(entry,run,journal,steps):
    # Same ownership and labels as the supplied EXP1 installer; no private key.
    # Split into journaled steps so a failure names the exact stage instead of a
    # bare "ADB exit 1" from one long chain.
    run('stage-adb-dir','set -e; mkdir -p /data/misc/adb; chown 1000:9998 /data/misc; chmod 1771 /data/misc; '
        'chown 1000:2000 /data/misc/adb; chmod 2750 /data/misc/adb; '
        'cat /tmp/hchanger-host-adbkey.pub > /data/misc/adb/adb_keys; '
        'chown 1000:2000 /data/misc/adb/adb_keys; chmod 640 /data/misc/adb/adb_keys')
    run('label-adb-dir','chcon u:object_r:system_data_file:s0 /data/misc; '
        'chcon u:object_r:adb_keys_file:s0 /data/misc/adb /data/misc/adb/adb_keys')
    # Echo the device's actual values first (captured in the journal and in the
    # error text on failure), then assert. Mode is compared with a single leading
    # zero stripped so TWRP's toybox printing 02750/0640 still matches 2750/640.
    run('verify-adb-authorization',
        'da=$(toybox stat -c "%u %g %a" /data/misc/adb); '
        'ka=$(toybox stat -c "%u %g %a" /data/misc/adb/adb_keys); '
        'dl=$(ls -Zd /data/misc/adb); kl=$(ls -Zd /data/misc/adb/adb_keys); '
        'kh=$(sha256sum /data/misc/adb/adb_keys | cut -d" " -f1); '
        'echo "adb=[$da] keys=[$ka] dir_label=[$dl] keys_label=[$kl] key_sha=[$kh]"; '
        'set -e; dm=${da##* }; km=${ka##* }; '
        'test "${da% *} ${dm#0}" = "1000 2000 2750"; '
        'test "${ka% *} ${km#0}" = "1000 2000 640"; '
        'echo "$dl" | grep -q u:object_r:adb_keys_file:s0; '
        'echo "$kl" | grep -q u:object_r:adb_keys_file:s0; '
        'test "$kh" = "'+entry['sha256']+'"')
    run('sync-data','sync')
    return steps


def execute_uninstall(adb,serial,config,journal):
    validate_cleanup(config)
    results=[]
    for package in config.get('uninstall',[]):
        row={'package':package,'status':'running'};results.append(row);journal(results)
        try:
            row['output']=adb.shell(serial,'pm uninstall --user 0 '+package,timeout=180)
            remaining=adb.shell(serial,'pm path --user 0 '+package,check=False)
            if remaining:raise DeviceError('Package vẫn được cài cho user 0: '+package)
            row['status']='complete'
        except Exception as exc:
            row.update(status='failed',error=str(exc));journal(results);raise
        journal(results)
    return results


def restore_adb_access(adb,serial,entry,journal):
    if pin_public_key(entry['path'])!=entry:raise ValueError('Public key đã thay đổi')
    adb.require_data(serial)
    adb.push(serial,entry['path'],'/tmp/hchanger-host-adbkey.pub')
    adb.shell(serial,'test "$(sha256sum /tmp/hchanger-host-adbkey.pub | cut -d\' \' -f1)" = '+entry['sha256'])
    steps=[]
    def run(name,command,timeout=180):
        row={'action':name,'status':'running'};steps.append(row);journal(steps)
        try:row['output']=adb.shell(serial,command,timeout=timeout);row['status']='complete'
        except Exception as exc:row.update(status='failed',error=str(exc));journal(steps);raise
        journal(steps);return row
    return _prepare_adb_after_data(entry,run,journal,steps)
