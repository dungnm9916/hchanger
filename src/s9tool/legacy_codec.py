"""Pinned compatibility codec using only the original data e/d and path APIs.

The original library is supplied locally, never downloaded. No entitlement,
activation or expiry operation is exposed. Identity uses the original p_r/g pair.
"""
from __future__ import annotations
import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from .storage import sha256

ASSETS={
    'Pchanger-4.4.jar':'44aaf6b3ec44b624482268ac3dca45437132d120c9b906dca5104aa76b2b769f',
    'data/lib/json-20230227.jar':'9ed26791dc2d8629fdf8a207f1aebadcb50d641be637664310ef51c0f73e269b',
    'data/lib/ddmlib-31.5.1.jar':'c571c0224fe3e7e6607196d95cc3142fdc19f013e8f1510f68c7b4a686c53809',
    'data/lib/javafx-base-11.0.2-win.jar':'612f5f2e4a683848654f39ab90664770a8d49b3d3ab9c231d47bbcab6a2cce63',
    'data/lib/javafx-base-11.0.2.jar':'1f2f88898f54f1a29e2b58caaeb0a11050598a07524f296cd9aef6c00bb93d0f',
    'data/lib/javafx-controls-11.0.2-win.jar':'2abbc62d9b2830d46997531ec404bb2fae1176604ff2b19eb716a3b33eadc527',
    'data/lib/javafx-controls-11.0.2.jar':'60106c2cf52a7f31eca1b8d08a952cf4b93b5b1d85492a755e97a0808a69ff9a',
    'data/lib/javafx-fxml-11.0.2-win.jar':'f46dffcf9ffc477a98cb64954fd906852df2faf3d3b428c06d1396d5c8949707',
    'data/lib/javafx-fxml-11.0.2.jar':'ca22d230125e44bbcf98c0c159bd2c6668b1ea4195f233f52621d30013eb2432',
    'data/lib/javafx-graphics-11.0.2-win.jar':'853109f747709bc31e9298baf531c84dbda1764fe24533390635aa4049cfb29b',
    'data/lib/javafx-graphics-11.0.2.jar':'dee900a186a70bae8266845c56b03ad9a24e697cb52ba3da421c6049089b3638',
    'data/natives/x64/cryptoutils64.dll':'1ba073999c3d9fe1baea838291951dd4306608dde3ec37d0d500fb1d567a9071',
    'data/natives/x64/libcrypto-3-x64.dll':'36a6a330e955a1cd54a6efc3a902ef381f58fd55c67c93ea8ce0c6ed705e34c2',
    'data/natives/x64/libwinpthread-1.dll':'6e2fe244110f8c3ba8cfe106c94ac888d09325f179d8527198a2da85497058be',
}
PATHS={'dk':'/system/etc/proc','k_v':'/system/etc/proc/version',
       'k_u':'/system/etc/proc/uptime','k_ur':'/system/etc/proc/uname_r','k_uv':'/system/etc/proc/uname_v'}
BRIDGE_SHA256='f3bc8826522dadaef425c7a0ba38015f8b6771325020b79b89670ad1f33a5e2d'
RANDOM_BRIDGE_SHA256='bedd417aa30dba2311ae05b1ffdb67dc12e2bf6e19baeaa424ff8ac1d0372100'
BUNDLED_MANIFEST_SHA256='abfbe4a334a9b162d0ef212e1001e023abed7b30dc8622e9a38ac523894ebdf4'
_BUNDLED_CACHE=None


def bridge_directory():
    root=Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
    return root/'data/nativebridge'


def bundled_config():
    folder=bridge_directory().parent/'compatibility'
    if not (folder/'manifest.json').is_file() or not (folder/'java/bin/java.exe').is_file():
        raise ValueError('Bản cài chưa có runtime dữ liệu đóng gói')
    return {'bundle':'@bundled','java':'@bundled'}


def verify_bundled(folder):
    global _BUNDLED_CACHE
    folder=Path(folder).resolve();manifest=folder/'manifest.json'
    if manifest.is_symlink() or sha256(manifest)!=BUNDLED_MANIFEST_SHA256:raise ValueError('Manifest runtime dữ liệu đã thay đổi')
    data=json.loads(manifest.read_text(encoding='utf-8'))
    files=data.get('files',{})
    if data.get('schema')!=1 or not isinstance(files,dict) or not files:raise ValueError('Manifest runtime dữ liệu không hợp lệ')
    signature=[]
    for name in files:
        path=folder/name
        if not path.resolve().is_relative_to(folder) or any(p.is_symlink() for p in (path,*path.parents) if p!=folder.parent):
            raise ValueError('Đường dẫn runtime dữ liệu không hợp lệ')
        stat=path.stat();signature.append((name,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns))
    signature=(str(folder),tuple(signature))
    if signature!=_BUNDLED_CACHE:
        for name,expected in files.items():
            if sha256(folder/name)!=expected:raise ValueError('Runtime dữ liệu bị thiếu/thay đổi: '+name)
        _BUNDLED_CACHE=signature


def java_path(path):
    """Use Windows' local short alias for native Java launchers when available."""
    text=str(path)
    if os.name=='nt' and not text.isascii():
        import ctypes
        buffer=ctypes.create_unicode_buffer(32768)
        function=ctypes.windll.kernel32.GetShortPathNameW
        function.argtypes=[ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint32];function.restype=ctypes.c_uint32
        length=function(text,buffer,len(buffer))
        if length and length<len(buffer) and buffer.value.isascii():return buffer.value
    return text


class LegacyCodec:
    def __init__(self,bundle,java):
        self.bundled=bundle=='@bundled' or java=='@bundled'
        if '@bundled' in (bundle,java):
            if bundle!='@bundled' or java!='@bundled':raise ValueError('Runtime đóng gói cần cả bundle và java là @bundled')
            bundled_config()
            folder=bridge_directory().parent/'compatibility'
            bundle=folder;java=folder/'java/bin/java.exe'
        self.bundle=Path(bundle).resolve();self.java=Path(java).resolve()
    def preflight(self):
        if self.bundled:verify_bundled(self.bundle)
        if self.bundled and any(not java_path(p).isascii() for p in (self.java,self.bundle,bridge_directory())):
            raise ValueError('Windows không có đường dẫn ngắn cho thư mục có dấu. Hãy giải nén HChanger vào thư mục không dấu, ví dụ C:\\HChanger. Chưa chạy Random hoặc ghi lên điện thoại.')
        if not self.java.is_file() or self.java.name.lower()!='java.exe':raise ValueError('Chọn Java 64-bit java.exe cục bộ')
        for name,expected in ASSETS.items():
            path=self.bundle/name
            if not path.is_file() or sha256(path)!=expected:raise ValueError('Codec Pchanger không đúng bản đã kiểm: '+name)
        if sha256(bridge_directory()/'LegacyCodecBridge.class')!=BRIDGE_SHA256:raise ValueError('Native bridge đã thay đổi')
    def request(self,operations):
        self.preflight();requests=[];expected=[]
        if len(operations)>256:raise ValueError('Quá nhiều yêu cầu codec')
        for op,name,value in operations:
            if op not in ('E','D','P','I') or not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',name):raise ValueError('Codec operation không hợp lệ')
            if op=='P' and name not in PATHS:raise ValueError('Không gọi native ngoài các đường dữ liệu')
            if op=='I' and (name!='identity' or not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{6,128}',value)):
                raise ValueError('Serial identity không hợp lệ')
            if not isinstance(value,str) or len(value)>16384:raise ValueError('Codec payload không hợp lệ')
            expected.append((op,name));requests.append(op+'\t'+name+'\t'+base64.b64encode(value.encode('utf-8')).decode('ascii'))
        if len(set(expected))!=len(expected):raise ValueError('Codec request trùng')
        env=os.environ.copy()
        for key in ('JAVA_TOOL_OPTIONS','_JAVA_OPTIONS','JDK_JAVA_OPTIONS','CLASSPATH'):env.pop(key,None)
        env['FXP_NATIVE_DIR']=java_path(self.bundle/'data/natives/x64')
        classpath=os.pathsep.join((java_path(bridge_directory()),java_path(self.bundle/'Pchanger-4.4.jar')))
        result=subprocess.run([java_path(self.java),'-Djava.home='+java_path(self.java.parent.parent),'-Dfile.encoding=UTF-8','-cp',classpath,'LegacyCodecBridge'],
            input=('\n'.join(requests)+'\n').encode('utf-8'),capture_output=True,env=env,
            cwd=java_path(self.bundle),timeout=45,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:raise RuntimeError('Native data codec thất bại; chưa ghi thiết bị (exit '+str(result.returncode)+')')
        values={}
        for line in result.stdout.decode('utf-8','strict').splitlines():
            if not line.startswith('HC1\t'):continue
            parts=line.split('\t')
            if len(parts)!=4:raise ValueError('Codec response sai định dạng')
            key=(parts[1],parts[2])
            if key not in expected or key in values:raise ValueError('Codec response không khớp yêu cầu')
            values[key]=base64.b64decode(parts[3],validate=True).decode('utf-8')
        if set(values)!=set(expected):raise ValueError('Codec thiếu kết quả; chưa ghi thiết bị')
        for (op,name),value in values.items():
            if op=='P' and value!=PATHS[name]:raise ValueError('Native trả đường dẫn khác contract; dừng')
        return values

    def identity(self,serial):
        fields=self.request([('I','identity',serial)])[('I','identity')].splitlines()
        if len(fields)!=2 or fields[0]!='ro.pchanger.android' or not re.fullmatch(r'[0-9a-f]{15}',fields[1]):
            raise ValueError('Pchanger không trả đúng property/key nhận dạng')
        if fields[1] in ('4144b12e835613f','fde73860568c49f'):
            raise ValueError('Pchanger báo lỗi nhận dạng ROM hoặc trùng serial')
        return {'property':fields[0],'serial':serial,'key':fields[1]}
    def encode(self,values):
        response=self.request([('E',key,value) for key,value in values.items()]+[('P',key,'') for key in PATHS])
        return {key:response[('E',key)] for key in values}

    def generate(self,fields):
        self.preflight()
        if sha256(bridge_directory()/'LegacyRandomBridge.class')!=RANDOM_BRIDGE_SHA256:raise ValueError('Random bridge đã đổi')
        if len(fields)!=19 or any(not isinstance(value,str) or len(value)>4096 or '\0' in value for value in fields):
            raise ValueError('Random gốc cần đúng 19 trường dữ liệu model/carrier/country')
        env=os.environ.copy()
        for key in ('JAVA_TOOL_OPTIONS','_JAVA_OPTIONS','JDK_JAVA_OPTIONS','CLASSPATH'):env.pop(key,None)
        env['FXP_NATIVE_DIR']=java_path(self.bundle/'data/natives/x64')
        classpath=os.pathsep.join((java_path(bridge_directory()),java_path(self.bundle/'Pchanger-4.4.jar')))
        data='\t'.join(base64.b64encode(value.encode('utf-8')).decode('ascii') for value in fields)+'\n'
        result=subprocess.run([java_path(self.java),'-Djava.home='+java_path(self.java.parent.parent),'-Dfile.encoding=UTF-8','-cp',classpath,'LegacyRandomBridge'],input=data.encode('ascii'),
            capture_output=True,env=env,cwd=java_path(self.bundle),timeout=45,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:raise RuntimeError('Bộ sinh dữ liệu j gốc thất bại; chưa ghi thiết bị')
        values={}
        for line in result.stdout.decode('utf-8').splitlines():
            if not line.startswith('HR1\t'):continue
            parts=line.split('\t')
            if len(parts)!=3 or not re.fullmatch('[A-Za-z][A-Za-z0-9_]*',parts[1]) or parts[1] in values:raise ValueError('Random response không hợp lệ')
            values[parts[1]]=base64.b64decode(parts[2],validate=True).decode('utf-8')
        if len(values)<40:raise ValueError('Random gốc thiếu trường')
        return values


LEGACY_NAMES=('SerialNo','GLVendor','GLRender','GLVersion','lat','lon','realtime','model',
    'wifiName','BSSID','wifiMac','salt','IMEI','Meid','SimOperator','CountryCode',
    'SimSerial','SubscriberId','IccSerialNumber','PhoneNumber','PhoneNumberMsisdn','SimOperatorName')
KERNEL_FILES={'version':'etc/proc/version','uptime':'etc/proc/uptime',
              'uname_r':'etc/proc/uname_r','uname_v':'etc/proc/uname_v'}
NATIVE_VALUE_MAX_BYTES=512


def _native_value_bytes(value):
    # CryptoUtils.e uses JNI GetStringUTFChars. The paired ARM64 reader caps
    # the transformed result at 512 bytes, after decoding and whitespace trim.
    # JNI modified UTF-8 uses six bytes for a supplementary Unicode character.
    size=0
    for char in value:
        code=ord(char)
        if 0xD800<=code<=0xDFFF:
            raise ValueError('Identity legacy chứa surrogate không hợp lệ')
        size+=2 if code==0 else 1 if code<=0x7F else 2 if code<=0x7FF else 3 if code<=0xFFFF else 6
    return size


def validate_legacy(config):
    if not isinstance(config,dict) or set(config)-{'codec','values','kernel','reset_utils','generator','region','location_mode'}:raise ValueError('Legacy config không hợp lệ')
    if config.get('location_mode','profile') not in ('profile','country'):raise ValueError('location_mode phải là profile hoặc country')
    if config.get('location_mode')=='country' and ('region' not in config or 'generator' not in config):raise ValueError('Random tọa độ country cần region/generator')
    if not config:return config
    codec=config.get('codec',{})
    if not isinstance(codec,dict) or set(codec)!={'bundle','java'} or any(not isinstance(v,str) or not v for v in codec.values()):
        raise ValueError('Legacy codec cần bundle và java cục bộ')
    for group,allowed in (('values',LEGACY_NAMES),('kernel',KERNEL_FILES)):
        values=config.get(group,{})
        if not isinstance(values,dict) or set(values)-set(allowed):raise ValueError('Trường legacy chưa hỗ trợ: '+group)
        for key,value in values.items():
            if not isinstance(value,str) or not value or len(value)>4096 or '\0' in value:
                raise ValueError('Giá trị legacy không hợp lệ: '+key)
            if group=='values' and any(c in value for c in '\r\n'):raise ValueError('Identity legacy phải một dòng')
            if group=='values' and _native_value_bytes(value)>NATIVE_VALUE_MAX_BYTES:
                raise ValueError('Identity legacy vượt giới hạn đọc native 512 byte: '+key)
    if 'reset_utils' in config and type(config['reset_utils']) is not bool:raise ValueError('reset_utils phải boolean')
    if config.get('reset_utils',False):
        # Meid is CDMA-only; absent on Exynos S9 family (G960F/G965F/N960F).
        required=set(LEGACY_NAMES)-{'lat','lon','realtime','Meid'}
        if required-set(config.get('values',{})):raise ValueError('Reset Utils cần đủ các giá trị định danh bắt buộc')
    serial=config.get('values',{}).get('SerialNo')
    if serial is not None and not re.fullmatch('[0-9a-f]{14}',serial):raise ValueError('SerialNo legacy phải là 14 ký tự hex thường')
    if 'generator' in config:
        gen=config['generator']
        if not isinstance(gen,dict) or set(gen)!={'tac','board','country','model'}:raise ValueError('Native generator cần TAC/board/country/model có nguồn')
        if not isinstance(gen['tac'],str) or not (gen['tac']=='original' or re.fullmatch('[0-9]{8}',gen['tac'])):
            raise ValueError('TAC phải là original hoặc đúng 8 chữ số tham chiếu')
        if not all(isinstance(gen[key],str) and gen[key] and len(gen[key])<128 for key in ('board','model')):raise ValueError('Native generator thiếu model/board')
        if not isinstance(gen['country'],str) or not re.fullmatch('[A-Z]{2}',gen['country']):raise ValueError('Country code phải là hai chữ in hoa')
    if 'region' in config:
        from .regions import validate_region
        region=validate_region(config['region'])
        if config.get('generator',{}).get('country')!=region['code']:raise ValueError('Country generator khác region reference')
    return config


def prepare_legacy(config):
    validate_legacy(config)
    if not config:return {}
    codec=LegacyCodec(**config['codec'])
    values=codec.encode(config.get('values',{}))
    result={'Utils/'+key:(value+'\n').encode('utf-8') for key,value in values.items()}
    result.update({KERNEL_FILES[key]:(value+'\n').encode('utf-8') for key,value in config.get('kernel',{}).items()})
    return result


def verify_legacy_payloads(config,payloads):
    """Read backed-up values with the pinned bundled codec, never a historical executable path."""
    validate_legacy(config)
    operations=[]
    for key in config.get('values',{}):
        raw=payloads.get('Utils/'+key)
        if not isinstance(raw,bytes) or not 1<len(raw)<=16384 or not raw.endswith(b'\n'):return False
        encoded=raw[:-1].decode('utf-8','strict')
        if not encoded or any(char in encoded for char in '\r\n\0'):return False
        operations.append(('D',key,encoded))
    for key,value in config.get('kernel',{}).items():
        if payloads.get(KERNEL_FILES[key])!=(value+'\n').encode('utf-8'):return False
    if not operations:return True
    # Encryption is randomized; freshly encoding the same value cannot verify saved ciphertext.
    codec=LegacyCodec(**bundled_config())
    decoded=codec.request(operations)
    return all(decoded.get(('D',key))==value for key,value in config.get('values',{}).items())
