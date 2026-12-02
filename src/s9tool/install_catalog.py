"""Pin the shared APK/XAPK folder used by Pchanger's Wa restore branch."""
from pathlib import Path
from .workflow import pin_apks


def folder_plan(folder):
    if not folder:return []
    root=Path(folder)
    if not root.is_absolute() or not root.is_dir():raise ValueError('Thư mục APK / XAPK không tồn tại')
    files=sorted((p for p in root.iterdir() if p.is_file() and p.suffix.lower() in ('.apk','.xapk')),
                 key=lambda p:(p.suffix.lower()!='.apk',p.name.casefold(),p.name))
    if len(files)>100:raise ValueError('Thư mục tự cài tối đa 100 APK / XAPK')
    if any(p.is_symlink() or p.resolve().parent!=root.resolve() for p in files):
        raise ValueError('Không tự cài qua liên kết ra ngoài thư mục ứng dụng')
    return pin_apks(files)
