from __future__ import annotations
import gzip
import re
import shutil
from pathlib import Path
from .adb import DeviceError, quote
from .storage import sha256, validate_tar, validate_twrp_tar, write_json
from .rom import Rom
from .twrp_result import EXTERNAL_STORAGE_WARNINGS, completed, verify_result

FLAGS = {"boot": "B", "system": "S", "data": "D", "recovery": "R"}
RAW = {"system": "SYSTEM", "vendor": "VENDOR", "efs": "EFS"}


def internal_twrp_backup(adb, serial, path, name):
    resolved = adb.shell(serial, 'readlink -f ' + quote(path)).strip()
    suffix = r'/TWRP/BACKUPS/[A-Za-z0-9_.-]+/' + re.escape(name)
    if re.fullmatch(r'/data/media(?:/[0-9]+)?' + suffix, resolved):
        return True
    if not re.fullmatch('/sdcard' + suffix, resolved):
        return False

    # S9 TWRP can bind /data/media/0 to /sdcard without a symlink.
    lines = adb.shell(serial, 'cat /proc/self/mountinfo').splitlines()
    mounts = [fields[2:5] for fields in map(str.split, lines) if len(fields) >= 5]
    data = [(device, root) for device, root, target in mounts if target == '/data']
    sdcard = [(device, root) for device, root, target in mounts if target == '/sdcard']
    nested = any(target.startswith('/sdcard/') and
                 (resolved == target or resolved.startswith(target + '/'))
                 for _, _, target in mounts)
    return (len(data) == len(sdcard) == 1 and data[0][1] == '/' and
            data[0][0] == sdcard[0][0] and bool(re.fullmatch(r'/media(?:/[0-9]+)?', sdcard[0][1])) and
            not nested)


class Partitions:
    def __init__(self, adb, store):
        self.adb, self.store = adb, store

    def physical_serial(self, serial):
        # The job keeps its Android logical serial across a verified USB
        # handover. Recovery can expose a different transport and boot serial.
        transport=self.adb.transport(serial)
        context=self.adb.transitions.get(serial,{})
        expected=context.get('identities',{}).get(transport,transport)
        value=self.adb.prop(serial,'ro.boot.serialno') or self.adb.prop(serial,'ro.serialno')
        if value!=expected:raise DeviceError('Serial trong recovery không khớp USB đã xác minh; dừng tác vụ phân vùng')
        return value

    @staticmethod
    def validate_contents(folder, record):
        folder=Path(folder)
        summary={}
        if not record.get('partitions'):raise ValueError('Backup không có phân vùng')
        for name,entry in record['partitions'].items():
            if name not in (*FLAGS,*RAW) or type(entry.get('bytes')) is not int or entry['bytes']<=0:
                raise ValueError('Metadata phân vùng không hợp lệ')
            if entry.get('method')=='raw-gzip-in-twrp':
                if name not in RAW:raise ValueError('Phân vùng không hỗ trợ image raw')
                size=0
                with gzip.open(folder/(name+'.img.gz'),'rb') as stream:
                    for chunk in iter(lambda:stream.read(1048576),b''):size+=len(chunk)
                if size!=entry['bytes']:raise ValueError('Image sai kích thước: '+name)
            elif entry.get('method')=='twrp':
                images=sorted(p for p in (folder/'twrp').glob(name+'.*.win*') if re.fullmatch(name+r'\.[^.]+\.win\d*',p.name))
                if not images:raise ValueError('Thiếu archive TWRP: '+name)
                if name in ('boot','recovery'):
                    if len(images)!=1 or images[0].stat().st_size!=entry['bytes']:
                        raise ValueError('Image Boot/Recovery sai kích thước')
                    with images[0].open('rb') as stream:
                        if stream.read(8)!=b'ANDROID!':raise ValueError('Image Boot/Recovery không có Android boot header')
                else:
                    stats={}
                    for image in images:validate_twrp_tar(image,name,stats=stats)
                    summary[name]=stats
            else:raise ValueError('Phương thức backup chưa hỗ trợ')
        return summary

    def discover(self, serial):
        self.adb.recovery(serial)
        fstab = self.adb.shell(serial, "cat /etc/recovery.fstab")
        rows = {}
        for name in dict.fromkeys((*FLAGS, *RAW)):
            candidates = [line for line in fstab.splitlines() if line.strip().startswith('/'+name+' ')]
            if not candidates:
                continue
            columns = candidates[0].split()
            blocks = [c for c in columns if c.startswith('/dev/block/')]
            if not blocks:
                continue
            block = blocks[0]
            # Never use hardcoded /dev/block/sdaN. Check detected fstab path.
            if not re.fullmatch(r"/dev/block/[A-Za-z0-9_./-]+", block):
                continue
            size = int(self.adb.shell(serial, "blockdev --getsize64 " + quote(block)))
            raw = name not in FLAGS or 'backup=0' in candidates[0]
            if raw and name not in RAW:
                continue
            rows[name] = {"block": block, "bytes": size, "fstab": candidates[0],
                          "method": "raw-gzip-in-twrp" if raw else "twrp"}
        return rows

    def backup(self, serial, selected, boot=True):
        if not selected or set(selected) - set((*FLAGS, *RAW)):
            raise ValueError("Chọn phân vùng được hỗ trợ")
        layout = self.discover(serial)
        if set(selected) - set(layout):
            raise DeviceError("TWRP không phát hiện đủ phân vùng đã chọn")
        Rom(self.adb, self.store).mount(serial,allow_shared_restore=True)
        folder, record = self.store.begin(serial, "partitions", self.adb.inspect(serial))
        try:
            record["partitions"] = {n: layout[n] for n in selected}
            record['partition_status']={n:'pending' for n in selected}
            record['physical_serial']=self.physical_serial(serial)
            record['source_api'] = '32'
            record['recovery_boot_id'] = self.adb.shell(serial, 'cat /proc/sys/kernel/random/boot_id')
            estimates = {n:layout[n]['bytes'] for n in selected}
            if 'data' in selected and layout['data']['method'] == 'twrp':
                self.adb.require_data(serial)
                fields = self.adb.shell(serial, 'df -Pk /data').splitlines()[-1].split()
                if len(fields) < 6 or not fields[2].isdigit():
                    raise DeviceError('Không đọc được dung lượng Data đang sử dụng')
                # Used filesystem blocks include media too: a conservative upper
                # estimate, while TWRP Data excludes shared storage from the archive.
                estimates['data'] = int(fields[2])*1024
            record['estimated_bytes'] = estimates
            write_json(folder/'manifest.json', record)
            write_json(folder/'partitions.json', record['partitions'])
            need = sum(estimates.values())
            if shutil.disk_usage(folder).free < need + 512*1024**2:
                raise DeviceError("PC không đủ dung lượng backup ước tính + 512 MB dự phòng")
            flags = ''.join(FLAGS[n] for n in selected if layout[n]['method'] == 'twrp')
            if flags:
                self.adb.require_data(serial)
                fields=self.adb.shell(serial,'df -Pk /sdcard').splitlines()[-1].split()
                native_need=sum(estimates[n] for n in selected if layout[n]['method']=='twrp')
                if len(fields)<6 or not fields[3].isdigit() or int(fields[3])*1024<native_need+128*1024**2:
                    raise DeviceError('Máy không đủ dung lượng lưu backup TWRP + 128 MB')
                name = "s9tool-" + folder.name
                before = self.adb.shell(serial, "cat /tmp/recovery.log", check=False)
                # Compression requested; digest generation stays enabled (no M flag).
                self.adb.log("TWRP backup: " + flags)
                self.adb.recovery_idle(serial)
                result = self.adb.shell(serial, "twrp backup " + flags + "O " + name, timeout=7200)
                after = self.adb.shell(serial, "cat /tmp/recovery.log")
                record['twrp_result']=verify_result(before,after,result,'BACKUP',data_backup=set(selected)=={'data'})
                paths = self.adb.shell(serial, "find /sdcard/TWRP/BACKUPS -type d -name " + quote(name)).splitlines()
                if len(paths) != 1 or not paths[0].startswith('/sdcard/TWRP/BACKUPS/'):
                    raise DeviceError("Không xác định thư mục TWRP backup")
                warnings = record['twrp_result']['ignored_warnings']
                if not set(warnings).isdisjoint(EXTERNAL_STORAGE_WARNINGS.values()):
                    if not internal_twrp_backup(self.adb, serial, paths[0], name):
                        raise DeviceError('TWRP báo lỗi gắn bộ nhớ ngoài và chưa xác minh bản sao nằm trên bộ nhớ trong')
                if warnings:
                    self.adb.log('TWRP Data có marker hoàn tất. Đang kiểm tra tệp sao lưu. Cảnh báo đã ghi: ' + ', '.join(warnings))
                self.adb.pull(serial, paths[0], folder / "twrp")
                record["twrp_name"] = name
                # Verify readable unencrypted tar streams (split tar spans joined).
                for partition in (n for n in selected if layout[n]['method'] == 'twrp'):
                    matches = sorted((folder / "twrp").glob(partition + ".*.win*"))
                    images = [p for p in matches if re.fullmatch(partition + r"\.[^.]+\.win\d*", p.name)]
                    if not images:
                        raise DeviceError("TWRP thiếu archive: " + partition)
                    if partition not in ("boot", "recovery"):
                        # Split .winNNN files can each be separate tar streams.
                        for image in images:
                            validate_twrp_tar(image, partition)
                    record['partition_status'][partition]='archive-verified'
                    write_json(folder/'manifest.json',record)
            for name in selected:
                if layout[name]['method'] == 'raw-gzip-in-twrp':
                    target = folder / (name + ".img.gz")
                    self.adb.log("Cold image backup trong TWRP: " + name)
                    self.adb.stream(serial, "set -e; dd if=" + quote(layout[name]["block"]) + " bs=1048576 2>/tmp/s9tool-dd.log | gzip -c", target)
                    size = 0
                    with gzip.open(target, 'rb') as stream:
                        for chunk in iter(lambda: stream.read(1048576), b''):
                            size += len(chunk)
                    if size != layout[name]["bytes"]:
                        raise DeviceError("Cold image sai kích thước")
                    record['partition_status'][name]='image-verified'
                    write_json(folder/'manifest.json',record)
            self.adb.pull(serial, "/tmp/recovery.log", folder / "recovery.log")
            write_json(folder/'partitions.json', record['partitions'])
            self.validate_contents(folder,record)
            if 'twrp_result' in record:record['twrp_result']['archive_validation']='passed'
            self.store.finish(folder, record)
            if boot:
                self.adb.android(serial)
            return folder
        except Exception as exc:
            record["error"]=str(exc)
            write_json(folder/"manifest.json",record)
            raise

    def preflight_restore(self,serial,folder,*,fresh_data=False):
        folder = Path(folder)
        import json
        state=folder.with_name(folder.name+'.restore-state.json')
        if state.exists():
            previous=json.loads(state.read_text(encoding='utf-8'))
            safe_staging=(previous.get('stage')=='staging' and previous.get('serial')==serial and previous.get('completed')==[])
            if previous.get('stage')!='complete' and not safe_staging:
                raise DeviceError('Restore phân vùng trước chưa kết thúc; không tự ghi lại. Kiểm tra journal hoặc chỉ xác minh khi đã ghi xong: '+str(state))
        record = self.store.load(folder, serial, "partitions")
        if json.loads((folder/'partitions.json').read_text(encoding='utf-8')) != record['partitions']:
            raise ValueError('Bố cục phân vùng không khớp metadata')
        contents=self.validate_contents(folder,record)  # Validate every archive before any reboot/write.
        if fresh_data and (set(record['partitions'])!={'data'} or record['partitions']['data']['method']!='twrp'):
            raise ValueError('Kiểm trước Format chỉ dành cho TWRP Data')
        layout = self.discover(serial)
        self.adb.recovery_idle(serial)
        physical=self.physical_serial(serial)
        if record.get('physical_serial',record['device'].get('serial'))!=physical:
            raise DeviceError('Backup phân vùng không thuộc máy vật lý này')
        for name, old in record["partitions"].items():
            if name not in (*FLAGS, *RAW) or name not in layout or old["bytes"] != layout[name]["bytes"] or old["block"] != layout[name]["block"] or old['method']!=layout[name]['method']:
                raise DeviceError("Bố cục phân vùng khác backup")
        if 'data' in record['partitions'] and 'system' not in record['partitions']:
            if record.get('source_api') != '32':
                raise DeviceError('Data backup thiếu phiên bản Android nguồn đã xác minh')
            Rom(self.adb, self.store).mount(serial,allow_shared_restore=True)
        self.adb.require_data(serial)
        stage_need=sum(p.stat().st_size for p in (folder/'twrp').glob('*') if p.is_file())
        stage_need+=max((old['bytes']+(folder/(n+'.img.gz')).stat().st_size for n,old in record['partitions'].items() if old['method']=='raw-gzip-in-twrp'),default=0)
        if fresh_data:
            # This is an upper-capacity check, not a promise about free space
            # after mkfs. The exact free-space check still runs after Format.
            data_need=contents.get('data',{}).get('estimated_allocated_bytes',0)
            if stage_need+data_need+128*1024**2>layout['data']['bytes']:
                raise DeviceError('Phân vùng đích không đủ dung lượng ước tính cho staging, dữ liệu Full Data và dự phòng; chưa Format Data')
            self.adb.log('Full Data preflight: đã kiểm máy vật lý, archive, bố cục và dung lượng ước tính trước Format')
            return record,layout,stage_need
        fields=self.adb.shell(serial,'df -Pk /sdcard').splitlines()[-1].split()
        if len(fields)<6 or not fields[3].isdigit() or int(fields[3])*1024 < stage_need+128*1024**2:
            raise DeviceError('Máy không đủ dung lượng staging + 128 MB; chưa ghi phân vùng')
        return record,layout,stage_need

    def restore(self, serial, folder, *, boot=True, track=True):
        folder=Path(folder)
        state = folder.with_name(folder.name + ".restore-state.json")
        record,layout,_=self.preflight_restore(serial,folder)
        checkpoint={'serial':serial,'partitions':list(record['partitions']),'completed':[]}
        write_json(state, {**checkpoint,'stage':'staging'})
        flags = ''.join(FLAGS[n] for n in record["partitions"] if record['partitions'][n]['method'] == 'twrp')
        if flags:
            remote = "/sdcard/s9tool-restore-" + folder.name
            self.adb.push(serial, folder / "twrp", remote)
            for p in (folder / "twrp").iterdir():
                if p.is_file():
                    actual = self.adb.shell(serial, "sha256sum " + quote(remote + '/' + p.name)).split()[0]
                    if actual != sha256(p):
                        raise DeviceError("TWRP restore staging sai hash")
            before = self.adb.shell(serial, "cat /tmp/recovery.log")
            self.adb.shell(serial, 'twrp set tw_skip_digest_check 0')
            self.adb.shell(serial, 'twrp set tw_force_digest_check 1')
            self.adb.recovery_idle(serial)
            write_json(state,{**checkpoint,'stage':'writing','current':flags})
            self.adb.log('Khôi phục phân vùng TWRP: '+flags)
            result = self.adb.shell(serial, "twrp restore " + quote(remote) + " " + flags, timeout=7200)
            after = self.adb.shell(serial, "cat /tmp/recovery.log")
            checkpoint['twrp_result']=verify_result(before,after,result,'RESTORE')
            checkpoint['twrp_result']['archive_validation']='passed-before-write'
            for name in ('boot', 'recovery'):
                image = folder/'twrp'/(name+'.emmc.win')
                if name in record['partitions'] and image.exists() and image.stat().st_size == layout[name]['bytes']:
                    actual = self.adb.shell(serial, 'sha256sum '+quote(layout[name]['block']), timeout=3600).split()[0]
                    if actual != sha256(image): raise DeviceError('Readback image TWRP khác backup: '+name)
            checkpoint['completed']=[n for n in record['partitions'] if record['partitions'][n]['method']=='twrp']
            write_json(state,{**checkpoint,'stage':'partition-written'})
        for name in record["partitions"]:
            if record['partitions'][name]['method'] == 'raw-gzip-in-twrp':
                remote = "/sdcard/s9tool-" + name + ".img.gz"
                self.adb.push(serial, folder / (name + ".img.gz"), remote)
                if self.adb.shell(serial, "sha256sum " + quote(remote)).split()[0] != sha256(folder / (name + ".img.gz")):
                    raise DeviceError("Raw staging sai hash")
                self.adb.recovery_idle(serial)
                self.adb.shell(serial, "twrp unmount " + name, check=False)
                if name == 'system':
                    self.adb.shell(serial, 'umount /system_root', check=False)
                if any(line.split()[1] in ('/'+name, '/'+name+'_root') for line in self.adb.shell(serial, "cat /proc/mounts").splitlines()):
                    raise DeviceError("Không ghi raw khi phân vùng còn mount")
                # Decompress first and verify size, so gzip truncation never starts dd.
                plain = "/sdcard/s9tool-" + name + ".img"
                self.adb.shell(serial, "gzip -dc " + quote(remote) + " > " + quote(plain), timeout=3600)
                if int(self.adb.shell(serial, "toybox stat -c %s " + quote(plain))) != layout[name]["bytes"]:
                    raise DeviceError("Raw staging sai kích thước")
                expected = self.adb.shell(serial, "sha256sum " + quote(plain)).split()[0]
                write_json(state,{**checkpoint,'stage':'writing','current':name})
                self.adb.log('Khôi phục phân vùng image: '+name)
                self.adb.shell(serial, "set -e; dd if=" + quote(plain) + " of=" + quote(layout[name]["block"]) + " bs=1048576; sync", timeout=3600)
                if self.adb.shell(serial, "sha256sum " + quote(layout[name]["block"]), timeout=3600).split()[0] != expected:
                    raise DeviceError("Raw readback sai hash; dừng và giữ TWRP")
                checkpoint['completed'].append(name)
                write_json(state,{**checkpoint,'stage':'partition-written'})
                self.adb.shell(serial,'rm -f '+quote(plain)+' '+quote(remote))
        write_json(state, {**checkpoint,'stage':'written'})
        if boot:self.adb.android(serial)
        if track:self.store.restored(folder)
        write_json(state, {**checkpoint,'stage':'complete'})

    def verify_restore(self, serial, folder):
        import json
        folder=Path(folder);self.store.load(folder,serial,'partitions')
        state_file=folder.with_name(folder.name+'.restore-state.json')
        state=json.loads(state_file.read_text(encoding='utf-8'))
        if state.get('serial')!=serial or state.get('stage') not in ('written','complete'):
            raise DeviceError('Phân vùng chưa ghi xong; không tự chạy lại phần ghi')
        self.adb.android(serial,reboot=False)
        if state['stage']!='complete':self.store.restored(folder)
        state['stage']='complete';write_json(state_file,state)
        return {'status':'home-verified','backup':str(folder),'partitions':state['partitions']}
