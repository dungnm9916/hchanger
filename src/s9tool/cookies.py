"""Local-only cookie export from the user's cold Android app databases.

Known paths and names come from Pchanger 4.4's da helper. Cookie values are
never logged or sent to a server; encrypted blobs stay explicitly encrypted.
"""
from __future__ import annotations
import base64
import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from .adb import DeviceError, quote
from .storage import sha256, write_json

SOURCES = {
    'shopee': {'path':'/data/data/com.shopee.vn/app_webview_com.shopee.vn/Default/Cookies',
               'names':('SPC_F','SPC_ST','username'),'domains':('%.shopee.vn',)},
    'tiktok': {'path':'/data/data/com.ss.android.ugc.trill/app_webview/Default/Cookies',
              'names':('sid_tt',),'domains':('%.tiktok.com','%.tiktokv.com','%.byteoversea.com')},
}


def validate_cookie_apps(apps):
    if not isinstance(apps,list) or any(not isinstance(app,str) or app not in SOURCES for app in apps) or len(apps)!=len(set(apps)):
        raise ValueError('cookies phải là danh sách duy nhất gồm shopee/tiktok')
    return apps


def read_selected(path,app):
    source=SOURCES[app];result={}
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as connection:
        connection.execute('PRAGMA query_only=ON')
        for name in source['names']:
            found=None
            for domain in source['domains']:
                row=connection.execute('SELECT name,value,encrypted_value FROM cookies WHERE host_key LIKE ? '
                    'AND LOWER(name)=LOWER(?) ORDER BY last_access_utc DESC LIMIT 1',(domain,name)).fetchone()
                if row is None:continue
                if row[1]:found={'status':'plaintext','value':str(row[1])};break
                if row[2]:found={'status':'encrypted','encrypted_base64':base64.b64encode(bytes(row[2])).decode('ascii')};break
            result[name]=found or {'status':'missing'}
    return result


def pchanger_records(report,name_file,updated_at=None):
    """Pchanger da/ba schema: TXT files actually contain UTF-8 JSON arrays."""
    if not isinstance(name_file,str) or len(name_file)>512 or any(c in name_file for c in '\0\r\n'):
        raise ValueError('Tên bản xuất cookie không hợp lệ')
    updated_at=updated_at or datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
    result={}
    for app,item in report['apps'].items():
        records=[];cookies=item.get('cookies',{})
        def value(name):
            cookie=cookies.get(name,{})
            if cookie.get('status')=='plaintext':return cookie['value']
            if cookie.get('status')=='encrypted':return 'ENC['+cookie['encrypted_base64']+']'
            return None
        if item.get('status')=='exported':
            row={'name_file':name_file,'updated_at':updated_at}
            if app=='shopee':
                for source,target in (('username','username'),('SPC_ST','spc_st'),('SPC_F','spc_f')):
                    text=value(source)
                    if text is not None:row[target]=text
                records.append(row)
            elif value('sid_tt'):
                row['sid_tt']=value('sid_tt');records.append(row)
        result['cookies.txt' if app=='shopee' else 'cookiesTik.txt']=records
    return result


def export_cookies(adb,serial,apps,folder,name_file=None):
    validate_cookie_apps(apps)
    if not adb.inspect(serial).get('twrp'):raise DeviceError('Cookie export cần TWRP để đọc DB khi app đã dừng')
    adb.require_data(serial)
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=False)
    report={'schema':1,'serial':serial,'format':'hchanger-selected-cookies-v1','status':'incomplete',
            'network_used':False,'apps':{}}
    write_json(folder/'export.json',report)
    try:
        with tempfile.TemporaryDirectory(prefix='cold-db-',dir=folder) as td:
            for app in apps:
                remote=SOURCES[app]['path']
                item={'status':'missing','source':remote};report['apps'][app]=item
                exists=adb.shell(serial,'if test -f '+quote(remote)+'; then echo yes; fi')=='yes'
                if not exists:continue
                local=Path(td)/app/'Cookies';local.parent.mkdir()
                inventory=[]
                for suffix in ('','-wal','-shm'):
                    source=remote+suffix
                    if suffix and adb.shell(serial,'if test -f '+quote(source)+'; then echo yes; fi')!='yes':continue
                    expected=adb.shell(serial,'sha256sum '+quote(source)).split()[0]
                    dest=local.with_name(local.name+suffix);adb.pull(serial,source,dest)
                    if sha256(dest)!=expected:raise DeviceError('Cookie DB readback không khớp: '+app)
                    inventory.append({'file':'Cookies'+suffix,'sha256':expected,'bytes':dest.stat().st_size})
                item.update(status='exported',source_files=inventory,cookies=read_selected(local,app))
        compatible=pchanger_records(report,serial if name_file is None else name_file)
        for filename,records in compatible.items():write_json(folder/filename,records)
        report.update(status='complete',pchanger_files=list(compatible))
        write_json(folder/'export.json',report)
        write_json(folder/'SHA256SUMS.json',{'files':[{'path':name,'sha256':sha256(folder/name)}
            for name in ('export.json',*compatible)]})
    except Exception as exc:
        report.update(status='failed',error=type(exc).__name__)
        # Preserve a failure record without exposing tokens in the log/error.
        write_json(folder/'export.json',report)
        raise DeviceError('Cookie export lỗi; dừng trước cleanup. Xem bản xuất cục bộ: '+str(folder)) from exc
    return folder
