from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from .queue import Job
from .service import Service


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'): stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description='S9 Tool: ChangeInfo / Backup / Restore')
    parser.add_argument('--adb', required=True, type=Path)
    parser.add_argument('--backups', type=Path, default=Path('Backups'))
    parser.add_argument('--probe', type=Path)
    parser.add_argument('--serial')
    parser.add_argument('--yes', action='store_true', help='Xác nhận reboot/ghi các thay đổi đã chọn')
    parser.add_argument('action', choices=['devices', 'inspect', 'apps', 'change', 'backup-change', 'verify',
                                         'profile-backup', 'profile-restore', 'apps-backup', 'apps-restore',
                                         'partitions', 'partitions-backup', 'partitions-restore', 'partitions-verify', 'install-backup-apk', 'apps-rollback', 'backup-integrity', 'install-apk','apps-verify'])
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--folder', type=Path)
    parser.add_argument('--packages', nargs='+', default=[])
    parser.add_argument('--partitions', nargs='+', default=['boot', 'system', 'vendor', 'data'])
    parser.add_argument('--package')
    parser.add_argument('--apk',type=Path)
    args = parser.parse_args(argv)
    service = Service(args.adb, args.backups, args.probe)
    try:
        if args.action == 'devices': result = service.adb.devices()
        else:
            if not args.serial: parser.error('--serial bắt buộc')
            if args.action not in ('inspect', 'apps', 'backup-integrity') and not args.yes:
                parser.error('Tác vụ có reboot/cài APK/ghi dữ liệu; thêm --yes sau khi xem phạm vi')
            if args.action in ('change', 'backup-change') and not args.profile: parser.error('--profile bắt buộc')
            if (args.action.endswith('-restore') or args.action in ('apps-rollback','backup-integrity','apps-verify','partitions-verify','install-backup-apk')) and not args.folder: parser.error('--folder bắt buộc')
            if args.action=='install-backup-apk' and not args.package:parser.error('--package bắt buộc')
            if args.action == 'install-apk' and not args.apk: parser.error('--apk bắt buộc')
            result = service.execute(Job(args.serial, args.action, vars(args)))
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    except Exception as exc:
        print('STOP: '+str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
