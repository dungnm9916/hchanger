from __future__ import annotations
import json
import os
import re
import shlex
import subprocess
import time
import uuid
import tempfile
from pathlib import Path
from typing import Callable


class DeviceError(RuntimeError):
    pass

class InfrastructureError(DeviceError):
    pass


class TransportError(InfrastructureError):
    """USB loss is tolerated only inside an explicitly requested boot wait."""
    pass


def quote(value: str) -> str:
    return shlex.quote(str(value))


def identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value):
        raise ValueError("Định danh không hợp lệ")
    return value


def package_name(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", value):
        raise ValueError("Tên package không hợp lệ")
    return value


def cpu_topology_count(possible):
    cpus=set()
    if not re.fullmatch(r'[0-9]+(?:-[0-9]+)?(?:,[0-9]+(?:-[0-9]+)?)*',possible.strip()):raise DeviceError('Không đọc được CPU topology vật lý')
    for segment in possible.strip().split(','):
        bounds=segment.split('-');first=int(bounds[0]);last=int(bounds[-1])
        if first>last or last>255:raise DeviceError('CPU topology không hợp lệ')
        cpus.update(range(first,last+1))
    return len(cpus)


class Adb:
    def __init__(self, executable: Path, log: Callable[[str], None] = print, *, usb_locator=None):
        self.exe = str(executable.resolve())
        self.log = log
        self.aliases = {}
        self.transitions = {}
        self.boot_settings = {}
        self.pchanger_keys = {}
        self.saved_serials = {}
        from .usb_identity import windows_usb_locations
        self.usb_locator = usb_locator or windows_usb_locations

    def usb_anchors(self,rows,*,windows=False):
        self.usb_lookup_error=''
        anchors={row['serial']:'adb:'+row['usb'] for row in rows if row.get('usb') and not windows}
        missing=[row['serial'] for row in rows if windows or not row.get('usb')]
        if missing:
            try:anchors.update(self.usb_locator(missing))
            except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
                self.usb_lookup_error=f'{type(exc).__name__}: {exc}'[:300]
        return anchors

    def run(self, args: list[str], serial: str | None = None, timeout=60,
            check=True, binary=False, resolve=True):
        if serial and resolve: serial=self.transport(serial)
        command = [self.exe] + (["-s", identifier(serial)] if serial else []) + args
        try:
            result = subprocess.run(command, capture_output=True, timeout=timeout,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise InfrastructureError('Lệnh ADB hết thời gian chờ; kiểm tra máy, không tự chạy lại phần ghi') from exc
        if check and result.returncode:
            error=(result.stderr+result.stdout).decode('utf-8','replace').lower()
            if re.search(r'device\b.*\bnot found',error) or any(s in error for s in ('device offline','device not found','no devices/emulators found','connection reset','error: closed')):
                raise TransportError(error)
            if any(s in error for s in ('cannot connect to daemon', 'failed to start daemon', 'cannot connect to server')):
                raise InfrastructureError(result.stderr.decode('utf-8', 'replace'))
            raise DeviceError(f"ADB exit {result.returncode}: " + result.stderr.decode("utf-8", "replace") + result.stdout.decode("utf-8", "replace") +
                              (" [" + ' '.join(args[:2]) + "]" if not result.stderr and not result.stdout else ''))
        return result.stdout if binary else result.stdout.decode("utf-8", "replace").strip()

    def transport(self,logical):
        context=self.transitions.get(logical)
        if not context:return self.aliases.get(logical,logical)
        rows=[row for row in self.devices() if row['state'] in ('device','recovery')]
        candidates=[row for row in rows if row['serial'] in context['allowed']
                    and (not context.get('usb') or row.get('usb')==context['usb'])]
        verified=[]
        for row in candidates:
            try:physical=self.run(['shell','getprop ro.boot.serialno'],row['serial'],resolve=False)
            except TransportError:continue
            if physical==context.get('identities',{}).get(row['serial'],context['physical_serial']):verified.append(row['serial'])
        if len(verified)>1:raise DeviceError('Nhiều transport cùng nhận dạng vật lý; không chọn máy thay')
        if not verified:
            mode=context.get('handover')
            anchor=context.get('usb_anchor')
            seen=', '.join(row['serial']+' ('+row['state']+')' for row in rows) or 'chưa thấy ADB'
            if not mode:raise TransportError('Chưa thấy đúng máy ở serial đã xác minh; hiện có: '+seen)
            boot=context.get('boot_serial')
            # A captured original serial survives changed Android properties and
            # Windows-specific port enumeration; never use a sole unknown phone.
            matches=[row for row in rows if boot and
                     ((mode=='recovery' and row['serial']==boot) or
                      (mode=='android' and row['state']=='device' and row['serial'] in context['allowed']))]
            by_boot=bool(matches)
            if not matches:
                if boot:raise TransportError('Serial gốc '+boot+' chưa nối lại; hiện có: '+seen)
                if not anchor:raise TransportError('Chưa thấy serial ADB gốc đã lưu; không tự chọn điện thoại khác; hiện có: '+seen)
                locations=self.usb_anchors(rows,windows=anchor.startswith('windows:'))
                matches=[row for row in rows if locations.get(row['serial'])==anchor]
                if not matches:
                    observed=', '.join(row['serial']+'='+locations.get(row['serial'],'không đọc được cổng') for row in rows) or 'chưa có thiết bị'
                    detail=f'; cổng nguồn: {anchor}; cổng hiện tại: {observed}'
                    if self.usb_lookup_error:detail+='; lỗi đọc USB: '+self.usb_lookup_error
                    raise TransportError('Chưa thấy điện thoại trở lại đúng cổng USB nguồn; hiện có: '+seen+detail)
            if len(matches)>1:raise DeviceError('Nhiều kết nối ADB cùng nhận dạng nguồn; chưa chọn thiết bị')
            candidate=matches[0]['serial']
            # Independent, read-only inspection: no alias lookup or reboot here.
            reader=Adb(Path(self.exe),self.log,usb_locator=self.usb_locator)
            state=reader.inspect(candidate)
            if mode=='recovery' and not state['twrp']:raise TransportError('Máy nối lại chưa vào TWRP')
            if mode=='android' and (state['twrp'] or state['api']!='32'):
                raise TransportError('Máy nối lại chưa vào Android tương thích')
            physical=identifier(state['physical_serial'])
            if boot:
                target_boot=reader.boot_serial(candidate)
                if ((mode=='recovery' and (state['physical_serial']!=boot or (target_boot and target_boot!=boot)))
                        or (mode=='android' and target_boot!=boot)):
                    raise TransportError('Serial gốc của máy nối lại không khớp máy trước reboot; chưa ghi')
            old=self.aliases.get(logical,logical)
            context['allowed'].add(candidate)
            context.setdefault('identities',{})[candidate]=physical
            if state['twrp']:context['boot_serial']=physical
            verified=[candidate]
            context['usb']=matches[0].get('usb')
            proof='serial ADB gốc' if by_boot else 'đúng cổng USB'
            self.log(f'{old} → {candidate}: đã nối lại theo {proof}, xác minh S9/{"TWRP" if state["twrp"] else "Android"}')
        self.aliases[logical]=verified[0]
        return verified[0]

    def boot_serial(self,transport):
        """Capture the original ADB identity even when Android hides cmdline."""
        # Pchanger keeps the recovery serial here even when both Android
        # serial properties have been replaced by the current profile.
        saved=self.run(['shell','getprop ro.pchanger.android'],transport,timeout=8,check=False,resolve=False)
        self.saved_serials[transport]=saved
        if saved and (not re.fullmatch(r'[A-Za-z0-9_.-]{6,128}',saved)
                      or saved.lower() in ('unknown','null','none')):
            raise DeviceError('ro.pchanger.android không chứa serial gốc hợp lệ; chưa reboot hoặc ghi')
        output=self.run(['shell','head -c 4096 /proc/cmdline'],transport,timeout=8,check=False,resolve=False)
        values=re.findall(r'(?:^|\s)androidboot\.serialno=([^\s]+)',output)
        if len(values)==1 and re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',values[0]) and values[0].lower() not in ('unknown','null','none'):
            if saved and saved!=values[0]:raise DeviceError('ro.pchanger.android khác serial kernel; chưa chọn máy')
            return values[0]
        if values:
            if saved:raise DeviceError('Serial kernel không hợp lệ hoặc mơ hồ; chưa chọn máy')
            return None
        if saved:return saved
        # ro.serialno is init's ADB identity, separate from the profile's
        # ro.boot.serialno/ro.boot.serialno2. Never adopt a recovery by count.
        original=self.run(['shell','getprop ro.serialno'],transport,timeout=8,check=False,resolve=False)
        if re.fullmatch(r'[A-Za-z0-9_.-]{6,128}',original) and original.lower() not in ('unknown','null','none'):
            return original
        return None

    def pchanger_identity(self,serial):
        if serial not in self.pchanger_keys:
            from .legacy_codec import LegacyCodec,bundled_config
            self.pchanger_keys[serial]=LegacyCodec(**bundled_config()).identity(serial)
        return dict(self.pchanger_keys[serial])

    def bind_verified(self,logical,transport,physical_serial):
        identifier(logical);identifier(transport);identifier(physical_serial)
        rows=[row for row in self.devices() if row['serial']==transport and row['state'] in ('device','recovery')]
        if len(rows)!=1:raise DeviceError('Transport không sẵn sàng để xác minh máy nguồn')
        physical=self.run(['shell','getprop ro.boot.serialno'],transport,resolve=False)
        if physical!=physical_serial:raise DeviceError('Nhận dạng vật lý không khớp máy nguồn; chưa ghi')
        self.aliases[logical]=transport
        previous=next((c.get('boot_serial') for c in self.transitions.values()
                       if transport in c['allowed'] and c.get('boot_serial')),None)
        original=self.boot_serial(transport) or previous
        key=self.pchanger_identity(original)['key'] if original and self.saved_serials.get(transport)==original else None
        if original:self.log(f'{transport}: đã lưu serial ADB gốc {original} trước reboot')
        if key:self.log(f'{transport}: key Pchanger {key} · serial recovery gốc {original}')
        self.transitions[logical]={'physical_serial':physical,'usb':rows[0].get('usb'),
                                   'allowed':{logical,transport,physical},'requested_transport':transport,
                                   'identities':{transport:physical},
                                   'usb_anchor':self.usb_anchors(rows).get(transport),
                                   'boot_serial':original,'device_key':key}
        return self.transitions[logical]

    def prepare_transition(self,serial,expected):
        identifier(expected)
        transport=self.transport(serial)
        physical=self.run(['shell','getprop ro.boot.serialno'],transport,resolve=False)
        identifier(physical)
        if not physical:raise DeviceError('Không đọc được serial vật lý; chưa đổi serial')
        context=self.bind_verified(physical,transport,physical)
        if any(row['serial']==expected and row['serial']!=transport for row in self.devices()):
            raise DeviceError('Serial đích đang thuộc transport khác; chưa ghi')
        context['allowed'].add(expected)
        return physical,context

    def expect_transport(self,logical,expected):
        identifier(expected)
        if logical not in self.transitions:raise DeviceError('Thiếu binding vật lý cho serial mới')
        self.transitions[logical]['allowed'].add(expected)

    def shell(self, serial, command, timeout=60, check=True):
        return self.run(["shell", command], serial, timeout, check)

    def devices(self):
        devices = []
        for line in self.run(["devices", "-l"]).splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and not parts[0].startswith(('emulator-', 'adb-')) and ':' not in parts[0] and '._tcp' not in parts[0]:
                devices.append({"serial": parts[0], "state": parts[1],
                                **dict(p.split(":", 1) for p in parts[2:] if ":" in p)})
        return devices

    def prop(self, serial, name):
        return self.shell(serial, "getprop " + quote(name))

    def inspect(self, serial):
        transport=self.transport(serial)
        row = next((d for d in self.devices() if d["serial"] == transport), None)
        if row is None or row["state"] not in ("device", "recovery"):
            raise DeviceError("Máy chưa kết nối/ủy quyền: " + serial)
        from .device_identity import (IDENTITY_PROPERTIES, KERNEL_IDENTITY_COMMAND,
            identify_s9, rom_identity_candidate, rom_identity_command)
        properties={name:self.prop(serial,name) for name in IDENTITY_PROPERTIES}
        twrp = properties['ro.twrp.version']
        if not twrp and (row['state']=='recovery' or properties.get('ro.bootmode')=='recovery'):
            tools=self.shell(serial,'command -v twrp && command -v sha256sum',timeout=8,check=False).splitlines()
            if (len(tools)==2 and tools[0].strip().startswith('/') and tools[0].strip().endswith('/twrp')
                    and tools[1].strip().startswith('/') and tools[1].strip().endswith('/sha256sum')):
                twrp='unknown-version'
        code = properties['ro.product.device'] if twrp else properties['ro.product.vendor.device']
        bootloader = properties['ro.bootloader'] or properties['ro.boot.bootloader']
        supported,reason=identify_s9(properties)
        receipt=''
        kernel=''
        if not supported:
            try:
                kernel=self.shell(serial,KERNEL_IDENTITY_COMMAND,timeout=8,check=False)
            except InfrastructureError:
                raise
            except DeviceError:
                kernel=''
            supported,reason=identify_s9(properties,kernel)
        if not supported and rom_identity_candidate(properties):
            try:
                receipt=self.shell(serial,rom_identity_command(),timeout=12,check=False)
            except InfrastructureError:
                raise
            except DeviceError:
                receipt=''
            supported,reason=identify_s9(properties,kernel,receipt)
        if not supported:
            raise DeviceError("Chỉ hỗ trợ S9 Exynos starlte. " + reason)
        from .rom_compatibility import parse_identity_receipt,parse_shared_snapshot_receipt
        return {"serial": serial, "transport_serial":transport, "physical_serial":self.prop(serial,'ro.boot.serialno'), "device": code, "twrp": twrp,
                'support_reason':reason,'rom_contract':(parse_identity_receipt(receipt) or parse_shared_snapshot_receipt(receipt)) if receipt else None,
                "api": self.prop(serial, "ro.build.version.sdk"),
                "fingerprint": self.prop(serial, "ro.build.fingerprint"), "bootloader": bootloader}

    def recovery(self, serial, timeout=180):
        initial=self.inspect(serial)
        context=self.transitions.get(serial)
        last_error='Chưa thấy TWRP';notice=time.monotonic()+30
        try:
            if not initial.get('twrp'):
                if context:context['handover']='recovery'
                self.log(f"{serial}: reboot TWRP")
                self.run(["reboot", "recovery"], serial)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    state = self.inspect(serial)
                    if state["twrp"]:
                        self.shell(serial, "command -v twrp && command -v sha256sum")
                        return state
                    last_error='ADB đã kết nối nhưng chưa xác nhận được TWRP và bộ lệnh recovery'
                except TransportError as exc:
                    last_error=str(exc)
                except InfrastructureError:
                    raise
                except (DeviceError, subprocess.TimeoutExpired) as exc:
                    last_error=str(exc)
                if time.monotonic()>=notice:
                    self.log(f'{serial}: chờ kết nối TWRP · '+last_error[:450]);notice=time.monotonic()+30
                time.sleep(2)
            raise DeviceError(f"TWRP không sẵn sàng sau {timeout} giây. "+last_error[:500]+'. Kiểm tra màn hình máy và driver USB recovery.')
        finally:
            if context:context.pop('handover',None)

    def recovery_idle(self,serial,*,archives=False):
        processes=self.shell(serial,'ps')
        if re.search(r'twrp install|/tmp/updater|update-binary\.elixir',processes):
            raise DeviceError('TWRP đang cài ZIP; dừng trước khi ghi hoặc xóa dữ liệu')
        if archives and re.search(r'twrp (?:backup|restore)|(?:^|\s)(?:\S*/)?(?:tar|dd|gzip|pigz)(?:\s|$)',processes):
            raise DeviceError('TWRP còn tác vụ sao lưu/ghi dữ liệu; chưa tự khởi động Android')

    def android(self, serial, timeout=900, reboot=True,allow_setup=False):
        self.log(f"{serial}: {'reboot' if reboot else 'chờ'} Android")
        context=self.transitions.get(serial)
        if context and reboot:context['handover']='android'
        try:
            started=time.monotonic()
            # Every Android-returning flow shares provisioning, including
            # restore, backup, runtime updates and an ordinary Change.
            state=self._wait_android(serial,timeout,reboot,True)
            from .android_setup import finish_setup
            finish_setup(self,serial)
            if isinstance(state,dict) and state.get('boot_destination')=='setup-wizard':
                remaining=max(1,timeout-int(time.monotonic()-started))
                state=self._wait_android(serial,remaining,False,False)
            from .android_setup import sync_rom_settings
            self.boot_settings[serial]=sync_rom_settings(self,serial)
            failed=[step['action'] for step in self.boot_settings[serial] if step.get('status')=='failed']
            if failed:self.log('Android đã vào Home; thiết lập sau boot chưa hoàn tất: '+', '.join(failed))
            return state
        finally:
            if context:context.pop('handover',None)

    def _wait_android(self, serial, timeout, reboot,allow_setup=False):
        if reboot:self.run(["reboot"], serial)
        deadline = time.monotonic() + timeout
        stable = 0
        notice = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if (not self.prop(serial, "ro.twrp.version") and
                        self.prop(serial, "sys.boot_completed") == "1" and
                        self.prop(serial, "init.svc.bootanim") == "stopped"):
                    self.shell(serial, "input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard; input keyevent KEYCODE_HOME")
                    windows = self.shell(serial, "dumpsys window")
                    resumed = self.shell(serial, "dumpsys activity activities")
                    ok = re.search(r"mCurrentFocus=.*(?:launcher|Launcher)", windows) or re.search(
                        r"(?:mResumedActivity|topResumedActivity).*?(?:launcher|Launcher)", resumed)
                    if not ok and 'showing=false' in windows:
                        ok = re.search(r'mFocusedApp=.*(?:launcher|Launcher)', windows)
                    setup=allow_setup and re.search(
                        r'(?:mCurrentFocus|mFocusedApp|mResumedActivity|topResumedActivity)[^\n]*\b'
                        r'(?:com\.google\.android\.(?:pixel\.)?setupwizard|com\.sec\.android\.app\.SecSetupWizard|com\.android\.(?:setupwizard|provision))/',
                        windows+'\n'+resumed)
                    destination='setup-wizard' if not ok and setup else 'home'
                    ok=ok or setup
                    stable = stable + 1 if ok else 0
                    if stable >= 3:
                        state=self.inspect(serial)
                        return {**state,'boot_destination':destination} if destination=='setup-wizard' else state
            except TransportError:
                stable=0
            except InfrastructureError:
                raise
            except (DeviceError, subprocess.TimeoutExpired):
                stable = 0
            if time.monotonic() >= notice:
                self.log(f'{serial}: đang chờ boot/Home; chưa tự ghi lại cấu hình')
                notice = time.monotonic() + 30
            time.sleep(3)
        raise DeviceError("Boot/Home chưa được xác nhận; không tự ghi lại hay flash lại.")

    def pull(self, serial, remote, local):
        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        self.run(["pull", remote, str(local)], serial, timeout=3600)

    def push(self, serial, local, remote):
        self.run(["push", str(local), remote], serial, timeout=3600)

    def stream(self, serial, script, local):
        """Binary exec-out directly to disk; never through PowerShell pipelines."""
        # Old recovery adbd can still translate LF on shell -T. Push an LF-only
        # script and exec-out with simple argv: no nested sh -c quoting or PTY.
        remote = '/tmp/s9tool-stream-'+uuid.uuid4().hex+'.sh'
        with tempfile.TemporaryDirectory() as td:
            source = Path(td)/'stream.sh'
            source.write_bytes(('set -e\n'+script+'\n').encode('utf-8'))
            self.push(serial, source, remote)
        command = [self.exe, "-s", identifier(self.transport(serial)), "exec-out", "sh", remote]
        with Path(local).open("xb") as dest:
            result = subprocess.run(command, stdout=dest, stderr=subprocess.PIPE,
                                    timeout=3600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise DeviceError(result.stderr.decode("utf-8", "replace"))

    def require_data(self, serial):
        mounts = self.shell(serial, "cat /proc/mounts")
        mounted = any(len(line.split()) > 2 and line.split()[1] == '/data' and line.split()[0].startswith('/dev/block/')
                      for line in mounts.splitlines())
        if not mounted:
            self.shell(serial, "twrp mount data")
            mounts = self.shell(serial, "cat /proc/mounts")
        if not any(line.split()[1] == "/data" and line.split()[0].startswith("/dev/block/")
                   for line in mounts.splitlines() if len(line.split()) > 2):
            raise DeviceError("/data chưa mount trên phân vùng thật")
        if self.prop(serial, "ro.crypto.state") == "encrypted" and self.prop(serial, "twrp.decrypt.done") != "true":
            # TWRP versions expose different properties; do not guess decryption.
            encrypted = self.shell(serial, "twrp get tw_is_encrypted", check=False)
            decrypted = self.shell(serial, "twrp get tw_is_decrypted", check=False)
            if not re.search(r"(?:=|:)\s*1\b", decrypted) and re.search(r"(?:=|:)\s*1\b", encrypted):
                raise DeviceError("Data mã hóa chưa được giải mã; mở khóa trong TWRP")
        self.shell(serial, "test -d /data/user/0 && test -r /data/system/packages.xml")
