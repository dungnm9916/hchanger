"""Present immutable backup readiness separately from the last Restore journal."""
import json
from pathlib import Path
from .presentation import completion_warning_text


def restore_status(folder):
    folder=Path(folder).resolve();path=folder.with_name(folder.name+'.session-restore.json')
    if not path.exists() and not path.is_symlink():return '', ''
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size>8*1024**2:raise ValueError('journal')
        data=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data,dict) or Path(data.get('source','')).resolve()!=folder:raise ValueError('source')
        stage=data.get('stage')
        if stage=='complete':
            warnings=data.get('warnings',[])
            if not isinstance(warnings,list) or any(not isinstance(w,dict) for w in warnings):raise ValueError('warnings')
            if data.get('history_error') and not data.get('history_recorded'):
                warnings=warnings+[{'action':'backup-history','error':''}]
            if warnings:return 'Restore có cảnh báo',completion_warning_text(warnings)+'\nJournal: '+str(path)
            return 'Restore đã hoàn tất','Kết quả của lần Restore đã lưu; không phải trạng thái điện thoại hiện tại.\nJournal: '+str(path)
        if stage=='rolled-back':return 'Đã khôi phục bản an toàn','Lần Restore lỗi đã được hoàn tác bằng bản an toàn.\nJournal: '+str(path)
        if stage=='preflight-failed' and data.get('mutation_started') is False:
            return 'Restore dừng trước khi ghi','Lần Restore dừng ở bước chuẩn bị, chưa bắt đầu ghi/xóa trong phiên đó.\nJournal: '+str(path)
        return 'Restore chưa xác nhận hoàn tất','Cần kiểm tra Log/journal trước khi tiếp tục. Không tự chạy lại Format/Clear/Restore.\nJournal: '+str(path)
    except (OSError,ValueError,TypeError,AttributeError):
        return 'Chưa đọc được lịch sử Restore','Journal thiếu, hỏng hoặc không thuộc bản sao này. Kiểm tra Log; không suy rằng dữ liệu điện thoại chưa đổi.\nJournal: '+str(path)
