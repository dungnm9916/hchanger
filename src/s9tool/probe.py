from __future__ import annotations
import html
import json
import time
from pathlib import Path
from .adb import DeviceError
from .rom import HASHES
from .storage import write_json

PACKAGE = "vn.local.s9probe"


def verify(adb, serial, apk, output, profile=None):
    info = adb.inspect(serial)
    if info["twrp"] or info["api"] != "32":
        raise DeviceError("Probe yêu cầu Android API 32 đang chạy")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    samples, components = [], {}
    for name, expected in HASHES.items():
        path = '/system/' + name
        if name.startswith('apex/'):
            path = '/' + name
        result = adb.shell(serial, 'sha256sum ' + path, check=False)
        actual = result.split()[0] if result else ''
        components[name] = {"expected": expected, "actual": actual,
                            "status": "match" if actual == expected else "different" if len(actual) == 64 else "unverified"}
    existing = adb.shell(serial, 'pm path ' + PACKAGE, check=False)
    installed = False
    cleanup = "not-needed"
    error = None
    try:
        if existing:
            raise DeviceError("Probe cùng tên đã có; giữ nguyên, không ghi đè dữ liệu")
        result = adb.run(['install', '--no-incremental', str(apk)], serial, timeout=180)
        if 'Success' not in result:
            raise DeviceError(result)
        installed = True
        for n in range(2):
            adb.log(f"Probe {serial}: mẫu {n+1}/2")
            adb.shell(serial, 'am force-stop ' + PACKAGE)
            adb.shell(serial, 'run-as ' + PACKAGE + ' rm -f files/report.json')
            adb.shell(serial, 'am start -W -n ' + PACKAGE + '/.MainActivity', timeout=45)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                raw = adb.shell(serial, 'run-as ' + PACKAGE + ' cat files/report.json', check=False)
                try:
                    sample = json.loads(raw)
                    if sample.get('schema') == 1:
                        samples.append(sample)
                        try:
                            image=adb.run(['exec-out','screencap','-p'],serial,binary=True)
                            if image.startswith(b'\x89PNG\r\n\x1a\n'):
                                (output/f'screen-{n+1}.png').write_bytes(image)
                        except Exception as exc: adb.log('Không chụp được màn hình probe: '+str(exc))
                        break
                except ValueError:
                    pass
                time.sleep(2)
            else:
                raise DeviceError('Probe không xuất báo cáo trong 45 giây')
    except Exception as exc:
        error = str(exc)
    finally:
        if installed:
            try:
                result = adb.run(['uninstall', PACKAGE], serial, timeout=60)
                cleanup = 'removed' if 'Success' in result else 'failed'
            except Exception:
                cleanup = 'failed'
    checks = []
    if profile:
        mapping = {'display.dpi': 'dpi',
                   'memory.totalBytes': 'memoryTotal', 'kernel.release': 'kernelRelease',
                   'gps.latitude': 'latitude', 'gps.longitude': 'longitude'}
        for key, field in mapping.items():
            if key not in profile.get('extended', {}) or profile['extended'].get(key.split('.')[0]+'.enabled') != 'true':
                continue
            expected = profile['extended'][key]
            values = [s.get(field) for s in samples]
            comparable = bool(values) and all(v is not None for v in values)
            def equal(v):
                try:
                    return abs(float(v)-float(expected)) <= (1e-5 if key.startswith('gps.') else 0)
                except (ValueError, TypeError):
                    return str(v) == expected
            status = 'unverified' if not comparable else 'match' if all(equal(v) for v in values) else 'different'
            checks.append({'key': key, 'expected': expected, 'observed': values, 'status': status})
        ext = profile.get('extended', {})
        if ext.get('display.enabled') == 'true':
            expected = sorted([int(ext['display.width']), int(ext['display.height'])])
            values = [sorted([s.get('width', 0), s.get('height', 0)]) for s in samples]
            checks.append({'key': 'display.size', 'expected': expected, 'observed': values,
                           'status': 'unverified' if not values else 'match' if all(v == expected for v in values) else 'different'})
        identity_mapping = {'gpu.vendor':'gpuVendor','gpu.renderer':'gpuRenderer','gpu.version':'gpuVersion',
                            'operator.numeric':'simOperator','operator.name':'simOperatorName'}
        for key, field in identity_mapping.items():
            if key in profile.get('identity', {}):
                expected = profile['identity'][key]; values = [s.get(field) for s in samples]
                checks.append({'key':key, 'expected':expected, 'observed':values,
                               'status':'unverified' if not values or None in values else 'match' if all(v == expected for v in values) else 'different'})
        if profile.get('extended',{}).get('cpu.enabled')=='true':
            expected=int(profile['extended']['cpu.coreCount']);values=[sample.get('runtimeAvailableProcessors') for sample in samples]
            checks.append({'key':'cpu.runtimeAvailableProcessors','expected':expected,'observed':values,
                           'status':'unverified' if not values or None in values else 'match' if all(v==expected for v in values) else 'different'})
        for field, expected in [('model',profile.get('identity',{}).get('model')),('product',profile.get('extended',{}).get('hardware.product'))]:
            if expected and field not in profile.get('build',{}):
                values=[sample.get('build',{}).get(field) for sample in samples]
                checks.append({'key':'reference.'+field,'expected':expected,'observed':values,
                               'status':'unverified' if not values or None in values else 'match' if all(v==expected for v in values) else 'different'})
        for field, expected in profile.get('build', {}).items():
            values = [s.get('build', {}).get(field) for s in samples]
            checks.append({'key': 'build.'+field, 'expected': expected, 'observed': values,
                           'status': 'unverified' if not values or None in values else 'match' if all(v == expected for v in values) else 'different'})
        ext = profile.get('extended', {})
        if ext.get('install.enabled') == 'true':
            for key, field in [('install.firstMillis', 'firstInstallTime'), ('install.updateMillis', 'lastUpdateTime')]:
                values = [s.get(field) for s in samples]
                expected = ext.get(key)
                per_package = ext.get('install.perPackage') == 'true'
                status = 'unverified' if per_package or expected is None or not values or None in values else 'match' if all(str(v) == expected for v in values) else 'different'
                checks.append({'key': key, 'expected': expected, 'observed': values, 'status': status})
    result = {'schema': 1, 'device': info, 'components': components, 'samples': samples,
              'checks': checks, 'cleanup': cleanup, 'error': error,
              'scope': 'Java API + app-controlled Location getters; not hardware/native attestation',
              'status': 'complete' if len(samples) == 2 and cleanup == 'removed' else 'partial'}
    write_json(output/'report.json', result)
    (output/'report.html').write_text('<!doctype html><meta charset="utf-8"><title>S9 Tool report</title>'
                                    '<h1>Báo cáo S9 Tool</h1><pre>'+html.escape(json.dumps(result, ensure_ascii=False, indent=2))+'</pre>', encoding='utf-8')
    return output
