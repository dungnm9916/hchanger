from pathlib import Path
import zipfile
from .adb import DeviceError

def install_apk(adb, serial, path):
    path=Path(path).resolve()
    if path.suffix.lower()!='.apk' or not path.is_file():raise ValueError('Chọn file APK hợp lệ')
    with zipfile.ZipFile(path) as archive:
        if 'AndroidManifest.xml' not in archive.namelist(): raise ValueError('APK thiếu AndroidManifest.xml')
    info=adb.inspect(serial)
    if info['twrp'] or info['api']!='32':raise DeviceError('Cài APK cần Android API 32')
    adb.log('Cài APK: '+path.name)
    result=adb.run(['install','--no-incremental','-r',str(path)],serial,timeout=300)
    if 'Success' not in result:raise DeviceError('Cài APK thất bại: '+result)
    return {'apk':str(path),'status':'installed'}
