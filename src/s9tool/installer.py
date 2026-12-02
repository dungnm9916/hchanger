"""Run the supplied EXP1 installer with its checks, plus an expected USB serial.

The original bundle is kept intact. A pinned adapter only relocates PSScriptRoot,
binds device selection, and takes the two user-entered confirmations as parameters.
No installer is executed merely by importing this module.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from .adb import InfrastructureError, identifier
from .locking import DeviceLease
from .storage import safe_path, sha256

SCRIPT_SHA256 = '903c3b7ffb5e266fc96ba4723d24623ded278f26e7cc5b681e2b61363382696b'
MODES = ('Validate', 'CleanInstall', 'CheckResume', 'ResumeInstall', 'Logs', 'Home', 'English')
MODE_LABELS = {
    'Validate': 'Kiểm tra bộ cài (không kết nối máy)',
    'CleanInstall': 'Cài ROM sạch — XÓA ứng dụng và bộ nhớ trong',
    'CheckResume': 'Kiểm tra điều kiện tiếp tục sau Format Data',
    'ResumeInstall': 'Tiếp tục sau Format Data — không format lại',
    'Logs': 'Lấy log recovery',
    'Home': 'Hoàn tất thiết lập và kiểm tra Home',
    'English': 'Đổi TWRP sang English (có reboot recovery)',
}


def adapter_source(source: str) -> str:
    """Fail closed if the known source structure changes."""
    replacements = [
        ("param(\n", "param(\n    [Parameter(Mandatory=$true)][string]$InstallerDirectory,\n"
         "    [string]$ExpectedSerial = '',\n    [string]$InstallConfirmation = '',\n"
         "    [string]$FormatConfirmation = '',\n", 1),
        ("$PSScriptRoot", "$InstallerDirectory", 4),
        ("$script:Serial = $Devices[0].Serial",
         "if ($Devices[0].Serial -cne $ExpectedSerial) { throw 'USB serial differs from selected HChanger device. Stopping.' }\n"
         "    $script:Serial = $Devices[0].Serial", 2),
        ("(Read-Host 'Type CAI-EXP1 to install the experimental ROM')", "$InstallConfirmation", 1),
        ("(Read-Host 'Type FORMAT-DATA to confirm data deletion')", "$FormatConfirmation", 1),
    ]
    source = source.replace('\r\n', '\n')
    for old, new, count in replacements:
        if source.count(old) != count:
            raise ValueError('Installer source structure changed: ' + old)
        source = source.replace(old, new)
    marker = "Set-StrictMode -Version Latest"
    source = source.replace(marker, "[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)\n" + marker, 1)
    return source


class InstallerBundle:
    def __init__(self, path, log=print):
        path = Path(path).resolve()
        if path.name == 'Install-EXP1.ps1':
            path = path.parent
        if path.name == 'BoCai':
            path = path.parent
        self.root = path
        self.directory = path/'BoCai'
        self.script = self.directory/'Install-EXP1.ps1'
        self.log = log

    def preflight(self):
        for path in (self.script, self.root/'SHA256SUMS.json', self.directory/'CaiDatSach.bat',
                     self.directory/'adb/adb.exe', self.directory/'RomInstall/Pchanger.zip'):
            if not path.is_file():
                raise ValueError('Thiếu thành phần bộ cài: ' + str(path))
        if sha256(self.script) != SCRIPT_SHA256:
            raise ValueError('Install-EXP1.ps1 khác bản đã tích hợp; cần rà soát adapter trước khi chạy')
        manifest = json.loads((self.root/'SHA256SUMS.json').read_text(encoding='utf-8-sig'))
        files = manifest.get('files')
        if not isinstance(files, list) or not files:
            raise ValueError('Manifest bộ cài không hợp lệ')
        required = {'BoCai/Install-EXP1.ps1', 'BoCai/CaiDatSach.bat', 'BoCai/adb/adb.exe',
                    'BoCai/RomInstall/Pchanger.zip'}
        seen = set()
        for entry in files:
            path = safe_path(self.root, entry['path'])
            name = path.relative_to(self.root).as_posix()
            if name in seen:
                raise ValueError('Manifest bộ cài có đường dẫn trùng')
            seen.add(name)
        if not required.issubset(seen):
            raise ValueError('Manifest thiếu thành phần bắt buộc của bộ cài')
        # The PowerShell Verify-Bundle validates every packaged file and ROM hash
        # immediately before its device actions, including in CheckResume.
        return adapter_source(self.script.read_text(encoding='utf-8-sig'))

    def run(self, mode='Validate', serial=None, *, install_confirmation='', format_confirmation='', boot_timeout=900):
        if mode not in MODES:
            raise ValueError('Chế độ bộ cài không hỗ trợ')
        if type(boot_timeout) is not int or not 10 <= boot_timeout <= 1800:
            raise ValueError('Thời gian chờ boot phải từ 10 đến 1800 giây')
        if mode != 'Validate':
            if not serial:
                raise ValueError('Chọn đúng một serial USB cho bộ cài')
            identifier(serial)
        if mode in ('CleanInstall', 'ResumeInstall') and install_confirmation != 'CAI-EXP1':
            raise ValueError('Phải nhập chính xác CAI-EXP1')
        if mode == 'CleanInstall' and format_confirmation != 'FORMAT-DATA':
            raise ValueError('Cài sạch xóa toàn bộ /data; phải nhập chính xác FORMAT-DATA')
        source = self.preflight()
        if os.name != 'nt':
            raise RuntimeError('Bộ cài EXP1 yêu cầu Windows PowerShell')
        powershell = Path(os.environ.get('SystemRoot', 'C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
        if not powershell.is_file():
            raise FileNotFoundError('Không tìm thấy Windows PowerShell')
        lease = DeviceLease.for_serial(serial) if mode != 'Validate' else DeviceLease.for_serial('installer-validate')
        bundle_lease = DeviceLease.for_serial('installer-bundle-' + str(self.root).casefold())
        lease.acquire()
        try:
            bundle_lease.acquire()
            try:
                with tempfile.TemporaryDirectory(prefix='hchanger-exp1-') as temporary:
                    adapter = Path(temporary)/'Install-HChanger.ps1'
                    # UTF-8 BOM is required by Windows PowerShell 5 for non-ASCII.
                    adapter.write_text(source, encoding='utf-8-sig')
                    command = [str(powershell), '-NoLogo', '-NoProfile', '-NonInteractive',
                               '-ExecutionPolicy', 'Bypass', '-File', str(adapter),
                               '-InstallerDirectory', str(self.directory), '-Mode', mode,
                               '-BootTimeoutSeconds', str(boot_timeout)]
                    if mode != 'Validate':
                        command += ['-ExpectedSerial', serial]
                    if mode in ('CleanInstall', 'ResumeInstall'):
                        command += ['-InstallConfirmation', install_confirmation]
                    if mode == 'CleanInstall':
                        command += ['-FormatConfirmation', format_confirmation]
                    self.log('EXP1 ' + mode + ' · ' + str(self.root))
                    self.log('Log bộ cài: ' + str(self.directory/'Logs'))
                    env = os.environ.copy()
                    # Hosts running pwsh may export a PSModulePath that excludes
                    # Windows PowerShell 5's built-ins (e.g. Get-FileHash).
                    env['PSModulePath'] = os.pathsep.join([
                        str(powershell.parent/'Modules'),
                        str(Path(env.get('ProgramFiles', 'C:/Program Files'))/'WindowsPowerShell/Modules')])
                    process = subprocess.Popen(command, cwd=self.directory, stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                        errors='replace', env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    # No process-level kill/retry: the installer owns its bounded
                    # ADB calls and must not be interrupted midway through flash.
                    log_error = None
                    try:
                        for line in process.stdout:
                            try:
                                self.log(line.rstrip('\r\n'))
                            except Exception as exc:
                                # Keep the lease and drain output to completion,
                                # even if the GUI/log sink fails during flash.
                                log_error = exc
                        code = process.wait()
                    finally:
                        process.stdout.close()
                    if code:
                        raise InfrastructureError(f'Bộ cài EXP1 dừng (exit {code}). Xem {self.directory / "Logs"}; không chạy lại phần format/flash tự động.')
                    if log_error:
                        raise InfrastructureError('Bộ cài đã kết thúc nhưng log HChanger lỗi; kiểm tra Logs, không chạy lại phần ghi: ' + str(log_error))
                    return {'mode': mode, 'status': 'complete', 'bundle': str(self.root),
                            'logs': str(self.directory/'Logs'), 'serial': serial if mode != 'Validate' else None}
            finally:
                bundle_lease.release()
        finally:
            lease.release()
