"""Build a pinned ROM patch locally; never connects to or modifies a device."""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import zipfile
from runtime_dex import Dex, nio_prefix, openat_prefix, sim_prefix, file_prefix, wifi_prefix, sensor_prefix, camera_prefix

ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK = '52cb25e68b0725c23bacf2c7a21f2d00e2a6f7cf44ff0a4289e64ba9fa8c270a'
FRAMEWORK_WIFI = 'f6e321e02a85d1d2729de4ab3691c5b1a1481656a7f3d59e97cafbd8772455a3'
CORE = '0399f922093b85e4d2ed369b68ee3b6fb7be17c2b63064db6559723936ebe028'
NIO = 'Lsun/nio/fs/UnixNativeDispatcher;->open(Lsun/nio/fs/UnixPath;II)I'
OPENAT = 'Lsun/nio/fs/UnixNativeDispatcher;->openat(I[BII)I'
SIM_NAMES = {'getSimOperator': 'numeric', 'getSimOperatorNumeric': 'numeric',
             'getSimOperatorNumericForPhone': 'numeric', 'getSimOperatorName': 'name',
             'getSimOperatorNameForPhone': 'name', 'getNetworkOperator': 'numeric',
             'getNetworkOperatorForPhone': 'numeric', 'getNetworkOperatorName': 'name',
             'getNetworkOperatorNameForPhone': 'name',
             # SIM identity: ICCID/IMSI/phone (HChangerTelephony.iccid/imsi/phone)
             'getSimSerialNumber': 'iccid', 'getSimSerialNumberForSubscriber': 'iccid',
             'getIccSerialNumber': 'iccid',
             'getSubscriberId': 'imsi', 'getSubscriberIdForSubscriber': 'imsi',
             'getLine1Number': 'phone', 'getLine1NumberForSubscriber': 'phone'}

WIFI_METHOD  = 'Landroid/net/wifi/WifiManager;->getScanResults()Ljava/util/List;'
SENSOR_METHOD = 'Landroid/hardware/SystemSensorManager;->getFullSensorList()Ljava/util/List;'
CAMERA_METHOD = 'Landroid/hardware/camera2/CameraManager;->getCameraIdList()[Ljava/lang/String;'


def digest(data): return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--framework', type=Path, default=ROOT/'build/engine-audit/framework.jar')
    parser.add_argument('--framework-wifi', type=Path, default=ROOT/'build/engine-audit/framework-wifi.jar')
    parser.add_argument('--core', type=Path, default=ROOT/'build/engine-audit/core-oj-device.jar')
    args = parser.parse_args()
    for path, expected in ((args.framework, FRAMEWORK), (args.core, CORE),
                           (args.framework_wifi, FRAMEWORK_WIFI)):
        if digest(path.read_bytes()) != expected: raise ValueError('Unsupported input: '+str(path))
    sdk = Path(os.environ.get('ANDROID_HOME', str(Path.home()/'AppData/Local/Android/Sdk')))
    jdk = Path(os.environ.get('JAVA_HOME', r'C:\Program Files\BellSoft\LibericaJDK-11-Full'))
    android = sorted((sdk/'platforms').glob('android-*/android.jar'))[-1]
    tool = sdk/'build-tools/36.0.0'
    build = ROOT/'build/runtime-patch'; build.mkdir(parents=True, exist_ok=True)
    classes = build/'classes'; classes.mkdir(exist_ok=True)
    def run(executable, *arguments):
        result = subprocess.run([str(executable), *map(str, arguments)], capture_output=True)
        if result.returncode:
            raise RuntimeError(result.stderr.decode('utf-8', 'replace')[-10000:])
    run(jdk/'bin/javac.exe', '-encoding', 'UTF-8', '--release', '8', '-classpath', android,
        '-d', classes, *sorted((ROOT/'runtime/stubs').rglob('*.java')),
        *sorted((ROOT/'runtime/java').rglob('*.java')))
    def d8(inputs, folder, min_api=32):
        folder.mkdir(exist_ok=True)
        for stale in folder.glob('*.dex'): stale.unlink()
        run(jdk/'bin/java.exe', '-cp', tool/'lib/d8.jar', 'com.android.tools.r8.D8',
            '--min-api', str(min_api), '--lib', android, '--output', folder, *inputs)
        files = list(folder.glob('*.dex'))
        if len(files) != 1: raise ValueError('Unexpected multi-DEX output: '+str(folder))
        return files[0].read_bytes()
    output = ROOT/'data/runtime'; output.mkdir(parents=True, exist_ok=True)
    staged = build/'package'; staged.mkdir(exist_ok=True)

    # Detect if core-oj already contains HChangerNio.
    with zipfile.ZipFile(args.core) as _cz:
        _core_dex = Dex(_cz.read('classes.dex'))
        _core_has_nio = any('HChangerNio' in t for t in _core_dex.types)
    del _core_dex, _cz

    # Detect if framework already has HChangerTelephony (prior install with numeric/name only).
    with zipfile.ZipFile(args.framework) as _fz:
        _fw_dex = Dex(_fz.read('classes3.dex'))
        _fw_has_telephony = any('HChangerTelephony' in t for t in _fw_dex.types)
    del _fw_dex, _fz

    # Build helper class lists (compile output is already in `classes/`).
    # Each group goes into exactly one target DEX to avoid duplicate-class rejection.
    #   framework.jar   classes.dex  → HChangerSensor + HChangerCamera
    #   framework.jar   classes3.dex → HChangerSim
    #   framework-wifi.jar classes.dex → HChangerWifi  (WifiManager is defined here, not in framework.jar)
    if _fw_has_telephony:
        def _glob(names):
            return sorted(p.relative_to(classes).as_posix()
                          for name in names for p in (classes/'android/util').glob(name + '*.class'))
        sc_helpers   = _glob(('HChangerSensor', 'HChangerCamera'))  # 4 files (2 outer + 2 Entry)
        wifi_helpers = _glob(('HChangerWifi',))                     # 2 files (outer + Entry)
        sim_helpers  = _glob(('HChangerSim',))                      # 1 file  (no inner class)
        if len(sc_helpers)   != 4: raise ValueError('Unexpected Sensor/Camera class set: ' + repr(sc_helpers))
        if len(wifi_helpers) != 2: raise ValueError('Unexpected WiFi class set: '          + repr(wifi_helpers))
        if len(sim_helpers)  != 1: raise ValueError('Unexpected Sim class set: '           + repr(sim_helpers))

    # pairs: (source_path, ota_target_path, staged_filename, dexname, helpers, hook_prefixes)
    # hook_prefixes: set of valid 'ClassName;->' substrings for the final verification pass.
    # WifiManager is defined in framework-wifi.jar classes.dex (not framework.jar classes2.dex
    # where only the cross-DEX reference exists), so the WiFi hook goes there only.
    pairs = []
    if not _core_has_nio:
        pairs.append((args.core, 'apex/com.android.art/javalib/core-oj.jar', 'core-oj.jar',
                      'classes.dex', ['sun/nio/fs/HChangerNio.class'], {'HChangerNio;->redirect'}))

    if _fw_has_telephony:
        pairs.append((args.framework, 'framework/framework.jar', 'framework.jar',
                      'classes.dex', sc_helpers, {'HChangerSensor;->', 'HChangerCamera;->'}))
        pairs.append((args.framework, 'framework/framework.jar', 'framework.jar',
                      'classes3.dex', sim_helpers, {'HChangerSim;->'}))
        pairs.append((args.framework_wifi, 'apex/com.android.wifi/javalib/framework-wifi.jar', 'framework-wifi.jar',
                      'classes.dex', wifi_helpers, {'HChangerWifi;->'}))
    else:
        pairs.append((args.framework, 'framework/framework.jar', 'framework.jar',
                      'classes3.dex', 'android/util/HChangerTelephony.class',
                      {'HChangerTelephony;->'}))

    # Phase 1: process each DEX patch independently and collect patched bytes.
    # Key: (source_path, staged_filename); value: dict of dexname -> canonical_bytes.
    jar_dex_map = {}   # (source, staged) -> {dexname: canonical_bytes}
    jar_touched = {}   # (source, staged) -> {dexname: [touched method names]}
    jar_hidden  = {}   # (source, staged) -> {dexname: int}
    jar_meta    = {}   # (source, staged) -> {'ota_target': str}

    for source, ota_target, staged_name, dexname, helper, hook_prefixes in pairs:
        key = (source, staged_name)
        jar_dex_map.setdefault(key, {})
        jar_touched.setdefault(key, {})
        jar_hidden.setdefault(key, {})
        jar_meta.setdefault(key, {'ota_target': ota_target})

        with zipfile.ZipFile(source) as archive:
            original = archive.read(dexname)
            original_dex = Dex(original)
            hidden_flags = original_dex.hidden_api()
            if original[:8] == b'dex\n040\0':
                if any(any(c.isspace() for c in name) for name in original_dex.methods + original_dex.fields + original_dex.types):
                    raise ValueError('040-only simple names require another compiler')
                original_dex.data[:8] = b'dex\n039\0'; original = original_dex.finish()

        slug = staged_name.split('.')[0] + '-' + dexname.split('.')[0]
        intermediate = build/(slug+'-original.dex')
        intermediate.write_bytes(original)
        min_api = 32
        helper_list = [helper] if isinstance(helper, str) else helper
        merged = d8([intermediate, *(classes/h for h in helper_list)], build/(slug+'-merge'), min_api)
        dex = Dex(merged)

        if staged_name == 'core-oj.jar':
            prefixes = {NIO: nio_prefix,
                'Ljava/io/FileInputStream;-><init>(Ljava/io/File;)V': file_prefix(),
                'Ljava/io/RandomAccessFile;-><init>(Ljava/io/File;Ljava/lang/String;)V': file_prefix(True)}
            # Android java.nio opens via openat(dfd, byte[], flags, mode) when
            # openatSupported()==true, bypassing the UnixPath open() hook; redirect it too.
            if OPENAT in dex.methods: prefixes[OPENAT] = openat_prefix
        elif dexname == 'classes.dex' and staged_name == 'framework.jar' and _fw_has_telephony:
            # Sensor: SystemSensorManager.getFullSensorList()
            # Camera: CameraManager.getCameraIdList()
            prefixes = {}
            if SENSOR_METHOD in dex.methods:
                prefixes[SENSOR_METHOD] = sensor_prefix
            if CAMERA_METHOD in dex.methods:
                prefixes[CAMERA_METHOD] = camera_prefix
            if not prefixes: raise ValueError('Missing Sensor/Camera targets in classes.dex')
        elif dexname == 'classes.dex' and staged_name == 'framework-wifi.jar':
            if WIFI_METHOD not in dex.methods: raise ValueError('Missing WiFi target in framework-wifi.jar')
            prefixes = {WIFI_METHOD: wifi_prefix}
        elif _fw_has_telephony:
            # classes3.dex: SIM identity upgrade
            sim_upgrade = {k: v for k, v in SIM_NAMES.items() if v in ('iccid', 'imsi', 'phone')}
            prefixes = {method: sim_prefix(sim_upgrade[method.split('->')[1].split('(')[0]])
                for method in dex.methods if method.startswith('Landroid/telephony/TelephonyManager;->')
                and method.split('->')[1].split('(')[0] in sim_upgrade
                and method.endswith(')Ljava/lang/String;')}
            if len(prefixes) < 3: raise ValueError('Missing telephony upgrade targets (iccid/imsi/phone)')
        else:
            # Fresh install: inject HChangerTelephony with all hooks
            prefixes = {method: sim_prefix(SIM_NAMES[method.split('->')[1].split('(')[0]])
                for method in dex.methods if method.startswith('Landroid/telephony/TelephonyManager;->')
                and method.split('->')[1].split('(')[0] in SIM_NAMES
                and method.endswith(')Ljava/lang/String;')}
            if len(prefixes) < 10: raise ValueError('Missing telephony API targets')

        instrumented, touched = dex.instrument(prefixes)
        intermediate = build/(slug+'-instrumented.dex')
        intermediate.write_bytes(instrumented)
        canonical = d8([intermediate], build/(slug+'-final'), min_api)
        with zipfile.ZipFile(source) as archive:
            restored = Dex(canonical)
            restored.data[:8] = archive.read(dexname)[:8]
            canonical = restored.restore_hidden_api(hidden_flags)
        checked = build/(slug+'-deploy.dex')
        checked.write_bytes(canonical)
        run(tool/'dexdump.exe', '-c', checked)

        # Verify every hooked method survived normalization with the right invocation.
        final = Dex(canonical)
        code_by_name = {final.methods[m[3]]: m[2]
                        for _, _, _, groups in final.classes() for group in groups for m in group}
        for method in touched:
            code = code_by_name[method]
            if final.u16(code+16) & 255 not in (0x71, 0x77): raise ValueError('Missing entry invocation: '+method)
            called = final.methods[final.u16(code+18)]
            if not any(p in called for p in hook_prefixes):
                raise ValueError('Wrong hook target in ' + method + ': ' + called)

        jar_dex_map[key][dexname] = canonical
        jar_touched[key][dexname] = touched
        jar_hidden[key][dexname]  = len(hidden_flags)

    # Phase 2: assemble each patched JAR and write to staged/.
    changes = []
    for (source, staged_name), dex_map in jar_dex_map.items():
        meta = jar_meta[(source, staged_name)]
        all_touched = [m for methods in jar_touched[(source, staged_name)].values() for m in methods]
        total_hidden = sum(jar_hidden[(source, staged_name)].values())
        buffer = io.BytesIO()
        with zipfile.ZipFile(source) as archive:
            with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as result:
                for entry in archive.infolist():
                    if entry.filename.upper().startswith('META-INF/') and \
                            entry.filename.upper().endswith(('.SF', '.RSA', '.DSA', '.EC')):
                        continue
                    patched = dex_map.get(entry.filename)
                    result.writestr(entry, patched if patched is not None else archive.read(entry.filename))
        data = buffer.getvalue()
        (staged/staged_name).write_bytes(data)
        changes.append({'target': meta['ota_target'], 'file': staged_name,
                        'before_sha256': digest(source.read_bytes()),
                        'after_sha256': digest(data),
                        'methods': all_touched,
                        'hidden_api_members_preserved': total_hidden})

    manifest = {'schema': 1, 'id': 'hchanger-runtime-1', 'status': 'offline-built-not-device-accepted',
                'sdk_dex_validation': 'passed',
                'api': '32', 'flattened_art_required': True, 'files': changes,
                'source_sha256': {p.relative_to(ROOT).as_posix(): digest(p.read_bytes())
                    for base in (ROOT/'runtime',) for p in sorted(base.rglob('*.java'))}}
    for item in changes:
        (output/(item['file']+'.new')).write_bytes((staged/item['file']).read_bytes())
        (output/(item['file']+'.new')).replace(output/item['file'])
    (output/'manifest.json.new').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    (output/'manifest.json.new').replace(output/'manifest.json')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__': main()
