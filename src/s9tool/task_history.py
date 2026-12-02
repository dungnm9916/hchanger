"""Read-only task summaries; never render saved payloads or replay jobs."""
import json
from pathlib import Path
from .presentation import task_completion_text,completion_warning_text,describe_error,normalize_warnings


def result_text(result,names):
    serial=str(result.get('serial','?'));action=str(result.get('action','?'))
    header=serial+' · '+names.get(action,action)
    log='\nNhật ký tác vụ: '+result['log'] if isinstance(result.get('log'),str) else ''
    if result.get('checkpoint_error'):
        log+='\nLưu checkpoint gặp lỗi; kết quả thực thi: '+('đã hoàn tất' if result.get('execution_status')=='complete' else 'chưa hoàn tất')+'. Kiểm tra journal/log; không tự chạy lại phần ghi.'
    if result.get('status')=='complete':
        warnings=normalize_warnings(result.get('warnings',[]))
        text=header+'\n'+task_completion_text(action,warnings,result.get('verification'))
        if warnings:text+='\n'+completion_warning_text(warnings)
        prop=result.get('property_verification')
        if isinstance(prop,dict) and isinstance(prop.get('report'),str):
            text+='\nBáo cáo đối chiếu property: '+prop['report']
        acceptance=result.get('acceptance')
        if isinstance(acceptance,dict) and isinstance(acceptance.get('report'),str):
            text+='\nBáo cáo nghiệm thu 10 tiêu chí: '+acceptance['report']
        return text+log
    problem=describe_error(result.get('error','Tác vụ chưa hoàn tất'))
    return header+'\n'+problem.title+'\n'+problem.body+'\n'+problem.next_step+log


def read_history(directory,names,*,exclude=None,limit=100):
    root=Path(directory);rows=[]
    if not root.exists():return rows
    paths=[];skipped=0
    for path in root.glob('*.json'):
        try:
            if path.is_symlink() or not path.is_file():continue
            if exclude is not None and path.resolve()==Path(exclude).resolve():continue
            paths.append((path.stat().st_mtime_ns,path))
        except OSError:skipped+=1
    paths.sort(key=lambda item:(item[0],item[1].name),reverse=True)
    for _,path in paths[:limit]:
        try:
            if path.stat().st_size>8*1024**2:raise ValueError('oversized')
            data=json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(data,dict) or data.get('schema')!=1:raise ValueError('schema')
            if data.get('moved_to'):continue  # Destination is read only if in the selected Queue root.
            results=data.get('results',[])
            if not isinstance(results,list):raise ValueError('results')
            text=['Phiên đã lưu · '+str(data.get('updated','Không có mốc thời gian')),'Bản ghi: '+str(path)]
            active=data.get('active');pending=data.get('pending',[])
            if active:
                text.append('Có tác vụ chưa xác nhận kết thúc; cần kiểm tra Log/journal. Không tự chạy lại.')
                if isinstance(active,dict):
                    from .task_log import log_path
                    try:
                        log=log_path(root.parent,active.get('serial'),active.get('id'))
                        if log.is_file() and not log.is_symlink():text.append('Nhật ký tác vụ gián đoạn: '+str(log))
                    except (OSError,ValueError,TypeError):pass
            if isinstance(pending,list) and pending:text.append(str(len(pending))+' tác vụ chưa chạy trong phiên này.')
            text.extend(result_text(r,names) for r in results[-200:] if isinstance(r,dict))
            if len(results)>200:text.append('Chỉ hiển thị 200 kết quả cuối của phiên.')
            rows.append('\n'.join(text))
        except (OSError,ValueError,TypeError,AttributeError):skipped+=1
    if len(paths)>limit:rows.append('Chỉ hiển thị '+str(limit)+' bản ghi gần nhất.')
    if skipped:rows.append('Có '+str(skipped)+' bản ghi không đọc được hoặc không hợp lệ; không tự sửa file.')
    return rows
