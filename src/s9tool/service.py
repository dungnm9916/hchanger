from __future__ import annotations
import threading
import json
import uuid
import hashlib
from pathlib import Path
from .adb import Adb
from .apps import Apps
from .partitions import Partitions
from .profile import load, randomize, validate
from .probe import verify
from .rom import Rom
from .storage import Store
from .locking import DeviceLease, keep_awake
from .adb import identifier, cpu_topology_count, DeviceError, InfrastructureError
from .change_plan import plan_change
from .change_state import needs_restore
from .storage import write_json


class Service:
    def __init__(self, adb, root, probe=None, log=print,*,settings_root=None):
        self.adb = Adb(Path(adb), log)
        self.store = Store(root)
        self.rom = Rom(self.adb, self.store)
        self.apps = Apps(self.adb, self.store, self.rom)
        self.partitions = Partitions(self.adb, self.store)
        self.probe = probe
        self.locks = {}
        self._mutex = threading.Lock()
        self._job_logs={}
        from .wifi_store import WifiStore
        self.wifi=WifiStore(settings_root) if settings_root is not None else None

    def get_job_log(self,job_id):
        return self._job_logs.get(job_id)

    def execute(self, job):
        if 'shared_snapshot' in job.payload:
            if type(job.payload['shared_snapshot']) is not bool:
                raise ValueError('shared_snapshot phải là boolean tường minh')
            if job.action not in ('change','backup-change','profile-backup','profile-restore'):
                raise ValueError('shared_snapshot chỉ dành cho Change/Backup/Restore hồ sơ thử nghiệm')
        if isinstance(getattr(self.adb,'boot_settings',None),dict):self.adb.boot_settings={}
        with keep_awake():
            value=self._execute(job)
        if self.wifi and job.action in ('change','backup-change','session-restore','session-resume','session-undo','profile-restore','apps-restore','partitions-restore','runtime-install'):
            try:
                contexts=getattr(self.adb,'transitions',{})
                key=next((c['physical_serial'] for c in contexts.values() if job.serial in c.get('allowed',set())),job.serial)
                profile=self.wifi.load(key)
                if profile and profile['automatic']:
                    from .device_wifi import connect
                    wifi_lease=DeviceLease.for_serial(key);wifi_lease.acquire()
                    try:connect(self.adb,key,profile)
                    finally:wifi_lease.release()
                    self.adb.log('Đã tự kết nối Wi-Fi sau tác vụ · '+key)
            except Exception:
                if not isinstance(value,dict):value={'folder':str(value) if value is not None else None}
                value.setdefault('warnings',[]).append({'action':'wifi','error':'Chưa tự kết nối Wi-Fi; dữ liệu tác vụ đã hoàn tất, có thể bấm Wi-Fi để thử riêng'})
        reports=getattr(self.adb,'boot_settings',None)
        warnings=[]
        if isinstance(reports,dict):
            from .workflow import workflow_warnings
            warnings=workflow_warnings([step for steps in reports.values() for step in steps])
        if warnings and job.action!='partitions':
            if not isinstance(value,dict):value={'folder':str(value) if value is not None else None}
            else:value=dict(value)
            combined=list(value.get('warnings',[]))
            for warning in warnings:
                if warning not in combined:combined.append(warning)
            value.update(warnings=combined,status='applied-with-warnings')
        return value

    def _execute(self, job):
        identifier(job.serial)
        if job.action=='pchanger-import':
            from .pchanger_backup import import_backup,import_session
            loader=import_session if job.payload.get('scope')=='session' else import_backup
            return {'folder':str(loader(job.payload['folder'],self.store,job.serial)),
                    'scope':job.payload.get('scope','profile-only'),'device_actions':False}
        if job.action == 'plan-change':
            profile = job.payload['profile']
            return plan_change(profile if isinstance(profile,dict) else load(profile))
        if job.action == 'rom-installer':
            from .installer import InstallerBundle
            p = job.payload
            return InstallerBundle(p['bundle'], self.adb.log).run(
                p.get('mode', 'Validate'), job.serial,
                install_confirmation=p.get('install_confirmation', ''),
                format_confirmation=p.get('format_confirmation', ''),
                boot_timeout=p.get('boot_timeout', 900))
        with self._mutex:
            lock = self.locks.setdefault(job.serial, threading.Lock())
        if not lock.acquire(blocking=False):
            raise RuntimeError('Máy đã có giao dịch đang chạy')
        lease = DeviceLease.for_serial(job.serial)
        extra_leases=[]
        original_log = self.adb.log
        try:
            lease.acquire()
            logdir = self.store.root/'Logs'; logdir.mkdir(exist_ok=True)
            from .task_log import log_path
            logfile=log_path(self.store.root,job.serial,job.id)
            self._job_logs[job.id]=str(logfile)
            def persistent_log(message):
                with logfile.open('a', encoding='utf-8') as stream: stream.write(str(message)+'\n')
                original_log(message)
            self.adb.log = persistent_log
            self.adb.log('BEGIN '+job.action+' '+job.serial)
            self.adb.log('TASK-ID '+job.id)
            p, serial = job.payload, job.serial
            effective_clear_confirmation=p.get('clear_confirmation','')
            plan = None
            effective_cleanup=None
            legacy_payloads=None
            if job.action=='post-boot':
                if type(p.get('sync_rom',False)) is not bool:raise ValueError('Tùy chọn đồng bộ quốc gia ROM phải là boolean')
                requested=validate(p['profile']).get('workflow',{})
                if requested.get('locale'):
                    from .android_setup import bridge_asset
                    bridge_asset()
            if job.action == 'runtime-install':
                from .runtime_patch import confirmation
                if p.get('runtime_confirmation') != confirmation():
                    raise ValueError('Cần xác nhận riêng bản vá thư viện khởi động SIM/CPU')
            if job.action=='backup-change':
                from .session_archive import packages_for,display_name
                packages_for(p.get('backup_mode','App'),p.get('packages',[]));display_name(p.get('backup_name','Before Change'))
            if job.action in ('change', 'backup-change'):
                for flag in ('verify_after_change','verify_after_reboot'):
                    if type(p.get(flag,False)) is not bool:raise ValueError(flag+' phải là boolean')
                if p.get('verify_after_reboot') and not p.get('verify_after_change'):
                    raise ValueError('Kiểm tra sau reboot cần bật đo ứng dụng sau Change')
                if p.get('verify_after_change') and (not self.probe or not Path(self.probe).is_file()):
                    raise ValueError('Thiếu APK đo; chưa ghi hồ sơ')
                if type(p.get('quiet_change',False)) is not bool:
                    raise ValueError('Tùy chọn tắt âm/rung phải là boolean')
                profile = p['profile'] if isinstance(p['profile'], dict) else load(p['profile'])
                plan = plan_change(profile)
                if p.get('shared_snapshot') is True:
                    from .rom import targets_for
                    plan['targets']=targets_for(plan['profile'],shared_snapshot=True)
                    plan['shared_snapshot_trial']={'status':'TRIAL_NOT_ACCEPTED',
                        'reboot_policy':'REBOOT_REQUIRED','device_acceptance':'NOT_EVALUATED'}
                if p.get('profile_sha256') and p['profile_sha256'] != plan['profile_sha256']:
                    raise ValueError('Profile đã thay đổi sau preview; chưa ghi lên máy')
                profile = plan['profile']
                from .workflow import preflight_apks
                preflight_apks(profile.get('workflow', {}))
                from .cleanup import preflight_cleanup,automatic_public_key
                effective_cleanup=dict(profile.get('cleanup',{}))
                if type(p.get('automatic_adb_key',False)) is not bool:
                    raise ValueError('Tùy chọn tự cấp quyền ADB phải là boolean')
                if effective_cleanup.get('mode')=='format-data' and (p.get('automatic_adb_key') or not effective_cleanup.get('adb_public_key')):
                    if p.get('clear_confirmation','')!='FORMAT-DATA '+serial:
                        raise ValueError('Cần xác nhận đúng phạm vi xóa: FORMAT-DATA '+serial)
                    effective_cleanup['adb_public_key']=automatic_public_key(self.adb,self.store.root/'HostAdb')
                preflight_cleanup(effective_cleanup,serial,p.get('clear_confirmation',''))
                if profile.get('legacy'):
                    from .legacy_codec import prepare_legacy
                    legacy_payloads=prepare_legacy(profile['legacy'])
            cold_actions={'change','backup-change','runtime-install','profile-backup','profile-restore','apps-backup',
                'apps-restore','apps-rollback','partitions','partitions-backup','partitions-restore','session-restore','session-resume','session-undo','cookies-export'}
            context=None
            held={job.serial}
            expected_serial=profile.get('legacy',{}).get('values',{}).get('SerialNo') if plan else None
            binding_actions=cold_actions|{'quality-check','apps-verify','partitions-verify','install-backup-apk','quiet-restore','post-boot','wifi-connect','wifi-settings'}
            if job.action in binding_actions:
                if p.get('folder') and job.action in ('profile-restore','apps-restore','apps-rollback','partitions-restore','session-restore','session-resume','session-undo','apps-verify','partitions-verify','install-backup-apk'):
                    metadata=json.loads((Path(p['folder'])/'manifest.json').read_text(encoding='utf-8'))
                    logical=identifier(metadata['serial'])
                    physical=metadata.get('device',{}).get('physical_serial') or logical
                    context=self.adb.bind_verified(logical,job.serial,physical)
                    serial=logical
                    restore_build=Path(p['folder'])/('build.prop' if job.action=='profile-restore' else 'profile/build.prop')
                    if restore_build.is_file():
                        import re
                        match=re.search(r'^ro\.boot\.serialno2=([A-Za-z0-9_.-]{1,128})$',restore_build.read_text(encoding='utf-8'),re.M)
                        if match:
                            expected_serial=match[1];self.adb.expect_transport(serial,expected_serial)
                else:
                    serial,context=self.adb.prepare_transition(job.serial,expected_serial or job.serial)
                lock_aliases=[serial,expected_serial or serial]
                if context.get('usb_anchor'):
                    lock_aliases.append('usb-'+hashlib.sha256(context['usb_anchor'].encode('utf-8')).hexdigest())
                for alias in dict.fromkeys(lock_aliases):
                    if alias not in held:
                        other=DeviceLease.for_serial(alias);other.acquire();extra_leases.append(other);held.add(alias)
                if plan and plan['cleanup']['mode']!='none':
                    effective_clear_confirmation=plan['cleanup']['confirmation']+' '+serial
            if job.action in ('change','backup-change','profile-backup','profile-restore') and 'shared_snapshot' not in p:
                from .runtime_patch import integrated_snapshot_installed
                if integrated_snapshot_installed(self.adb,serial):
                    p={**p,'shared_snapshot':True}
                    self.adb.log('ROM đã tích hợp engine snapshot: tự chọn cơ chế tương thích; không cần cập nhật engine SIM/CPU riêng.')
                    if plan:
                        from .rom import targets_for
                        plan['targets']=targets_for(plan['profile'],shared_snapshot=True)
                        plan['shared_snapshot_trial']={'status':'TRIAL_NOT_ACCEPTED',
                            'reboot_policy':'REBOOT_REQUIRED','device_acceptance':'NOT_EVALUATED'}
            if job.action in ('change', 'backup-change', 'runtime-install'):
                for checkpoint in (self.store.root/serial).glob('*.change-state.json'):
                    state = json.loads(checkpoint.read_text(encoding='utf-8'))
                    if needs_restore(state,checkpoint):
                        raise RuntimeError('Giao dịch chưa kết thúc; restore snapshot trước: '+str(state.get('backup')))
            if job.action == 'runtime-install':
                from .runtime_patch import install
                return install(self.rom, serial, p['runtime_confirmation'])
            if job.action == 'quiet-restore':
                from .quiet import QuietChange
                return QuietChange(self.adb,serial,self.store.root).restore()
            if job.action=='wifi-connect':
                if not self.wifi:raise ValueError('Chưa có nơi lưu cấu hình Wi-Fi')
                config=self.wifi.load(context.get('physical_serial') or serial)
                if not config:raise ValueError('Chưa có Wi-Fi đã lưu. Mở Options → Wi-Fi để cấu hình')
                from .device_wifi import connect
                return connect(self.adb,serial,config)
            if job.action=='wifi-settings':
                if self.adb.prop(serial,'ro.twrp.version') or self.adb.prop(serial,'sys.boot_completed')!='1':
                    raise DeviceError('Cài đặt Wi-Fi chỉ mở khi Android đã khởi động')
                output=self.adb.shell(serial,'am start -a android.settings.WIFI_SETTINGS',timeout=15)
                if any(text in output for text in ('Error:','Error type','Exception')):
                    raise DeviceError('Android chưa mở được Cài đặt Wi-Fi')
                return {'status':'opened'}
            if job.action == 'post-boot':
                # Retry Android settings only: never enter recovery or replay
                # the previous Change/Clear/Restore transaction.
                source=validate(p['profile'])
                config={key:value for key,value in source.get('workflow',{}).items() if key in ('locale','timezone')}
                from .workflow import execute_workflow
                receipt=self.store.root/serial/'PostBoot'/(job.id+'.json')
                receipt.parent.mkdir(parents=True,exist_ok=True)
                record={'serial':serial,'action':'post-boot','status':'running','requested':config}
                def journal(steps):
                    record['steps']=steps;write_json(receipt,record)
                write_json(receipt,record)
                try:
                    if p.get('sync_rom'):
                        mismatch=(config.get('timezone') and self.adb.prop(serial,'ro.pchanger.timezone')!=config['timezone']) or (
                            config.get('locale') and self.adb.prop(serial,'ro.pchanger.lang')!=config['locale'])
                        if mismatch:
                            self.adb.log('Đồng bộ quốc gia trong ROM qua TWRP; không Change/Clear dữ liệu')
                            record['region_snapshot']=self.rom.align_region(serial,config)
                    self.adb.android(serial,reboot=False)
                    record['setup']='complete';write_json(receipt,record)
                except Exception as exc:
                    record.update(status='failed',error=str(exc));write_json(receipt,record);raise
                steps=execute_workflow(self.adb,serial,config,journal,continue_on_error=True)
                from .workflow import workflow_warnings
                warnings=workflow_warnings(steps)
                record.update(status='applied-with-warnings' if warnings else 'complete',warnings=warnings)
                write_json(receipt,record)
                return {'status':record['status'],'receipt':str(receipt),'warnings':warnings,'transport_serial':self.adb.transport(serial)}
            if job.action == 'install-apk':
                from .apk import install_apk
                return install_apk(self.adb,serial,p['apk'])
            if job.action == 'inspect': return self.adb.inspect(serial)
            if job.action == 'apps': return self.apps.list(serial)
            if job.action == 'cookies-export':
                from .cookies import export_cookies
                self.adb.recovery(serial)
                folder=self.store.root/serial/'CookieExports'/job.id
                result=export_cookies(self.adb,serial,['shopee','tiktok'],folder)
                self.adb.android(serial)
                return {'folder':str(result),'format':'hchanger-selected-cookies-v1'}
            if job.action == 'session-restore':
                from .backup_session import BackupSession
                return BackupSession(self.adb,self.store,self.rom,self.partitions).restore(serial,p['folder'],allow_format=p.get('allow_format',False),install_apks=p.get('restore_install_apks'),cleanup=p.get('restore_cleanup'))
            if job.action=='session-undo':
                from .backup_session import BackupSession
                from .session_recovery import undo
                return undo(BackupSession(self.adb,self.store,self.rom,self.partitions),serial,p['folder'],allow_format=p.get('allow_format',False))
            if job.action=='session-resume':
                if p.get('resume_confirmation')!='RESUME-READBACK '+job.serial:raise ValueError('Chưa xác nhận tiếp tục kiểm tra Restore')
                from .backup_session import BackupSession
                from .session_recovery import resume
                return resume(BackupSession(self.adb,self.store,self.rom,self.partitions),serial,p['folder'],confirmation='RESUME-READBACK '+serial)
            if job.action == 'profile-backup':
                result = self.rom.backup(serial,**({'shared_snapshot':True} if p.get('shared_snapshot') is True else {}))
                self.adb.android(serial)
                return result
            if job.action == 'profile-restore':
                options={'shared_snapshot':True} if p.get('shared_snapshot') is True else {}
                if p.get('undo_change') is True:
                    # Re-select under the device lease: the GUI choice may be stale.
                    from .change_state import undo_candidate, undo_expectation
                    folder,state=undo_candidate(self.store.root/serial)
                    if folder.resolve()!=Path(p['folder']).resolve():
                        raise ValueError('Change gần nhất đã thay đổi; mở lại Hoàn tác Change')
                    options['expect_current']=undo_expectation(state)
                    if state.get('shared_snapshot') is True:options['shared_snapshot']=True
                result = self.rom.restore(serial, p['folder'],**options)
                state_file = Path(p['folder']).with_name(Path(p['folder']).name+'.change-state.json')
                if state_file.exists():
                    write_json(state_file, {'serial': serial, 'backup': str(p['folder']), 'stage': 'restored'})
                return result
            if job.action == 'apps-backup': return self.apps.backup(serial, p['packages'])
            if job.action == 'apps-restore': return self.apps.restore(serial, p['folder'])
            if job.action == 'apps-verify': return self.apps.verify_restore(serial,p['folder'])
            if job.action == 'apps-rollback': return self.apps.rollback(serial,p['folder'])
            if job.action == 'backup-integrity':
                m=self.store.load(p['folder'],serial)
                return {'kind':m['kind'],'files':len(m['files']),'integrity':'sha256-match'}
            if job.action == 'partitions-backup': return self.partitions.backup(serial, p['partitions'])
            if job.action == 'partitions-restore': return self.partitions.restore(serial, p['folder'])
            if job.action == 'partitions-verify': return self.partitions.verify_restore(serial,p['folder'])
            if job.action == 'partitions':
                layout=self.partitions.discover(serial)
                self.adb.android(serial)
                return layout
            if job.action == 'install-backup-apk': return self.apps.install_missing(serial, p['folder'], p['package'])
            if job.action in ('change', 'backup-change'):
                ext=profile.get('extended',{});build=profile.get('build',{})
                if ext.get('hardware.bound')=='true':
                    for key,target in [('hardware.model','model'),('hardware.product','product')]:
                        if ext.get(key) and build.get(target)!=ext[key]:
                            raise ValueError('Model tham khảo chưa có hồ sơ đổi đầy đủ hoặc thông tin không nhất quán. Chọn hồ sơ đã kiểm chứng, hoặc hoàn thiện thông tin Build trong phần nâng cao. Chưa ghi lên máy.')
                if profile.get('extended',{}).get('cpu.enabled')=='true':
                    self.adb.inspect(serial)
                    physical=cpu_topology_count(self.adb.shell(serial,'cat /sys/devices/system/cpu/possible'))
                    requested=int(profile['extended']['cpu.coreCount'])
                    if requested!=physical:
                        raise DeviceError(f'CPU profile yêu cầu {requested} nhân, máy thật có {physical}. Engine hiện chưa mô phỏng Runtime/nhân không tồn tại. Tắt CPU trong hồ sơ nếu muốn đổi các trường khác.')
                directory = self.store.root/serial/'Transactions'; directory.mkdir(parents=True,exist_ok=True)
                transaction = directory/(job.id+'.json')
                if transaction.exists():
                    raise RuntimeError('Transaction đã tồn tại; không tự chạy lại: '+str(transaction))
                record = {'schema':1, 'id':job.id, 'serial':serial, 'plan':plan,
                          'requested_serial':job.serial,'transport_binding':
                              {**context,'allowed':sorted(context['allowed'])} if context else None,
                          'stage':'prepared', 'log':str(logfile)}
                snapshot = None
                warnings=[]
                before_native=None
                quiet = None
                if p.get('quiet_change',False):
                    from .quiet import QuietChange
                    quiet=QuietChange(self.adb,serial,self.store.root)
                    record['quiet_change']=True
                def checkpoint(stage, *, update_snapshot=True, **extra):
                    if context:record['transport_binding']={**context,'allowed':sorted(context['allowed'])}
                    record.update(stage=stage, **extra); write_json(transaction,record)
                    if snapshot and update_snapshot:
                        state_file = snapshot.with_name(snapshot.name+'.change-state.json')
                        old = json.loads(state_file.read_text(encoding='utf-8'))
                        old.update(stage=stage, transaction=str(transaction))
                        old.update({key:record[key] for key in ('profile_written','android_ready',
                            'boot_home_confirmed','api_verification') if key in record})
                        write_json(state_file,old)
                try:
                    checkpoint('preflight')
                    initial=self.adb.inspect(serial)
                    if initial.get('twrp'):
                        raise DeviceError('Máy đang ở TWRP; chọn Reboot → System để vào Android rồi chạy Change Info. Chưa ghi profile cho lần dừng này.')
                    self.adb.android(serial,reboot=False)
                    from .runtime_patch import require_installed
                    if p.get('shared_snapshot') is True:
                        require_installed(self.adb,serial,profile,shared_snapshot=True)
                    else:
                        require_installed(self.adb, serial, profile)
                    if p.get('verify_after_change'):
                        from .quality import collect_native
                        before_native=collect_native(self.adb,serial)
                    if quiet:
                        checkpoint('quiet-before-change')
                        record['quiet_before']=quiet.apply('trước Change')
                    if job.action == 'backup-change':
                        from .backup_session import BackupSession
                        checkpoint('backing-up-session')
                        session_backup=BackupSession(self.adb,self.store,self.rom,self.partitions).backup(
                            serial,p.get('backup_mode','App'),p.get('packages',[]),p.get('backup_name','Before Change'),boot=False)
                        checkpoint('session-backed-up',session_backup=str(session_backup))
                    checkpoint('applying-profile')
                    def cleanup_in_recovery(folder):
                        nonlocal snapshot
                        snapshot=Path(folder)
                        if profile.get('cookies'):
                            from .cookies import export_cookies
                            checkpoint('exporting-cookies',snapshot=str(snapshot))
                            exported=export_cookies(self.adb,serial,profile['cookies'],self.store.root/serial/'CookieExports'/job.id)
                            checkpoint('cookies-exported',cookie_export=str(exported))
                        if plan['cleanup']['mode']!='none':
                            checkpoint('cleanup-running',snapshot=str(snapshot),data_cleanup_started=True)
                            from .cleanup import execute_cleanup
                            execute_cleanup(self.adb,serial,effective_cleanup,effective_clear_confirmation,
                                lambda steps:checkpoint('cleanup-running',cleanup_steps=steps))
                            checkpoint('cleanup-complete')
                    if plan['cleanup']['mode']!='none' or profile.get('cookies'):
                        kwargs={'legacy_payloads':legacy_payloads} if legacy_payloads is not None else {}
                        if p.get('shared_snapshot') is True:kwargs['shared_snapshot']=True
                        snapshot=Path(self.rom.apply(serial,profile,before_boot=cleanup_in_recovery,**kwargs))
                    else:
                        kwargs={'legacy_payloads':legacy_payloads} if legacy_payloads is not None else {}
                        if p.get('shared_snapshot') is True:kwargs['shared_snapshot']=True
                        snapshot = Path(self.rom.apply(serial, profile,**kwargs))
                    boot_state=json.loads(snapshot.with_name(snapshot.name+'.change-state.json').read_text(encoding='utf-8'))
                    destination=boot_state.get('boot_destination','home')
                    if destination=='setup-wizard':
                        warnings.append({'action':'android-setup','error':'Cần hoàn tất màn hình thiết lập Android lần đầu sau Format Data'})
                        self.adb.log('Android đã khởi động; cần hoàn tất thiết lập lần đầu trên điện thoại. Không cần Restore profile.')
                    checkpoint('profile-applied',snapshot=str(snapshot),profile_written=True,
                               android_ready=True,boot_destination=destination,
                               boot_home_confirmed=destination=='home',api_verification='not-requested')
                    def post_step(name,operation):
                        checkpoint('post-boot-running')
                        try:return operation()
                        except Exception as exc:
                            warnings.append({'action':name,'error':str(exc)})
                            self.adb.log('Thông tin đã ghi; thiết lập sau boot chưa hoàn tất: '+name)
                            if isinstance(exc,(InfrastructureError,OSError)):raise
                    if quiet:
                        record['quiet_after_boot']=post_step('quiet',lambda:quiet.apply('sau khởi động'))
                    if plan['cleanup']['uninstall']:
                        from .cleanup import execute_uninstall
                        post_step('uninstall',lambda:execute_uninstall(self.adb,serial,profile['cleanup'],
                            lambda steps:checkpoint('post-boot-running',uninstall_steps=steps)))
                    if profile.get('workflow'):
                        from .workflow import execute_workflow
                        checkpoint('post-boot-running')
                        workflow=dict(profile['workflow'])
                        if quiet:workflow.pop('do_not_disturb',None)
                        steps=post_step('workflow',lambda:execute_workflow(self.adb,serial,workflow,
                            lambda steps: checkpoint('post-boot-running',workflow_steps=steps),continue_on_error=True))
                        from .workflow import workflow_warnings
                        warnings.extend(workflow_warnings(steps))
                    if quiet:
                        record['quiet_complete']=post_step('quiet',lambda:quiet.apply('hoàn tất Change'))
                    from .profile_audit import collect as collect_properties
                    property_report=post_step('property-verification',lambda:collect_properties(self.adb,serial,profile))
                    property_verification={'status':'not-requested'}
                    if profile.get('build') and property_report is None:
                        property_verification={'status':'unverified','reason':'Không thu được getprop sau boot'}
                    if property_report is not None:
                        report_file=transaction.with_suffix('.properties.json')
                        property_report['profile_sha256']=plan['profile_sha256']
                        write_json(report_file,property_report)
                        property_verification={'status':property_report['status'],'scope':'adb-properties-only',
                            'report':str(report_file),'different':len(property_report['different']),
                            'unverified':len(property_report['unverified'])}
                        if property_report['different']:
                            keys=', '.join(c['key'] for c in property_report['different'][:8])
                            warnings.append({'action':'property-verification','error':'Property sau boot không khớp hồ sơ: '+keys})
                        if property_report['unverified']:
                            warnings.append({'action':'property-verification','error':'Chưa đọc được '+str(len(property_report['unverified']))+' property cần đối chiếu; xem báo cáo'})
                        if property_report['reference_gaps']:
                            self.adb.log('Phạm vi chưa đối chiếu vì hồ sơ không yêu cầu giá trị: '+', '.join(property_report['reference_gaps'])+'; xem báo cáo, không chứng nhận SoC model đích')
                        self.adb.log('Đối chiếu property sau boot: '+property_report['status']+' · '+str(report_file))
                        self.adb.log('Phạm vi kiểm tra: ADB property; chưa xác nhận API ứng dụng/native hoặc phần cứng model đích')
                    acceptance_summary=None
                    api_verification='not-requested'
                    if profile.get('build'):
                        from .quality import collect_native,assess,restore_evidence,save as save_acceptance
                        api_report=None;native=None;reboot_receipt=None
                        acceptance_dir=self.store.root/serial/'Acceptance'/job.id
                        if p.get('verify_after_change'):
                            from .change_plan import verification_summary
                            def measure(folder):
                                report=verify(self.adb,serial,self.probe,folder,profile)
                                return json.loads((Path(report)/'report.json').read_text(encoding='utf-8'))
                            checkpoint('post-boot-running',api_verification='unverified')
                            api_report=post_step('api-verification',lambda:measure(acceptance_dir/'app'))
                            if api_report:
                                api_verification=verification_summary(api_report)['status']
                            else:api_verification='unverified'
                            native=collect_native(self.adb,serial)
                            if p.get('verify_after_reboot'):
                                first_boot=native.get('readings',{}).get('boot_id')
                                self.adb.android(serial,reboot=True)
                                native_after=collect_native(self.adb,serial)
                                second_report=post_step('api-verification',lambda:measure(acceptance_dir/'app-after-reboot')) or {}
                                from .runtime_patch import payloads as runtime_payloads,ACTIVE
                                expected=hashlib.sha256(runtime_payloads(profile)[ACTIVE]).hexdigest()
                                observed=self.adb.shell(serial,'sha256sum /system/'+ACTIVE,check=False).split()
                                reboot_receipt={'boot_id_changed':bool(first_boot and native_after.get('readings',{}).get('boot_id') and first_boot!=native_after['readings']['boot_id']),
                                    'same_profile_generation':bool(observed and observed[0]==expected),
                                    'second_probe_matches':verification_summary(second_report)['status']=='verified',
                                    'first_boot_id':first_boot,'second_boot_id':native_after.get('readings',{}).get('boot_id')}
                                native=native_after
                                if second_report:api_report=second_report;api_verification=verification_summary(second_report)['status']
                        transition={key:boot_state.get(key) for key in ('readback_verified','manifest_written','feature_contract_verified','cleared_targets')}
                        acceptance=assess(profile,properties=property_report,probe=api_report,native=native,
                            before_native=before_native,transition=transition,reboot=reboot_receipt,
                            restore=restore_evidence(self.store.root/serial,serial,plan['profile_sha256']),profile_sha256=plan['profile_sha256'])
                        report_path=save_acceptance(acceptance_dir,acceptance)
                        from .quality import failure_summary
                        for line in failure_summary(acceptance):self.adb.log(line)
                        acceptance_summary={'status':acceptance['status'],'report':str(report_path),
                            'failed':acceptance['failed'],'pending':acceptance['pending'],'api_verification':api_verification}
                        from .quality import pending_details
                        acceptance_summary['pending_details']=pending_details(acceptance,api_report or {})
                        if acceptance['status']=='failed' or api_verification in ('verification-failed','verified-with-gaps','unverified'):
                            reason='Kiểm tra sau Change có mục không đạt' if acceptance['status']=='failed' else 'Phép đo sau Change còn mục yêu cầu chưa xác minh'
                            warnings.append({'action':'acceptance','error':reason+'; xem '+str(report_path)})
                        self.adb.log('Nghiệm thu 10 tiêu chí: '+acceptance['status']+' · '+str(report_path))
                    status='applied-with-warnings' if warnings else 'applied'
                    checkpoint(status,warnings=warnings,property_verification=property_verification,acceptance=acceptance_summary,api_verification=api_verification)
                    return {'snapshot': str(snapshot), 'session_backup':record.get('session_backup'),
                            'transaction':str(transaction), 'profile_sha256':plan['profile_sha256'],
                            'transport_serial':self.adb.transport(serial),
                            'status':status,'api_verification':api_verification,'warnings':warnings,'acceptance':acceptance_summary,
                            'property_verification':property_verification,
                            'profile_written':True,'android_ready':True,
                            **({'shared_snapshot_trial':dict(plan['shared_snapshot_trial'])}
                               if p.get('shared_snapshot') is True else {})}
                except Exception as exc:
                    failed_stage=record['stage']
                    checkpoint('applied-with-warnings' if record.get('android_ready') or record.get('boot_home_confirmed') else 'interrupted',
                               update_snapshot=bool(record.get('profile_written')),
                               failed_stage=failed_stage,error=str(exc),warnings=warnings)
                    if (record.get('android_ready') or record.get('boot_home_confirmed')) and isinstance(exc,(InfrastructureError,OSError)):
                        if warnings and warnings[-1]['action']=='api-verification':
                            raise InfrastructureError('Đã ghi thông tin; Probe chưa hoàn tất: '+str(exc)) from exc
                        raise InfrastructureError('Đã ghi thông tin và boot Android; kết nối sau boot bị gián đoạn: '+str(exc)) from exc
                    raise
            if job.action=='quality-check':
                if not self.probe:raise ValueError('Thiếu APK đo')
                if type(p.get('verify_after_reboot',False)) is not bool:raise ValueError('Tùy chọn reboot phải là boolean')
                from .quality import run_existing
                summary=run_existing(self.adb,serial,self.probe,self.store.root,
                    self.store.root/serial/'Acceptance'/job.id,transaction=p.get('transaction'),
                    reboot=p.get('verify_after_reboot',False),manual=p.get('manual_evidence'))
                reason='Có mục không đạt' if summary['status']=='failed' else 'Báo cáo còn mục chưa đo hoặc thiếu bằng chứng'
                warnings=[] if summary['status']=='accepted' else [{'action':'acceptance','error':reason+'; xem '+summary['report']}]
                return {'acceptance':summary,'report':summary['report'],'warnings':warnings,'transport_serial':self.adb.transport(serial)}
            if job.action == 'verify':
                if not self.probe: raise RuntimeError('Thiếu probe APK')
                from .quality import validation_target
                from .runtime_patch import ACTIVE
                current=self.adb.shell(serial,'sha256sum /system/'+ACTIVE,check=False).split()
                try:_,_,measured_profile,_=validation_target(self.store.root,serial,active_sha256=current[0] if current else '')
                except ValueError:measured_profile=None
                folder = verify(self.adb, serial, self.probe, self.store.root / serial / ('report-'+uuid.uuid4().hex[:12]),measured_profile)
                result = json.loads((folder/'report.json').read_text(encoding='utf-8'))
                if result['status'] != 'complete':
                    raise RuntimeError('Probe chưa hoàn tất: '+str(result['error'])+'; report: '+str(folder))
                return folder
            raise ValueError('Tác vụ không hỗ trợ')
        except Exception as exc:
            try:self.adb.log('STOP '+str(exc))
            except OSError:
                # Preserve the task exception if the log directory is full/locked.
                try:original_log('Không ghi được log STOP; lỗi tác vụ gốc: '+str(exc))
                except Exception:pass
            raise
        finally:
            self.adb.log = original_log
            for other in reversed(extra_leases):other.release()
            lease.release()
            lock.release()
