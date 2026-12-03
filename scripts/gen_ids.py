#!/usr/bin/env python3
"""Generate a farm-safe transport-identity set for one S9 profile.

Usage:
    python gen_ids.py --tac 35264610 [--out p001.json] [--farm-csv farm.csv] [--count 5]

Outputs a JSON ids block per profile. With --count N, generates N independent
sets (useful for seeding a batch before assigning to devices).

If --farm-csv is given, the CSV is checked for IMEI/serial/android_id/mac_wifi
duplicates before writing; each new entry is appended, so subsequent runs on
the same farm file cannot produce a collision.

The CSV schema is:
    slot,imei1,imei2,serial,android_id,gsf_id,gaid,mac_wifi,mac_bt

Slot is an auto-incrementing integer you can map to a device row in your farm
spreadsheet.

TAC reference for S9 family (Exynos):
    SM-G960F  starltexx   : 35264610
    SM-G960N  starltekor  : 35264610  (same TAC, different market suffix)
    SM-G965F  star2ltexx  : 35269810
    SM-N960F  crownltexx  : 35448910
"""
from __future__ import annotations
import argparse
import csv
import json
import sys
from pathlib import Path

# Allow running from project root or scripts/ directly.
_SRC = Path(__file__).resolve().parent.parent / 'src'
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from s9tool.ids import generate, validate  # noqa: E402


_CSV_HEADER = ['slot', 'imei1', 'imei2', 'serial', 'android_id', 'gsf_id', 'gaid', 'mac_wifi', 'mac_bt']
# Mọi field định danh đều phải duy nhất toàn farm: trùng bất kỳ field nào = bị nối cụm.
# IMEI pool chung (imei1 của A == imei2 của B cũng bị tính trùng);
# MAC pool chung (mac_wifi của A == mac_bt của B cũng tính trùng).
_UNIQUE_FIELDS = ('imei1', 'imei2', 'serial', 'android_id', 'gsf_id', 'gaid', 'mac_wifi', 'mac_bt')


def _load_farm(path: Path) -> tuple[int, set]:
    """Return (next_slot, set_of_all_unique_values)."""
    seen: set = set()
    max_slot = 0
    if not path.exists():
        return 1, seen
    with path.open(newline='', encoding='utf-8') as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            try:
                max_slot = max(max_slot, int(row.get('slot', 0)))
            except (ValueError, TypeError):
                pass
            for field in _UNIQUE_FIELDS:
                val = row.get(field, '').strip()
                if val:
                    # Normalize MAC fields to uppercase so external CSV entries
                    # (lowercase) don't slip past the duplicate check.
                    if field in ('mac_wifi', 'mac_bt'):
                        val = val.upper()
                    seen.add(val)
    return max_slot + 1, seen


def _append_farm(path: Path, slot: int, ids: dict) -> None:
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open('a', newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(fh, fieldnames=_CSV_HEADER)
        if write_header:
            writer.writeheader()
        writer.writerow({'slot': slot, **{f: ids.get(f, '') for f in _CSV_HEADER[1:]}})


def _generate_unique(tac: str, seen: set, max_attempts: int = 100) -> dict:
    for _ in range(max_attempts):
        ids = generate(tac)
        if not any(ids[f] in seen for f in _UNIQUE_FIELDS):
            return ids
    raise RuntimeError(f'Không tìm được bộ ID duy nhất sau {max_attempts} lần thử; TAC có thể quá hẹp')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--tac', required=True, help='8-digit TAC (e.g. 35264610 for SM-G960F)')
    parser.add_argument('--out', help='Output JSON file (default: stdout for count=1, required for count>1)')
    parser.add_argument('--farm-csv', dest='farm_csv', help='Path to farm CSV for duplicate tracking')
    parser.add_argument('--count', type=int, default=1, help='Number of ID sets to generate (default: 1)')
    args = parser.parse_args()

    if args.count < 1:
        parser.error('--count phải >= 1')
    if args.count > 1 and not args.out:
        parser.error('--out bắt buộc khi --count > 1')

    farm_path = Path(args.farm_csv) if args.farm_csv else None
    next_slot, seen = _load_farm(farm_path) if farm_path else (1, set())

    results = []
    for i in range(args.count):
        ids = _generate_unique(args.tac, seen)
        validate(ids)
        for f in _UNIQUE_FIELDS:
            val = ids[f]
            if f in ('mac_wifi', 'mac_bt'):
                val = val.upper()
            seen.add(val)
        if farm_path:
            _append_farm(farm_path, next_slot + i, ids)
        results.append(ids)

    if args.count == 1:
        output = json.dumps(results[0], ensure_ascii=False, indent=2)
    else:
        output = json.dumps(results, ensure_ascii=False, indent=2)

    if args.out:
        Path(args.out).write_text(output + '\n', encoding='utf-8')
        print(f'Đã ghi {args.count} bộ ID vào {args.out}', file=sys.stderr)
    else:
        print(output)

    if farm_path:
        print(f'Farm CSV: {farm_path} (slot {next_slot}–{next_slot + args.count - 1})', file=sys.stderr)


if __name__ == '__main__':
    main()
