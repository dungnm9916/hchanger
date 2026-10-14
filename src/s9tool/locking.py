from __future__ import annotations
import os
import tempfile
import hashlib
from pathlib import Path


class DeviceLease:
    """OS-held lock also prevents two GUI/CLI processes writing one device."""
    def __init__(self, path):
        self.path = Path(path)
        self.stream = None

    @classmethod
    def for_serial(cls, serial):
        # Shared by portable releases and backup roots for this Windows user.
        key = hashlib.sha256(serial.encode('utf-8')).hexdigest()
        return cls(Path(tempfile.gettempdir())/'HChanger'/'device-locks'/(key+'.lock'))

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open('a+b')
        self.stream.seek(0)
        if self.path.stat().st_size == 0:
            self.stream.write(b'0'); self.stream.flush(); self.stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close(); self.stream = None
            raise RuntimeError('Thiết bị đang được tiến trình khác sử dụng')

    def release(self):
        if self.stream:
            self.stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_UN)
            self.stream.close(); self.stream = None
