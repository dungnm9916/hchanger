"""Farm-wide ID uniqueness registry (Phần 6.2 của hướng dẫn spoof S9).

Nguyên tắc: một profile = một bộ ID cố định, và hai máy TRÙNG bất kỳ ID nào
(IMEI, serial, ANDROID_ID, GSF, GAID, MAC) là bị gom cụm ngay. Registry giữ một
CSV toàn farm và kiểm tra chéo trước khi cấp profile mới.

Các field cùng một "không gian giá trị" (namespace) được gộp khi so trùng:
IMEI slot1/slot2 chung một pool, MAC Wi-Fi/BT chung một pool — nên imei1 của máy
A trùng imei2 của máy B vẫn tính là trùng. BSSID list không nằm trong CSV theo
đặc tả, kiểm tra chồng lấn BSSID để riêng (xem bssid_overlap).
"""
from __future__ import annotations
import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

from .ids import generate as _generate_ids, validate as _validate_ids

# Thứ tự cột CSV đúng theo hướng dẫn Phần 6.2 + SIM identity fields.
FIELDS = ('imei1', 'imei2', 'serial', 'android_id', 'gsf_id', 'gaid', 'mac_wifi', 'mac_bt',
          'iccid', 'imsi', 'phone')
COLUMNS = ('profile_id',) + FIELDS
NAMESPACE = {
    'imei1': 'imei', 'imei2': 'imei',
    'mac_wifi': 'mac', 'mac_bt': 'mac',
    'serial': 'serial', 'android_id': 'android_id', 'gsf_id': 'gsf_id', 'gaid': 'gaid',
    'iccid': 'iccid', 'imsi': 'imsi', 'phone': 'phone',
}


class FarmCollision(ValueError):
    """Candidate IDs trùng với profile khác đã có trong farm."""

    def __init__(self, profile_id, conflicts):
        self.profile_id = profile_id
        self.conflicts = conflicts
        detail = '; '.join(
            f"{c['field']}={c['value']} trùng {c['existing_field']} của {c['existing_profile']}"
            for c in conflicts)
        super().__init__(f"Profile {profile_id!r} trùng ID với máy khác: {detail}")


def _norm(field, value):
    # MAC so khớp không phân biệt hoa/thường; các field còn lại so khớp nguyên văn.
    return value.upper() if NAMESPACE[field] == 'mac' else value


class FarmRegistry:
    def __init__(self, path):
        self.path = Path(path)
        self.rows = {}  # profile_id -> {field: value}
        if self.path.exists():
            self._load()

    def _load(self):
        with self.path.open('r', encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None:
                return
            # Allow old CSV without SIM columns (iccid/imsi/phone); they load as empty string.
            known = set(reader.fieldnames or [])
            legacy_columns = [c for c in COLUMNS if c not in known]
            required_legacy = [c for c in ('profile_id', 'imei1', 'imei2', 'serial',
                                            'android_id', 'gsf_id', 'gaid', 'mac_wifi', 'mac_bt')
                               if c not in known]
            if required_legacy:
                raise ValueError('CSV registry thiếu cột bắt buộc: ' + ','.join(required_legacy))
            if legacy_columns:
                pass  # old CSV without SIM fields; new fields fill as empty
            for line in reader:
                pid = (line.get('profile_id') or '').strip()
                if not pid:
                    raise ValueError('Registry có dòng thiếu profile_id')
                if pid in self.rows:
                    raise ValueError('Registry trùng profile_id: ' + pid)
                self.rows[pid] = {field: (line.get(field) or '').strip() for field in FIELDS}

    def _index(self, exclude=None):
        """(namespace, giá trị chuẩn hoá) -> (profile_id, field) cho mọi profile khác."""
        index = {}
        for pid, row in self.rows.items():
            if pid == exclude:
                continue
            for field in FIELDS:
                value = row.get(field)
                if value:
                    index[(NAMESPACE[field], _norm(field, value))] = (pid, field)
        return index

    def conflicts(self, profile_id, ids):
        """Danh sách field của `ids` trùng profile khác (bỏ qua chính profile_id)."""
        index = self._index(exclude=profile_id)
        found = []
        for field in FIELDS:
            value = ids.get(field)
            if not value:
                continue
            hit = index.get((NAMESPACE[field], _norm(field, value)))
            if hit:
                found.append({'field': field, 'value': value,
                              'existing_profile': hit[0], 'existing_field': hit[1]})
        return found

    def register(self, profile_id, ids):
        """Kiểm tra chéo rồi ghi/cập nhật một profile. Raise FarmCollision nếu trùng."""
        profile_id = str(profile_id).strip()
        if not profile_id or any(c in profile_id for c in '\r\n'):
            raise ValueError('profile_id không hợp lệ')
        row = {field: ids.get(field, '') for field in FIELDS}
        _validate_ids({k: v for k, v in row.items() if v})  # định dạng + imei1≠imei2, mac_wifi≠mac_bt
        collisions = self.conflicts(profile_id, row)
        if collisions:
            raise FarmCollision(profile_id, collisions)
        self.rows[profile_id] = row
        self._save()
        return row

    def generate_unique(self, tac, profile_id, mcc_mnc='45201', attempts=64):
        """Sinh bộ ids không trùng farm rồi đăng ký. tac là 8 số; mcc_mnc là MCC+MNC nhà mạng."""
        for _ in range(attempts):
            ids = _generate_ids(tac, mcc_mnc)
            if not self.conflicts(profile_id, ids):
                self.register(profile_id, ids)
                return ids
        raise RuntimeError('Không sinh được bộ ID không trùng sau %d lần thử' % attempts)

    def audit(self):
        """Phát hiện trùng chéo giữa các profile đã đăng ký (lỗi #10 của hướng dẫn)."""
        return audit_rows(self.rows)

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + '.new')
        with tmp.open('w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS)
            writer.writeheader()
            for pid in sorted(self.rows):
                writer.writerow({'profile_id': pid, **self.rows[pid]})
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(8):
            try:
                tmp.replace(self.path)
                return
            except PermissionError as exc:  # OneDrive/AV giữ file tạm trên Windows
                if os.name != 'nt' or getattr(exc, 'winerror', None) not in (5, 32) or attempt == 7:
                    raise
                time.sleep(0.05 * (attempt + 1))


def audit_rows(rows):
    """rows: dict profile_id -> {field: value}. Trả về các trùng chéo theo namespace."""
    index = {}
    collisions = []
    for pid in sorted(rows):
        for field in FIELDS:
            value = rows[pid].get(field)
            if not value:
                continue
            key = (NAMESPACE[field], _norm(field, value))
            if key in index:
                opid, ofield = index[key]
                collisions.append({'namespace': key[0], 'value': value,
                                   'profile_a': opid, 'field_a': ofield,
                                   'profile_b': pid, 'field_b': field})
            else:
                index[key] = (pid, field)
    return collisions


def bssid_overlap(profiles):
    """profiles: dict profile_id -> ids dict. Trả về các cặp profile dùng chung
    một BSSID (cùng phòng = bị gom cụm dù IMEI/IP khác). Ngoài đặc tả CSV nhưng
    là cạnh graph theo hướng dẫn 1.7/Nhóm D10."""
    owners = {}
    pairs = {}
    for pid, ids in profiles.items():
        raw = ids.get('bssid_list')
        if not raw:
            continue
        try:
            entries = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        for entry in entries:
            bssid = str(entry.get('bssid', '')).upper()
            if not bssid:
                continue
            for other in owners.get(bssid, ()):
                if other != pid:
                    pairs.setdefault(tuple(sorted((other, pid))), set()).add(bssid)
            owners.setdefault(bssid, set()).add(pid)
    return [{'profile_a': a, 'profile_b': b, 'bssids': sorted(v)}
            for (a, b), v in sorted(pairs.items())]


def _profile_ids(path):
    """Đọc (profile_id, ids) từ một file profile JSON của s9tool."""
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or 'ids' not in data:
        raise ValueError('Profile chưa có khối "ids" (hãy Random/Generate trước): ' + str(path))
    pid = data.get('name') or Path(path).stem
    return str(pid), data['ids']


def _collect(paths):
    """Gom (profile_id -> ids) từ danh sách file/thư mục profile JSON."""
    profiles = {}
    files = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            files.extend(sorted(p.glob('*.json')))
        else:
            files.append(p)
    for f in files:
        pid, ids = _profile_ids(f)
        if pid in profiles:
            raise ValueError('Trùng profile_id giữa các file: ' + pid)
        profiles[pid] = ids
    return profiles


def main(argv=None):
    # Thông điệp tiếng Việt: ép UTF-8 để không vỡ trên console Windows cp1252.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8')
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry', default='farm-registry.csv',
                        help='Đường dẫn CSV toàn farm (mặc định ./farm-registry.csv)')
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('list', help='In các dòng đã đăng ký')
    p_reg = sub.add_parser('register', help='Đăng ký profile JSON vào registry (kiểm tra chéo)')
    p_reg.add_argument('profiles', nargs='+')
    p_new = sub.add_parser('new', help='Sinh bộ ID không trùng và đăng ký')
    p_new.add_argument('--tac', required=True)
    p_new.add_argument('--profile-id', required=True)
    p_aud = sub.add_parser('audit', help='Soát trùng chéo: registry, hoặc các profile truyền vào')
    p_aud.add_argument('profiles', nargs='*')
    p_aud.add_argument('--bssid', action='store_true', help='Soát thêm BSSID dùng chung (cùng phòng)')
    args = parser.parse_args(argv)

    registry = FarmRegistry(args.registry)

    if args.cmd == 'list':
        print(','.join(COLUMNS))
        for pid in sorted(registry.rows):
            print(','.join([pid] + [registry.rows[pid][f] for f in FIELDS]))
        return 0

    if args.cmd == 'register':
        rc = 0
        for path in args.profiles:
            pid, ids = _profile_ids(path)
            try:
                registry.register(pid, ids)
                print('OK  ' + pid)
            except FarmCollision as exc:
                rc = 1
                print('TRÙNG  ' + str(exc), file=sys.stderr)
        return rc

    if args.cmd == 'new':
        ids = registry.generate_unique(args.tac, args.profile_id)
        print(json.dumps(ids, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == 'audit':
        if args.profiles:
            profiles = _collect(args.profiles)
            rows = {pid: {f: ids.get(f, '') for f in FIELDS} for pid, ids in profiles.items()}
            collisions = audit_rows(rows)
            overlaps = bssid_overlap(profiles) if args.bssid else []
        else:
            collisions = registry.audit()
            overlaps = []
        for c in collisions:
            print('TRÙNG %s: %s (%s.%s) == (%s.%s)' % (
                c['namespace'], c['value'], c['profile_a'], c['field_a'],
                c['profile_b'], c['field_b']), file=sys.stderr)
        for o in overlaps:
            print('BSSID chung: %s <-> %s : %s' % (
                o['profile_a'], o['profile_b'], ','.join(o['bssids'])), file=sys.stderr)
        if not collisions and not overlaps:
            print('OK: không phát hiện trùng chéo')
            return 0
        return 1

    return 2


if __name__ == '__main__':
    raise SystemExit(main())
