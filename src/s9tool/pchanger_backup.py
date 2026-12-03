"""Offline reader/importer for Pchanger Z/V/T's note, file and optional full.

No extractall and no ADB. Original archives are preserved, never replayed as
shell commands. Profile-only and scoped App/Gmail/Full session imports are separate.
"""
from __future__ import annotations
import hashlib
import json
import re
import shutil
import tarfile
from pathlib import Path,PurePosixPath
from .adb import identifier
from .rom import CORE_TARGETS,valid_target
from .legacy_codec import LEGACY_NAMES,KERNEL_FILES
from .storage import Store,sha256,write_json,validate_twrp_tar

MAX_PROFILE_FILE=4*1024**2
MAX_MEMBERS=1000000


def session_mode(value):
    modes={'App':'App','Gmail':'Gmail','Full Data':'Full Data','Full':'Full Data'}
    if not isinstance(value,str) or value.strip() not in modes:
        raise ValueError('Backup không thuộc loại App/Gmail/Full Data hợp lệ; không suy loại từ một phần tên')
    return modes[value.strip()]


def archive_name(value):
    if not isinstance(value,str) or not value or '\\' in value or '\0' in value or value.startswith('//'):
        raise ValueError('Tên member không hợp lệ')
    value=value.removeprefix('/').removeprefix('./').rstrip('/')
    if not value or any(part in ('','..','.') for part in value.split('/')) or re.match(r'^[A-Za-z]:',value):
        raise ValueError('Archive có đường dẫn không an toàn')
    return value


def profile_target(name):
    for prefix in ('system_root/system/','system/'):
        if name.startswith(prefix):
            target=name[len(prefix):]
            from .runtime_patch import BINARIES
            if target in BINARIES or target.startswith('etc/HChangerRuntime/'):return None
            return target if valid_target(target) and not target.startswith('vendor/') else None
    if name.startswith('vendor/') and valid_target(name):return name
    return None


def read_note(folder):
    path=Path(folder)/'note'
    if path.is_symlink() or not path.is_file() or path.stat().st_size>65536:raise ValueError('Thiếu note hoặc note quá lớn')
    lines=path.read_text(encoding='utf-8-sig').splitlines()
    if len(lines)<5 or any('\0' in line for line in lines):raise ValueError('note cần đủ 5 dòng theo schema Z')
    if not lines[3].isdigit() or int(lines[3])>2147483647:raise ValueError('Total Restore trong note không hợp lệ')
    return dict(zip(('name','date_created','last_restore','total_restore','type'),lines[:5]))


def _scan_file(path,output=None):
    seen=set();targets={};aliases={};count=0;data_count=0;utils_directory=False
    with tarfile.open(path,'r:*') as archive:
        for item in archive:
            count+=1
            if count>MAX_MEMBERS:raise ValueError('Archive vượt giới hạn member')
            name=archive_name(item.name)
            if name in seen:raise ValueError('Archive trùng member: '+name)
            seen.add(name)
            if item.size<0 or not (item.isfile() or item.isdir() or item.issym() or item.islnk()):raise ValueError('Archive có special file')
            if item.issym() or item.islnk():
                if not item.linkname or '\\' in item.linkname or '..' in PurePosixPath(item.linkname).parts:
                    raise ValueError('Archive có liên kết không an toàn')
            if name.startswith(('data/','data_mirror/','sdcard/')):data_count+=1
            if name in ('system_root/system/Utils','system/Utils'):
                if not item.isdir():raise ValueError('Utils nguồn không phải thư mục thường')
                utils_directory=True
            for prefix in ('system_root/system/Utils/','system/Utils/'):
                if name.startswith(prefix) and (not valid_target('Utils/'+name[len(prefix):]) or item.isdir()):
                    raise ValueError('Utils có mục không thể nhập thành snapshot phẳng')
            target=profile_target(name)
            if target is None:continue
            if item.isdir():continue
            reserved={'CON','PRN','AUX','NUL',*(str(prefix)+str(index) for prefix in ('COM','LPT') for index in range(1,10))}
            if any(part.endswith(('.', ' ')) or part.split('.')[0].upper() in reserved for part in target.split('/')):
                raise ValueError('Tên target không thể lưu an toàn trên Windows')
            if not item.isfile() or item.size>MAX_PROFILE_FILE:raise ValueError('Profile target phải là tệp thường, tối đa 4 MiB')
            if target.casefold() in aliases:raise ValueError('Archive có target trùng/alias khác hoa thường: '+target)
            aliases[target.casefold()]=name
            stream=archive.extractfile(item);data=stream.read(MAX_PROFILE_FILE+1)
            if len(data)!=item.size:raise ValueError('Profile payload bị cắt cụt')
            entry={'target':target,'exists':True,'source_member':name,'bytes':len(data),
                'source_uid':item.uid,'source_gid':item.gid,'source_mode':oct(item.mode),
                'sha256':hashlib.sha256(data).hexdigest()}
            targets[target]=entry
            if len(targets)>4096 or sum(row['bytes'] for row in targets.values())>64*1024**2:
                raise ValueError('Profile component quá lớn')
            if output is not None:
                dest=Path(output)/target;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
    if not utils_directory or not any(name.startswith('Utils/') for name in targets):raise ValueError('Backup thiếu thư mục Utils và dữ liệu identity')
    if not all(name in targets for name in ('build.prop','system_ext/etc/build.prop')):raise ValueError('Backup thiếu main/system_ext build.prop')
    with tarfile.open(path,'r:*') as archive:
        data=archive.extractfile(aliases['build.prop']).read(MAX_PROFILE_FILE+1).decode('utf-8','strict')
    fields={line.split('=',1)[0]:line.split('=',1)[1] for line in data.splitlines() if '=' in line and not line.startswith('#')}
    for key in ('ro.build.version.sdk','org.elixir.version','ro.boot.serialno2'):
        if sum(line.startswith(key+'=') for line in data.splitlines())>1:raise ValueError('Build nguồn trùng trường quan trọng: '+key)
    if fields.get('ro.build.version.sdk')!='32':
        raise ValueError('Chỉ nhập profile nguồn Android API 32')
    elixir=fields.get('org.elixir.version','')
    evidence='legacy-elixir-metadata'
    if not elixir:
        # OtisTX removes branding properties at commit. Require the bounded
        # profile contract instead, without pretending it proves hardware/ABI.
        copies=('Utils/PchangerExtra.properties','etc/PchangerExtra.properties')
        if not all(name in targets for name in copies):
            # OtisTX backup: no elixir branding AND no HChanger Extended profiles.
            # Fall back to ro.build.fingerprint starlte/starltexx lineage evidence.
            fp=fields.get('ro.build.fingerprint','')
            if not re.search(r'\bstarlte(?:xx)?\b',fp,re.I):
                raise ValueError('Backup thiếu metadata ROM và fingerprint S9 starlte; chưa nhập')
            evidence='api32-starlte-fingerprint-only; source-ROM-unverified'
        else:
            with tarfile.open(path,'r:*') as archive:
                primary=archive.extractfile(aliases[copies[0].casefold()]).read(MAX_PROFILE_FILE+1)
                protected=archive.extractfile(aliases[copies[1].casefold()]).read(MAX_PROFILE_FILE+1)
            schemas=re.findall(rb'(?m)^[ \t]*schema[ \t]*[=:][ \t]*([^\r\n]*)',primary)
            if primary!=protected or schemas!=[b'1']:
                raise ValueError('Hai bản profile Extended không đồng bộ hoặc schema không hợp lệ; chưa nhập')
            evidence='api32-matching-extended-profiles; source-ROM-unverified'
    elif not elixir.startswith('2.0'):
        raise ValueError('Metadata ROM nguồn khác Elixir 2.0; chưa nhập')
    serial=fields.get('ro.boot.serialno2')
    if serial and not re.fullmatch('[A-Za-z0-9_.-]{1,128}',serial):raise ValueError('Serial build.prop nguồn không hợp lệ')
    return {'members':count,'data_members_preserved_only':data_count,'targets':list(targets.values()),
            'boot_serial':serial,'source_rom_verified':False,'format_evidence':evidence}


def _scan_full(path,output):
    """Inspect only /sdcard/data's flat TWRP payload; never extract Android data."""
    output=Path(output);output.mkdir(parents=True,exist_ok=True);files={};seen=set();images=[]
    with tarfile.open(path,'r:*') as archive:
        for index,item in enumerate(archive):
            if index>=MAX_MEMBERS:raise ValueError('Full vượt giới hạn member')
            name=archive_name(item.name)
            if name in seen:raise ValueError('Full trùng member')
            seen.add(name)
            if item.isdir() and name in ('sdcard','sdcard/data'):continue
            if not name.startswith('sdcard/data/') or '/' in name[len('sdcard/data/'):]:raise ValueError('Full chứa mục ngoài sdcard/data')
            filename=name[len('sdcard/data/'):]
            if not re.fullmatch(r'data\.[a-z0-9_]+\.win(?:[0-9]{3})?(?:\.(?:md5|sha2))?|data\.info|recovery\.log',filename):
                raise ValueError('Full có tên file TWRP chưa hỗ trợ')
            if not item.isfile():raise ValueError('Full có liên kết/special file')
            if item.size>shutil.disk_usage(output).free-128*1024**2:raise ValueError('PC thiếu dung lượng kiểm archive Full')
            dest=output/filename
            with archive.extractfile(item) as source,dest.open('xb') as stream:shutil.copyfileobj(source,stream,1024**2)
            if dest.stat().st_size!=item.size:raise ValueError('Full payload bị cắt cụt')
            files[filename]=dest
            if re.fullmatch(r'data\.[a-z0-9_]+\.win(?:[0-9]{3})?',filename):images.append(dest)
    if not images:raise ValueError('Full không có Data .win')
    for image in images:validate_twrp_tar(image,'data')
    for name,path in files.items():
        if not name.endswith(('.md5','.sha2')):continue
        image=files.get(name.rsplit('.',1)[0])
        if image is None or path.stat().st_size>4096:raise ValueError('Digest Full thiếu image hoặc quá lớn')
        text=path.read_text(encoding='ascii').strip();parts=text.split()
        digest=parts[0] if parts else '';size=32 if name.endswith('.md5') else 64
        if not re.fullmatch('[0-9a-fA-F]{'+str(size)+'}',digest) or len(parts)>2:raise ValueError('Digest Full không hợp lệ')
        if len(parts)==2 and parts[1].removeprefix('*')!=image.name:raise ValueError('Tên image trong digest Full không khớp')
        algorithm='md5' if size==32 else 'sha256'
        with image.open('rb') as stream:actual=hashlib.file_digest(stream,algorithm).hexdigest()
        if actual!=digest.lower():raise ValueError('Digest Full không khớp nội dung')
    return {'images':len(images),'files':len(files),'tar_validation':'passed','restore_enabled':False,
            'reason':'note gốc không có serial vật lý/bố cục phân vùng nguồn; không tự tạo metadata để ghi Data'}


def inspect_backup(folder):
    folder=Path(folder).resolve();note=read_note(folder)
    path=folder/'file'
    if path.is_symlink() or not path.is_file():raise ValueError('Thiếu archive file thường')
    report={'format':'pchanger-4.4','note':note,'file':_scan_file(path),
            'source_serial_verified':False,'full_present':(folder/'full').exists(),
            'full_validation':'not-run-by-inspect',
            'supported_restore_components':['profile'],'excluded_restore_components':['app-data','system-data','full-data','serial-seal']}
    if note['type'].strip() in ('Full','Full Data') and not report['full_present']:raise ValueError('note Full nhưng thiếu archive full')
    for name in ('note','file','full'):
        path=folder/name
        if path.exists() and (path.is_symlink() or not path.is_file()):raise ValueError('Nguồn không phải file thường: '+name)
    return report


def import_backup(folder,store,source_serial):
    """Copy originals, validate payload and expose only a profile restore component."""
    source_serial=identifier(source_serial);source=Path(folder).resolve()
    report=inspect_backup(source)
    if not isinstance(store,Store):raise TypeError('Cần Store cục bộ')
    need=sum((source/name).stat().st_size for name in ('note','file','full') if (source/name).exists())
    if shutil.disk_usage(store.root).free<need*2+256*1024**2:raise ValueError('PC thiếu dung lượng nhập và kiểm archive')
    dest,record=store.begin(source_serial,'profile',{'serial':source_serial,'physical_serial':source_serial,
        'api':'32','source':'user-declared-physical-serial; not present in Pchanger note'})
    try:
        originals=dest/'original';originals.mkdir();source_hashes={}
        for name in ('note','file','full'):
            path=source/name
            if not path.exists():continue
            before=sha256(path);shutil.copyfile(path,originals/name)
            if sha256(path)!=before or sha256(originals/name)!=before:raise ValueError('Nguồn thay đổi hoặc copy sai hash: '+name)
            source_hashes[name]=before
        copied=inspect_backup(originals)
        if copied!=report:raise ValueError('Archive đã đổi sau bước xem trước')
        parsed=_scan_file(originals/'file',dest)
        targets=[{'target':item['target'],'exists':True} for item in parsed['targets']]
        # Original Utils is a complete directory; known absent native names are
        # removed on restore. Also remove H-managed overlays absent in the source.
        for name in (*CORE_TARGETS[:3],*('Utils/'+key for key in LEGACY_NAMES),*KERNEL_FILES.values()):
            if not any(item['target']==name for item in targets):targets.append({'target':name,'exists':False})
        report.update(source_sha256=source_hashes,declared_physical_serial=source_serial,
            metadata_policy='preserve-target-metadata; defaults only for new system Utils/proc files',
            profile_restore_resets_utils=True)
        if (originals/'full').exists():report['full_validation']=_scan_full(originals/'full',dest/'twrp-review')
        record.update(imported_from='pchanger-4.4',targets=targets,source_api='32',
            import_name=report['note']['name'],source_serial_verified=False,
            restore_scope='profile-only',source_hashes=source_hashes)
        write_json(dest/'snapshot.json',targets);write_json(dest/'pchanger-import.json',report)
        store.finish(dest,record)
        return dest
    except Exception as exc:
        record.update(status='incomplete',error=str(exc));write_json(dest/'manifest.json',record)
        raise


def import_session(folder,store,source_serial):
    """Import V/T App/Gmail/Full payloads without executing archived commands."""
    from .session_archive import inferred_packages,roots_for,prepare_data,display_name
    source=Path(folder).resolve();note=read_note(source)
    mode=session_mode(note['type'])
    need=sum((source/n).stat().st_size for n in ('note','file','full') if (source/n).is_file())
    if shutil.disk_usage(store.root).free<need*5+256*1024**2:raise ValueError('PC thiếu dung lượng nhập và kiểm backup Pchanger')
    # Reuse the bounded identity importer and its Utils/reset policy.
    profile=import_backup(source,store,source_serial);store.mark_internal(profile,'imported-session-profile')
    if read_note(profile/'original')!=note:
        raise ValueError('note nguồn đã đổi trong lúc nhập; chưa tạo bản sao Restore. Chọn lại nguồn ổn định.')
    result,record=store.begin(source_serial,'session',{'api':'32','physical_serial':source_serial,'source':'user-declared physical serial'})
    record.update(internal=True,imported_from='pchanger-4.4-session',name=display_name(note['name']),backup_mode=mode,
                  restore_base_count=int(note['total_restore']),source_note=note,source_serial_verified=False)
    try:
        shutil.copytree(profile,result/'profile')
        for name in ('note','file','full'):
            if (profile/'original'/name).is_file():shutil.copyfile(profile/'original'/name,result/name)
        selected=inferred_packages(result/'file');record['packages']=selected if mode=='App' else []
        if mode=='Full Data':
            source_build=result/'profile/build.prop'
            if not source_build.is_file() or not re.search(r'^ro\.build\.version\.sdk=32\s*$',source_build.read_text(encoding='utf-8'),re.M):
                raise ValueError('Không xác minh được backup Full thuộc Android API 32 từ build.prop; chưa bật Restore Full')
            _scan_full(result/'full',result/'full-data');record['legacy_full']=True
        else:prepare_data(result/'file',result/'data.tar',roots_for(mode,selected))
        store.load(result/'profile',source_serial,'profile')
        record.update(internal=False,source_api='32',profile_backup='profile')
        store.finish(result,record);return result
    except Exception as exc:
        record.update(status='incomplete',error=str(exc));write_json(result/'manifest.json',record);raise
