"""User-visible scope of backup and restore before any queued device action."""
from pathlib import Path
import json

BACKUPS={'profile-backup','apps-backup','partitions-backup'}
RESTORES={'profile-restore','apps-restore','partitions-restore','apps-rollback','session-restore','session-resume','session-undo'}


def import_options(note):
    from .pchanger_backup import session_mode
    choices=[]
    try:
        mode=session_mode(note.get('type'))
        choices.append(('session','Nhập '+mode+' — Info và dữ liệu trong phạm vi bản sao'))
    except ValueError:pass
    choices.append(('profile-only','Chỉ nhập Info — không khôi phục dữ liệu app hoặc Full Data'))
    return choices


def imported_scope_text(record):
    origin=record.get('imported_from')
    if origin not in ('pchanger-4.4','pchanger-4.4-session'):return ''
    scope=('CHỈ INFO: không khôi phục dữ liệu ứng dụng hoặc Full Data.' if origin=='pchanger-4.4' else
           'Session '+str(record.get('backup_mode','không rõ'))+': khôi phục Info và dữ liệu trong phạm vi bản sao.')
    return scope+'\nSerial vật lý nguồn do người nhập khai báo; note gốc chưa xác minh được serial nguồn. Hash hợp lệ không chứng minh nguồn ROM hoặc phần cứng.'


def confirmation(action,serials,payload,backup_root):
    if action not in BACKUPS|RESTORES:return None
    lines=['Máy đích: '+', '.join(serials)]
    if action in BACKUPS:
        lines+=['Lưu tại: '+str(Path(backup_root).resolve()),'Máy sẽ vào TWRP để đọc dữ liệu rồi khởi động lại Android. Không chạy Change hoặc xóa dữ liệu.']
        if action=='profile-backup':lines+=['Phạm vi: chỉ hồ sơ/thông tin máy. KHÔNG lưu ứng dụng, tài khoản, ảnh hoặc bộ nhớ trong.']
        elif action=='apps-backup':
            if not payload['packages']:raise ValueError('Chọn ít nhất một ứng dụng trước khi sao lưu')
            lines+=['Ứng dụng: '+', '.join(payload['packages']),'Lưu APK, split APK, dữ liệu riêng CE/DE và hồ sơ máy. File OBB, ảnh, Download và dữ liệu bộ nhớ chung không nằm trong bản sao app.']
        else:
            if not payload['partitions']:raise ValueError('Chọn ít nhất một phân vùng trước khi sao lưu')
            lines+=['Phân vùng: '+', '.join(payload['partitions']),'TWRP Data KHÔNG bao gồm bộ nhớ trong /data/media (ảnh, Download, OBB). Đây không phải bản sao toàn bộ điện thoại.','Cần dung lượng trống trên cả PC và điện thoại. Nếu thiếu dung lượng, tác vụ sẽ dừng trước khi tạo bản sao hoàn chỉnh.']
        return 'Xác nhận sao lưu','\n\n'.join(lines)
    folder=Path(payload.get('folder') or '')
    if not payload.get('folder') or not (folder/'manifest.json').is_file():raise ValueError('Chọn thư mục backup hợp lệ')
    record=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    expected={'profile-restore':'profile','apps-restore':'apps','partitions-restore':'partitions','apps-rollback':'apps','session-restore':'session','session-resume':'session','session-undo':'session'}[action]
    if record.get('status')!='complete':raise ValueError('Bản sao chưa hoàn tất; không thể khôi phục')
    if record.get('kind')!=expected:raise ValueError('Loại bản sao không khớp thao tác khôi phục')
    if action=='session-undo':
        from .session_recovery import safety_info
        _,_,safety,safe_record=safety_info(folder)
        lines+=['THAY THẾ DỮ LIỆU bằng bản an toàn trước Restore: '+str(safety),
                'Tool tạo thêm bản an toàn của trạng thái hiện tại trước khi hoàn tác. Không chạy lại bản Restore đã lỗi.']
        if safe_record['backup_mode']=='Full Data':lines+=['XÓA DỮ LIỆU: Format Data để khôi phục TWRP Data an toàn. Ảnh/Download hiện tại sẽ bị xóa.']
        return 'Khôi phục bản an toàn trước Restore','\n\n'.join(lines)
    if action=='session-resume':
        from .session_recovery import eligible
        _,journal,_=eligible(folder)
        from .backup_session import options_digest
        saved=journal.get('restore_options')
        if saved is not None:
            if (not isinstance(saved,dict) or set(saved)!={'install_apks','cleanup'}
                    or options_digest(saved)!=journal.get('restore_options_sha256')):
                raise ValueError('Tùy chọn Restore trong journal không còn nguyên vẹn; chưa tiếp tục')
            extra=['Giữ lựa chọn của phiên Restore gốc, không lấy lại từ các ô đang chọn trên giao diện.']
            installs=saved.get('install_apks')
            uninstall=(saved.get('cleanup') or {}).get('uninstall',[])
            if installs is not None:
                extra+=['Sau khi khôi phục Info và boot: '+('cài/cập nhật '+str(len(installs))+' APK / XAPK đã chọn trước đó.' if installs else 'không cài thêm APK / XAPK; giữ APK đang cài.')]
            if uninstall:extra+=['Sau boot: gỡ app theo lựa chọn đã lưu: '+', '.join(uninstall)]
        else:
            extra=['Journal cũ không lưu lựa chọn cài/gỡ app. Lần tiếp tục này không tự cài/gỡ; cần kiểm tra riêng sau Restore.']
        return 'Tiếp tục Restore bị lỗi kiểm tra file','\n\n'.join(lines+[
            'Bản sao: '+str(folder.resolve()),
            'Chỉ kiểm lại dữ liệu đã giải nén trên máy, không Format, không Clear, không giải nén lại dữ liệu.',
            'Nếu tất cả file khớp SHA-256: khôi phục Info rồi khởi động Android.',
            'Nếu kiểm tra không đạt, tool dừng và giữ nguyên journal cùng bản an toàn.']+extra)
    lines+=['Bản sao: '+folder.name,'Máy nguồn: '+str(record.get('serial','Không rõ')),'Thư mục: '+str(folder.resolve()),'Máy sẽ vào TWRP và khởi động lại. Phải giữ nguyên cáp/cổng USB; không tắt máy khi đang ghi.']
    if expected=='session':
        from .session_archive import validate_session_record
        mode=validate_session_record(folder,record)
        lines+=['THAY THẾ DỮ LIỆU · '+mode,'Khôi phục đồng thời Info và trạng thái dữ liệu/hệ thống trong bản sao. Tạo bản an toàn trước khi thay thế.']
        lines+=['Giữ lại cơ sở dữ liệu telephony hiện tại nếu có, theo luồng Restore Pchanger.']
        if mode=='Full Data':lines+=['XÓA DỮ LIỆU: Format Data trước khi khôi phục TWRP Data. Ảnh/Download hiện tại bị xóa và không nằm trong bản sao Data.']
        else:lines+=['Khôi phục dữ liệu '+('nhóm Google/Gmail' if mode=='Gmail' else 'app: '+(', '.join(record.get('packages',[])) or 'không có package riêng'))+' và dữ liệu hệ thống. APK đang cài được giữ lại; không kiểm ép cùng phiên bản như luồng App riêng cũ.']
        if record.get('legacy_full'):lines+=['Backup Pchanger không có bố cục phân vùng/serial nguồn đã xác minh. Dùng bố cục Data của S9 đích, chỉ khôi phục TWRP tar đã kiểm, không ghi image raw.']
        if mode=='App' and 'restore_install_apks' in payload:
            entries=payload['restore_install_apks']
            lines+=['Sau Restore App: tự cài APK / XAPK từ thư mục ứng dụng, độc lập với Auto Install của Change.']
            lines+=['Sẽ cài/cập nhật: '+', '.join(Path(entry['path']).name for entry in entries)] if entries else ['Chưa có APK / XAPK được chọn: không cài thêm; giữ APK đang cài và khôi phục dữ liệu trong bản sao.']
        if mode=='Gmail' and payload.get('restore_cleanup'):
            from .cleanup import validate_cleanup
            config=validate_cleanup(payload['restore_cleanup'])
            lines+=['Xóa dữ liệu bổ sung trước Restore: '+(', '.join(config.get('packages',[])) or 'không có'),
                    'Gỡ app sau khi Android khởi động: '+(', '.join(config.get('uninstall',[])) or 'không có')]
    elif expected=='profile' and payload.get('undo_change'):
        lines+=['HOÀN TÁC CHANGE lúc '+str(record.get('created','không rõ'))+': ghi lại các tệp trước Change và xóa tệp Change đã tạo (gồm battery/thermal).',
                'Chỉ ghi khi máy còn đúng nội dung Change đó (SHA-256 từng tệp); nếu khác, dừng trước khi ghi.',
                'Không khôi phục dữ liệu app, tài khoản, ảnh hoặc dữ liệu đã Format.']
    elif expected=='profile':lines+=['CHỈ KHÔI PHỤC INFO: thay thông tin máy bằng hồ sơ đã lưu. Không khôi phục dữ liệu app, tài khoản, ảnh hoặc dữ liệu đã Format.','Tool tạo snapshot an toàn trước khi thay hồ sơ.']
    elif expected=='apps':
        names=[m['package'] for m in record.get('apps',[])]
        if not names:raise ValueError('Backup không chứa dữ liệu ứng dụng')
        lines+=['THAY THẾ DỮ LIỆU ỨNG DỤNG: '+', '.join(names),'Dữ liệu app hiện tại sẽ bị thay bằng bản sao. Phiên bản/APK/split phải khớp; nếu chưa cài app, dùng Cài APK từ backup trước.','Khôi phục cả hồ sơ thông tin máy đi kèm app. Tạo safety backup trước khi thay dữ liệu. Ảnh/OBB và bộ nhớ chung không được phục hồi bởi thao tác này.']
        if action=='apps-rollback':lines+=['Hoàn tác về safety backup của lần restore trước, không phải khôi phục lại backup đang chọn.']
    else:
        names=record.get('partitions',{})
        if not names:raise ValueError('Backup không chứa phân vùng')
        lines+=['GHI ĐÈ PHÂN VÙNG: '+', '.join(names),'Dữ liệu hiện tại trong các phân vùng này sẽ bị thay thế. Data không phục hồi bộ nhớ chung /data/media. Không tự chạy lại Restore nếu bị mất kết nối.']
    imported=imported_scope_text(record)
    if imported:lines.append(imported)
    lines+=['Tool kiểm tra SHA-256 và nhận dạng vật lý trước khi ghi; không chỉ dựa vào tên model đã đổi.']
    return 'Xác nhận khôi phục','\n\n'.join(lines)
