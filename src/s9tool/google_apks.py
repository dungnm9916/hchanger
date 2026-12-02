"""Cold Google APK relocation matching Ha's package list and path format.

Copy and verify first; never remove the old tree after a partial/failed copy.
Only regular files/directories below an exact /data/app package root are allowed.
"""
from __future__ import annotations
import re
import secrets
import string
from pathlib import PurePosixPath
from .adb import DeviceError,quote

PACKAGES=('com.google.android.gms','com.android.vending','com.android.webview')
ALPHABET=string.ascii_uppercase+string.ascii_lowercase+string.digits


def valid_root(path,package):
    return package in PACKAGES and bool(re.fullmatch(
        r'/data/app/(?:~~[A-Za-z0-9_+=-]+/)?'+re.escape(package)+r'-[A-Za-z0-9_+=-]+',path))


def new_root(package):
    if package not in PACKAGES:raise ValueError('Package ngoài nhánh APK Google')
    token=lambda:''.join(secrets.choice(ALPHABET) for _ in range(22))+'=='
    return '/data/app/~~'+token()+'/'+package+'-'+token()


def inventory(adb,serial,root,package):
    if not valid_root(root,package):raise DeviceError('Đường dẫn APK ngoài phạm vi /data/app của package')
    adb.shell(serial,'set -e; test -d '+quote(root)+'; test "$(readlink -f '+quote(root)+')" = '+quote(root))
    listing=adb.shell(serial,'find '+quote(root)+' -print0')
    paths=listing.split('\0')
    if paths[-1]!='':raise DeviceError('Danh sách APK không kết thúc bằng NUL')
    paths=paths[:-1]
    if not paths or len(paths)>10000 or len(paths)!=len(set(paths)) or root not in paths:
        raise DeviceError('Danh sách APK rỗng, trùng hoặc quá lớn')
    entries={}
    # Validate the entire path listing before inspecting/copying anything.
    for path in paths:
        relative=path.removeprefix(root+'/') if path!=root else '.'
        if path!=root and (not path.startswith(root+'/') or not re.fullmatch(r'[A-Za-z0-9_./+=-]+',relative)
                or any(part in ('.','..','') for part in relative.split('/'))):
            raise DeviceError('Tên tệp APK không thể kiểm chứng an toàn')
    for path in sorted(paths,key=lambda p:(p.count('/'),p)):
        relative=path.removeprefix(root+'/') if path!=root else '.'
        result=adb.shell(serial,'set -e; test ! -L '+quote(path)+
            '; if test -d '+quote(path)+'; then echo directory; elif test -f '+quote(path)+
            '; then echo file; else exit 1; fi; toybox stat -c \'%u %g %a\' '+quote(path)+
            '; ls -Zd '+quote(path)+'; if test -f '+quote(path)+'; then sha256sum '+quote(path)+'; fi')
        lines=result.splitlines()
        if len(lines) not in (3,4) or lines[0] not in ('file','directory') or not re.fullmatch(r'\d+ \d+ [0-7]{3,4}',lines[1]):
            raise DeviceError('Không đọc được metadata APK')
        labels=re.findall(r'u:object_r:[A-Za-z0-9_]+:s0(?::c\d+(?:,c\d+)*)?',lines[2])
        if len(labels)!=1:raise DeviceError('Không đọc được SELinux label APK')
        item={'type':lines[0],'metadata':lines[1],'label':labels[0]}
        if item['type']=='file':
            if len(lines)!=4 or not re.fullmatch('[0-9a-f]{64}',lines[3].split()[0]):raise DeviceError('Hash APK không hợp lệ')
            item['sha256']=lines[3].split()[0]
        elif len(lines)!=3:raise DeviceError('Metadata thư mục APK sai định dạng')
        entries[relative]=item
    if entries.get('base.apk',{}).get('type')!='file':raise DeviceError('Thư mục package thiếu base.apk')
    return entries


def relocate_google(adb,serial,run,journal_step):
    """Called only after cleanup confirmation, TWRP-idle and data-mount checks.

    run records each command in the cleanup journal. journal_step stores inventory
    and the durable old/new mapping before any write; recovery never auto-retries.
    """
    state=adb.shell(serial,'if test ! -e /data/app && test ! -L /data/app; then echo missing; '
        'else test -d /data/app && test "$(readlink -f /data/app)" = /data/app; fi')
    if state=='missing':return []
    planned=[]
    for package in PACKAGES:
        listing=run('apk-discover:'+package,'find /data/app -mindepth 1 -maxdepth 2 -type d -name '+quote(package+'-*')+' -print0')['output']
        if listing and not listing.endswith('\0'):raise DeviceError('Danh sách package không kết thúc bằng NUL')
        roots=[path for path in listing.split('\0') if path]
        if len(roots)!=len(set(roots)):raise DeviceError('Package có đường dẫn trùng')
        for old in roots:
            if not valid_root(old,package):raise DeviceError('Package có đường dẫn ngoài phạm vi')
            source=inventory(adb,serial,old,package);dest=new_root(package)
            if old==dest:raise DeviceError('Đường dẫn APK mới trùng nguồn')
            planned.append({'package':package,'old':old,'new':dest,'inventory':source})
    # All source trees have been checked before the first write.
    for move in planned:
        old,dest,source=move['old'],move['new'],move['inventory'];package=move['package']
        journal_step('apk-relocation-planned',move)
        parent=str(PurePosixPath(dest).parent)
        run('apk-copy:'+package,'set -e; test ! -e '+quote(parent)+'; test ! -L '+quote(parent)+
            '; mkdir '+quote(parent)+'; chmod 755 '+quote(parent)+'; chown 1000:1000 '+quote(parent)+
            '; chcon '+quote(source['.']['label'])+' '+quote(parent)+
            '; cp -a '+quote(old)+' '+quote(dest)+'; sync',timeout=600)
        # cp -a support for SELinux/xattrs differs by recovery; set exact metadata.
        for relative,item in source.items():
            path=dest if relative=='.' else dest+'/'+relative
            uid,gid,mode=item['metadata'].split()
            run('apk-metadata:'+package,'set -e; test ! -L '+quote(path)+'; chown '+uid+':'+gid+' '+quote(path)+
                '; chmod '+mode+' '+quote(path)+'; chcon '+quote(item['label'])+' '+quote(path))
        copied=inventory(adb,serial,dest,package)
        if copied!=source:raise DeviceError('Bản copy APK không khớp hash/metadata; giữ thư mục nguồn')
        if inventory(adb,serial,old,package)!=source:raise DeviceError('Nguồn APK đã thay đổi; chưa xóa nguồn')
        journal_step('apk-relocation-verified',move)
        # Delete only this exact root, after fresh canonical-path validation.
        run('apk-remove-old:'+package,'set -e; test "$(readlink -f '+quote(old)+')" = '+quote(old)+
            '; test "$(readlink -f '+quote(dest)+')" = '+quote(dest)+
            '; test -f '+quote(dest+'/base.apk')+'; rm -rf -- '+quote(old)+'; sync; test ! -e '+quote(old),timeout=600)
        journal_step('apk-relocation-complete',move)
    return planned
