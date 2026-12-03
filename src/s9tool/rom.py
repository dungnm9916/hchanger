from __future__ import annotations
import hashlib
import json
import re
import tempfile
from pathlib import Path
from .adb import DeviceError, quote
from .profile import properties, validate
from .storage import sha256, write_json

from .rom_compatibility import BASE_HASHES as HASHES, match_components
CORE_TARGETS = ["Utils/PchangerExtra.properties", "etc/PchangerExtra.properties",
           "etc/PchangerIdentity.properties", "build.prop", "system_ext/etc/build.prop",
           "etc/HChangerRuntime/active.properties"]
from .managed_properties import TARGET as MANAGED_PROPERTIES
CORE_TARGETS.append(MANAGED_PROPERTIES)
from .pchanger_build import VENDOR_TARGETS
from .legacy_codec import LEGACY_NAMES, KERNEL_FILES
from .runtime_patch import BINARIES, CPU_FILES, BATTERY_FILES, THERMAL_FILES
from .vulkan_engine import TARGETS as VULKAN_TARGETS
TARGETS = CORE_TARGETS + list(VENDOR_TARGETS) + ['Utils/'+name for name in LEGACY_NAMES] + list(KERNEL_FILES.values()) + list(BINARIES) + list(CPU_FILES)
SHARED_SNAPSHOT = 'etc/HChangerRuntime/snapshot.properties'
# Writable when a profile emits them, but kept out of TARGETS: backup() with no
# explicit list snapshots every TARGETS entry and must not grow by 132 names.
PROJECTION_FILES = frozenset(BATTERY_FILES + THERMAL_FILES)


def valid_target(name):
    if name == SHARED_SNAPSHOT:return True
    if name in VULKAN_TARGETS:return True
    if name in TARGETS:return True
    if name in PROJECTION_FILES:return True
    if not isinstance(name,str) or not re.fullmatch(r'Utils/[A-Za-z0-9_.-]{1,128}',name):return False
    leaf=name.split('/')[-1]
    reserved={'CON','PRN','AUX','NUL',*(prefix+str(index) for prefix in ('COM','LPT') for index in range(1,10))}
    return not leaf.endswith('.') and leaf.split('.')[0].upper() not in reserved


def targets_for(profile, *, shared_snapshot=False):
    if type(shared_snapshot) is not bool:raise ValueError('Explicit snapshot mode boolean required')
    result = list(CORE_TARGETS)
    from .runtime_patch import payloads
    result.extend(name for name in payloads(profile) if name not in result)
    config = profile.get('pchanger', {})
    if config.get('main'):
        result.extend(('vendor/odm/etc/build.prop', 'vendor/vendor_dlkm/etc/build.prop'))
    if config.get('vendor') or config.get('ensure_rild'):
        result.append('vendor/build.prop')
    legacy=profile.get('legacy',{})
    if legacy.get('reset_utils'):
        result.extend('Utils/'+name for name in LEGACY_NAMES)
    else:result.extend('Utils/'+name for name in legacy.get('values',{}))
    result.extend(KERNEL_FILES[key] for key in legacy.get('kernel',{}))
    if profile.get('build'):
        result.extend(VENDOR_TARGETS)
        result.extend('Utils/'+name for name in LEGACY_NAMES)
        result.extend(KERNEL_FILES.values())
    elif profile.get('extended',{}).get('kernel.legacyEnabled')=='false' or (
        profile.get('extended',{}).get('kernel.enabled')=='false' and not legacy.get('kernel')):result.extend(KERNEL_FILES.values())
    if profile.get('extended',{}).get('gps.enabled')=='false':result.extend('Utils/'+name for name in ('lat','lon','realtime'))
    if shared_snapshot:result.append(SHARED_SNAPSHOT)
    return list(dict.fromkeys(result))


def remote_target(name):
    if not valid_target(name):
        raise ValueError('Target ngoài allowlist')
    return '/' + name if name.startswith('vendor/') else '/system_root/system/' + name


def target_path_check(name, *, allow_missing_parent=False):
    remote=remote_target(name)
    if allow_missing_parent and not name.startswith('etc/HChangerRuntime/'):
        raise ValueError('Chỉ thư mục runtime được phép chưa tồn tại')
    root='/vendor' if name.startswith('vendor/') else '/system_root/system'
    parent=str(Path(remote).parent).replace(chr(92),'/')
    command='set -e; test ! -L '+quote(remote)+'; p='+quote(parent)+'; '
    if allow_missing_parent:
        # TWRP readlink -f fails on a missing parent. Check the closest existing
        # ancestor before mkdir, rather than trusting/creating an unresolved path.
        command+=('while ! test -e "$p" && ! test -L "$p"; do '
                  'case "$p" in '+root+'/*) p=${p%/*} ;; *) exit 1 ;; esac; done; ')
    return command+('test -d "$p"; p=$(readlink -f "$p"); '
                    'case "$p" in '+root+'|'+root+'/*) ;; *) exit 1;; esac')


def selinux_context_check(path,label):
    if not re.fullmatch(r'[A-Za-z0-9_:]+',label):raise ValueError('SELinux context không hợp lệ')
    # BusyBox ls -Z prints permissions before the context; toybox can print
    # context first. Require the full context token, independent of its column.
    pattern='(^|[[:space:]])'+label+'([[:space:]]|$)'
    return 'ls -Zd '+quote(path)+' | grep -Eq '+quote(pattern)


def build_properties(text, values):
    # Android derives base ro.product fields from partition fields only when absent.
    mapping={f'ro.product.{"name" if key=="product" else key}':value for key,value in values.items()
             if key in ('brand','manufacturer','model','product','device')}
    if 'fingerprint' in values:mapping['ro.build.fingerprint']=values['fingerprint']
    for field,key in {'release':'ro.build.version.release','id':'ro.build.id','incremental':'ro.build.version.incremental',
                      'security_patch':'ro.build.version.security_patch'}.items():
        if field in values:mapping[key]=values[field]
    lines=[];seen=set()
    for line in text.splitlines():
        key=line.split('=',1)[0]
        match=re.fullmatch(r'ro\.product\.(?:(?:system|system_ext|product|vendor|odm|bootimage|vendor_dlkm)\.)?(brand|manufacturer|model|name|device)',key)
        field='product' if match and match[1]=='name' else match[1] if match else None
        if key in mapping:line=key+'='+mapping[key];seen.add(key)
        elif field in values:line=key+'='+values[field]
        elif 'fingerprint' in values and re.fullmatch(r'ro\.(?:system\.|system_ext\.|product\.|vendor\.|odm\.|bootimage\.|vendor_dlkm\.)?build\.fingerprint',key):
            line=key+'='+values['fingerprint']
        lines.append(line)
    for key,value in mapping.items():
        if key not in seen:lines.append(key+'='+value)
    return '\n'.join(lines)+'\n'


class Rom:
    def __init__(self, adb, store):
        self.adb, self.store = adb, store

    @staticmethod
    def inspect_compiled_projection(raw, *, snapshot_sha256, policy_sha256,
                                    artifact_sha256, rom_base_sha256,
                                    provider_policy_sha256, compiler_sha256):
        """Inspect exact V2 bytes only; never admits a writer or touches a device."""
        from .compiled_projection import inspect_v2
        inspected = inspect_v2(raw, snapshot_sha256=snapshot_sha256,
                               policy_sha256=policy_sha256,
                               artifact_sha256=artifact_sha256,
                               rom_base_sha256=rom_base_sha256,
                               provider_policy_sha256=provider_policy_sha256,
                               compiler_sha256=compiler_sha256)
        for target in inspected.targets:
            if not valid_target(target.path):
                raise ValueError('Compiled target outside current ROM allowlist: '+target.path)
        return inspected

    def mount(self, serial, *, restoring=(), shared_snapshot=False, allow_shared_restore=False):
        if type(shared_snapshot) is not bool:raise ValueError('Explicit snapshot mode boolean required')
        if type(allow_shared_restore) is not bool:raise ValueError('Explicit restore mode boolean required')
        restoring=set(restoring)
        if not restoring.issubset(BINARIES):
            raise ValueError('Chỉ snapshot đã kiểm tra mới được phục hồi thư viện runtime')
        self.adb.recovery(serial)
        self.adb.recovery_idle(serial)
        self.adb.shell(serial, "set -e; b=/dev/block/platform/11120000.ufs/by-name/SYSTEM; "
                       "test -b $b; mkdir -p /system_root; "
                       "if ! grep -q ' /system_root ' /proc/mounts; then mount -t ext4 -o rw $b /system_root; fi; "
                       "src=$(awk '$2==\"/system_root\" {print $1}' /proc/mounts); "
                       "test \"$(readlink -f $src)\" = \"$(readlink -f $b)\"; "
                       "mount -o remount,rw /system_root; "
                       "grep -q '^ro.build.version.sdk=32$' /system_root/system/build.prop")
        observed = {}
        for path, expected in HASHES.items():
            command="sha256sum " + quote("/system_root/system/" + path)
            raw=self.adb.shell(serial,command,check=False) if path in restoring else self.adb.shell(serial,command)
            actual=raw.split()[0] if raw.split() else ''
            from .runtime_patch import accepted_hashes
            if not shared_snapshot and not allow_shared_restore and path not in restoring and actual not in accepted_hashes(path, expected):
                raise DeviceError("ROM không khớp Extended: " + path)
            if path not in restoring:observed[path] = actual
        if shared_snapshot:
            # Central fixed-pair contract is supplied only after root qualification.
            # There is no unknown-hash, per-file mixing or caller-provided override.
            from .rom_compatibility import match_shared_snapshot_components
            contract = match_shared_snapshot_components(observed, restoring=restoring)
        else:
            contract = match_components(observed, restoring=restoring)
            if contract is None and allow_shared_restore:
                from .rom_compatibility import match_shared_snapshot_components
                contract = match_shared_snapshot_components(observed,restoring=restoring)
        if contract is None:
            raise DeviceError('ROM có bộ thư viện không đồng bộ; chưa ghi cấu hình/engine')
        from .rom_compatibility import is_shared_snapshot_contract
        if is_shared_snapshot_contract(contract):
            self.verify_shared_native_contract(serial,contract)
        self.adb.log('ROM tương thích: ' + contract)
        return contract

    def verify_shared_native_contract(self,serial,contract):
        from .rom_compatibility import shared_snapshot_native_hashes
        for target,expected in shared_snapshot_native_hashes(contract).items():
            raw=self.adb.shell(serial,'sha256sum '+quote('/system_root/system/'+target),check=False)
            actual=raw.split()[0] if isinstance(raw,str) and raw.split() else ''
            if actual!=expected:
                raise DeviceError('Thư viện GLES native không khớp engine Java của ROM; chưa ghi profile/engine: '+target)

    def mount_vendor(self, serial):
        self.adb.shell(serial, "set -e; b=/dev/block/platform/11120000.ufs/by-name/VENDOR; "
                       "test -b $b; mkdir -p /vendor; "
                       "if ! grep -q ' /vendor ' /proc/mounts; then mount -t ext4 -o rw $b /vendor; fi; "
                       "src=$(awk '$2==\"/vendor\" {print $1}' /proc/mounts); "
                       "test \"$(readlink -f $src)\" = \"$(readlink -f $b)\"; "
                       "mount -o remount,rw /vendor")

    def validate_target_path(self, serial, name, *, allow_missing_parent=False):
        self.adb.shell(serial,target_path_check(name,allow_missing_parent=allow_missing_parent))

    def backup(self, serial, mounted=False, targets=None, *, shared_snapshot=False):
        if type(shared_snapshot) is not bool:raise ValueError('Explicit snapshot mode boolean required')
        targets = list(TARGETS if targets is None else targets)
        if shared_snapshot and SHARED_SNAPSHOT not in targets:
            targets.append(SHARED_SNAPSHOT)
        if not targets or len(targets) != len(set(targets)) or not all(valid_target(name) for name in targets):
            raise ValueError('Danh sách target backup không hợp lệ')
        if set(targets).intersection(VULKAN_TARGETS) and not set(VULKAN_TARGETS).issubset(targets):
            raise ValueError('Backup Vulkan cần đủ hai thư viện')
        if not mounted:
            if shared_snapshot:self.mount(serial,shared_snapshot=True)
            else:self.mount(serial)
        if any(name.startswith('vendor/') for name in targets):
            self.mount_vendor(serial)
        folder, record = self.store.begin(serial, "profile", self.adb.inspect(serial))
        if shared_snapshot:record['shared_snapshot']=True
        record["targets"] = []
        for name in targets:
            remote = remote_target(name)
            if name==SHARED_SNAPSHOT:
                self.validate_target_path(serial,name,allow_missing_parent=True)
            exists = self.adb.shell(serial, "if test -f " + quote(remote) + "; then echo yes; fi") == "yes"
            entry = {"target": name, "exists": exists}
            if exists:
                self.validate_target_path(serial,name)
                local = folder / name
                self.adb.pull(serial, remote, local)
                entry["metadata"] = self.adb.shell(serial, "toybox stat -c '%u %g %a' " + quote(remote))
                labels = re.findall(r"u:object_r:[A-Za-z0-9_]+:s0(?::c\d+(?:,c\d+)*)?", self.adb.shell(serial, "ls -Zd " + quote(remote)))
                entry["label"] = labels[0] if len(labels) == 1 else ''
                if not re.fullmatch(r"\d+ \d+ [0-7]{3,4}", entry["metadata"]) or not re.fullmatch(
                        r"[A-Za-z0-9_:]+", entry["label"]):
                    raise DeviceError("Không đọc được metadata để rollback")
            record["targets"].append(entry)
        write_json(folder / "snapshot.json", record["targets"])
        self.store.finish(folder, record)
        return folder

    def align_region(self,serial,workflow):
        """Update only the ROM-facing locale/timezone, with a safety snapshot."""
        from .pchanger_build import with_region,rewrite,MAIN
        from .runtime_patch import ACTIVE
        values=with_region({'schema':1,'workflow':workflow}).get('pchanger',{}).get('main',{})
        if not values:return None
        self.mount(serial, allow_shared_restore=True)
        snapshot=self.backup(serial,mounted=True,targets=['build.prop','system_ext/etc/build.prop',ACTIVE])
        self.store.mark_internal(snapshot,'region-safety')
        entries=json.loads((snapshot/'snapshot.json').read_text(encoding='utf-8'))
        matched=set();payloads=[]
        for entry in entries:
            if not entry['exists'] or entry['target']==ACTIVE:continue
            original=(snapshot/entry['target']).read_bytes();text=original.decode('utf-8')
            for line in text.splitlines():
                if 'error' in line:continue
                for key in MAIN:
                    if key in line:matched.add(key);break
            changed=rewrite(text,values,primary=entry['target']=='build.prop').encode('utf-8')
            if changed!=original:payloads.append((entry,original,changed))
        if set(values)-matched:raise DeviceError('ROM thiếu trường quốc gia: '+', '.join(sorted(set(values)-matched)))
        path=snapshot.with_name(snapshot.name+'.change-state.json')
        record={'serial':serial,'operation':'region-sync','backup':str(snapshot),'requested':workflow}
        write_json(path,{**record,'stage':'writing'})
        try:
            for entry,original,changed in payloads:
                self.write_file(serial,entry['target'],changed,entry['metadata'],entry['label'])
            write_json(path,{**record,'stage':'written'})
        except Exception:
            try:
                for entry,original,changed in payloads:
                    self.write_file(serial,entry['target'],original,entry['metadata'],entry['label'])
                write_json(path,{**record,'stage':'rolled-back'})
            except Exception as rollback_error:
                write_json(path,{**record,'stage':'restore-required','error':str(rollback_error)})
            raise
        self.adb.android(serial)
        write_json(path,{**record,'stage':'boot-home-verified'})
        return str(snapshot)

    def write_file(self, serial, target, data, metadata="0 0 644", label="u:object_r:system_file:s0"):
        from .vulkan_engine import validate_file
        validate_file(target, data)
        if not valid_target(target):
            raise ValueError("Target ngoài allowlist")
        self.adb.log('Ghi + readback: '+target)
        uid, gid, mode = metadata.split()
        if not re.fullmatch(r"\d+ \d+ [0-7]{3,4}", metadata) or not re.fullmatch(r"[A-Za-z0-9_:]+", label):
            raise ValueError("Metadata không hợp lệ")
        remote = remote_target(target)
        if target.startswith('etc/HChangerRuntime/'):
            self.validate_target_path(serial,target,allow_missing_parent=True)
        else:self.validate_target_path(serial,target)
        expected = hashlib.sha256(data).hexdigest()
        directory_setup=''
        if target.startswith('etc/HChangerRuntime/'):
            parent=quote('/system_root/system/etc/HChangerRuntime')
            directory_setup=(f'test ! -L {parent}; mkdir -p {parent}; '
                f'chown 0:0 {parent}; chmod 755 {parent}; '
                f'chcon u:object_r:system_file:s0 {parent} >/tmp/s9tool-runtime-dir.log 2>&1 || true; '
                +selinux_context_check('/system_root/system/etc/HChangerRuntime','u:object_r:system_file:s0')+'; '
                f'test "$(toybox stat -c \'%u %g %a\' {parent})" = \'0 0 755\'; '
                +target_path_check(target)+'; ')
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "payload"
            path.write_bytes(data)
            self.adb.push(serial, path, "/tmp/s9tool-payload")
        self.adb.shell(serial, f"set -e; test $(sha256sum /tmp/s9tool-payload | cut -d' ' -f1) = {expected}; "
                       +directory_setup+
                       f"mkdir -p {quote(str(Path(remote).parent).replace(chr(92), '/'))}; "
                       f"cp /tmp/s9tool-payload {quote(remote + '.s9tool-new')}; "
                       f"chown {uid}:{gid} {quote(remote + '.s9tool-new')}; chmod {mode} {quote(remote + '.s9tool-new')}; "
                       f"chcon {quote(label)} {quote(remote + '.s9tool-new')} >/tmp/s9tool-chcon.log 2>&1 || true; "
                       +selinux_context_check(remote+'.s9tool-new',label)+'; '+
                       f"mv {quote(remote + '.s9tool-new')} {quote(remote)}; sync; "
                       f"test $(sha256sum {quote(remote)} | cut -d' ' -f1) = {expected}; "
                       f"test \"$(toybox stat -c '%u %g %a' {quote(remote)})\" = {quote(metadata)}")

    def restore(self, serial, folder, boot=True, track=True, *, shared_snapshot=False, expect_current=None):
        if type(shared_snapshot) is not bool:raise ValueError('Explicit snapshot mode boolean required')
        if expect_current is not None and (not isinstance(expect_current,dict) or not expect_current):
            raise ValueError('Kỳ vọng hoàn tác phải là danh sách tệp không rỗng')
        record = self.store.load(folder, serial, "profile")
        if json.loads((Path(folder)/'snapshot.json').read_text(encoding='utf-8')) != record['targets']:
            raise ValueError('Snapshot metadata không khớp manifest')
        if record.get('imported_from')=='pchanger-4.4':
            if shared_snapshot:raise DeviceError('Imported profile chưa có shared snapshot conversion; chưa ghi')
            return self.restore_imported(serial,folder,record,boot=boot,track=track)
        names = [entry['target'] for entry in record['targets']]
        if 'shared_snapshot' in record and type(record['shared_snapshot']) is not bool:
            raise ValueError('Invalid backup snapshot mode metadata')
        shared_snapshot=shared_snapshot or record.get('shared_snapshot',False) or SHARED_SNAPSHOT in names
        if len(names) != len(set(names)) or not all(valid_target(name) for name in names):
            raise ValueError('Snapshot target không hợp lệ hoặc trùng')
        snapshot_payloads={entry['target']:(Path(folder)/entry['target']).read_bytes()
                           for entry in record['targets'] if entry['exists']}
        from .vulkan_engine import validate_pair
        validate_pair(snapshot_payloads, targets=names)
        from .runtime_patch import PINNED
        from .rom_compatibility import (shared_snapshot_sets, shared_snapshot_hashes,
                                        is_shared_snapshot_contract)
        restore_cohorts=[(False,{name:values[index] for name,values in PINNED.items()})
                         for index in (0,1)]
        if shared_snapshot or any(name in PINNED for name in names):
            restore_cohorts.extend((True,shared_snapshot_hashes(contract))
                                   for contract,_ in shared_snapshot_sets())
        restoring={}
        runtime_restore_payloads={}
        for entry in record['targets']:
            name=entry['target']
            if name not in PINNED:continue
            if not entry['exists']:
                raise DeviceError('Snapshot không được yêu cầu xóa thư viện khởi động: '+name)
            data=snapshot_payloads[name]
            digest=hashlib.sha256(data).hexdigest()
            if not any(digest==pair[name] for _,pair in restore_cohorts):
                raise DeviceError('Thư viện trong snapshot khác engine đã hỗ trợ; chưa ghi: '+name)
            restoring[name]=digest
            runtime_restore_payloads[name]=data
        restore_matches=[snapshot_mode for snapshot_mode,pair in restore_cohorts
                         if restoring==pair] if restoring else []
        if restoring and not restore_matches:
            raise DeviceError('Snapshot cần đủ hai thư viện runtime cùng phiên bản; chưa ghi')
        mount_options={'shared_snapshot':True} if shared_snapshot else {}
        if restoring:
            if restore_matches[0]:
                mount_options={'shared_snapshot':True}
            contract=self.mount(serial,restoring=tuple(restoring),**mount_options)
            if restore_matches[0]:
                restored_contract=next(name for name,_ in shared_snapshot_sets()
                                       if restoring==shared_snapshot_hashes(name))
                self.verify_shared_native_contract(serial,restored_contract)
            # Both known old boot libraries restore the legacy consumer contract.
            shared_snapshot=restore_matches[0]
        else:
            if not shared_snapshot:mount_options['allow_shared_restore']=True
            contract=self.mount(serial,**mount_options)
            shared_snapshot=shared_snapshot or is_shared_snapshot_contract(contract)
        converted_snapshot=None
        conversion='NOT_REQUIRED'
        if shared_snapshot and SHARED_SNAPSHOT not in names:
            from .reboot_snapshot import compile_snapshot
            from .runtime_patch import ACTIVE
            required=('Utils/PchangerExtra.properties','etc/PchangerIdentity.properties',ACTIVE)
            if any(name not in snapshot_payloads for name in required):
                raise DeviceError('Backup cũ thiếu đủ ba config để phục hồi shared snapshot; chưa ghi')
            converted_snapshot=compile_snapshot({name:snapshot_payloads[name] for name in required})
            conversion='GENERATED_FROM_VERIFIED_LEGACY_CONFIGS'
        if any(name.startswith('vendor/') for name in names):
            self.mount_vendor(serial)
        if expect_current is not None:
            # Undo of a Change: refuse before any write unless the device still holds
            # exactly what that Change wrote (sha256) and lacks what it removed (None).
            for name,digest in expect_current.items():
                if not valid_target(name):raise ValueError('Target hoàn tác không hợp lệ: '+name)
                remote=quote(remote_target(name))
                if digest is None:
                    present=self.adb.shell(serial,'if test -e '+remote+' || test -L '+remote+'; then echo yes; fi')=='yes'
                    if present:raise DeviceError('Máy đã khác Change này (tệp đã xóa nay có lại); chưa ghi: '+name)
                    continue
                if not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('Hash hoàn tác không hợp lệ: '+name)
                try:self.adb.shell(serial,'test "$(sha256sum '+remote+' | cut -d\' \' -f1)" = '+quote(digest))
                except DeviceError as exc:
                    from .adb import InfrastructureError
                    if isinstance(exc,InfrastructureError):raise
                    raise DeviceError('Máy đã khác Change này; chưa ghi: '+name) from None
        # Restore-state is outside backup manifest integrity; use a sibling file.
        checkpoint = Path(folder).with_name(Path(folder).name + ".restore-state.json")
        write_json(checkpoint, {"serial": serial, "stage": "restoring"})
        # Restore the shared publication file only after all other restored inputs.
        def restore_entry(entry):
            name = entry["target"]
            if not valid_target(name):
                raise ValueError("Snapshot chứa target không hợp lệ")
            if entry["exists"]:
                data=snapshot_payloads[name]
                self.write_file(serial,name,data,entry['metadata'],entry['label'])
            else:
                remote=remote_target(name)
                if self.adb.shell(serial,'if test -e '+quote(remote)+' || test -L '+quote(remote)+'; then echo yes; fi')=='yes':
                    self.validate_target_path(serial,name)
                    self.adb.shell(serial, "rm -f " + quote(remote)+'; test ! -e '+quote(remote)+' && test ! -L '+quote(remote))
        for entry in record['targets']:
            if not shared_snapshot or entry['target']!=SHARED_SNAPSHOT:restore_entry(entry)
        # Snapshots created before runtime-1 cannot describe its derived view.
        # Disable it when restoring such a snapshot, otherwise old Build and a
        # new CPU/operator view would remain mixed after a successful Restore.
        from .runtime_patch import ACTIVE
        if ACTIVE not in names:
            remote=remote_target(ACTIVE)
            if self.adb.shell(serial,'if test -e '+quote(remote)+' || test -L '+quote(remote)+'; then echo yes; fi')=='yes':
                self.validate_target_path(serial,ACTIVE)
                self.adb.shell(serial,'rm -f '+quote(remote))
        if MANAGED_PROPERTIES not in names:
            remote=remote_target(MANAGED_PROPERTIES)
            if self.adb.shell(serial,'if test -e '+quote(remote)+' || test -L '+quote(remote)+'; then echo yes; fi')=='yes':
                self.validate_target_path(serial,MANAGED_PROPERTIES)
                self.adb.shell(serial,'rm -f '+quote(remote))
        if converted_snapshot is not None:
            self.write_file(serial,SHARED_SNAPSHOT,converted_snapshot)
        if shared_snapshot:
            for entry in record['targets']:
                if entry['target']==SHARED_SNAPSHOT:restore_entry(entry)
        restore_evidence={'serial':serial,'stage':'files-restored',
            'all_targets_readback_verified':True,'boot_verified':False,
            'backup_record_sha256':hashlib.sha256(json.dumps(record,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
            'backup_content_sha256':hashlib.sha256(json.dumps({'targets':record['targets'],'files':record.get('files')},sort_keys=True).encode()).hexdigest()}
        if shared_snapshot:
            restore_evidence['shared_snapshot_conversion']=conversion
            if converted_snapshot is not None:
                restore_evidence['shared_snapshot_sha256']=hashlib.sha256(converted_snapshot).hexdigest()
        for entry in record['targets']:
            remote=quote(remote_target(entry['target']))
            if entry['exists']:
                digest=hashlib.sha256(snapshot_payloads[entry['target']]).hexdigest()
                self.adb.shell(serial,'test "$(sha256sum '+remote+' | cut -d\' \' -f1)" = '+quote(digest))
            else:self.adb.shell(serial,'test ! -e '+remote+' && test ! -L '+remote)
        if converted_snapshot is not None:
            remote=quote(remote_target(SHARED_SNAPSHOT));digest=hashlib.sha256(converted_snapshot).hexdigest()
            self.adb.shell(serial,'test "$(sha256sum '+remote+' | cut -d\' \' -f1)" = '+quote(digest))
        from .restore_binding import identify
        binding=identify(self.store.root,serial,snapshot_payloads)
        if binding:
            restore_evidence['profile_sha256']=binding['profile_sha256']
            restore_evidence['profile_binding']=binding
        write_json(checkpoint, restore_evidence)
        if boot:
            self.adb.android(serial)
            restore_evidence.update(stage='boot-verified',boot_verified=True)
            write_json(checkpoint,restore_evidence)
        if track: self.store.restored(folder)
        restore_evidence.update(stage="complete")
        write_json(checkpoint, restore_evidence)

    def restore_imported(self,serial,folder,record,*,boot=True,track=True):
        """Restore the imported profile component with a native safety snapshot.

        Original Pchanger tar has no trustworthy SELinux inventory; preserve the
        target metadata instead of fabricating source labels. Data is not replayed.
        """
        if record.get('restore_scope')!='profile-only' or record.get('source_api')!='32':
            raise ValueError('Imported backup thiếu scope/API đã kiểm')
        entries=record['targets'];names=[item['target'] for item in entries]
        if len(names)!=len(set(names)) or not all(valid_target(name) for name in names):raise ValueError('Imported target không hợp lệ')
        from .runtime_patch import BINARIES
        if any(name in BINARIES or name.startswith('etc/HChangerRuntime/') for name in names):
            raise ValueError('Import Pchanger chỉ nhận profile gốc, không nhận thư viện engine/runtime')
        folder=Path(folder);state=folder.with_name(folder.name+'.restore-state.json')
        expected={item['path']:item['sha256'] for item in record['files']}
        payloads={item['target']:(folder/item['target']).read_bytes() for item in entries if item['exists']}
        if sum(map(len,payloads.values()))>64*1024**2 or any(hashlib.sha256(data).hexdigest()!=expected.get(name) for name,data in payloads.items()):
            raise ValueError('Imported payload đổi sau kiểm toàn vẹn; chưa ghi')
        if state.exists() and json.loads(state.read_text(encoding='utf-8')).get('stage') not in ('complete','rolled-back'):
            raise DeviceError('Imported restore đang gián đoạn; kiểm safety snapshot trước, không tự ghi lại')
        self.mount(serial, allow_shared_restore=True)
        listing=self.adb.shell(serial,'if test -d /system_root/system/Utils; then find /system_root/system/Utils -mindepth 1 -maxdepth 1 -print0; fi')
        if listing and not listing.endswith('\0'):raise DeviceError('Danh sách Utils bị cắt cụt; chưa ghi')
        extras=[]
        for path in listing.split('\0'):
            if not path:continue
            name=path.removeprefix('/system_root/system/')
            if not name.startswith('Utils/') or not valid_target(name):raise DeviceError('Utils có mục không thể sao lưu trước import restore')
            self.adb.shell(serial,'test -f '+quote(path)+' && test ! -L '+quote(path))
            if name not in names:extras.append(name)
        from .runtime_patch import ACTIVE
        if ACTIVE not in names and self.adb.shell(serial,'if test -f '+quote(remote_target(ACTIVE))+'; then echo yes; fi')=='yes':
            extras.append(ACTIVE)
        safety=self.backup(serial,mounted=True,targets=names+extras)
        self.store.mark_internal(safety,'import-restore-safety')
        originals=json.loads((safety/'snapshot.json').read_text(encoding='utf-8'))
        by_name={item['target']:item for item in originals}
        for item in entries:
            name=item['target'];current=by_name[name]
            if item['exists'] and name in ('build.prop','system_ext/etc/build.prop',*VENDOR_TARGETS) and not current['exists']:
                raise DeviceError('Máy đích thiếu build target nhập; chưa ghi: '+name)
        checkpoint={'serial':serial,'stage':'prepared','safety_snapshot':str(safety),'scope':'profile-only'}
        write_json(state,checkpoint)
        try:
            checkpoint['stage']='writing';write_json(state,checkpoint)
            for name in extras+[item['target'] for item in entries if not item['exists']]:
                if not by_name[name]['exists']:continue
                self.validate_target_path(serial,name)
                self.adb.shell(serial,'rm -f -- '+quote(remote_target(name)))
            for item in entries:
                if not item['exists']:continue
                name=item['target'];current=by_name[name]
                self.write_file(serial,name,payloads[name],
                    current.get('metadata','0 0 644'),current.get('label','u:object_r:system_file:s0'))
            checkpoint['stage']='files-restored';write_json(state,checkpoint)
        except Exception:
            try:
                self.restore(serial,safety,boot=False,track=False);checkpoint['stage']='rolled-back'
            except Exception as error:
                checkpoint.update(stage='restore-required',rollback_error=str(error))
            write_json(state,checkpoint);raise
        if boot:self.adb.android(serial)
        if track:self.store.restored(folder)
        checkpoint['stage']='complete';write_json(state,checkpoint)
        return {'scope':'profile-only','safety_snapshot':str(safety),'source_identity':'user-declared',
                'data_restored':False,'serial_seal_restored':False}

    def apply(self, serial, profile, before_boot=None, legacy_payloads=None, *, shared_snapshot=False):
        if type(shared_snapshot) is not bool:raise ValueError('Explicit snapshot mode boolean required')
        from .change_plan import plan_change
        plan = plan_change(profile)
        profile = plan['profile']
        shared_payload=None
        if shared_snapshot:
            from .reboot_snapshot import compile_profile_snapshot
            shared_payload=compile_profile_snapshot(profile)
            plan['targets'].append(SHARED_SNAPSHOT)
        if (plan['cleanup']['mode']!='none' or profile.get('cookies')) and before_boot is None:
            raise ValueError('Cleanup cần executor và xác nhận của Service; chưa ghi lên máy')
        if profile.get('legacy') and legacy_payloads is None:
            raise ValueError('Legacy cần codec preflight trước ADB; dùng Service')
        if shared_snapshot:self.mount(serial,shared_snapshot=True)
        else:self.mount(serial,allow_shared_restore=True)
        from .runtime_patch import require_installed
        if shared_snapshot:require_installed(self.adb, serial, profile, recovery=True,shared_snapshot=True)
        else:require_installed(self.adb, serial, profile, recovery=True)
        # Snapshot the complete flat Utils directory before the original reset.
        reset_targets=[]
        if profile.get('legacy',{}).get('reset_utils'):
            listing=self.adb.shell(serial,'if test -d /system_root/system/Utils; then find /system_root/system/Utils -mindepth 1 -maxdepth 1 -print0; fi')
            for remote in listing.split('\0'):
                if not remote:continue
                name=remote.removeprefix('/system_root/system/')
                if not name.startswith('Utils/') or not valid_target(name):raise DeviceError('Utils có mục không thể snapshot; chưa ghi')
                self.adb.shell(serial,'test -f '+quote(remote)+' && test ! -L '+quote(remote))
                reset_targets.append(name)
                if name not in plan['targets']:plan['targets'].append(name)
        # Projection files are only written when a profile emits them; one left by an
        # earlier Change would otherwise stay on /system. Snapshot it, then remove it.
        # Only the shared-snapshot core-oj (HChangerNio) consumes these files.
        stale_projection=[]
        runtime_dir=remote_target(SHARED_SNAPSHOT).rsplit('/',1)[0]
        listing=self.adb.shell(serial,'if test -d '+quote(runtime_dir)+'; then find '+quote(runtime_dir)+' -mindepth 1 -maxdepth 1 -print0; fi') if shared_snapshot else ''
        for remote in listing.split('\0'):
            name=remote.strip().removeprefix('/system_root/system/')
            if name in PROJECTION_FILES and name not in plan['targets'] and name not in stale_projection:
                stale_projection.append(name);plan['targets'].append(name)
        if shared_snapshot:backup = self.backup(serial, mounted=True, targets=plan['targets'],shared_snapshot=True)
        else:backup = self.backup(serial, mounted=True, targets=plan['targets'])
        self.store.mark_internal(backup,'change-snapshot')
        # Verify requested files are available before any profile write. Original
        # matching rules do not imply that a given ROM contains all five files.
        entries = json.loads((backup/'snapshot.json').read_text(encoding='utf-8'))
        build_targets=[name for name in plan['targets'] if name in ('build.prop','system_ext/etc/build.prop',*VENDOR_TARGETS)]
        missing = [e['target'] for e in entries if e['target'] in build_targets and not e['exists']]
        if missing:
            raise DeviceError('ROM thiếu target được yêu cầu; chưa ghi: ' + ', '.join(missing))
        # Build every payload and decode every source before the first write.
        from .pchanger_build import rewrite, MAIN, VENDOR
        config = profile.get('pchanger', {})
        from .managed_properties import load as load_managed,prepare as prepare_managed,record as record_managed,encode as encode_managed
        manifest_entry=next((e for e in entries if e['target']==MANAGED_PROPERTIES),None)
        managed=load_managed((backup/MANAGED_PROPERTIES).read_text(encoding='utf-8') if manifest_entry and manifest_entry['exists'] else None)
        reset_managed=bool(profile.get('build'))
        ext = {'schema':'1','revision':'s9tool',**profile.get('extended',{})}
        identity = {**profile.get('identity',{})}
        if profile.get('build',{}).get('model'): identity['model']=profile['build']['model']
        payloads = {CORE_TARGETS[0]: properties(ext), CORE_TARGETS[1]: properties(ext),
                    CORE_TARGETS[2]: properties({'schema':'1',**identity})}
        matches = {'main':set(),'vendor':set()}
        if profile.get('build') or config:
            for name in build_targets:
                original_text = (backup/name).read_text(encoding='utf-8',errors='strict')
                text=prepare_managed(original_text,managed['files'].get(name),reset_managed)
                prepared_text=text
                vendor = name == 'vendor/build.prop'; group = 'vendor' if vendor else 'main'
                if config:
                    if name=='build.prop' and '.PDA=' in config.get('main',{}):
                        matches['main'].add('.PDA=')
                    if name=='build.prop' and '.serialno2=' in config.get('main',{}) and 'ro.boot.serialno2' not in text:
                        matches['main'].add('.serialno2=')
                    for line in text.splitlines():
                        if 'error' in line: continue
                        for matcher in (VENDOR if vendor else MAIN):
                            if matcher in line:
                                matches[group].add(matcher);break
                if profile.get('build'):
                    text=build_properties(text,profile['build'])
                values=config.get(group,{})
                if values or (name=='build.prop' and config.get('ensure_ipv6')) or (vendor and config.get('ensure_rild')):
                    text=rewrite(text,values,vendor=vendor,primary=name=='build.prop',
                        ensure_ipv6=config.get('ensure_ipv6',False),ensure_rild=config.get('ensure_rild',False))
                from .profile_audit import model_properties
                text=model_properties(text,profile)
                record_managed(managed,name,original_text,prepared_text,text,reset_managed)
                payloads[name]=text.encode('utf-8')
        if legacy_payloads:
            expected={'Utils/'+key for key in profile.get('legacy',{}).get('values',{})} | {KERNEL_FILES[key] for key in profile.get('legacy',{}).get('kernel',{})}
            if set(legacy_payloads)!=expected:raise ValueError('Legacy payload không khớp profile')
            payloads.update(legacy_payloads)
        from .runtime_patch import payloads as runtime_payloads
        payloads[MANAGED_PROPERTIES]=encode_managed(managed)
        payloads.update(runtime_payloads(profile))
        if shared_snapshot:payloads[SHARED_SNAPSHOT]=shared_payload
        clear_managed=[]
        if profile.get('build'):
            requested_legacy={'Utils/'+name for name in profile.get('legacy',{}).get('values',{})}
            clear_managed.extend('Utils/'+name for name in LEGACY_NAMES if 'Utils/'+name not in requested_legacy)
        if profile.get('extended',{}).get('gps.enabled')=='false':
            clear_managed.extend('Utils/'+name for name in ('lat','lon','realtime') if name not in profile.get('legacy',{}).get('values',{}))
        if profile.get('build') or profile.get('extended',{}).get('kernel.legacyEnabled')=='false' or (
            profile.get('extended',{}).get('kernel.enabled')=='false' and not profile.get('legacy',{}).get('kernel')):
            requested_kernel={KERNEL_FILES[name] for name in profile.get('legacy',{}).get('kernel',{})}
            clear_managed.extend(name for name in KERNEL_FILES.values() if name not in requested_kernel)
        clear_managed.extend(name for name in stale_projection if name not in payloads)
        unmatched={}
        for group in ('main','vendor'):
            absent=set(config.get(group,{}))-matches[group]
            if absent:
                unmatched[group]=sorted(absent)
                if not config.get('randomize_build'):
                    raise DeviceError('ROM không có matcher '+group+'; chưa ghi: '+', '.join(sorted(absent)))
        state = backup.with_name(backup.name + ".change-state.json")
        base_state = {"serial": serial, "backup": str(backup), "profile": profile,
                      "profile_sha256": plan['profile_sha256'], 'unmatched_matchers':unmatched,
                      'payload_sha256':{name:hashlib.sha256(data).hexdigest() for name,data in payloads.items()},
                      'cleared_targets':clear_managed,'readback_verified':False,'verified_writes':0}
        if shared_snapshot:base_state['shared_snapshot']=True
        def checkpoint(stage, **extra):
            write_json(state, {**base_state, 'stage': stage, **extra})
        def record_write():
            base_state['verified_writes'] += 1
            checkpoint('writing')
        checkpoint('writing')
        try:
            for name in clear_managed:
                entry=next((e for e in entries if e['target']==name),None)
                if entry and entry['exists']:
                    self.validate_target_path(serial,name)
                    remote=quote(remote_target(name))
                    self.adb.shell(serial,'rm -f -- '+remote+'; test ! -e '+remote+' && test ! -L '+remote)
                    record_write()
            for name in reset_targets:
                remote=quote(remote_target(name))
                self.adb.shell(serial,'rm -f -- '+remote+'; test ! -e '+remote+' && test ! -L '+remote)
                record_write()
            for name,data in payloads.items():
                original=next(e for e in entries if e['target']==name)
                metadata=original.get('metadata','0 0 644');label=original.get('label','u:object_r:system_file:s0')
                if name.startswith('etc/HChangerRuntime/'):
                    metadata='0 0 644';label='u:object_r:system_file:s0'
                self.write_file(serial,name,data,metadata,label)
                record_write()
            base_state.update(readback_verified=True,manifest_written=MANAGED_PROPERTIES in payloads,
                              feature_contract_verified=True)
            checkpoint('written')
            if before_boot:
                before_boot(backup)
        except Exception:
            self.adb.log("Ghi lỗi; rollback về snapshot trước ChangeInfo")
            try:
                if shared_snapshot:self.restore(serial, backup, boot=False,shared_snapshot=True)
                else:self.restore(serial, backup, boot=False)
                checkpoint('rolled-back')
            except Exception as rollback_error:
                checkpoint('restore-required',error=str(rollback_error))
            raise
        # A boot failure retains a valid backup; never flash/write again automatically.
        if profile.get('cleanup',{}).get('mode')=='format-data':
            boot=self.adb.android(serial,allow_setup=True)
        else:boot=self.adb.android(serial)
        destination=boot.get('boot_destination','home') if isinstance(boot,dict) else 'home'
        checkpoint('boot-setup-ready' if destination=='setup-wizard' else 'boot-home-verified',boot_destination=destination)
        return backup
