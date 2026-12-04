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
from runtime_dex import Dex, nio_prefix, sim_prefix, file_prefix

ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK = 'efa8e4fa2b88389c6217161df64617a00cb6f51f186286e885e6e308f8dad4c8'
CORE = '76fb9520725e078a830d9d3c57a4b930cb48fcb9592f496fce74649b07d3d1ec'
NIO = 'Lsun/nio/fs/UnixNativeDispatcher;->open(Lsun/nio/fs/UnixPath;II)I'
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


def digest(data): return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--framework', type=Path, default=ROOT/'build/engine-audit/framework.jar')
    parser.add_argument('--core', type=Path, default=ROOT/'build/engine-audit/core-oj-device.jar')
    args = parser.parse_args()
    for path, expected in ((args.framework, FRAMEWORK), (args.core, CORE)):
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
    changes = []
    # Detect if core-oj already contains HChangerNio (e.g. installed by build_runtime_core.py).
    # If so, skip injecting it again — D8 rejects duplicate class definitions.
    with zipfile.ZipFile(args.core) as _cz:
        _core_dex = Dex(_cz.read('classes.dex'))
        _core_has_nio = any('HChangerNio' in t for t in _core_dex.types)
    del _core_dex, _cz
    # Detect if framework already has HChangerTelephony (prior runtime install with numeric/name only).
    # If so, inject HChangerSim (new class name) instead to avoid D8 duplicate-class rejection,
    # and only instrument the not-yet-patched iccid/imsi/phone TelephonyManager methods.
    with zipfile.ZipFile(args.framework) as _fz:
        _fw_dex = Dex(_fz.read('classes3.dex'))
        _fw_has_telephony = any('HChangerTelephony' in t for t in _fw_dex.types)
    del _fw_dex, _fz
    pairs = []
    if not _core_has_nio:
        pairs.append((args.core, 'apex/com.android.art/javalib/core-oj.jar', 'classes.dex', 'sun/nio/fs/HChangerNio.class'))
    if _fw_has_telephony:
        # Injected as one D8 merge; nested Entry classes must travel with their outer class.
        upgrade_helpers = sorted(p.relative_to(classes).as_posix() for name in
                                 ('HChangerSim', 'HChangerWifi', 'HChangerSensor', 'HChangerCamera')
                                 for p in (classes/'android/util').glob(name + '*.class'))
        if len(upgrade_helpers) != 7: raise ValueError('Unexpected helper class set: ' + repr(upgrade_helpers))
        pairs.append((args.framework, 'framework/framework.jar', 'classes3.dex', upgrade_helpers))
    else:
        pairs.append((args.framework, 'framework/framework.jar', 'classes3.dex', 'android/util/HChangerTelephony.class'))
    for source, target, dexname, helper in pairs:
        with zipfile.ZipFile(source) as archive:
            original = archive.read(dexname)
            original_dex = Dex(original)
            hidden_flags = original_dex.hidden_api()
            # R8 incorrectly gates DEX 040 behind its development API level.
            # Its format change concerns simple-name characters. These pinned
            # inputs contain no whitespace in member/type names, so use 039
            # during normalization and restore the input magic afterwards.
            if original[:8] == b'dex\n040\0':
                if any(any(c.isspace() for c in name) for name in original_dex.methods + original_dex.fields + original_dex.types):
                    raise ValueError('040-only simple names require another compiler')
                original_dex.data[:8] = b'dex\n039\0'; original = original_dex.finish()
            intermediate = build/('core-original.dex' if source == args.core else 'framework-original.dex')
            intermediate.write_bytes(original)
            min_api = 32
            merged = d8([intermediate, *(classes/h for h in ([helper] if isinstance(helper, str) else helper))], build/('core-merge' if source == args.core else 'framework-merge'), min_api)
            dex = Dex(merged)
            if source == args.core:
                prefixes = {NIO: nio_prefix,
                    'Ljava/io/FileInputStream;-><init>(Ljava/io/File;)V':file_prefix(),
                    'Ljava/io/RandomAccessFile;-><init>(Ljava/io/File;Ljava/lang/String;)V':file_prefix(True)}
            else:
                if _fw_has_telephony:
                    # Upgrade: numeric/name already hooked; only add iccid/imsi/phone via HChangerSim.
                    sim_upgrade = {k: v for k, v in SIM_NAMES.items() if v in ('iccid', 'imsi', 'phone')}
                    prefixes = {method: sim_prefix(sim_upgrade[method.split('->')[1].split('(')[0]])
                        for method in dex.methods if method.startswith('Landroid/telephony/TelephonyManager;->')
                        and method.split('->')[1].split('(')[0] in sim_upgrade
                        and method.endswith(')Ljava/lang/String;')}
                    if len(prefixes) < 3: raise ValueError('Missing telephony upgrade targets (iccid/imsi/phone)')
                else:
                    # Fresh: inject HChangerTelephony with all hooks.
                    prefixes = {method: sim_prefix(SIM_NAMES[method.split('->')[1].split('(')[0]])
                        for method in dex.methods if method.startswith('Landroid/telephony/TelephonyManager;->')
                        and method.split('->')[1].split('(')[0] in SIM_NAMES
                        and method.endswith(')Ljava/lang/String;')}
                    if len(prefixes) < 10: raise ValueError('Missing telephony API targets')
            instrumented, touched = dex.instrument(prefixes)
            intermediate = build/('core-instrumented.dex' if source == args.core else 'framework-instrumented.dex')
            intermediate.write_bytes(instrumented)
            canonical = d8([intermediate], build/('core-final' if source == args.core else 'framework-final'), min_api)
            restored = Dex(canonical)
            restored.data[:8] = archive.read(dexname)[:8]
            canonical = restored.restore_hidden_api(hidden_flags)
            checked = build/('core-deploy.dex' if source == args.core else 'framework-deploy.dex')
            checked.write_bytes(canonical)
            run(tool/'dexdump.exe', '-c', checked)
            # Ensure every target survived normalization with the exact injected
            # invocation, plus the expected helper declaration and no stubs.
            final = Dex(canonical)
            code_by_name = {final.methods[m[3]]:m[2] for _,_,_,groups in final.classes() for group in groups for m in group}
            for method in touched:
                code = code_by_name[method]
                if final.u16(code+16) & 255 not in (0x71,0x77): raise ValueError('Missing entry invocation: '+method)
                called = final.methods[final.u16(code+18)]
                if source == args.core:
                    expected_hook = 'HChangerNio;->redirect'
                elif _fw_has_telephony:
                    expected_hook = 'HChangerSim;->'
                else:
                    expected_hook = 'HChangerTelephony;->'
                if expected_hook not in called:
                    raise ValueError('Wrong hook target: '+method)
            filename = 'core-oj.jar' if source == args.core else 'framework.jar'
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as result:
                for entry in archive.infolist():
                    if entry.filename.upper().startswith('META-INF/') and entry.filename.upper().endswith(('.SF','.RSA','.DSA','.EC')):
                        continue
                    result.writestr(entry, canonical if entry.filename == dexname else archive.read(entry))
            data = buffer.getvalue(); (staged/filename).write_bytes(data)
            changes.append({'target':target,'file':filename,'before_sha256':digest(source.read_bytes()),
                            'after_sha256':digest(data),'methods':touched,
                            'hidden_api_members_preserved':len(hidden_flags)})
    manifest = {'schema':1,'id':'hchanger-runtime-1','status':'offline-built-not-device-accepted',
                'sdk_dex_validation':'passed',
                'api':'32','flattened_art_required':True,'files':changes,
                'source_sha256':{p.relative_to(ROOT).as_posix():digest(p.read_bytes())
                    for base in (ROOT/'runtime',) for p in sorted(base.rglob('*.java'))}}
    # Publish only after both SDK checks. A failed build cannot re-enable the
    # quarantined installer manifest or publish just one validated library.
    for item in changes:
        (output/(item['file']+'.new')).write_bytes((staged/item['file']).read_bytes())
        (output/(item['file']+'.new')).replace(output/item['file'])
    (output/'manifest.json.new').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    (output/'manifest.json.new').replace(output/'manifest.json')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__': main()
