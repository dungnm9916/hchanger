"""Pinned, separately confirmed boot-library update and profile payloads."""
from __future__ import annotations
import base64
import hashlib
import json
from pathlib import Path
import re
from .profile import properties
from .storage import write_json
from .adb import DeviceError, quote

ACTIVE = 'etc/HChangerRuntime/active.properties'
BINARIES = ('apex/com.android.art/javalib/core-oj.jar', 'framework/framework.jar',
            'apex/com.android.wifi/javalib/framework-wifi.jar')
CPU_FILES = tuple('etc/HChangerRuntime/'+name for name in
    ('cpuinfo','possible','present',*(f'cpu{i}-maxfreq' for i in range(32))))
BATTERY_FILES = tuple('etc/HChangerRuntime/battery-'+leaf for leaf in
    ('cycle_count','temp','voltage_now','charge_full_design'))
# Same 0..63 bound as payloads() (1..64 zones) and HChangerNio.thermalLeaf().
THERMAL_FILES = tuple(f'etc/HChangerRuntime/thermal-{index}-{kind}'
    for index in range(64) for kind in ('type','temp'))
PINNED = {
    # core-oj: HChangerNio injection — NIO file-path redirection hook, now incl.
    # the openat(I[BII)I) hook that closes the java.nio gap (Files.readAllBytes
    # opens via openat, bypassing the UnixPath open() hook). Rebuilt from stock
    # BoCai ROM base (5514590d) by scripts/build_runtime_core.py at HEAD → a8983d52.
    # Fresh reproducible lineage, NOT the earlier shipped 0399f922 (unreproducible
    # from HEAD); a device already at 0399f922 upgrades via alternate_before_sha256.
    BINARIES[0]:('5514590d4a34e66f628eb8f3fa58d026916fb150ff0be1fba260de375dd0a8a9',
                 'a8983d5243f6029d04fff577e4ce6db19772292da268f9a7968fbc2eb13720a3'),
    # framework: two-pass chain built offline (telephony first, then Sensor/Camera/SIM upgrade).
    # Install is single-shot: device sees df30e51c (BoCai ROM base) → pushed f072a287 (all hooks).
    BINARIES[1]:('df30e51c7d3142e20c60b024497401a58c928066adaebade3b2c0131b677a91e',
                 'f072a2878c6f8a5037e4e5bb8ed902a413f890791be8f44537ac8962f23b5976'),
    # framework-wifi: WifiManager.getScanResults() hook via HChangerWifi.
    BINARIES[2]:('f6e321e02a85d1d2729de4ab3691c5b1a1481656a7f3d59e97cafbd8772455a3',
                 'aa55a7f52ad807539990f2a72f2fffc75dcd8f09d1c825dbb1dc510d7c7cd665')}


def bundle_dir():
    import sys
    root = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]
    return root/'data/runtime'


def manifest():
    value = json.loads((bundle_dir()/'manifest.json').read_text(encoding='utf-8'))
    if value.get('schema') != 1 or value.get('id') != 'hchanger-runtime-1':
        raise ValueError('Bản vá runtime không hợp lệ')
    if value.get('status') != 'offline-built-not-device-accepted' or value.get('sdk_dex_validation') != 'passed':
        raise ValueError('Bản vá runtime chưa qua kiểm tra định dạng DEX; chưa được cài')
    files = value.get('files', [])
    # Allow 1–3 files: upgrade builds omit core-oj when HChangerNio is already present;
    # framework-wifi.jar is a new optional entry alongside framework.jar.
    VALID_FILES = {'core-oj.jar', 'framework.jar', 'framework-wifi.jar'}
    if not (1 <= len(files) <= 3) or not {item.get('target') for item in files} <= set(BINARIES) or not files:
        raise ValueError('Bản vá thiếu hoặc thừa thư viện')
    for item in files:
        if item.get('file') not in VALID_FILES or any(
            not re.fullmatch('[0-9a-f]{64}', item.get(key,'')) for key in ('before_sha256','after_sha256')):
            raise ValueError('Manifest runtime có đường dẫn/hash không hợp lệ')
        alt = item.get('alternate_before_sha256')
        if alt is not None and not re.fullmatch('[0-9a-f]{64}', alt):
            raise ValueError('Manifest runtime có alternate_before_sha256 không hợp lệ')
        pinned_pair = PINNED.get(item['target'])
        if pinned_pair is None or 'UNSET' in pinned_pair[1]:
            raise ValueError('Giá trị ghim chưa được cập nhật; chạy build_runtime_patch.py trước')
        if (item['before_sha256'], item['after_sha256']) != pinned_pair:
            raise ValueError('Manifest runtime khác bản vá đã ghim trong engine')
    return value


def patched_hashes():
    return {item['target']:item['after_sha256'] for item in manifest()['files']}


def accepted_hashes(target, original):
    # A missing optional bundle never admits an unknown installed component.
    try: alternate = patched_hashes().get(target)
    except (OSError, ValueError, KeyError): alternate = None
    # Include all hashes this target has ever had in any registered cohort, so
    # any device in a known intermediate state (shared-snapshot, battery-thermal,
    # etc.) passes the mount check without needing a separate acceptance ceremony.
    from .rom_compatibility import OTISTX_SERVICES, shared_snapshot_sets
    cohort_hashes = {components[target] for _, components in shared_snapshot_sets() if target in components}
    services = OTISTX_SERVICES if target == 'framework/services.jar' else None
    return ({original, alternate, services} | cohort_hashes) - {None}


def confirmation():
    data = json.dumps(manifest(), sort_keys=True, separators=(',',':')).encode('utf-8')
    return 'RUNTIME-'+hashlib.sha256(data).hexdigest()


def sim_mode(profile):
    identity = profile.get('identity', {})
    return identity.get('operator.mode', 'virtual' if identity.get('operator.numeric') else 'physical')


def needed(profile):
    ext = profile.get('extended', {})
    return (ext.get('cpu.enabled') == 'true' or sim_mode(profile) == 'virtual'
            or 'battery.enabled' in ext or 'wifi.enabled' in ext
            or 'thermal.enabled' in ext or 'sensor.enabled' in ext or 'camera.enabled' in ext)


def payloads(profile):
    ext = profile.get('extended', {}); identity = profile.get('identity', {})
    config = {'schema':'1','cpu.enabled':ext.get('cpu.enabled','false'),'sim.mode':sim_mode(profile)}
    if config['sim.mode'] == 'virtual':
        config.update({key:identity[key] for key in ('operator.numeric','operator.name')})
        # Optional SIM identity fields from the ids block (ICCID/IMSI/phone).
        # Served by the SIM hook in active.properties when present; no-op if the
        # installed ROM build does not read these keys.
        ids = profile.get('ids', {})
        for sim_key in ('iccid', 'imsi', 'phone'):
            value = ids.get(sim_key)
            if value:
                config['sim.' + sim_key] = value
    result = {}
    if config['cpu.enabled'] == 'true':
        cores = int(ext['cpu.coreCount']); identities = ext['cpu.identities'].split(',')
        config['cpu.coreCount'] = str(cores)
        frequencies = ext['cpu.maxFrequenciesKHz'].split(',')
        if not (1 <= cores <= 32 and len(identities) == len(frequencies) == cores):
            raise ValueError('CPU runtime không khớp số nhân')
        if any(not re.fullmatch('[0-9]{6,7}',value) or not 100000 <= int(value) <= 6000000 for value in frequencies):
            raise ValueError('Tần số CPU runtime phải từ 100000 đến 6000000 kHz')
        parts = []
        for core, text in enumerate(identities):
            implementer, part, variant, revision = text.split(':')
            parts.append(f'processor\t: {core}\nBogoMIPS\t: 52.00\nFeatures\t: fp asimd\n'
                f'CPU implementer\t: 0x{int(implementer,16):x}\nCPU architecture: 8\n'
                f'CPU variant\t: 0x{int(variant):x}\nCPU part\t: 0x{int(part,16):x}\n'
                f'CPU revision\t: {int(revision)}\n\n')
            result[f'etc/HChangerRuntime/cpu{core}-maxfreq'] = (frequencies[core]+'\n').encode('ascii')
        result['etc/HChangerRuntime/cpuinfo'] = ''.join(parts).encode('ascii')
        for name in ('possible','present'):
            result['etc/HChangerRuntime/'+name] = ('0\n' if cores == 1 else f'0-{cores-1}\n').encode('ascii')
    # Battery sysfs projection (mirrors LegacyRuntimeProjectionCompiler; gated on
    # presence of battery.enabled so profiles that never opt in stay byte-identical).
    def _range(value, low, high, field):
        if value is None or not re.fullmatch('[0-9]{1,7}', value):
            raise ValueError(field + ' phải là số nguyên')
        number = int(value)
        if not low <= number <= high:
            raise ValueError(field + ' ngoài phạm vi')
        return number
    battery = ext.get('battery.enabled')
    if battery is not None:
        if battery not in ('true', 'false'):
            raise ValueError('battery.enabled phải là true/false')
        config['battery.enabled'] = battery
        if battery == 'true':
            cycle = _range(ext.get('battery.cycleCount'), 0, 5000, 'battery.cycleCount')
            temp = _range(ext.get('battery.temperatureTenths'), 150, 550, 'battery.temperatureTenths')
            voltage_mv = _range(ext.get('battery.voltageMv'), 3000, 5000, 'battery.voltageMv')
            design_mah = _range(ext.get('battery.designCapacityMah'), 500, 10000, 'battery.designCapacityMah')
            config['battery.cycleCount'] = str(cycle); config['battery.temperatureTenths'] = str(temp)
            config['battery.voltageMv'] = str(voltage_mv); config['battery.designCapacityMah'] = str(design_mah)
            # sysfs units: temp tenths of °C, voltage_now in µV, charge_full_design in µAh.
            result['etc/HChangerRuntime/battery-cycle_count'] = (str(cycle) + '\n').encode('ascii')
            result['etc/HChangerRuntime/battery-temp'] = (str(temp) + '\n').encode('ascii')
            result['etc/HChangerRuntime/battery-voltage_now'] = (str(voltage_mv * 1000) + '\n').encode('ascii')
            result['etc/HChangerRuntime/battery-charge_full_design'] = (str(design_mah * 1000) + '\n').encode('ascii')
    # Wi-Fi scan fingerprint: a single scalar in the runtime config, served by
    # WifiService through android.util.HChangerWifi. No extra artifact file.
    wifi = ext.get('wifi.enabled')
    if wifi is not None:
        if wifi not in ('true', 'false'):
            raise ValueError('wifi.enabled phải là true/false')
        config['wifi.enabled'] = wifi
        if wifi == 'true':
            scan = ext.get('wifi.scanList')
            if not scan or len(scan) > 4096:
                raise ValueError('wifi.scanList cần 1..4096 ký tự')
            entries = scan.split(';')
            if not 1 <= len(entries) <= 8 or any(len(entry.split(',')) != 5 for entry in entries):
                raise ValueError('wifi.scanList cần 1..8 mục, mỗi mục 5 trường')
            config['wifi.scanList'] = scan
    # Thermal zones: sysfs file projection (mirrors battery/CPU), gated on
    # thermal.enabled. Zone type strings are hardware ground truth supplied by the
    # caller (captured from the real star2lte), never invented here.
    thermal = ext.get('thermal.enabled')
    if thermal is not None:
        if thermal not in ('true', 'false'):
            raise ValueError('thermal.enabled phải là true/false')
        config['thermal.enabled'] = thermal
        if thermal == 'true':
            zones = ext.get('thermal.zones')
            if not zones or len(zones) > 8192:
                raise ValueError('thermal.zones cần 1..8192 ký tự')
            entries = zones.split(';')
            if not 1 <= len(entries) <= 64:
                raise ValueError('thermal.zones cần 1..64 vùng')
            for index, entry in enumerate(entries):
                field = entry.split(',')
                if len(field) != 2:
                    raise ValueError('thermal.zones: mỗi vùng cần typeB64,tempMilli')
                try:
                    zone_type = base64.b64decode(field[0], validate=True).decode('utf-8')
                except (ValueError, UnicodeDecodeError):
                    raise ValueError('thermal.zones: type base64 không hợp lệ')
                if not 1 <= len(zone_type) <= 64 or any(c in zone_type for c in '\r\n\0'):
                    raise ValueError('thermal.zones: type dài 1..64, không ký tự điều khiển')
                if not re.fullmatch('-?[0-9]{1,7}', field[1]) or not -40000 <= int(field[1]) <= 200000:
                    raise ValueError('thermal.zones: tempMilli ngoài phạm vi')
                result['etc/HChangerRuntime/thermal-%d-type' % index] = (zone_type + '\n').encode('utf-8')
                result['etc/HChangerRuntime/thermal-%d-temp' % index] = (field[1] + '\n').encode('ascii')
            config['thermal.zoneCount'] = str(len(entries))
    # Sensor list + Camera characteristics: single runtime scalars, served through
    # android.util.HChangerSensor / HChangerCamera. The consumer validates each
    # field; here only the opt-in flag and coarse shape are checked (as for Wi-Fi).
    for family, maxcount, nfields in (('sensor', 64, 8), ('camera', 8, 11)):
        flag = ext.get(family + '.enabled')
        if flag is None:
            continue
        if flag not in ('true', 'false'):
            raise ValueError(family + '.enabled phải là true/false')
        config[family + '.enabled'] = flag
        if flag == 'true':
            spec = ext.get(family + '.list')
            if not spec or len(spec) > 8192:
                raise ValueError(family + '.list cần 1..8192 ký tự')
            items = spec.split(';')
            if not 1 <= len(items) <= maxcount or any(len(it.split(',')) != nfields for it in items):
                raise ValueError('%s.list cần 1..%d mục, mỗi mục %d trường' % (family, maxcount, nfields))
            config[family + '.list'] = spec
    config['generation'] = hashlib.sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    # Active is last. Every payload is staged in recovery; apps never see a
    # partially updated generation while the device is running Android.
    result[ACTIVE] = properties(config)
    return result


def integrated_snapshot_installed(adb, serial):
    """Read-only routing hint; Rom.mount still revalidates before writing."""
    from .device_identity import rom_identity_command
    from .rom_compatibility import parse_shared_snapshot_receipt
    receipt = adb.shell(serial, rom_identity_command(), timeout=12, check=False)
    return parse_shared_snapshot_receipt(receipt) is not None


def require_installed(adb, serial, profile, *, recovery=False, shared_snapshot=False):
    if type(shared_snapshot) is not bool:raise ValueError('Explicit snapshot mode boolean required')
    if not shared_snapshot and not needed(profile): return
    if shared_snapshot:
        from .rom_compatibility import (BASE_HASHES,match_shared_snapshot_components,
                                       shared_snapshot_native_hashes)
        root='/system_root/system/' if recovery else '/system/'
        observed={}
        for target in BASE_HASHES:
            path=root+target if recovery or not target.startswith('apex/') else '/'+target
            raw=adb.shell(serial,'sha256sum '+quote(path),check=False)
            observed[target]=raw.split()[0] if isinstance(raw,str) and raw.split() else ''
        contract=match_shared_snapshot_components(observed)
        if contract is None:
            raise DeviceError('Engine snapshot tích hợp không khớp bộ ROM đã kiểm tra. '
                              'Không cài engine SIM/CPU cũ lên ROM này. '
                              'Chưa ghi profile; không cần Restore cho lần dừng này.')
        expected_hashes=shared_snapshot_native_hashes(contract)
    else:expected_hashes=patched_hashes()
    root = '/system_root/system/' if recovery else '/system/'
    for target, expected in expected_hashes.items():
        path = root+target if recovery or not target.startswith('apex/') else '/'+target
        result = adb.shell(serial, 'sha256sum '+quote(path), check=False)
        actual = result.split()[0] if isinstance(result,str) and result.split() else ''
        if actual != expected:
            if shared_snapshot:
                raise DeviceError('Engine snapshot tích hợp không khớp bộ ROM đã kiểm tra. '
                                  'Không cài engine SIM/CPU cũ lên ROM này. '
                                  'Chưa ghi profile; không cần Restore cho lần dừng này.')
            from .rom_compatibility import shared_snapshot_hashes
            if actual == shared_snapshot_hashes().get(target):
                raise DeviceError('ROM có engine snapshot nhưng bộ thư viện chưa được xác minh đồng bộ. '
                                  'Không cài engine SIM/CPU cũ lên ROM này. '
                                  'Chưa ghi profile; không cần Restore cho lần dừng này.')
            raise DeviceError('Máy chưa có bản vá SIM/CPU tương thích. Mở Options → Cập nhật engine SIM/CPU trước khi Change. '
                              'Chưa ghi profile; không cần Restore cho lần dừng này.')


def install(rom, serial, token):
    if token != confirmation(): raise ValueError('Cần xác nhận riêng bản vá thư viện khởi động SIM/CPU')
    items = manifest()['files']; binaries = {}
    for item in items:
        data = (bundle_dir()/item['file']).read_bytes()
        if hashlib.sha256(data).hexdigest() != item['after_sha256']:
            raise ValueError('File runtime đã đổi sau build: '+item['file'])
        binaries[item['target']] = data
    # allow_shared_restore: accept BATTERY_THERMAL_CORE and other shared-snapshot contracts
    # that are registered in shared_snapshot_sets() but not in component_sets().
    rom.mount(serial, allow_shared_restore=True)
    rom.adb.shell(serial, 'test -d /system_root/system/apex/com.android.art && '
                  'test ! -L /system_root/system/apex/com.android.art && '
                  'test -f /system_root/system/apex/com.android.art/javalib/core-oj.jar')
    current = {}
    for item in items:
        raw = rom.adb.shell(serial, 'sha256sum '+quote('/system_root/system/'+item['target']))
        actual = raw.split()[0]
        accepted = {item['before_sha256'], item['after_sha256']}
        alt = item.get('alternate_before_sha256')
        if alt: accepted.add(alt)
        if actual not in accepted:
            raise DeviceError('Runtime trên máy khác bản nguồn đã kiểm tra; chưa ghi: '+item['target'])
        current[item['target']] = actual
    if all(current[item['target']] == item['after_sha256'] for item in items):
        rom.adb.android(serial)
        return {'status':'already-installed','runtime':manifest()['id']}
    if any(current[item['target']] == item['after_sha256'] for item in items):
        raise DeviceError('Hai thư viện runtime không đồng bộ. Khôi phục snapshot của lần cập nhật trước; chưa ghi thêm.')
    rom.validate_target_path(serial,ACTIVE,allow_missing_parent=True)
    snapshot = rom.backup(serial, mounted=True, targets=[*BINARIES, ACTIVE])
    rom.store.mark_internal(snapshot,'engine-safety')
    state = snapshot.with_name(snapshot.name+'.change-state.json')
    checkpoint = {'serial':serial,'backup':str(snapshot),'operation':'runtime-install','stage':'runtime-installing'}
    write_json(state, checkpoint)
    entries = json.loads((snapshot/'snapshot.json').read_text(encoding='utf-8'))
    metadata = {entry['target']:entry for entry in entries}
    try:
        # The disabled config is compatible with either original or patched
        # libraries. Prove directory creation, permissions and SELinux work
        # before replacing the first boot JAR. Profile application stays active-last.
        rom.write_file(serial, ACTIVE, properties({'schema':'1','cpu.enabled':'false','sim.mode':'physical'}))
        for target, data in binaries.items():
            entry = metadata[target]
            rom.write_file(serial, target, data, entry['metadata'], entry['label'])
    except Exception as write_error:
        try:rom.restore(serial, snapshot, boot=False)
        except Exception as restore_error:
            checkpoint.update(stage='restore-required',error=str(write_error),rollback_error=str(restore_error))
            write_json(state,checkpoint)
            raise DeviceError('Cập nhật engine lỗi, khôi phục chưa hoàn tất. Giữ máy ở TWRP. Snapshot: '+str(snapshot)) from restore_error
        checkpoint['error']=str(write_error)
        checkpoint['stage'] = 'rolled-back'; write_json(state, checkpoint)
        raise DeviceError('Cập nhật engine đã được hoàn tác; máy còn ở TWRP. Lỗi: '+str(write_error)) from write_error
    checkpoint['stage'] = 'runtime-boot-pending'; write_json(state, checkpoint)
    rom.adb.android(serial)
    for item in items:
        target = item['target']; path = '/'+target if target.startswith('apex/') else '/system/'+target
        actual = rom.adb.shell(serial, 'sha256sum '+quote(path)).split()[0]
        if actual != item['after_sha256']:
            raise DeviceError('Runtime sau boot không khớp; khôi phục snapshot: '+str(snapshot))
    checkpoint['stage'] = 'verified'; write_json(state, checkpoint)
    return {'snapshot':str(snapshot),'runtime':manifest()['id'],'status':'installed',
            'physical_api_acceptance':'pending-profile-change'}
