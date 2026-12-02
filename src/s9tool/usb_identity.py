"""Read-only Windows USB port lookup, including ADB builds without a usb: column.

LocationPaths describes position in the device tree, not a hardware serial:
https://learn.microsoft.com/en-us/powershell/module/pnpdevice/get-pnpdeviceproperty
It is used only inside an explicitly requested reboot handover.

A physical port is anchored from its PCIROOT( location when Windows exposes one,
otherwise from the ACPI( mirror (some controllers - USB-C/Thunderbolt/USB4, hubs,
docks, ARM hosts - are only enumerated under ACPI). Only per-interface USBMI
leaves are stripped. Repeated USB port numbers do not prove a redundant node.
"""
import base64
import json
import os
from pathlib import Path
import re
import subprocess


SCRIPT = r'''
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$wanted=([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__SERIALS__')) | ConvertFrom-Json)
$rows=@()
foreach($device in (Get-PnpDevice -PresentOnly -InstanceId 'USB\VID_*')){
    if($device.InstanceId -notmatch '^USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4}\\([^\\]+)$'){continue}
    $serial=$Matches[1]
    if($wanted -notcontains $serial){continue}
    try {
        $locations=@((Get-PnpDeviceProperty -InstanceId $device.InstanceId -KeyName DEVPKEY_Device_LocationPaths).Data)
    } catch {
        # PnP can remove a node between enumeration and the property query.
        # Keep inspecting the remaining devices; the next boot poll retries it.
        [Console]::Error.WriteLine(('LocationPaths '+$device.InstanceId+': '+$_.Exception.Message))
        continue
    }
    $rows+=@{serial=$serial;locations=$locations}
}
ConvertTo-Json -InputObject @($rows) -Compress -Depth 4
'''


VALID_PATH=re.compile(r'[A-Za-z0-9_()#&.,-]{1,512}')
# A numbered ACPI leaf (HS08, SS03, PRT1, …) or a #USB(n) leaf names one port;
# generic controller/hub nodes (_SB_, PCI0, XHC_, RHUB, …) are not a port.
ACPI_PORT_LEAF=re.compile(r'ACPI\([A-Z]{1,4}[0-9]+\)|USB\([0-9]+\)')


def _physical_port(path):
    """Canonical key for the physical USB port a LocationPath points at, or
    None when the path does not name a specific USB port.

    Windows returns several LocationPaths for one device: a PCIROOT( form and
    an ACPI( mirror of the same port, plus, for a composite phone, per-interface
    leaves - #USBMI(n). A nested USB path is retained even when adjacent port
    numbers match: the number alone is insufficient to prove redundancy.
    Conflicting paths remain ambiguous rather than selecting a parent port.
    Returns (family,key):
    the family lets a PCIROOT port win over its own ACPI mirror.
    """
    nodes=path.split('#')
    if nodes[0].startswith('PCIROOT('):family='pci'
    elif nodes[0].startswith('ACPI('):family='acpi'
    else:return None
    while len(nodes)>1 and nodes[-1].startswith('USBMI('):
        nodes.pop()
    if family=='pci':
        if not any(node.startswith('USB(') for node in nodes):return None
    elif not ACPI_PORT_LEAF.fullmatch(nodes[-1]):return None
    return family,'#'.join(nodes)


def parse_locations(output):
    result={}
    rows=json.loads(output)
    if not isinstance(rows,list):raise ValueError('USB inventory must be a list')
    for row in rows:
        if (not isinstance(row,dict) or not isinstance(row.get('serial'),str)
                or not isinstance(row.get('locations'),list)):
            raise ValueError('Invalid USB inventory row')
        serial=row['serial'].upper()
        ports={'pci':set(),'acpi':set()}
        for path in row['locations']:
            if not isinstance(path,str) or not VALID_PATH.fullmatch(path):continue
            port=_physical_port(path.upper())
            if port:ports[port[0]].add(port[1])
        # Prefer a PCIROOT port; its ACPI mirror is the same port, so ACPI is
        # only the anchor on machines that expose no PCIROOT form at all.
        chosen=ports['pci'] or ports['acpi']
        if len(chosen)!=1 or serial in result:
            result[serial]=None
        else:result[serial]='windows:'+next(iter(chosen))
    return {key:value for key,value in result.items() if value}


def windows_usb_locations(serials):
    if os.name!='nt' or not serials:return {}
    executable=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    payload=base64.b64encode(json.dumps(list(serials)).encode('utf-8')).decode('ascii')
    encoded=base64.b64encode(SCRIPT.replace('__SERIALS__',payload).encode('utf-16le')).decode('ascii')
    result=subprocess.run([str(executable),'-NoProfile','-NonInteractive','-EncodedCommand',encoded],
        capture_output=True,timeout=12,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise RuntimeError('Windows chưa đọc được vị trí cổng USB của điện thoại: '+result.stderr.decode('utf-8-sig','replace').strip()[:300])
    found=parse_locations(result.stdout.decode('utf-8-sig'))
    if not found and result.stderr.strip():
        raise RuntimeError(result.stderr.decode('utf-8-sig','replace').strip()[:300])
    return {serial:found[serial.upper()] for serial in serials if serial.upper() in found}
