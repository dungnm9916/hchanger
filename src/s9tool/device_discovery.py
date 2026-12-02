"""Bounded read-only USB discovery. Never mount, reboot, install or change a profile."""
import re
from PySide6.QtCore import QThread,Signal
from .device_identity import (identify_s9, KERNEL_IDENTITY_COMMAND,
    rom_identity_candidate, rom_identity_command)


def describe_device(row,properties,kernel='',rom_receipt=''):
    from .rom_compatibility import parse_identity_receipt
    recovery=bool(properties.get('ro.twrp.version')) or row['state']=='recovery'
    emulator=row['serial'].startswith('emulator-')
    device=properties.get('ro.product.vendor.device') or properties.get('ro.product.device') or row.get('device','')
    supported,reason=identify_s9(properties,kernel,rom_receipt)
    return {**row,'model':properties.get('ro.product.model') or row.get('model','').replace('_',' ') or 'Chưa đọc được model',
        'brand':properties.get('ro.product.brand','—'),'product':properties.get('ro.product.name','—'),
        'fingerprint':properties.get('ro.build.fingerprint','—'),
        'version':'TWRP '+properties.get('ro.twrp.version','') if recovery else 'Android '+properties.get('ro.build.version.release','—'),
        'physical_serial':properties.get('ro.boot.serialno',row['serial']),
        'mode':'recovery' if recovery else row['state'],'supported':supported and not emulator,
        'support_reason':reason,
        'rom_contract':parse_identity_receipt(rom_receipt) if rom_receipt else None,
        'emulator':emulator,'device':device}


class DeviceDiscovery(QThread):
    discovered=Signal(object)
    failed=Signal(str)
    def __init__(self,adb,parent=None):super().__init__(parent);self.adb=adb
    def run(self):
        try:
            raw=self.adb.run(['devices','-l'],timeout=8)
            rows=[];result=[]
            for line in raw.splitlines():
                parts=line.split()
                if len(parts)<2 or parts[1] not in ('device','recovery','unauthorized','offline'):continue
                row={'serial':parts[0],'state':parts[1]}
                row.update(part.split(':',1) for part in parts[2:] if ':' in part);rows.append(row)
            for row in rows:
                if self.isInterruptionRequested():return
                props={}
                if row['state'] in ('device','recovery'):
                    try:
                        raw=self.adb.run(['shell','getprop'],row['serial'],timeout=8,resolve=False)
                        props=dict(re.findall(r'^\[([^\]]+)\]: \[(.*)\]$',raw.replace('\r',''),re.M))
                    except Exception as exc:row={**row,'read_error':str(exc)}
                kernel=''
                if row['state'] in ('device','recovery') and not identify_s9(props)[0]:
                    try:
                        kernel=self.adb.run(['shell',KERNEL_IDENTITY_COMMAND],row['serial'],timeout=8,resolve=False)
                    except Exception:
                        pass  # An unreadable kernel path is not permission to enable Change.
                receipt=''
                if (row['state'] in ('device','recovery') and not identify_s9(props,kernel)[0]
                        and rom_identity_candidate(props)):
                    try:
                        receipt=self.adb.run(['shell',rom_identity_command()],row['serial'],timeout=12,resolve=False)
                    except Exception:
                        pass
                description=describe_device(row,props,kernel,receipt)
                original=props.get('ro.pchanger.android') or (description.get('physical_serial') if description['mode']=='recovery' else '')
                if not original and description['supported'] and description['mode']=='device':
                    try:
                        # EXP1's virtual property may be absent from bulk getprop.
                        saved=self.adb.run(['shell','getprop ro.pchanger.android'],row['serial'],timeout=8,check=False,resolve=False)
                        if re.fullmatch(r'[A-Za-z0-9_.-]{6,128}',saved) and saved.lower() not in ('unknown','null','none'):original=saved
                    except Exception:
                        pass  # Transition workers still require their own identity proof.
                if original and description['supported']:
                    try:
                        identity=self.adb.pchanger_identity(original)
                        description.update(device_key=identity['key'],recovery_serial=identity['serial'])
                    except (ValueError,OSError,RuntimeError) as exc:
                        description['identity_error']=str(exc)
                result.append(description)
            self.discovered.emit(result)
        except Exception as exc:self.failed.emit(str(exc))
