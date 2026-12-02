"""Pchanger V/Ha/T archive scope, separate from private APK-only backups."""
from pathlib import Path,PurePosixPath
import copy
import re
import tarfile
from .adb import package_name
from .cleanup import GOOGLE_DATA
from .storage import validate_tar,re_drive

MODES=('Full Data','Gmail','App')
SYSTEM_ROOTS=('data/system','data/system_de','data/system_ce')
PACKAGE_ROOTS=('data/data/{p}','data/user_de/0/{p}','sdcard/Android/data/{p}',
    'data/misc/profiles/ref/{p}','data/misc/profiles/cur/0/{p}','data_mirror/ref_profiles/{p}',
    'data_mirror/data_de/null/0/{p}','data_mirror/data_ce/null/0/{p}','data_mirror/cur_profiles/0/{p}')
RESTORE_EXCLUDES=('data/system/package-cstats.list','data/system/package-dcl.list','data/system/package-dex-usage.list',
    'data/system/package-usage.list','data/system/package-watchdog.xml','data/system/package_cache',
    'data/system/packages-warnings.xml','data/system/users/0.xml','data/system/users/userlist.xml',
    'data/system/users/0/package-restrictions.xml','data/system/recoverablekeystore','data/system/packages.list','data/system/packages.xml')


def packages_for(mode,selected):
    if mode not in MODES:raise ValueError('Chọn App, Gmail hoặc Full Data')
    if (not isinstance(selected,list) or len(selected)>500
            or any(not isinstance(p,str) for p in selected) or len(selected)!=len(set(selected))):
        raise ValueError('Danh sách package backup phải là mảng duy nhất, tối đa 500 mục')
    for package in selected:package_name(package)
    values=[p for p in GOOGLE_DATA if p!='com.google.android.googlequicksearchbox'] if mode=='Gmail' else list(selected) if mode=='App' else []
    return sorted(set(package_name(p) for p in values))


def validate_session_record(folder,record):
    """Check scope metadata before any recovery/clear/format operation."""
    from .pchanger_backup import read_note,session_mode
    mode=record.get('backup_mode');selected=record.get('packages')
    packages_for(mode,selected);display_name(record.get('name'))
    if mode=='Full Data' and selected:raise ValueError('Manifest Full Data không nhận phạm vi app riêng')
    if session_mode(read_note(folder)['type'])!=mode:
        raise ValueError('Loại trong note không khớp backup_mode của manifest; chưa Restore')
    if record.get('profile_backup')!='profile':raise ValueError('Manifest thiếu thành phần profile chuẩn')
    legacy=record.get('legacy_full',False)
    if type(legacy) is not bool or legacy and mode!='Full Data':
        raise ValueError('Manifest legacy_full không phù hợp loại backup')
    entries=record.get('files',[])
    if not isinstance(entries,list) or any(not isinstance(e,dict) or not isinstance(e.get('path'),str) for e in entries):
        raise ValueError('Danh mục file session không hợp lệ')
    inventory={entry['path'] for entry in entries}
    required={'profile/manifest.json','file'}
    if mode!='Full Data':required.add('data.tar')
    elif not legacy:
        if record.get('partition_backup')!='partitions':raise ValueError('Manifest Full Data thiếu thành phần partitions chuẩn')
        required.add('partitions/manifest.json')
    else:
        images=[p for p in (Path(folder)/'full-data').iterdir() if re.fullmatch(r'data\.[a-z0-9_]+\.win(?:[0-9]{3})?',p.name)]
        if not images:raise ValueError('Backup Full Data thiếu archive TWRP')
        required.update('full-data/'+p.name for p in images)
    if not required<=inventory:
        raise ValueError('Manifest session thiếu file bắt buộc: '+', '.join(sorted(required-inventory)))
    return mode


def roots_for(mode,selected):
    packages=packages_for(mode,selected)
    return [template.format(p=p) for p in packages for template in PACKAGE_ROOTS]+list(SYSTEM_ROOTS)


def display_name(value):
    if not isinstance(value,str) or len(value)>128:raise ValueError('Tên backup tối đa 128 ký tự')
    value=re.sub(r'[\\/:*?"<>|]|[\x00-\x1f\x7f]','_',value).strip()
    return value or 'Untitled'


def member_name(value):
    value=value.removeprefix('./').removeprefix('/').rstrip('/')
    if not value or '\\' in value or re_drive(value) or PurePosixPath(value).is_absolute() or '..' in PurePosixPath(value).parts or any(ord(c)<32 for c in value):
        raise ValueError('Đường dẫn trong backup không an toàn')
    return value


def inferred_packages(path):
    result=set()
    with tarfile.open(path,'r:*') as tar:
        for item in tar:
            name=member_name(item.name)
            for template in PACKAGE_ROOTS:
                prefix=template.split('{p}')[0]
                if name.startswith(prefix):
                    value=name[len(prefix):].split('/')[0]
                    try:result.add(package_name(value))
                    except ValueError:pass
    return sorted(result)


def validate_data(path,roots):
    # Android's /data/data alias is an existing mount path, not an archive link.
    # Archive links may not introduce ancestors that redirect later writes.
    seen=set()
    with tarfile.open(path,'r:*') as archive:
        for item in archive:
            name=member_name(item.name)
            if name in seen:raise ValueError('Archive trùng member: '+name)
            seen.add(name)
            if len(seen)>1000000:raise ValueError('Archive vượt giới hạn member')
            if not (item.isfile() or item.isdir() or item.issym() or item.islnk()):
                raise ValueError('Archive có special file')
    return validate_tar(path,tuple(roots),managed_links=True)


def prepare_data(source,dest,roots,*,clear_marker=False):
    """Extract a scoped tar component on PC, never extract Android files to PC."""
    allowed=tuple(roots);count=0
    with tarfile.open(source,'r:*') as src,tarfile.open(dest,'w',format=tarfile.PAX_FORMAT) as out:
        for original in src:
            name=member_name(original.name)
            if not any(name==r or name.startswith(r+'/') for r in allowed):continue
            if clear_marker and (any(name==r or name.startswith(r+'/') for r in RESTORE_EXCLUDES)
                    or name.startswith('data/system/users/0/wallpaper_info')):continue
            item=copy.copy(original);item.name=name
            if item.islnk():item.linkname=member_name(item.linkname)
            out.addfile(item,src.extractfile(original) if item.isfile() else None);count+=1
    if not count:raise ValueError('Backup không có dữ liệu trong phạm vi đã chọn')
    validate_data(dest,roots)
    return count
