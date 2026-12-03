#!/usr/bin/env python3
"""farm_rotate.py — Apply and rotate s9tool profiles across a device farm.

Usage:
    python farm_rotate.py --config farm-config.json [--once] [--dry-run]
    python farm_rotate.py --config farm-config.json --serial <adb-serial> --once

farm-config.json (xem farm-config-template.json):
{
  "adb": "adb",                        # path to adb.exe
  "registry": "farm-registry.csv",    # ID uniqueness CSV (Phần 6.2)
  "log": "farm-rotation.jsonl",        # rotation log
  "interval_hours": 24,                # 0 = run once then exit
  "assignments": [
    {
      "serial": "1cc846eb12037ece",    # ADB USB serial (adb devices)
      "profile": "profiles/tested-model-01.json",
      "tac": "35264610",               # 8-digit TAC for IMEI generation
      "profile_id": "device-01"        # unique key in registry (default: profile stem)
    }
  ]
}

Mỗi rotation với mỗi device:
  1. Load + validate profile JSON
  2. Randomize (GPS, step, battery, createdMillis)
  3. Lấy IDs từ registry (sinh mới nếu lần đầu, giữ nguyên nếu đã có)
  4. Sinh fresh bssid_list (thay đổi mỗi lần)
  5. Ghi temp profile → gọi s9tool change
  6. Ghi kết quả vào log JSONL
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

_SRC = Path(__file__).resolve().parent.parent / 'src'
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from s9tool.ids import gen_bssid_list, validate as validate_ids
from s9tool.farm_registry import FarmRegistry
from s9tool.profile import load as load_profile, randomize, validate as validate_profile


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _run_change(adb: str, serial: str, profile_path: Path) -> dict:
    import subprocess
    # Inject _SRC into PYTHONPATH so the subprocess finds s9tool.cli.
    env = os.environ.copy()
    env['PYTHONPATH'] = str(_SRC) + os.pathsep + env.get('PYTHONPATH', '')
    cmd = [
        sys.executable, '-c',
        'import sys; from s9tool.cli import main; sys.exit(main())',
        '--adb', adb,
        '--serial', serial,
        '--profile', str(profile_path),
        '--yes',
        'change',
    ]
    t0 = time.monotonic()
    result = subprocess.run(cmd, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', env=env)
    elapsed = time.monotonic() - t0
    return {
        'returncode': result.returncode,
        'stdout': result.stdout[-4000:],
        'stderr': result.stderr[-4000:],
        'elapsed_s': round(elapsed, 1),
    }


def _fresh_bssid(ids_core: dict) -> dict:
    """Ghép IDs cố định từ registry với bssid_list mới sinh mỗi rotation."""
    n = 3 + secrets.randbelow(6)
    return dict(ids_core, bssid_list=json.dumps(gen_bssid_list(n), ensure_ascii=False))


def rotate_one(assignment: dict, registry: FarmRegistry, adb_default: str,
               dry_run: bool) -> dict:
    serial = assignment['serial']
    profile_path = Path(assignment['profile'])
    tac = assignment['tac']
    adb = assignment.get('adb', adb_default)
    profile_id = assignment.get('profile_id') or profile_path.stem

    profile = load_profile(profile_path)
    profile = randomize(profile)

    mcc_mnc = profile.get('identity', {}).get('operator.numeric', '45201')
    ids_existed = profile_id in registry.rows
    if ids_existed:
        ids_core = dict(registry.rows[profile_id])
    else:
        ids_core = dict(registry.generate_unique(tac, profile_id, mcc_mnc=mcc_mnc))

    ids_full = _fresh_bssid(ids_core)
    validate_ids(ids_full)

    profile['ids'] = ids_full
    validate_profile(profile)

    if dry_run:
        return {
            'ts': _iso(time.time()),
            'serial': serial,
            'profile_id': profile_id,
            'profile_file': str(profile_path),
            'ids_source': 'existing' if ids_existed else 'generated',
            'dry_run': True,
        }

    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False,
                                     encoding='utf-8',
                                     prefix=f'farm_{serial[:8]}_',
                                     dir=tempfile.gettempdir()) as tmp:
        json.dump(profile, tmp, ensure_ascii=False, indent=2)
        tmp_path = Path(tmp.name)

    try:
        change_result = _run_change(adb, serial, tmp_path)
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass

    return {
        'ts': _iso(time.time()),
        'serial': serial,
        'profile_id': profile_id,
        'profile_file': str(profile_path),
        'ids_source': 'existing' if ids_existed else 'generated',
        **change_result,
    }


def _log(log_path: Path, record: dict) -> None:
    with log_path.open('a', encoding='utf-8') as lf:
        lf.write(json.dumps(record, ensure_ascii=False) + '\n')


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--config', required=True, help='farm-config.json')
    parser.add_argument('--once', action='store_true',
                        help='Chạy một lần rồi thoát (bỏ qua interval_hours)')
    parser.add_argument('--dry-run', action='store_true',
                        help='Chỉ in kế hoạch, không thực sự Change device')
    parser.add_argument('--serial',
                        help='Chỉ chạy cho một serial cụ thể (debug một máy)')
    args = parser.parse_args(argv)

    cfg = json.loads(Path(args.config).read_text(encoding='utf-8-sig'))
    adb = cfg.get('adb', 'adb')
    registry_path = cfg.get('registry', 'farm-registry.csv')
    log_path = Path(cfg.get('log', 'farm-rotation.jsonl'))
    interval = int(cfg.get('interval_hours', 24)) * 3600
    assignments = list(cfg['assignments'])

    if args.serial:
        assignments = [a for a in assignments if a['serial'] == args.serial]
        if not assignments:
            print(f'Serial {args.serial} không có trong config', file=sys.stderr)
            return 1

    registry = FarmRegistry(registry_path)

    while True:
        rotation_start = time.time()
        print(f'\n=== Farm rotation {_iso(rotation_start)} ===', flush=True)
        ok_count = fail_count = 0

        for a in assignments:
            label = f'{a["serial"]} / {Path(a["profile"]).stem}'
            print(f'  → {label}', end='', flush=True)
            try:
                result = rotate_one(a, registry, adb, args.dry_run)
                ok = result.get('dry_run') or result.get('returncode') == 0
                if ok:
                    ok_count += 1
                    print(f'  OK ({result.get("elapsed_s", 0):.0f}s)', flush=True)
                else:
                    fail_count += 1
                    print(f'  FAIL rc={result.get("returncode")}', flush=True)
                    stderr_tail = (result.get('stderr') or '')[-300:]
                    if stderr_tail:
                        print(f'    stderr: {stderr_tail}', flush=True)
            except Exception as exc:
                fail_count += 1
                result = {
                    'ts': _iso(time.time()),
                    'serial': a['serial'],
                    'profile_id': a.get('profile_id') or Path(a['profile']).stem,
                    'error': str(exc),
                }
                print(f'  ERROR: {exc}', flush=True)
            _log(log_path, result)

        print(f'  Kết quả: {ok_count} OK, {fail_count} lỗi', flush=True)

        if args.once or interval <= 0:
            break

        elapsed = time.time() - rotation_start
        sleep_s = max(0.0, interval - elapsed)
        next_ts = _iso(time.time() + sleep_s)
        print(f'  Lần sau: {next_ts} (sau {sleep_s / 3600:.1f}h)', flush=True)
        time.sleep(sleep_s)

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
