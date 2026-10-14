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
    def __init__(self, executable: Path, log: Callable[[str], None] = print):
        self.exe = str(executable.resolve())
        self.log = log

    def run(self, args: list[str], serial: str | None = None, timeout=60,
            check=True, binary=False):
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
        row = next((d for d in self.devices() if d["serial"] == serial), None)
        if row is None or row["state"] not in ("device", "recovery"):
            raise DeviceError("Máy chưa kết nối/ủy quyền: " + serial)
        twrp = self.prop(serial, "ro.twrp.version")
        code = self.prop(serial, "ro.product.device") if twrp else self.prop(serial, "ro.product.vendor.device")
        bootloader = self.prop(serial, 'ro.boot.bootloader')
        # System Build fields can change; vendor and bootloader stay physical.
        supported = code in ('starlte', 'starltexx')
        if not twrp:
            supported = supported or bool(re.fullmatch(r'G960[FN][A-Za-z0-9]+', bootloader))
        if not supported:
            raise DeviceError("Chỉ hỗ trợ S9 Exynos starlte: " + code + ' / ' + bootloader)
        return {"serial": serial, "device": code, "twrp": twrp,
                "api": self.prop(serial, "ro.build.version.sdk"),
                "fingerprint": self.prop(serial, "ro.build.fingerprint"), "bootloader": bootloader}

    def recovery(self, serial):
        self.inspect(serial)
        if not self.prop(serial, "ro.twrp.version"):
            self.log(f"{serial}: reboot TWRP")
            self.run(["reboot", "recovery"], serial)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                state = self.inspect(serial)
                if state["twrp"]:
                    self.shell(serial, "command -v twrp && command -v sha256sum")
                    return state
            except TransportError:
                pass
            except InfrastructureError:
                raise
            except (DeviceError, subprocess.TimeoutExpired):
                pass
            time.sleep(2)
        raise DeviceError("TWRP không sẵn sàng sau 180 giây. Kiểm tra màn hình máy.")

    def android(self, serial, timeout=900, reboot=True):
        self.log(f"{serial}: {'reboot' if reboot else 'chờ'} Android")
        if reboot: self.run(["reboot"], serial)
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
                    stable = stable + 1 if ok else 0
                    if stable >= 3:
                        return self.inspect(serial)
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
        command = [self.exe, "-s", identifier(serial), "exec-out", "sh", remote]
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
