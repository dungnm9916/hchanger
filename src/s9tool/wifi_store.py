"""Portable AES-GCM Wi-Fi storage; DPAPI is read only for legacy migration.

The envelope follows Extended WifiProfileStore: PCHWIFI2 + 12-byte nonce +
ciphertext + 16-byte tag, with the header as AAD and a local 32-byte key.
The JSON payload remains HChanger's own schema, not a Pchanger import format.
"""
import ctypes,hashlib,json,os,tempfile,threading
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .device_wifi import validate
from .app_preferences import preferences_path

MAGIC=b'PCHWIFI2'
_LOCK=threading.RLock()


def _read(path,limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>limit:
        raise ValueError('Cấu hình Wi-Fi không hợp lệ')
    return path.read_bytes()


def _atomic(path,data):
    if path.is_symlink():raise ValueError('Không lưu Wi-Fi qua liên kết file')
    descriptor,temporary=tempfile.mkstemp(prefix='wifi-',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(descriptor,'wb') as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())
        Path(temporary).replace(path)
    finally:Path(temporary).unlink(missing_ok=True)


def protect(raw,*,decrypt=False):
    if os.name!='nt':raise ValueError('Lưu Wi-Fi yêu cầu Windows DPAPI')
    from ctypes import wintypes
    class Blob(ctypes.Structure):_fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
    buffer=ctypes.create_string_buffer(raw);source=Blob(len(raw),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)));target=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    fn=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)];fn.restype=wintypes.BOOL
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    if not fn(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target)):raise ValueError('Không mở/lưu được cấu hình Wi-Fi của tài khoản Windows này')
    try:return ctypes.string_at(target.data,target.size)
    finally:kernel.LocalFree(target.data)


class WifiStore:
    def __init__(self,app_root,codec=protect):self.root=preferences_path(app_root).parent/'Wifi';self.codec=codec
    def _folder(self):
        if self.root.is_symlink() or (self.root.exists() and self.root.resolve()!=self.root.absolute()):
            raise ValueError('Không lưu Wi-Fi qua liên kết thư mục')
        self.root.mkdir(parents=True,exist_ok=True)
    def _key(self,create=False):
        path=self.root/'portable.key'
        if not path.exists() and not path.is_symlink():
            if not create:raise ValueError('Thiếu portable.key. Hãy chép cả thư mục HChanger-Data/Wifi từ máy gốc.')
            if any(_read(p,65536).startswith(MAGIC) for p in self.root.glob('*.dpapi')):
                raise ValueError('Thiếu portable.key của Wi-Fi đã lưu; không tự tạo khóa thay thế.')
            # Exclusive creation prevents two app instances from replacing a key.
            try:
                with path.open('xb') as stream:
                    stream.write(os.urandom(32));stream.flush();os.fsync(stream.fileno())
            except FileExistsError:pass
        key=_read(path,32)
        if len(key)!=32:raise ValueError('portable.key không hợp lệ; hãy chép lại từ máy gốc.')
        return key
    def path(self,key):
        if key is None:return self.root/'default.dpapi'
        from .adb import identifier
        identifier(key)
        return self.root/(hashlib.sha256(key.encode()).hexdigest()+'.dpapi')
    def has_override(self,key):
        return key is not None and (self.path(key).exists() or self.path(key).is_symlink())
    def use_default(self,key):
        if key is None:raise ValueError('Chọn máy để bỏ Wi-Fi riêng')
        with _LOCK:
            self._folder();path=self.path(key)
            if path.is_symlink():raise ValueError('Không xóa cấu hình qua liên kết file')
            path.unlink(missing_ok=True)
    def save(self,key,profile):
        payload=json.dumps(validate(profile),ensure_ascii=False).encode('utf-8')
        with _LOCK:
            self._folder();secret=self._key(create=True);nonce=os.urandom(12)
            encoded=MAGIC+nonce+AESGCM(secret).encrypt(nonce,payload,MAGIC)
            _atomic(self.path(key),encoded)
    def load(self,key):
        with _LOCK:
            path=self.path(key)
            if not path.exists() and not path.is_symlink() and key is not None:path=self.path(None)
            if not path.exists() and not path.is_symlink():return None
            self._folder()
            return self._decode(path)
    def _decode(self,path):
        encoded=_read(path,65536);portable=encoded.startswith(MAGIC)
        if portable:
            secret=self._key()
            try:
                if len(encoded)<len(MAGIC)+12+16:raise ValueError()
                offset=len(MAGIC);nonce=encoded[offset:offset+12]
                plain=AESGCM(secret).decrypt(nonce,encoded[offset+12:],MAGIC)
                return validate(json.loads(plain.decode('utf-8')))
            except Exception:
                raise ValueError('Wi-Fi đã lưu bị hỏng hoặc portable.key không khớp. Chép lại cả thư mục Wifi từ máy gốc.') from None
        try:profile=validate(json.loads(self.codec(encoded,decrypt=True).decode('utf-8')))
        except Exception:
            raise ValueError('Wi-Fi DPAPI cũ cần chuyển đổi trên tài khoản Windows đã lưu; hoặc nhập và lưu lại Wi-Fi trên máy này.') from None
        # Only replace the original after successful DPAPI decode and validation.
        secret=self._key(create=True);nonce=os.urandom(12)
        _atomic(path,MAGIC+nonce+AESGCM(secret).encrypt(nonce,json.dumps(profile,ensure_ascii=False).encode('utf-8'),MAGIC))
        return profile
    def migrate_legacy(self):
        """Migrate all readable old profiles; failures never discard old bytes."""
        with _LOCK:
            if not self.root.exists():return {'converted':0,'pending':0}
            self._folder();converted=pending=0
            paths=list(self.root.glob('*.dpapi'))
            if len(paths)>10000:raise ValueError('Kho Wi-Fi vượt giới hạn số cấu hình')
            for path in paths:
                try:
                    if _read(path,65536).startswith(MAGIC):continue
                    self._decode(path);converted+=1
                except (ValueError,OSError):pending+=1
            return {'converted':converted,'pending':pending}
