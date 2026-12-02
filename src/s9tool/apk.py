"""APK/XAPK installation with package-scoped OBB and external app data."""
import hashlib
import json
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from .adb import DeviceError, quote

MAX_UNPACKED = 12 * 1024**3


def external_target(path,package):
    """Accept only this package's two standard external storage roots."""
    if not isinstance(path,str):raise ValueError('Đường dẫn dữ liệu phải là chuỗi')
    value=PurePosixPath(path)
    if (value.is_absolute() or '\\' in path or ':' in path
            or any(ord(c)<32 for c in path) or any(p in ('','..','.') for p in path.split('/'))):
        raise ValueError('XAPK có đường dẫn dữ liệu không an toàn')
    parts=value.parts
    if len(parts)<4 or parts[:3] not in (('Android','obb',package),('Android','data',package)):
        raise ValueError('Dữ liệu XAPK phải thuộc Android/obb hoặc Android/data của chính package')
    return value.as_posix()


def inspect_package(path):
    path=Path(path).resolve()
    if path.suffix.lower() not in ('.apk','.xapk') or not path.is_file():
        raise ValueError('Chọn file APK hoặc XAPK hợp lệ')
    try:
        with zipfile.ZipFile(path) as z:
            if path.suffix.lower()=='.apk':
                if 'AndroidManifest.xml' not in z.namelist():raise ValueError('APK thiếu AndroidManifest.xml')
                return {'kind':'apk','apks':[],'obb':[]}
            entries=z.infolist();names=set();size=0
            if len(entries)>2048:raise ValueError('XAPK có quá nhiều mục')
            for entry in entries:
                name=entry.filename;p=PurePosixPath(name)
                if ('\\' in name or ':' in name or p.is_absolute() or '..' in p.parts
                        or any(ord(c)<32 for c in name) or stat.S_ISLNK(entry.external_attr>>16)):
                    raise ValueError('XAPK có đường dẫn không an toàn')
                if name.casefold() in names:raise ValueError('XAPK có tên file trùng nhau')
                names.add(name.casefold());size+=entry.file_size
                if size>MAX_UNPACKED or entry.flag_bits&1:raise ValueError('XAPK quá lớn hoặc được mã hóa')
            if 'manifest.json' not in z.namelist() or z.getinfo('manifest.json').file_size>1024**2:
                raise ValueError('XAPK thiếu manifest.json hợp lệ')
            meta=json.loads(z.read('manifest.json').decode('utf-8-sig'))
            if not isinstance(meta,dict):raise ValueError('Manifest XAPK phải là đối tượng')
            package=meta.get('package_name','')
            if not isinstance(package,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+',package):
                raise ValueError('XAPK thiếu package_name hợp lệ')
            apks=[e.filename for e in entries if not e.is_dir() and e.filename.lower().endswith('.apk')]
            if not 1<=len(apks)<=100:raise ValueError('XAPK phải chứa từ 1 đến 100 APK')
            declared=meta.get('split_apks',[])
            if not isinstance(declared,list):
                raise ValueError('Danh sách split APK phải là mảng')
            if declared and (any(not isinstance(e,dict) for e in declared)
                             or any(not isinstance(e.get('file'),str) for e in declared)
                             or sorted(e.get('file','') for e in declared)!=sorted(apks)):
                raise ValueError('Danh sách split APK không khớp manifest XAPK')
            for name in apks:
                with z.open(name) as nested,zipfile.ZipFile(nested) as apk:
                    if 'AndroidManifest.xml' not in apk.namelist():raise ValueError('APK bên trong XAPK thiếu AndroidManifest.xml')
            obb=[];app_data=[];destinations=set()
            for e in entries:
                if e.is_dir():continue
                if e.filename.startswith('Android/data/'):
                    target=external_target(e.filename,package)
                    app_data.append({'file':e.filename,'target':target})
                    destinations.add(target.casefold());continue
                if not e.filename.lower().endswith('.obb'):continue
                basename=PurePosixPath(e.filename).name
                if not re.fullmatch(r'(?:main|patch)\.\d+\.'+re.escape(package)+r'\.obb',basename):
                    raise ValueError('Tên OBB không thuộc package XAPK')
                if any(x['name']==basename for x in obb):raise ValueError('XAPK trùng OBB đích')
                obb.append({'file':e.filename,'name':basename})
                destinations.add(('Android/obb/'+package+'/'+basename).casefold())
            expansions=meta.get('expansions',[])
            if not isinstance(expansions,list):raise ValueError('Danh sách OBB không hợp lệ')
            for e in expansions:
                if (not isinstance(e,dict) or not isinstance(e.get('file'),str)
                        or e['file'] not in z.namelist() or z.getinfo(e['file']).is_dir()
                        or e['file'] in apks or e['file']=='manifest.json'
                        or e.get('install_location','EXTERNAL_STORAGE')!='EXTERNAL_STORAGE'
                        or not isinstance(e.get('install_path'),str)):
                    raise ValueError('XAPK yêu cầu đường dẫn dữ liệu chưa hỗ trợ')
                dest=e['install_path'];base=PurePosixPath(e['file']).name
                if dest in ('Android/obb/'+package,'Android/data/'+package) or dest.endswith('/'):
                    dest=dest.rstrip('/')+'/'+base
                target=external_target(dest,package)
                if target.startswith('Android/obb/'):
                    match=next((o for o in obb if o['file']==e['file']),None)
                    if not match or target!='Android/obb/'+package+'/'+match['name']:
                        raise ValueError('Expansion OBB không khớp package hoặc tên đích')
                else:
                    match=next((o for o in app_data if o['file']==e['file'] and o['target']==target),None)
                    if not match:
                        if target.casefold() in destinations:raise ValueError('XAPK trùng đường dẫn dữ liệu đích')
                        app_data.append({'file':e['file'],'target':target});destinations.add(target.casefold())
            all_targets=destinations
            if any('/'.join(t.split('/')[:i]) in all_targets for t in all_targets for i in range(3,len(t.split('/')))):
                raise ValueError('XAPK có file trùng với thư mục đích')
            return {'kind':'xapk','package':package,'apks':apks,'obb':obb,'data':app_data,'bytes':size}
    except (zipfile.BadZipFile,json.JSONDecodeError,UnicodeError) as exc:
        raise ValueError('File APK/XAPK hỏng hoặc manifest không đọc được') from exc


def install_apk(adb, serial, path):
    path=Path(path).resolve();plan=inspect_package(path)
    info=adb.inspect(serial)
    if info['twrp'] or info['api']!='32':raise DeviceError('Cài ứng dụng cần Android API 32')
    adb.log('Cài ứng dụng: '+path.name)
    if plan['kind']=='apk':
        result=adb.run(['install','--no-incremental','-r',str(path)],serial,timeout=300)
        if not re.search(r'(?m)^Success\s*$',result):raise DeviceError('Cài APK thất bại: '+result)
        return {'apk':str(path),'status':'installed'}
    with tempfile.TemporaryDirectory(prefix='hchanger-xapk-') as td:
        root=Path(td)
        if shutil.disk_usage(root).free<plan['bytes']+128*1024**2:
            raise ValueError('PC không đủ dung lượng giải nén XAPK + 128 MB dự phòng')
        files={}
        with zipfile.ZipFile(path) as z:
            for i,name in enumerate(dict.fromkeys(plan['apks']+[o['file'] for o in plan['obb']]+[o['file'] for o in plan['data']])):
                dest=root/(str(i)+Path(name).suffix.lower())
                with z.open(name) as source,dest.open('wb') as output:shutil.copyfileobj(source,output)
                files[name]=dest
            # Validate every nested APK before starting an install session.
            for name in plan['apks']:inspect_package(files[name])
        command=['install-multiple','--no-incremental','-r'] if len(plan['apks'])>1 else ['install','--no-incremental','-r']
        result=adb.run(command+[str(files[n]) for n in plan['apks']],serial,timeout=900)
        if not re.search(r'(?m)^Success\s*$',result):raise DeviceError('Cài bộ APK trong XAPK thất bại: '+result)
        installed=[];data_installed=[];warnings=[]
        try:
            package=plan['package']
            if plan['obb'] or plan['data']:
                if not adb.shell(serial,'pm path '+quote(package)).startswith('package:'):
                    raise DeviceError('Package vừa cài không khớp manifest XAPK; chưa chép dữ liệu')
                adb.shell(serial,'am force-stop '+quote(package))
                payloads=[{'file':o['file'],'target':'Android/obb/'+package+'/'+o['name'],'kind':'obb'} for o in plan['obb']]
                payloads.extend({**o,'kind':'data'} for o in plan['data'])
                for payload in payloads:
                    target=external_target(payload['target'],package);parts=target.split('/')
                    directory='/sdcard/'+str(PurePosixPath(target).parent)
                    guards=['test ! -L '+quote('/sdcard/'+'/'.join(parts[:i])) for i in range(1,len(parts)+1)]
                    adb.shell(serial,' && '.join(guards+['mkdir -p '+quote(directory)]))
                    dest='/sdcard/'+target;stage=directory+'/.hchanger-'+uuid.uuid4().hex
                    source=files[payload['file']]
                    with source.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
                    try:
                        adb.push(serial,source,stage)
                        check=adb.shell(serial,'sha256sum '+quote(stage)).split()
                        if not check or check[0]!=digest:raise DeviceError('Dữ liệu XAPK truyền không khớp SHA-256')
                        adb.shell(serial,' && '.join(guards+['mv -f '+quote(stage)+' '+quote(dest)]))
                        check=adb.shell(serial,'sha256sum '+quote(dest)).split()
                        if not check or check[0]!=digest:raise DeviceError('Dữ liệu XAPK đích không khớp SHA-256')
                        (installed if payload['kind']=='obb' else data_installed).append(PurePosixPath(target).name if payload['kind']=='obb' else target)
                        adb.log('Đã chép và kiểm tra dữ liệu XAPK: '+target)
                    finally:
                        # A disconnected transport must not replace the original
                        # copy/hash failure with a secondary cleanup error.
                        try:adb.shell(serial,'rm -f '+quote(stage),check=False)
                        except Exception:
                            adb.log('Chưa dọn được file tạm XAPK; kiểm tra kết nối trước khi xử lý tiếp.')
                            warning={'action':'install-cleanup','error':'Ứng dụng/dữ liệu đã cài; chưa xác nhận dọn file tạm XAPK. Không cần cài lại chỉ để dọn file tạm.'}
                            if warning not in warnings:warnings.append(warning)
        except Exception as exc:
            label='XAPK' if plan['data'] else 'OBB'
            raise DeviceError('APK đã cài; dữ liệu '+label+' chưa hoàn tất ('+str(len(installed)+len(data_installed))+'/'+str(len(plan['obb'])+len(plan['data']))+'). Không gỡ app hoặc xóa dữ liệu tự động. Chi tiết: '+str(exc)) from exc
        return {'apk':str(path),'package':plan['package'],'status':'installed-with-warnings' if warnings else 'installed','splits':len(plan['apks']),'obb':installed,'data':data_installed,'warnings':warnings}
