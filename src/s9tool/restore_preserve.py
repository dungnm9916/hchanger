"""Preserve target telephony databases during session Restore, like T/y.

Temporary content stays in recovery /tmp. Journals contain only path/hash/status,
never database content. Never reuse a fixed archive from a previous operation.
"""
import re,uuid
from .adb import DeviceError,quote

ROOT='data/user_de/0/com.android.providers.telephony/databases'
PREFIX='/tmp/hchanger-telephony-'


def capture(adb,serial):
    status=adb.shell(serial,'if test -L /'+ROOT+'; then echo HCHANGER_PRESERVE_LINK; '
        'elif test -d /'+ROOT+'; then echo HCHANGER_PRESERVE_PRESENT; else echo HCHANGER_PRESERVE_ABSENT; fi')
    if status=='HCHANGER_PRESERVE_ABSENT':return {'status':'absent'}
    if status!='HCHANGER_PRESERVE_PRESENT':raise DeviceError('Chưa xác minh được dữ liệu telephony cần giữ trước Restore; chưa thay dữ liệu')
    remote=PREFIX+uuid.uuid4().hex+'.tar'
    adb.shell(serial,'tar -cpf '+quote(remote)+' -C / '+quote(ROOT),timeout=120)
    digest=adb.shell(serial,'sha256sum '+quote(remote)).split()
    if not digest or not re.fullmatch('[0-9a-f]{64}',digest[0]):raise DeviceError('Chưa xác minh bản giữ telephony; chưa thay dữ liệu')
    return {'status':'saved','path':remote,'sha256':digest[0]}


def restore(adb,serial,record):
    if not record or record.get('status') in ('absent','restored'):return
    remote=record.get('path','');digest=record.get('sha256','')
    if record.get('status')!='saved' or not re.fullmatch(re.escape(PREFIX)+'[0-9a-f]{32}\\.tar',remote) or not re.fullmatch('[0-9a-f]{64}',digest):
        raise DeviceError('Journal giữ telephony không hợp lệ; không giải nén')
    # Require the exact archive created in this recovery session, not an old file.
    actual=adb.shell(serial,'test ! -L '+quote(remote)+' && sha256sum '+quote(remote)).split()
    if not actual or actual[0]!=digest:raise DeviceError('Bản giữ telephony đã mất hoặc sai hash. Dừng trước boot; không chạy lại Format/Clear/Restore.')
    adb.shell(serial,'tar -xpf '+quote(remote)+' -C / '+quote(ROOT)+'; rc=$?; sync; exit $rc',timeout=120)


def discard(adb,serial,record):
    remote=(record or {}).get('path','')
    if re.fullmatch(re.escape(PREFIX)+'[0-9a-f]{32}\\.tar',remote):
        adb.shell(serial,'rm -f -- '+quote(remote),check=False)
