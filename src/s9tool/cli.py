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
    parser.add_argument('--adb', type=Path)
    parser.add_argument('--backups', type=Path, default=Path('Backups'))
    parser.add_argument('--probe', type=Path)
    parser.add_argument('--serial')
    parser.add_argument('--yes', action='store_true', help='Xác nhận reboot/ghi các thay đổi đã chọn')
    parser.add_argument('action', choices=['devices', 'inspect', 'apps', 'change', 'backup-change', 'verify',
                                         'runtime-plan','runtime-install','quiet-restore','profile-backup', 'profile-restore', 'apps-backup', 'apps-restore',
                                         'partitions', 'partitions-backup', 'partitions-restore', 'partitions-verify', 'install-backup-apk', 'apps-rollback', 'backup-integrity', 'install-apk','apps-verify','rom-installer','plan-change','cookies-export','pchanger-inspect','pchanger-import','catalog-import','regions-import','quality-check','policy-report','otistx-read'])
    from .installer import MODES
    parser.add_argument('--bundle', type=Path)
    parser.add_argument('--mode', choices=MODES, default='Validate')
    parser.add_argument('--install-confirmation', default='')
    parser.add_argument('--format-confirmation', default='')
    parser.add_argument('--clear-confirmation', default='',help='Ví dụ CLEAR-APP <serial> hoặc FORMAT-DATA <serial>; xem plan-change trước')
    parser.add_argument('--runtime-confirmation',default='',help='Mã xác nhận từ runtime-plan; cập nhật hai thư viện khởi động')
    parser.add_argument('--boot-timeout', type=int, default=900)
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--shared-snapshot',action='store_true',default=argparse.SUPPRESS,
                        help='Change thử nghiệm shared snapshot; yêu cầu ROM tương thích và reboot, chưa nghiệm thu')
    parser.add_argument('--verify-after-change',action='store_true',help='Cài/gỡ probe và đo sau Change')
    parser.add_argument('--verify-after-reboot',action='store_true',help='Reboot thêm một lần và đo lại; cần --yes')
    parser.add_argument('--transaction',type=Path,help='Transaction đã áp dụng để nghiệm thu')
    parser.add_argument('--manual-evidence',type=Path,help='Quan sát người dùng, ràng buộc profile_sha256 và boot_id')
    parser.add_argument('--quiet-change',action=argparse.BooleanOptionalAction,default=True,
                        help='Mặc định tắt âm/rung Android khi Change; --no-quiet-change giữ cài đặt hiện tại')
    parser.add_argument('--folder', type=Path)
    parser.add_argument('--source-serial',help='Serial boot vật lý máy nguồn do người dùng khai báo; note Pchanger không chứa serial')
    parser.add_argument('--packages', nargs='+', default=[])
    parser.add_argument('--partitions', nargs='+', default=['boot', 'system', 'vendor', 'data'])
    parser.add_argument('--package')
    parser.add_argument('--apk',type=Path)
    parser.add_argument('--input',type=Path,help='Catalog model hoặc locationCountry.json')
    parser.add_argument('--carriers',type=Path,help='Carrier export Pchanger đã giải mã')
    parser.add_argument('--output',type=Path,help='File JSON import offline; policy-report yêu cầu thư mục MỚI')
    parser.add_argument('--comparison',type=Path,help='policy-report: JSON đối chiếu được cung cấp, không phải báo cáo legacy trước/sau')
    parser.add_argument('--policy',type=Path,help='policy-report: chính sách tường minh, không suy ra mặc định')
    parser.add_argument('--otistx-method',choices=['list','capabilities'],default='capabilities',
                        help='otistx-read: chỉ đọc từ ProfileService, không fallback sang engine cũ')
    args = parser.parse_args(argv)
    if getattr(args,'shared_snapshot',False) and args.action not in ('change','backup-change'):
        parser.error('--shared-snapshot chỉ dành cho change/backup-change thử nghiệm')
    if args.action=='policy-report':
        if not args.comparison or not args.policy or not args.output:
            parser.error('policy-report cần --comparison, --policy và --output NEW_DIRECTORY; báo cáo cục bộ chưa khử danh tính')
        from .otistx_report_cli import main as report_main
        return report_main(['--comparison',str(args.comparison),'--policy',str(args.policy),'--output',str(args.output)])
    if args.manual_evidence:
        if args.manual_evidence.stat().st_size>8192:parser.error('Bằng chứng thủ công quá lớn')
        args.manual_evidence=json.loads(args.manual_evidence.read_text(encoding='utf-8'))
    if args.action=='runtime-plan':
        from .runtime_patch import manifest,confirmation
        print(json.dumps({**manifest(),'confirmation':confirmation(),'device_actions':False},ensure_ascii=False,indent=2))
        return 0
    if args.action in ('catalog-import','regions-import'):
        if not args.input or not args.output:parser.error('--input và --output bắt buộc')
        if args.action=='regions-import' and not args.carriers:parser.error('--carriers bắt buộc')
        try:
            from .catalog import import_catalog
            from .regions import import_regions
            from .storage import write_json
            if args.output.resolve() in {p.resolve() for p in (args.input,args.carriers) if p}:raise ValueError('Output phải khác file nguồn')
            result=import_catalog(args.input) if args.action=='catalog-import' else {'schema':1,'countries':import_regions(args.input,args.carriers)}
            write_json(args.output,result)
            print(json.dumps({'output':str(args.output),'device_actions':False},ensure_ascii=False));return 0
        except Exception as exc:
            print('STOP: '+str(exc),file=sys.stderr);return 1
    if args.action in ('pchanger-inspect','pchanger-import'):
        if not args.folder:parser.error('--folder bắt buộc')
        if args.action=='pchanger-import' and not args.source_serial:parser.error('--source-serial vật lý bắt buộc; không suy từ serial giả')
        from .pchanger_backup import inspect_backup,import_backup
        from .storage import Store
        try:
            result=inspect_backup(args.folder) if args.action=='pchanger-inspect' else {
                'folder':str(import_backup(args.folder,Store(args.backups),args.source_serial)),
                'scope':'profile-only','device_actions':False}
            print(json.dumps(result,ensure_ascii=False,indent=2));return 0
        except Exception as exc:
            print('STOP: '+str(exc),file=sys.stderr);return 1
    if args.action=='plan-change':
        if not args.profile:parser.error('--profile bắt buộc')
        from .profile import load
        from .change_plan import plan_change
        try:
            print(json.dumps(plan_change(load(args.profile)),ensure_ascii=False,indent=2))
            return 0
        except Exception as exc:
            print('STOP: '+str(exc),file=sys.stderr);return 1
    if not args.adb:parser.error('--adb bắt buộc trừ plan-change offline')
    if args.action=='otistx-read':
        if not args.serial:parser.error('--serial bắt buộc')
        from .adb import Adb
        from .otistx_adb_transport import AdbProfileTransport
        from .otistx_protocol import Client
        try:
            result=Client(AdbProfileTransport(Adb(args.adb),args.serial)).call(args.otistx_method,{})
            print(json.dumps(result,ensure_ascii=False,indent=2));return 0
        except Exception as exc:
            print('STOP: '+str(exc),file=sys.stderr);return 1
    service = Service(args.adb, args.backups, args.probe)
    try:
        if args.action == 'devices': result = service.adb.devices()
        else:
            if args.action == 'rom-installer':
                if not args.bundle: parser.error('--bundle bắt buộc')
                if args.mode == 'Validate' and not args.serial: args.serial = 'bundle-validation'
            if not args.serial: parser.error('--serial bắt buộc')
            if args.action not in ('inspect', 'apps', 'backup-integrity') and not args.yes:
                parser.error('Tác vụ có reboot/cài APK/ghi dữ liệu; thêm --yes sau khi xem phạm vi')
            if args.action in ('change', 'backup-change') and not args.profile: parser.error('--profile bắt buộc')
            if ((args.action.endswith('-restore') and args.action!='quiet-restore') or args.action in ('apps-rollback','backup-integrity','apps-verify','partitions-verify','install-backup-apk')) and not args.folder: parser.error('--folder bắt buộc')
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
