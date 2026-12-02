"""User-facing App/Gmail/Full Data sessions following Pchanger V/Ha/T.

Never call a Pchanger controller or execute commands copied from an archive.
Internal profile/Data snapshots remain usable but are hidden from the main table.
"""
from pathlib import Path
import copy,json,re,shutil,tarfile,tempfile,uuid
from .adb import DeviceError,quote
from .storage import sha256,write_json
from .rom import remote_target
from .session_archive import (MODES,SYSTEM_ROOTS,packages_for,roots_for,display_name,
                             member_name,validate_data,prepare_data)


def internal(folder,role):
    folder=Path(folder);path=folder/'manifest.json'
    m=json.loads(path.read_text(encoding='utf-8'));m.update(internal=True,role=role);write_json(path,m)


def restore_options(mode,install_apks=None,cleanup=None):
    """Validate and freeze post-restore work before backup/clear/extraction."""
    from .workflow import validate_workflow,preflight_apks
    if cleanup is not None:
        from .cleanup import validate_cleanup
        if (not isinstance(cleanup,dict) or mode!='Gmail' or cleanup.get('mode')!='gmail-apps'
                or cleanup.get('shared',False) or cleanup.get('relocate_google',False)):
            raise ValueError('Restore Gmail chỉ nhận cleanup app, không Format/đổi đường dẫn APK hoặc xóa bộ nhớ chung')
        validate_cleanup(cleanup)
    if install_apks is not None:
        if mode!='App':raise ValueError('Tự cài sau Restore chỉ dành cho bản sao App')
        validate_workflow({'install_apks':install_apks});preflight_apks({'install_apks':install_apks})
    return copy.deepcopy({'install_apks':install_apks,'cleanup':cleanup})


def options_digest(options):
    import hashlib
    return hashlib.sha256(json.dumps(options,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode('utf-8')).hexdigest()


class BackupSession:
    def __init__(self,adb,store,rom,partitions):
        self.adb=adb;self.store=store;self.rom=rom;self.partitions=partitions

    def _capture(self,serial,folder,roots):
        available=[]
        for root in roots:
            if self.adb.shell(serial,'if test -e '+quote('/'+root)+'; then echo yes; fi')=='yes':available.append(root)
        if not available:raise DeviceError('Không có dữ liệu trong phạm vi backup')
        remote='/data/backup/.hchanger-'+uuid.uuid4().hex+'.tar'
        self.adb.shell(serial,'test ! -L /data/backup && mkdir -p /data/backup')
        estimate=self.adb.shell(serial,'du -sk '+' '.join(quote('/'+r) for r in available))
        rows=estimate.splitlines()
        if not rows or any(not row.split() or not row.split()[0].isdigit() for row in rows):
            raise DeviceError('Không đọc được dung lượng dữ liệu cần backup')
        need=sum(int(row.split()[0])*1024 for row in rows)
        if shutil.disk_usage(folder).free<need*2+256*1024**2:raise DeviceError('PC thiếu dung lượng backup và đóng gói')
        free=self.adb.shell(serial,'df -Pk /data').splitlines()[-1].split()
        if len(free)<6 or not free[3].isdigit() or int(free[3])*1024<need+128*1024**2:
            raise DeviceError('Máy thiếu dung lượng tạo archive backup')
        try:
            self.adb.shell(serial,'tar -cpf '+quote(remote)+' -C / '+' '.join(quote(r) for r in available),timeout=7200)
            expected=self.adb.shell(serial,'sha256sum '+quote(remote)).split()[0]
            self.adb.pull(serial,remote,folder/'data.tar')
            if sha256(folder/'data.tar')!=expected:raise DeviceError('Archive backup truyền về PC sai SHA-256')
            validate_data(folder/'data.tar',roots)
        finally:
            try:self.adb.shell(serial,'rm -f -- '+quote(remote),check=False)
            except Exception:
                self.adb.log('Chưa dọn được archive backup tạm trên máy; kiểm tra kết nối. Không tự chạy lại Backup & Change.')
        return available

    def backup(self,serial,mode,packages,name,*,boot=False,private=False):
        name=display_name(name);selected=packages_for(mode,packages)
        if mode=='App' and selected:
            from .cleanup import validate_cleanup
            validate_cleanup({'mode':'apps','packages':selected,'shared':False})
        device=self.adb.inspect(serial)
        if not device.get('twrp') and device.get('api')!='32':raise DeviceError('Backup cần S9 Android API 32 hoặc TWRP')
        folder,record=self.store.begin(serial,'session',device)
        record.update(name=name,backup_mode=mode,packages=selected,internal=True,role='safety' if private else 'user-backup')
        write_json(folder/'manifest.json',record)
        try:
            self.adb.log('Đang tạo bản sao '+mode+' · '+serial)
            self.adb.recovery(serial);self.adb.require_data(serial)
            from .rom_compatibility import is_shared_snapshot_contract
            contract=self.rom.mount(serial,allow_shared_restore=True)
            snapshot=Path(self.rom.backup(serial,mounted=True,
                **({'shared_snapshot':True} if is_shared_snapshot_contract(contract) else {})));internal(snapshot,'session-profile')
            shutil.copytree(snapshot,folder/'profile');record['profile_backup']='profile'
            roots=roots_for(mode,packages)
            if mode!='Full Data':record['data_roots']=self._capture(serial,folder,roots)
            else:
                part=Path(self.partitions.backup(serial,['data'],boot=False));internal(part,'session-data')
                shutil.copytree(part,folder/'partitions');record['partition_backup']='partitions'
                with tarfile.open(folder/'full','w') as output:
                    for path in sorted((folder/'partitions/twrp').iterdir()):
                        if path.is_file():output.add(path,arcname='sdcard/data/'+path.name,recursive=False)
            # Pchanger's `file` combines identity and scoped data, not an APK list.
            with tarfile.open(folder/'file','w',format=tarfile.PAX_FORMAT) as output:
                directories=set()
                for entry in json.loads((folder/'profile/snapshot.json').read_text(encoding='utf-8')):
                    if entry['exists']:
                        source=folder/'profile'/entry['target'];member=remote_target(entry['target']).lstrip('/')
                        for parent in reversed(Path(member).parents):
                            parent=parent.as_posix()
                            if parent=='.' or parent in directories:continue
                            item=tarfile.TarInfo(parent);item.type=tarfile.DIRTYPE;item.mode=0o755;output.addfile(item);directories.add(parent)
                        item=output.gettarinfo(str(source),arcname=member)
                        uid,gid,mode_bits=entry['metadata'].split();item.uid=int(uid);item.gid=int(gid);item.mode=int(mode_bits,8)
                        with source.open('rb') as stream:output.addfile(item,stream)
                if (folder/'data.tar').exists():
                    with tarfile.open(folder/'data.tar') as data:
                        for item in data:output.addfile(item,data.extractfile(item) if item.isfile() else None)
            from .backup_table import write_note
            write_note(folder,record)
            record.update(internal=private,status='incomplete');self.store.finish(folder,record)
            self.adb.log('Bản sao đã hoàn tất · '+mode+' · '+serial)
            if boot:self.adb.android(serial)
            return folder
        except Exception as exc:
            record.update(status='incomplete',error=str(exc))
            if not device.get('twrp'):
                try:
                    if self.adb.inspect(serial).get('twrp'):
                        self.adb.recovery_idle(serial,archives=True)
                        self.adb.android(serial)
                        record['returned_android_after_failure']=True
                except Exception as recovery_error:
                    record['return_android_error']=str(recovery_error)
                    self.adb.log('Chưa đưa máy về Android sau lỗi backup; kiểm tra tác vụ TWRP và kết nối trước khi thử lại.')
            write_json(folder/'manifest.json',record);raise

    def preflight(self,serial,folder):
        folder=Path(folder);record=self.store.load(folder,serial,'session')
        from .session_archive import validate_session_record
        mode=validate_session_record(folder,record)
        self.store.load(folder/'profile',serial,'profile')
        if mode=='Full Data' and not record.get('legacy_full'):
            parts=self.store.load(folder/'partitions',serial,'partitions')
            if set(parts['partitions'])!={'data'}:raise ValueError('Full Data chỉ nhận phân vùng Data')
            self.partitions.validate_contents(folder/'partitions',parts)
        elif mode=='Full Data':
            from .storage import validate_twrp_tar
            images=[p for p in (folder/'full-data').iterdir() if re.fullmatch(r'data\.[a-z0-9_]+\.win(?:[0-9]{3})?',p.name)]
            if not images:raise ValueError('Backup Full Data thiếu archive TWRP')
            for image in images:validate_twrp_tar(image,'data')
        elif mode!='Full Data':validate_data(folder/'data.tar',roots_for(mode,record['packages']))
        return record

    def _write_data(self,serial,folder,record,checkpoint,before_write=None,*,verify_only=False):
        roots=roots_for(record['backup_mode'],record['packages'])
        marker=self.adb.shell(serial,'if test -f /sdcard/restore; then cat /sdcard/restore; else printf NoName; fi')
        with tempfile.TemporaryDirectory(prefix='hchanger-restore-') as td:
            staged=Path(td)/'restore.tar';prepare_data(folder/'data.tar',staged,roots,clear_marker='Clear' in marker)
            remote='/tmp/hchanger-restore-'+uuid.uuid4().hex+'.tar'
            self.adb.push(serial,staged,remote)
            if self.adb.shell(serial,'sha256sum '+quote(remote)).split()[0]!=sha256(staged):raise DeviceError('Restore staging sai SHA-256')
            if not verify_only:
                if before_write:before_write()
                checkpoint('writing-data')
                self.adb.shell(serial,'tar -xpf '+quote(remote)+' -C /',timeout=7200)
            else:checkpoint('checking-existing-data')
            # Validate restored regular-file contents independently of tar's exit code.
            with tarfile.open(staged) as archive:
                import hashlib
                lines=[]
                for item in archive:
                    if item.isfile():
                        with archive.extractfile(item) as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
                        lines.append(digest+'  /'+member_name(item.name))
            if lines:
                # Android sha256sum treats CR from Windows CRLF as part of the filename.
                inventory=Path(td)/'restored.sha256';inventory.write_bytes(('\n'.join(lines)+'\n').encode('utf-8'))
                self.adb.push(serial,inventory,remote+'.sha256')
                try:self.adb.shell(serial,'sha256sum -c '+quote(remote+'.sha256'),timeout=7200)
                except DeviceError as exc:
                    checkpoint('data-readback-failed',readback_error=str(exc))
                    raise DeviceError('Kiểm tra dữ liệu Restore thất bại sau khi giải nén. Chưa khôi phục Info hoặc khởi động Android. Chi tiết nằm trong journal session-restore; không tự chạy lại Restore.') from exc
            self.adb.shell(serial,'sync; rm -f -- '+quote(remote)+' '+quote(remote+'.sha256'))

    def restore(self,serial,folder,*,allow_format=False,install_apks=None,cleanup=None):
        folder=Path(folder);record=self.preflight(serial,folder);mode=record['backup_mode']
        if type(allow_format) is not bool:raise ValueError('Xác nhận Format Data cần boolean')
        options=restore_options(mode,install_apks,cleanup)
        install_apks,cleanup=options['install_apks'],options['cleanup']
        if mode=='App' and record['packages']:
            from .cleanup import validate_cleanup
            validate_cleanup({'mode':'apps','packages':record['packages'],'shared':False})
        if mode=='Full Data' and not allow_format:raise ValueError('Restore Full Data cần xác nhận Format Data trên giao diện')
        state=folder.with_name(folder.name+'.session-restore.json')
        if state.exists():
            previous=json.loads(state.read_text(encoding='utf-8'))
            safe_prewrite=(previous.get('mutation_started') is False
                and previous.get('stage') in ('preparing','safety-complete','target-state-saved','target-layout-validated','full-preflight-complete')
                and previous.get('serial')==serial
                and Path(previous.get('source','')).resolve()==folder.resolve())
            if previous.get('stage') not in ('complete','preflight-failed','rolled-back') and not safe_prewrite:
                raise DeviceError('Restore trước chưa hoàn tất; kiểm tra journal/safety backup, không tự chạy lại Format hoặc ghi dữ liệu: '+str(state))
            if safe_prewrite:self.adb.log('Phiên Restore trước dừng ở bước chuẩn bị, chưa thay dữ liệu; kiểm tra lại từ đầu · '+serial)
        report={'serial':serial,'source':str(folder.resolve()),'backup_mode':mode,'mutation_started':False,
                'restore_options':options,'restore_options_sha256':options_digest(options)}
        def checkpoint(stage,**kw):report.update(stage=stage,**kw);write_json(state,report)
        checkpoint('preparing')
        try:
            self.adb.android(serial,reboot=False)
            from .cleanup import automatic_public_key,restore_adb_access
            public_key=automatic_public_key(self.adb,self.store.root/'HostAdb') if mode=='Full Data' else None
            safety=self.backup(serial,mode,record['packages'],('Before Restore '+record['name'])[:128],private=True)
            checkpoint('safety-complete',safety_backup=str(safety))
            if cleanup and (cleanup.get('packages') or cleanup.get('uninstall')):
                extra=sorted(set(cleanup.get('packages',[])+cleanup.get('uninstall',[])))
                extra_safety=self.backup(serial,'App',extra,('Before Gmail cleanup '+record['name'])[:128],private=True)
                checkpoint('safety-complete',cleanup_safety_backup=str(extra_safety))
            self.adb.log('Đang khôi phục bản sao · '+mode+' · '+serial)
            from .restore_preserve import capture
            preserved=capture(self.adb,serial)
            checkpoint('target-state-saved',preserved_telephony=preserved)
            if mode=='Full Data':
                # Validate the current partition layout BEFORE formatting Data.
                live=self.partitions.discover(serial)
                part_folder=folder/'partitions'
                if record.get('legacy_full'):
                    if live.get('data',{}).get('method')!='twrp':raise DeviceError('Data đích không hỗ trợ TWRP tar; chưa Format')
                    part_folder,part_record=self.store.begin(serial,'partitions',self.adb.inspect(serial))
                    shutil.copytree(folder/'full-data',part_folder/'twrp')
                    part_record.update(internal=True,source_api='32',physical_serial=self.partitions.physical_serial(serial),partitions={'data':live['data']},layout_policy='current-target-layout; original Pchanger does not record source layout')
                    write_json(part_folder/'partitions.json',part_record['partitions']);self.store.finish(part_folder,part_record)
                    checkpoint('target-layout-validated',target_staging=str(part_folder),source_layout_verified=False)
                old=self.store.load(part_folder,serial,'partitions')['partitions']['data']
                if 'data' not in live or any(live['data'][k]!=old[k] for k in ('block','bytes','method')):
                    raise DeviceError('Bố cục Data không khớp; chưa Format Data')
                self.partitions.preflight_restore(serial,part_folder,fresh_data=True)
                checkpoint('full-preflight-complete',physical_identity_checked=True,archive_capacity_checked=True)
                from .cleanup import execute_cleanup
                checkpoint('format-data-starting',mutation_started=True)
                execute_cleanup(self.adb,serial,{'mode':'format-data','adb_public_key':public_key},'FORMAT-DATA '+serial,
                    lambda steps:checkpoint('format-data',cleanup_steps=steps))
                checkpoint('restoring-full-data')
                self.partitions.restore(serial,part_folder,boot=False,track=False)
                restore_adb_access(self.adb,serial,public_key,lambda steps:checkpoint('restore-adb',adb_steps=steps))
            else:
                # Pchanger resets app/system state before unpacking the stored session.
                from .cleanup import execute_cleanup
                config={'mode':'apps' if mode=='App' and record['packages'] else 'gmail-apps',
                        'packages':record['packages'] if mode=='App' else [],'shared':False}
                if config['mode']=='gmail-apps':config['relocate_google']=False
                if cleanup:config={**cleanup,'shared':False,'relocate_google':False}
                def clear_targets():
                    checkpoint('clearing-restore-targets',mutation_started=True)
                    if mode!='App' or record['packages']:
                        execute_cleanup(self.adb,serial,config,('CLEAR-APP' if config['mode']=='apps' else 'CLEAR-GMAIL')+' '+serial,
                            lambda steps:checkpoint('clear-restore',cleanup_steps=steps))
                    else:
                        # App mode still restores system state when the package list is empty.
                        from .cleanup import APP_SYSTEM,COMMON,rm_pattern
                        for target in APP_SYSTEM+COMMON:self.adb.shell(serial,rm_pattern(target))
                self._write_data(serial,folder,record,checkpoint,before_write=clear_targets)
            return self._complete_restore(serial,folder,record,safety,checkpoint,install_apks,cleanup,preserved)
        except Exception as exc:
            checkpoint('failed' if report.get('mutation_started') else 'preflight-failed',
                       failed_stage=report.get('stage'),error=str(exc));raise

    def _complete_restore(self,serial,folder,record,safety,checkpoint,install_apks=None,cleanup=None,preserved=None,completion_warnings=None):
        from .workflow import execute_workflow,workflow_warnings
        from .restore_preserve import restore,discard
        mode=record['backup_mode']
        restore(self.adb,serial,preserved)
        if preserved and preserved.get('status')=='saved':
            preserved={**preserved,'status':'restored'}
            checkpoint('target-state-restored',preserved_telephony=preserved)
            discard(self.adb,serial,preserved)
        checkpoint('restoring-info',mutation_started=True);self.rom.restore(serial,folder/'profile',boot=False,track=False)
        self.adb.shell(serial,'printf %s '+quote(record['name'])+' > /sdcard/restore; printf %s '+quote(str(folder))+' > /sdcard/restoreDir; sync')
        checkpoint('waiting-android');self.adb.android(serial)
        warnings=list(completion_warnings or [])+workflow_warnings(getattr(self.adb,'boot_settings',{}).get(serial,[]))
        # Device completion precedes bookkeeping. A PC history error must never
        # imply that another Clear/Restore is needed on already restored data.
        checkpoint('data-restored',data_restored=True,profile_restored=True,android_ready=True)
        try:
            self.store.restored(folder)
            updated=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
            from .backup_table import write_note
            write_note(folder,updated)
            checkpoint('history-recorded',history_recorded=True)
        except (OSError,ValueError) as exc:
            warnings.append({'action':'backup-history','error':str(exc)})
            checkpoint('history-warning',history_error=str(exc))
        if cleanup and cleanup.get('uninstall'):
            from .cleanup import execute_uninstall
            try:execute_uninstall(self.adb,serial,cleanup,lambda steps:checkpoint('post-restore-uninstall',uninstall_steps=steps))
            except Exception as exc:warnings.append({'action':'uninstall','error':str(exc)})
        if install_apks:
            self.adb.log('Đã khôi phục dữ liệu; đang cài APK / XAPK sau Restore App · '+serial)
            try:
                steps=execute_workflow(self.adb,serial,{'install_apks':install_apks},
                    lambda steps:checkpoint('post-restore-install',install_steps=steps),continue_on_error=True)
                warnings.extend(workflow_warnings(steps))
            except Exception as exc:
                warnings.append({'action':'install-apk','error':str(exc)})
                checkpoint('post-restore-install',install_error=str(exc))
        elif install_apks is not None:
            checkpoint('post-restore-install',install_steps=[{'action':'install-apk','status':'not-requested'}])
            self.adb.log('Không chọn APK / XAPK cài thêm; giữ APK đang cài và khôi phục dữ liệu trong bản sao.')
        checkpoint('complete',warnings=warnings)
        self.adb.log('Đã khôi phục dữ liệu, thông tin và khởi động Android · '+serial+
                     (' · còn bước cần xem lại' if warnings else ''))
        return {'folder':str(folder),'safety_backup':str(safety),'backup_mode':mode,
                'status':'restored-with-warnings' if warnings else 'restored','warnings':warnings,
                'data_restored':True,'profile_restored':True,'android_ready':True,'api_verification':'not-requested'}
