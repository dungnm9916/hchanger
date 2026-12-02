"""Classify the current TWRP invocation; never trust an old success marker."""
import re
from .adb import DeviceError

PRELOAD=re.compile(r"^(?:E:[ \t]*)?Failed to mount '/preload' \(Invalid argument\)$",re.I)
EXTERNAL_STORAGE=re.compile(r"^(?:E:[ \t]*)?Unable to mount '(/external_sd|/usb-otg)'$",re.I)
EXTERNAL_STORAGE_WARNINGS={
    '/external_sd':'external-sd-mount-unavailable',
    '/usb-otg':'usb-otg-mount-unavailable',
}
ERROR=re.compile(r'^(?:E:|(?:Backup|Restore)[ \t]+(?:failed|failure)\b|(?:Error|Failed|Failure|Unable|Cannot)\b)',re.I)


def _pattern(operation):
    operation=operation.upper()
    if operation not in ('BACKUP','RESTORE'):raise ValueError('TWRP operation không hợp lệ')
    return re.compile(r'(?im)^[ \t]*(?:I:[ \t]*)?(?:'+operation+
        r' Complete[.!]?|\['+operation+r' COMPLETED IN [0-9]+(?:\.[0-9]+)? SECONDS?\])[ \t]*$')


def current_log(before,after):
    # Without a readable nonempty baseline, a whole recovery log may include
    # historical successes. A replacement/rotated log is not append evidence.
    if before and after.startswith(before):
        return after[len(before):]
    return ''


def completed(before,after,result,operation):
    pattern=_pattern(operation)
    return bool(pattern.search(result.replace('\r','')) or
                pattern.search(current_log(before,after).replace('\r','')))


def verify_result(before,after,result,operation,*,data_backup=False):
    operation=operation.upper();pattern=_pattern(operation)
    delta=current_log(before,after)
    output=result.replace('\r','');fresh=delta.replace('\r','')
    if not completed(before,after,result,operation):
        raise DeviceError('TWRP '+operation.lower()+' chưa có marker thành công mới; không tự chạy lại phần ghi')
    ignored=[]
    for raw in (output+'\n'+fresh).splitlines():
        line=raw.strip()
        if line.startswith('I:'):line=line[2:].lstrip()
        if PRELOAD.fullmatch(line) and operation=='BACKUP' and data_backup:
            ignored.append('preload-mount-invalid-argument')
            continue
        external_mount=EXTERNAL_STORAGE.fullmatch(line)
        if external_mount and operation=='BACKUP' and data_backup:
            ignored.append(EXTERNAL_STORAGE_WARNINGS[external_mount[1].lower()])
            continue
        if ERROR.match(line):
            raise DeviceError('TWRP '+operation.lower()+' báo lỗi trong phiên hiện tại: '+line[:500])
    return {'operation':operation,'completion_source':'command-output' if pattern.search(output) else 'recovery-log-append',
            'ignored_warnings':sorted(set(ignored)),'archive_validation':'pending'}
