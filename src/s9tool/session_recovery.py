"""Explicit continuation only for a failed post-extraction readback, never replay cleanup."""
import json
from pathlib import Path
from .adb import DeviceError
from .storage import write_json


def eligible(folder,store=None,serial=None):
    folder=Path(folder).resolve();state=folder.with_name(folder.name+'.session-restore.json')
    if not state.is_file() or state.stat().st_size>8*1024**2:raise ValueError('Không có journal Restore phù hợp')
    report=json.loads(state.read_text(encoding='utf-8'))
    error=report.get('readback_error') or report.get('error','')
    if (report.get('stage')!='failed' or report.get('resume_started') or report.get('data_restored')
            or report.get('backup_mode') not in ('App','Gmail')
            or 'sha256sum' not in error or not (report.get('readback_error') or "\r'" in error)):
        raise ValueError('Chỉ tiếp tục phiên lỗi kiểm tra file sau giải nén; không chạy lại Format/Clear/Restore')
    if Path(report.get('source','')).resolve()!=folder or serial and report.get('serial')!=serial:
        raise ValueError('Journal không thuộc bản sao/máy đã chọn')
    safety=Path(report.get('safety_backup','')).resolve()
    if store:
        if not safety.is_relative_to(store.root.resolve()) or len(safety.relative_to(store.root.resolve()).parts)!=2:
            raise ValueError('Bản an toàn ngoài root quản lý')
        source=store.load(folder,serial,'session');backup=store.load(safety,serial,'session')
        if not backup.get('internal') or source['backup_mode']!=report['backup_mode']:
            raise ValueError('Bản an toàn hoặc loại backup không khớp')
    return state,report,safety


def resume(engine,serial,folder,*,confirmation):
    folder=Path(folder).resolve();engine.preflight(serial,folder)
    if confirmation!='RESUME-READBACK '+serial:raise ValueError('Cần xác nhận riêng bước tiếp tục Restore')
    state,report,safety=eligible(folder,engine.store,serial)
    record=engine.store.load(folder,serial,'session')
    from .backup_session import restore_options,options_digest
    saved=report.get('restore_options')
    warnings=[]
    if saved is None:
        options={'install_apks':None,'cleanup':None}
        warnings=[{'action':'restore-options','error':'Journal cũ chưa lưu lựa chọn cài/gỡ app; cần kiểm tra riêng sau Restore'}]
    else:
        if (not isinstance(saved,dict) or set(saved)!={'install_apks','cleanup'}
                or options_digest(saved)!=report.get('restore_options_sha256')):
            raise ValueError('Tùy chọn Restore trong journal không còn nguyên vẹn; chưa tiếp tục')
        options=restore_options(record['backup_mode'],saved['install_apks'],saved['cleanup'])
    def checkpoint(stage,**kw):report.update(stage=stage,**kw);write_json(state,report)
    checkpoint('resume-preparing',resume_started=True)
    try:
        engine.adb.recovery(serial);engine.adb.require_data(serial)
        engine.adb.log('Tiếp tục Restore: chỉ kiểm dữ liệu đã có, không Clear/giải nén lại · '+serial)
        engine._write_data(serial,folder,record,checkpoint,verify_only=True)
        checkpoint('resume-data-verified')
        return engine._complete_restore(serial,folder,record,safety,checkpoint,
            options['install_apks'],options['cleanup'],report.get('preserved_telephony'),warnings)
    except Exception as exc:
        checkpoint('failed',resume_error=str(exc));raise DeviceError('Tiếp tục Restore chưa hoàn tất; giữ journal và bản an toàn. Không tự ghi lặp.') from exc


def safety_info(folder):
    folder=Path(folder).resolve();state=folder.with_name(folder.name+'.session-restore.json')
    if not state.is_file() or state.stat().st_size>8*1024**2:raise ValueError('Không có journal Restore phù hợp')
    report=json.loads(state.read_text(encoding='utf-8'));root=folder.parent.parent
    safety=Path(report.get('safety_backup','')).resolve()
    if report.get('stage')!='failed' or Path(report.get('source','')).resolve()!=folder or not safety.is_relative_to(root) or len(safety.relative_to(root).parts)!=2:
        raise ValueError('Không có bản an toàn của phiên Restore lỗi trong root quản lý')
    m=json.loads((safety/'manifest.json').read_text(encoding='utf-8'))
    if m.get('kind')!='session' or not m.get('internal') or m.get('serial')!=report.get('serial') or m.get('status')!='complete':raise ValueError('Bản an toàn không phù hợp')
    return state,report,safety,m


def undo(engine,serial,folder,*,allow_format=False):
    state,report,safety,m=safety_info(folder)
    if not safety.is_relative_to(engine.store.root.resolve()) or len(safety.relative_to(engine.store.root.resolve()).parts)!=2:raise ValueError('Bản an toàn ngoài root quản lý')
    if report['serial']!=serial:raise ValueError('Bản an toàn khác máy nguồn')
    engine.store.load(safety,serial,'session')
    result=engine.restore(serial,safety,allow_format=allow_format)
    report.update(stage='rolled-back',rollback_source=str(safety));write_json(state,report)
    return {**result,'rollback_source':str(safety)}
