from __future__ import annotations
import hashlib
import json
import os
import tarfile
import uuid
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from .adb import identifier


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path, data):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".new")
    with temporary.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(8):
        try:temporary.replace(path);break
        except PermissionError as exc:
            if os.name!='nt' or getattr(exc,'winerror',None) not in (5,32) or attempt==7:raise
            time.sleep(0.05*(attempt+1))


def safe_path(root, value):
    p = PurePosixPath(value.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or ":" in value or not p.parts:
        raise ValueError("Đường dẫn manifest không an toàn")
    target = (Path(root) / Path(*p.parts)).resolve()
    if not target.is_relative_to(Path(root).resolve()):
        raise ValueError("Đường dẫn thoát thư mục backup")
    return target


def validate_tar(path, allowed_prefixes=(), managed_links=False):
    if str(path).endswith('.tar') and Path(path).stat().st_size % 512:
        raise ValueError('Archive tar sai kích thước block (có thể lỗi CR/LF qua ADB)')
    with tarfile.open(path, "r:*") as archive:
        count = 0
        names, links, hardlinks = set(), [], []
        for m in archive:
            name = m.name.removeprefix("./").rstrip("/")
            p = PurePosixPath(name)
            if p.is_absolute() or ".." in p.parts or re_drive(name):
                raise ValueError("Archive traversal: " + name)
            if allowed_prefixes and not any(name == a or name.startswith(a + "/") for a in allowed_prefixes):
                raise ValueError("Archive chứa đường dẫn ngoài app: " + name)
            if m.isdev() or m.isfifo():
                raise ValueError("Archive có special file")
            if m.issym() or m.islnk():
                link = PurePosixPath(m.linkname)
                allowed = managed_links and m.issym() and m.linkname.startswith(('/data/app/', '/system/'))
                if (link.is_absolute() and not allowed) or ".." in link.parts:
                    raise ValueError("Archive có symlink/hardlink không an toàn")
                if m.issym(): links.append(name)
                else: hardlinks.append(m.linkname.removeprefix('./'))
            names.add(name)
            count += 1
        if not count:
            raise ValueError("Archive trống")
        if any(n.startswith(link+'/') for n in names for link in links):
            raise ValueError('Archive ghi xuống dưới symlink')
        if any(link not in names for link in hardlinks):
            raise ValueError('Hardlink trỏ ngoài archive')
    return count


def validate_app_tar(path, roots, hashes):
    validate_tar(path, tuple(roots), managed_links=True)
    names = set()
    observed = {}
    with tarfile.open(path) as archive:
        for item in archive:
            name = item.name.removeprefix('./').rstrip('/')
            names.add(name)
            if item.isfile() or item.islnk():
                h = hashlib.sha256()
                stream = archive.extractfile(item)
                for data in iter(lambda: stream.read(1048576), b''): h.update(data)
                observed['/'+name] = h.hexdigest()
    if any(root not in names for root in roots):
        raise ValueError('Archive thiếu CE/DE root đã khai báo')
    expected = {}
    for line in hashes.splitlines():
        if not line.strip(): continue  # CRLF from older Windows inventory files.
        if len(line) < 67 or line[64:66] not in ('  ', ' *'):
            raise ValueError('Inventory hash không hợp lệ')
        if any(c not in '0123456789abcdefABCDEF' for c in line[:64]) or line[66:] in expected:
            raise ValueError('Inventory hash không hợp lệ / trùng đường dẫn')
        expected[line[66:]] = line[:64].lower()
    if observed != expected:
        raise ValueError('Nội dung tar không khớp inventory SHA-256 trên máy')


def validate_twrp_tar(path, partition):
    """TWRP data archives use partition-relative /names and concatenated tar streams.

    This is inspected only; extraction is exclusively handled by TWRP with a
    selected partition. It must never be used with Python extractall or tar -C /.
    """
    count = 0
    names, links, hardlinks = set(), [], []
    with tarfile.open(path, 'r:*', ignore_zeros=True) as archive:
        for m in archive:
            name = m.name.lstrip('/').removeprefix('./').rstrip('/')
            parts = PurePosixPath(name).parts
            if '..' in parts or m.isdev() or m.isfifo():
                raise ValueError('TWRP archive có đường dẫn/special file không an toàn')
            if partition == 'data' and (name == 'media' or name.startswith('media/')):
                raise ValueError('Data archive chứa shared storage ngoài phạm vi')
            names.add(name)
            if m.issym():
                if '..' in PurePosixPath(m.linkname).parts:
                    raise ValueError('TWRP symlink traversal')
                if m.linkname.startswith('/') and not m.linkname.startswith(('/data/', '/system/', '/vendor/', '/apex/')):
                    raise ValueError('TWRP symlink ngoài roots hỗ trợ')
                links.append(name)
            if m.islnk(): hardlinks.append(m.linkname.lstrip('/'))
            count += 1
    if not count: raise ValueError('TWRP archive trống')
    if any(n.startswith(link+'/') for n in names for link in links):
        raise ValueError('TWRP archive ghi xuống dưới symlink')
    if any(link not in names for link in hardlinks):
        raise ValueError('TWRP hardlink trỏ ngoài archive')
    return count

def re_drive(name):
    # Android filenames may contain colons; only Windows drive prefixes are invalid.
    return len(name) > 1 and name[0].isalpha() and name[1] == ':'


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def begin(self, serial, kind, device):
        run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:10]
        folder = self.root / identifier(serial) / run
        folder.mkdir(parents=True, exist_ok=False)
        record = {"schema": 1, "kind": kind, "serial": serial, "device": device,
                  "created": datetime.now(timezone.utc).isoformat(), "status": "incomplete",
                  "files": [], "restores": [], "last_restore": None}
        write_json(folder / "manifest.json", record)
        return folder, record

    def finish(self, folder, record):
        record["files"] = [{"path": p.relative_to(folder).as_posix(), "bytes": p.stat().st_size,
                            "sha256": sha256(p)} for p in sorted(Path(folder).rglob("*"))
                           if p.is_file() and p not in (Path(folder)/"manifest.json", Path(folder)/"manifest.json.new")]
        if not record["files"]:
            raise ValueError("Backup không có dữ liệu")
        record['status']='incomplete'
        write_json(Path(folder)/'manifest.json',record)
        self._verify_files(folder,record)
        record['status']='complete'
        write_json(Path(folder)/'manifest.json',record)
        try:self.load(folder)
        except Exception:
            record['status']='incomplete';write_json(Path(folder)/'manifest.json',record)
            raise

    def load(self, folder, serial=None, kind=None):
        folder = Path(folder).resolve()
        m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        if m.get("schema") != 1 or m.get("kind") not in ('apps', 'profile', 'partitions') or m.get("status") != "complete" or not m.get("files"):
            raise ValueError("Backup chưa hoàn tất hoặc schema không hỗ trợ")
        if serial and m.get("serial") != serial:
            raise ValueError("Chỉ restore về đúng máy nguồn")
        if kind and m.get("kind") != kind:
            raise ValueError("Loại backup không phù hợp")
        self._verify_files(folder,m)
        return m

    @staticmethod
    def _verify_files(folder,m):
        seen = set()
        for entry in m["files"]:
            p = safe_path(folder, entry["path"])
            if p in seen or not p.is_file() or p.stat().st_size != entry["bytes"] or sha256(p) != entry["sha256"]:
                raise ValueError("Backup lỗi toàn vẹn: " + entry["path"])
            seen.add(p)

    def restored(self, folder):
        m = self.load(folder)
        stamp = datetime.now(timezone.utc).isoformat()
        m["restores"].append(stamp)
        m["last_restore"] = stamp
        write_json(Path(folder) / "manifest.json", m)

    def list(self):
        rows = []
        for p in sorted(self.root.glob("*/*/manifest.json"), reverse=True):
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
                rows.append({**m, "folder": str(p.parent)})
            except (ValueError, OSError):
                continue
        return rows
