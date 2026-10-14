from __future__ import annotations
import threading
import json
import uuid
from pathlib import Path
from .adb import Adb
from .apps import Apps
from .partitions import Partitions
from .profile import load, randomize, validate
from .probe import verify
from .rom import Rom
from .storage import Store
from .locking import DeviceLease
from .adb import identifier, cpu_topology_count, DeviceError


class Service:
    def __init__(self, adb, root, probe=None, log=print):
        self.adb = Adb(Path(adb), log)
        self.store = Store(root)
        self.rom = Rom(self.adb, self.store)
        self.apps = Apps(self.adb, self.store, self.rom)
        self.partitions = Partitions(self.adb, self.store)
        self.probe = probe
        self.locks = {}
        self._mutex = threading.Lock()

    def execute(self, job):
        identifier(job.serial)
        with self._mutex:
            lock = self.locks.setdefault(job.serial, threading.Lock())
        if not lock.acquire(blocking=False):
            raise RuntimeError('Máy đã có giao dịch đang chạy')
        lease = DeviceLease.for_serial(job.serial)
        original_log = self.adb.log
        try:
            lease.acquire()
            logdir = self.store.root/'Logs'; logdir.mkdir(exist_ok=True)
            logfile = logdir/(job.serial+'-'+uuid.uuid4().hex[:12]+'.log')
            def persistent_log(message):
                with logfile.open('a', encoding='utf-8') as stream: stream.write(str(message)+'\n')
                original_log(message)
            self.adb.log = persistent_log
            self.adb.log('BEGIN '+job.action+' '+job.serial)
            p, serial = job.payload, job.serial
            if job.action in ('change', 'backup-change'):
                for checkpoint in (self.store.root/serial).glob('*.change-state.json'):
                    state = json.loads(checkpoint.read_text(encoding='utf-8'))
                    if state.get('stage') not in ('boot-home-verified', 'rolled-back', 'restored'):
                        raise RuntimeError('Giao dịch chưa kết thúc; restore snapshot trước: '+str(state.get('backup')))
            if job.action == 'install-apk':
                from .apk import install_apk
                return install_apk(self.adb,serial,p['apk'])
            if job.action == 'inspect': return self.adb.inspect(serial)
            if job.action == 'apps': return self.apps.list(serial)
            if job.action == 'profile-backup':
                result = self.rom.backup(serial)
                self.adb.android(serial)
                return result
            if job.action == 'profile-restore':
                result = self.rom.restore(serial, p['folder'])
                state_file = Path(p['folder']).with_name(Path(p['folder']).name+'.change-state.json')
                if state_file.exists():
                    from .storage import write_json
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
                profile = p['profile'] if isinstance(p['profile'], dict) else load(p['profile'])
                validate(profile)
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
                if self.probe is None:
                    raise RuntimeError('Thiếu probe APK; không ChangeInfo khi chưa thể kiểm chứng')
                self.adb.android(serial,reboot=False)
                before = verify(self.adb,serial,self.probe,self.store.root/serial/('report-before-'+uuid.uuid4().hex[:12]))
                before_result=json.loads((before/'report.json').read_text(encoding='utf-8'))
                if before_result['status']!='complete':
                    raise RuntimeError('Không đo được thông tin trước đổi; chưa ghi cấu hình. Báo cáo: '+str(before))
                if job.action == 'backup-change' and p.get('packages'):
                    self.apps.backup(serial, p['packages'], boot=False)
                snapshot = self.rom.apply(serial, profile)
                output = self.store.root / serial / ('report-'+uuid.uuid4().hex[:12])
                report = verify(self.adb, serial, self.probe, output, profile)
                result = json.loads((report/'report.json').read_text(encoding='utf-8'))
                from .reports import comparison
                comparison(before,report)
                if result['status'] != 'complete' or any(c['status'] == 'different' for c in result['checks']):
                    raise RuntimeError('Hồ sơ đã ghi/boot, kiểm chứng API chưa đạt. Snapshot: '+str(snapshot)+'; report: '+str(report))
                self.adb.android(serial,reboot=False)
                return {'snapshot': str(snapshot), 'before_report':str(before), 'report': str(report)}
            if job.action == 'verify':
                if not self.probe: raise RuntimeError('Thiếu probe APK')
                folder = verify(self.adb, serial, self.probe, self.store.root / serial / ('report-'+uuid.uuid4().hex[:12]))
                result = json.loads((folder/'report.json').read_text(encoding='utf-8'))
                if result['status'] != 'complete':
                    raise RuntimeError('Probe chưa hoàn tất: '+str(result['error'])+'; report: '+str(folder))
                return folder
            raise ValueError('Tác vụ không hỗ trợ')
        except Exception as exc:
            self.adb.log('STOP '+str(exc))
            raise
        finally:
            self.adb.log = original_log
            lease.release()
            lock.release()
