"""Pchanger table operations on managed session folders only."""
from pathlib import Path
from datetime import datetime
import json,os,shutil,tempfile,uuid
from .session_archive import display_name
from .storage import write_json


def managed(root,folder):
    root=Path(root).resolve();source=Path(folder)
    if source.is_symlink() or source.resolve()!=source.absolute():raise ValueError('Không thao tác qua liên kết thư mục backup')
    source=source.resolve()
    if not source.is_relative_to(root) or len(source.relative_to(root).parts)!=2 or source.parent.name=='old':
        raise ValueError('Backup nằm ngoài thư mục quản lý')
    record=json.loads((source/'manifest.json').read_text(encoding='utf-8'))
    if record.get('kind')!='session' or record.get('internal'):raise ValueError('Chỉ thao tác bản sao người dùng, không xóa snapshot an toàn')
    return source,record


def write_note(folder,record):
    created=record.get('source_note',{}).get('date_created') or datetime.fromisoformat(record['created']).astimezone().strftime('%d/%m/%y %H:%M:%S')
    last=datetime.fromisoformat(record['last_restore']).astimezone().strftime('%d/%m/%y %H:%M:%S') if record.get('last_restore') else record.get('source_note',{}).get('last_restore','')
    path=Path(folder)/'note'
    if path.is_symlink():raise ValueError('Không ghi note qua liên kết file')
    mode=record['backup_mode']
    from .session_archive import MODES
    if mode not in MODES:raise ValueError('Loại backup không hợp lệ khi cập nhật note')
    base=record.get('restore_base_count',0);restores=record.get('restores',[])
    if type(base) is not int or base<0 or not isinstance(restores,list):raise ValueError('Lịch sử Restore không hợp lệ')
    count=base+len(restores)
    if type(count) is not int or not 0<=count<=2147483647:raise ValueError('Bộ đếm Restore ngoài phạm vi note')
    text='\n'.join((display_name(record['name']),created,last,str(count),mode))
    descriptor,temporary=tempfile.mkstemp(prefix='.hchanger-note-',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(descriptor,'w',encoding='utf-8',newline='\n') as stream:
            stream.write(text);stream.flush();os.fsync(stream.fileno())
        Path(temporary).replace(path)
    finally:Path(temporary).unlink(missing_ok=True)


def rename(root,folder,name):
    source,record=managed(root,folder);name=display_name(name)
    record['name']=name;write_note(source,record);write_json(source/'manifest.json',record)
    return name


def delete(root,folder,*,permanent=False):
    source,_=managed(root,folder)
    # Validate resolved paths in one filesystem API before recursive removal/move.
    if permanent:shutil.rmtree(source);return None
    archive=Path(root).resolve()/'old';archive.mkdir(exist_ok=True)
    if archive.is_symlink() or not archive.resolve().is_relative_to(Path(root).resolve()):raise ValueError('Thư mục xóa tạm không hợp lệ')
    target=archive/(source.name+'-'+uuid.uuid4().hex[:8])
    shutil.move(str(source),str(target));return target
