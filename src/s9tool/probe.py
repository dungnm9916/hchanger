from __future__ import annotations
import html
import hashlib
import json
import re
import time
from pathlib import Path
from .adb import DeviceError
from .rom import HASHES
from .storage import write_json
from .runtime_patch import accepted_hashes, sim_mode, patched_hashes

PACKAGE = "vn.local.s9probe"
# Exact captured APK restored and independently observed on S9, not a signer bypass.
# native-gpu-s9-qualification-20261030/abi32-01/original-arm64-Probe.apk;
# receipt d9d1518cbd47b7c0216a27e293c633dad99b051e09465eec30785d5818c514b3.
# Its GPU library SHA1911f59... is also present in observe-restored18/report.json.
QUALIFIED_EXISTING_APKS = frozenset({'e89e0b409838f2b20f6c679f1e193efacfa7dafe3525c0092fd2e490a295cd8c'})
# Exact .5 -> priority-property collector pair; signer equality is pinned in
# full-qa-20261105/probe6-upgrade-pins.json. Android -r also enforces the signer.
PROBE_UPGRADE_PAIRS = frozenset({(
    '2710c72ece76e7cdcbc387f62bc3a1036b8a9cdf2cb3ec0ca310672088eccedc',
    'a8a875bff34e3429141f7338278042eafb5e580cd29b4ad416e9c2e734111358')})


def _installed_path(value):
    if not isinstance(value,str):raise DeviceError('Không xác minh được đường dẫn APK Probe')
    match=re.fullmatch(r'package:(/data/app/(?:[A-Za-z0-9_~=+.-]+/){1,3}base\.apk)\s*',value)
    if not match or len(value)>1024 or any(part in ('.','..') for part in match[1].split('/')):
        raise DeviceError('Probe hiện có cần đúng một base.apk; từ chối split hoặc đường dẫn không rõ')
    return match[1]


def _apk_hash(adb,serial,path):
    value=adb.shell(serial,'sha256sum '+path,check=False)
    match=re.fullmatch(r'([0-9a-f]{64})\s+'+re.escape(path)+r'\s*',value) if isinstance(value,str) else None
    if not match:raise DeviceError('Không xác minh được SHA-256 APK Probe hiện có')
    return match[1]


def _provided_hash(apk):
    path=Path(apk)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>32*1024**2:
        raise DeviceError('Cần APK Probe đầu vào bình thường, tối đa32MiB để xác minh tái dùng')
    with path.open('rb') as stream:data=stream.read(32*1024**2+1)
    if len(data)>32*1024**2:raise DeviceError('APK Probe vượt giới hạn32MiB')
    return hashlib.sha256(data).hexdigest()


def _run_id(sample):
    provenance=sample.get('provenance') if isinstance(sample,dict) else None
    value=provenance.get('run_id') if isinstance(provenance,dict) else None
    return value if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',value) else None


def valid_reuse_evidence(report):
    """Validate the complete recorded reuse binding, never just cleanup='preserved'."""
    proof=report.get('reuse_evidence');samples=report.get('samples')
    if not isinstance(proof,dict) or not isinstance(samples,list) or len(samples)!=2:return False
    digest=proof.get('installed_apk_sha256');provided=proof.get('provided_apk_sha256')
    if not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest):return False
    try:
        if _installed_path('package:'+proof['installed_apk_path'])!=proof['installed_apk_path']:return False
    except (ValueError,TypeError,KeyError,DeviceError):return False
    try:
        provided_matches=(proof.get('qualification')=='provided-apk-exact-sha256' and
            digest==provided and _provided_hash(proof['provided_apk_path'])==provided)
    except (OSError,ValueError,TypeError,KeyError,DeviceError):provided_matches=False
    if not (provided_matches or proof.get('qualification')=='pinned-device-observed-arm64' and digest in QUALIFIED_EXISTING_APKS):return False
    if (type(proof.get('schema')) is not int or proof['schema']!=1 or proof.get('apk_rechecked_sha256')!=digest or
            proof.get('package_data_preserved') is not True or proof.get('report_deleted') is not False):return False
    ids=[_run_id(s) for s in samples]
    boots=[s.get('bootId') if isinstance(s,dict) else None for s in samples]
    if (None in ids or len(set(ids))!=2 or proof.get('run_ids')!=ids or
            proof.get('prior_run_id') in ids or proof.get('boot_ids')!=boots or
            not all(isinstance(b,str) and b and b==boots[0] for b in boots)):return False
    freshness=proof.get('freshness')
    if not isinstance(freshness,list) or len(freshness)!=2:return False
    for s,f in zip(samples,freshness):
        if not isinstance(f,dict):return False
        p=s.get('provenance',{})
        if not isinstance(p,dict):return False
        started=p.get('started_elapsed_ms');finished=p.get('finished_elapsed_ms');baseline=f.get('minimum_started_elapsed_ms')
        if (s.get('bootIdAfter')!=s.get('bootId') or p.get('boot_id')!=s.get('bootId') or
                f.get('boot_before')!=s.get('bootId') or f.get('boot_after')!=s.get('bootId') or
                type(baseline) is not int or baseline<0 or type(started) is not int or
                type(finished) is not int or started<baseline or finished<started or
                f.get('previous_report_sha256')==f.get('report_sha256')):return False
        try:sample_hash=hashlib.sha256(json.dumps(s,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()
        except (ValueError,TypeError,UnicodeError,RecursionError):return False
        if f.get('sample_sha256')!=sample_hash:return False
        if any(not isinstance(f.get(k),str) or not re.fullmatch('[0-9a-f]{64}',f[k])
               for k in ('previous_report_sha256','report_sha256')):return False
    return True


def cpu_identities(text):
    if not isinstance(text,str): return None
    result=[]
    try:
        for block in re.split(r'\n\s*\n',text.strip()):
            fields=dict(line.split(':',1) for line in block.splitlines() if ':' in line)
            fields={key.strip():value.strip() for key,value in fields.items()}
            if 'processor' not in fields: continue
            if int(fields['processor']) != len(result): return None
            result.append([int(fields['CPU implementer'],16),int(fields['CPU part'],16),
                           int(fields['CPU variant'],0),int(fields['CPU revision'],10)])
    except (KeyError,ValueError): return None
    return result or None


def all_slots_absent(samples):
    return bool(samples) and all(s.get('simSlotStates') and
        all(state == 1 for state in s['simSlotStates']) for s in samples)


def vulkan_device_name(sample, index=0):
    """One complete JNI reading, using the bounded raw envelope as authority."""
    from .otistx_gpu_observations import review_gpu
    try:
        review = review_gpu(sample, index)
        value = next(row['value'] for row in review['rows'] if row['key'] == 'gpu.vulkan')
        if value != sample.get('gpuObservations', {}).get('vulkan'):
            return None
        if (value.get('status') != 'OBSERVED' or value.get('api_domain') != 'VULKAN' or
                any(type(value.get(key)) is not int or value[key] != 0 for key in
                    ('create_result', 'count_result', 'list_result')) or
                value.get('list_called') is not True or value.get('instance_destroy_called') is not True or
                value.get('error_code') is not None or any(type(value.get(key)) is not int or value[key] != 1 for key in
                    ('initial_device_count', 'returned_device_count'))):
            return None
        devices = value.get('devices')
        if not isinstance(devices, list) or len(devices) != 1:
            return None
        device = devices[0]
        name = device.get('name')
        if (device.get('source') != 'vkGetPhysicalDeviceProperties' or device.get('status') != 'OBSERVED' or
                device.get('result_status') != 'VOID_API' or
                device.get('name_truncated') is not False or not isinstance(name, str) or
                not 0 < len(name.encode('utf-8')) < 256 or '\x00' in name):
            return None
        return name
    except (ValueError, TypeError, AttributeError, StopIteration, UnicodeError, RecursionError):
        return None


def verify(adb, serial, apk, output, profile=None, *, package=PACKAGE):
    if package not in (PACKAGE, PACKAGE+".observer2"):
        raise ValueError("Unsupported observer package")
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
        accepted = accepted_hashes(name, expected)
        components[name] = {"expected": actual if actual in accepted else expected, "actual": actual,
                            "status": "match" if actual in accepted else "different" if len(actual) == 64 else "unverified"}
    from .rom_compatibility import match_components,match_shared_snapshot_components
    observed={name:components[name]['actual'] for name in HASHES}
    contract=match_components(observed) or match_shared_snapshot_components(observed)
    # A boot pair is accepted only as part of the complete eight-component cohort.
    for item in components.values():
        item['status']='match' if contract else 'different' if len(item['actual'])==64 else 'unverified'
        if contract:item['expected']=item['actual']
    components['rom.contract']={'status':'match' if contract else 'unverified' if any(
        components[name]['status']=='unverified' for name in HASHES) else 'different',
        'expected':'complete pinned component set','actual':contract or 'not-verified'}
    try:
        patched = patched_hashes()
        states = [components[name]['actual'] == digest for name,digest in patched.items()]
        if any(states) and not all(states):
            components['runtime.pair'] = {'status':'different','expected':'both runtime libraries patched',
                                           'actual':'partial update'}
    except (OSError,ValueError,KeyError): pass
    existing = adb.shell(serial, 'pm path ' + package, check=False)
    installed = False
    cleanup = "not-needed"
    error = None
    reuse=None
    try:
        if existing:
            apk_path=_installed_path(existing);provided=_provided_hash(apk);digest=_apk_hash(adb,serial,apk_path)
            upgraded_from=None
            if (digest,provided) in PROBE_UPGRADE_PAIRS:
                upgraded_from=digest
                adb.log('Đang cập nhật thành phần kiểm tra; giữ dữ liệu Probe hiện có.')
                result=adb.run(['install','--no-incremental','-r',str(apk)],serial,timeout=180)
                if 'Success' not in result:
                    raise DeviceError('Chưa cập nhật được Probe; không gỡ ứng dụng hoặc xóa dữ liệu: '+result)
                apk_path=_installed_path(adb.shell(serial,'pm path '+package,check=False))
                digest=_apk_hash(adb,serial,apk_path)
                if digest!=provided:
                    raise DeviceError('APK Probe sau cập nhật chưa khớp hash đầu vào; dừng đo và giữ dữ liệu')
            if digest!=provided and digest not in QUALIFIED_EXISTING_APKS:
                raise DeviceError('Probe hiện có không khớp APK đầu vào hoặc APK ARM64 đã đối chiếu; giữ nguyên dữ liệu')
            prior=adb.shell(serial,'run-as '+package+' cat files/report.json',check=False)
            if not isinstance(prior,str) or len(prior.encode('utf-8'))>2*1024**2:
                raise DeviceError('Báo cáo Probe cũ vượt giới hạn2MiB hoặc không đọc được')
            try:prior_sample=json.loads(prior)
            except (ValueError,TypeError):prior_sample=None
            reuse=dict(schema=1,installed_apk_path=apk_path,installed_apk_sha256=digest,
                provided_apk_path=str(Path(apk).resolve()),provided_apk_sha256=provided,
                qualification='provided-apk-exact-sha256' if digest==provided else 'pinned-device-observed-arm64',
                prior_run_id=_run_id(prior_sample),package_data_preserved=True,report_deleted=False,
                run_ids=[],boot_ids=[],freshness=[])
            if upgraded_from:reuse['upgraded_from_sha256']=upgraded_from
            cleanup='preserved'
        else:
            result = adb.run(['install', '-g', '--no-incremental', str(apk)], serial, timeout=180)
            if 'Success' not in result:raise DeviceError(result)
            installed = True
        for n in range(2):
            adb.log(f"Probe {serial}: mẫu {n+1}/2")
            adb.shell(serial, 'am force-stop ' + package)
            if reuse:
                boot_before=adb.shell(serial,'cat /proc/sys/kernel/random/boot_id').strip()
                if not re.fullmatch(r'[0-9a-fA-F-]{36}',boot_before):raise DeviceError('Thiếu boot ID để xác minh Probe tái dùng')
                uptime=adb.shell(serial,'cat /proc/uptime').strip().split()
                if not uptime or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?',uptime[0]):raise DeviceError('Thiếu uptime để xác minh mẫu Probe mới')
                whole,_,fraction=uptime[0].partition('.')
                minimum=int(whole)*1000+int((fraction+'000')[:3])
                previous_hash=hashlib.sha256(prior.encode('utf-8')).hexdigest()
            else:adb.shell(serial, 'run-as ' + package + ' rm -f files/report.json')
            adb.shell(serial, 'am start -W -n ' + package + ('/.MainActivity' if package==PACKAGE else '/vn.local.s9probe.MainActivity'), timeout=45)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                raw = adb.shell(serial, 'run-as ' + package + ' cat files/report.json', check=False)
                try:
                    if reuse and (not isinstance(raw,str) or len(raw.encode('utf-8'))>2*1024**2):
                        raise DeviceError('Báo cáo Probe tái dùng vượt giới hạn2MiB')
                    sample = json.loads(raw)
                    fresh=True
                    if reuse:
                        p=sample.get('provenance',{}) if isinstance(sample,dict) else {}
                        run=_run_id(sample);started=p.get('started_elapsed_ms');finished=p.get('finished_elapsed_ms')
                        fresh=(run is not None and run!=reuse['prior_run_id'] and run not in reuse['run_ids'] and
                            hashlib.sha256(raw.encode('utf-8')).hexdigest()!=previous_hash and
                            sample.get('bootId')==boot_before and sample.get('bootIdAfter')==boot_before and
                            p.get('boot_id')==boot_before and type(started) is int and started>=minimum and
                            type(finished) is int and finished>=started)
                    if isinstance(sample,dict) and sample.get('schema') == 1 and fresh:
                        if reuse:
                            boot_after=adb.shell(serial,'cat /proc/sys/kernel/random/boot_id').strip()
                            if boot_after!=boot_before:raise DeviceError('Boot thay đổi trong lúc đo Probe tái dùng')
                            reuse['run_ids'].append(run);reuse['boot_ids'].append(boot_before)
                            reuse['freshness'].append(dict(boot_before=boot_before,boot_after=boot_after,
                                minimum_started_elapsed_ms=minimum,previous_report_sha256=previous_hash,
                                report_sha256=hashlib.sha256(raw.encode('utf-8')).hexdigest(),
                                sample_sha256=hashlib.sha256(json.dumps(sample,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()))
                            prior=raw
                        samples.append(sample)
                        try:
                            image=adb.run(['exec-out','screencap','-p'],serial,binary=True)
                            if image.startswith(b'\x89PNG\r\n\x1a\n'):
                                (output/f'screen-{n+1}.png').write_bytes(image)
                        except Exception as exc: adb.log('Không chụp được màn hình probe: '+str(exc))
                        break
                except (ValueError,TypeError,AttributeError):
                    pass
                time.sleep(2)
            else:
                raise DeviceError('Probe không xuất báo cáo trong 45 giây')
        if reuse:
            if _installed_path(adb.shell(serial,'pm path '+package,check=False))!=reuse['installed_apk_path']:
                raise DeviceError('APK Probe thay đổi đường dẫn trong lúc đo')
            reuse['apk_rechecked_sha256']=_apk_hash(adb,serial,reuse['installed_apk_path'])
            if not valid_reuse_evidence({'samples':samples,'reuse_evidence':reuse}):
                raise DeviceError('Bằng chứng tái dùng Probe không đủ hoặc APK đã thay đổi')
    except Exception as exc:
        error = str(exc)
    finally:
        if installed:
            try:
                result = adb.run(['uninstall', package], serial, timeout=60)
                cleanup = 'removed' if 'Success' in result else 'failed'
            except Exception:
                cleanup = 'failed'
    checks = []
    if profile:
        for key,field in (('locale','locale'),('timezone','timezone')):
            if key in profile.get('workflow',{}):
                expected=profile['workflow'][key];values=[sample.get(field) for sample in samples]
                checks.append({'key':'region.'+key,'expected':expected,'observed':values,
                    'status':'unverified' if not values or None in values else 'match' if all(v==expected for v in values) else 'different'})
        if profile.get('extended',{}).get('gps.enabled')=='true':
            fixes=[sample.get('gpsFix') for sample in samples]
            fresh=bool(fixes) and all(k in profile.get('extended',{}) for k in ('gps.latitude','gps.longitude')) and all(isinstance(fix,dict) and fix.get('provider')=='gps' and
                isinstance(fix.get('ageMillis'),(int,float)) and 0<=fix['ageMillis']<=120000 for fix in fixes)
            def fix_matches(fix):
                try:return abs(float(fix['latitude'])-float(profile['extended']['gps.latitude']))<=1e-5 and abs(float(fix['longitude'])-float(profile['extended']['gps.longitude']))<=1e-5
                except (KeyError,TypeError,ValueError):return False
            checks.append({'key':'region.gpsFix','expected':{k:profile['extended'].get(k) for k in ('gps.latitude','gps.longitude')},
                'observed':fixes,'status':'unverified' if not fresh else 'match' if all(fix_matches(fix) for fix in fixes) else 'different',
                'detail':'Fresh LocationManager GPS-provider reading, maximum age 120 seconds; not satellite/hardware attestation'})
        country=profile.get('legacy',{}).get('generator',{}).get('country')
        if country and profile.get('identity',{}).get('operator.mode','virtual')=='virtual':
            values=[sample.get('simCountryIso') for sample in samples]
            checks.append({'key':'region.simCountryIso','expected':country.lower(),'observed':values,
                'status':'unverified' if not values or None in values else 'match' if all(v==country.lower() for v in values) else 'different'})
        mapping = {'display.dpi': 'dpi',
                   'memory.totalBytes': 'memoryTotal', 'kernel.release': 'kernelRelease',
                   'gps.latitude': 'latitude', 'gps.longitude': 'longitude',
                   'gps.altitude':'altitude','gps.speed':'speed','gps.bearing':'bearing',
                   'gps.accuracy':'accuracy','gps.verticalAccuracy':'verticalAccuracy',
                   'gps.speedAccuracy':'speedAccuracy','gps.bearingAccuracy':'bearingAccuracy',
                   'kernel.version':'kernelVersion'}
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
            values = [sorted([s['width'],s['height']]) if all(type(s.get(k)) is int and s[k]>0 for k in ('width','height')) else None for s in samples]
            checks.append({'key': 'display.size', 'expected': expected, 'observed': values,
                           'status': 'unverified' if not values or None in values else 'match' if all(v == expected for v in values) else 'different'})
        identity_mapping = {'gpu.vendor':'gpuVendor','gpu.renderer':'gpuRenderer','gpu.version':'gpuVersion',
                            'operator.numeric':'simOperator','operator.name':'simOperatorName'}
        for key, field in identity_mapping.items():
            if key in profile.get('identity', {}):
                expected = profile['identity'][key]; values = [s.get(field) for s in samples]
                requested = expected
                physical_absent = key.startswith('operator.') and sim_mode(profile) == 'physical' and all_slots_absent(samples)
                if physical_absent: expected = ''
                checks.append({'key':key, 'expected':expected, 'observed':values,
                               'status':'unverified' if not values or None in values else 'match' if all(v == expected for v in values) else 'different'})
                if physical_absent:
                    checks[-1].update(requested=requested, policy='physical-sim-absent',
                        reason='Khe SIM vắng; giữ quy tắc SIM của ROM, không áp dụng nhà mạng ảo')
        if 'gpu.renderer' in profile.get('identity', {}):
            expected = profile['identity']['gpu.renderer']
            values = [vulkan_device_name(sample, index) for index, sample in enumerate(samples)]
            checks.append({'key':'gpu.vulkan.deviceName','expected':expected,'observed':values,
                'status':'unverified' if not values or None in values else 'match' if all(v==expected for v in values) else 'different',
                'scope':'Logical device name only; numeric capabilities and hardware IDs remain physical'})
        if sim_mode(profile) == 'virtual':
            for key,field in (('operator.networkNumeric','networkOperator'),('operator.networkName','networkOperatorName')):
                expected=profile.get('identity',{}).get('operator.numeric' if key.endswith('Numeric') else 'operator.name')
                values=[s.get(field) for s in samples]
                checks.append({'key':key,'expected':expected,'observed':values,
                    'status':'unverified' if not values or None in values else 'match' if all(v==expected for v in values) else 'different'})
        if profile.get('extended',{}).get('cpu.enabled')=='true':
            expected=int(profile['extended']['cpu.coreCount']);values=[sample.get('runtimeAvailableProcessors') for sample in samples]
            checks.append({'key':'cpu.runtimeAvailableProcessors','expected':expected,'observed':values,
                           'status':'unverified' if not values or None in values else 'match' if all(v==expected for v in values) else 'different'})
            expected=profile['extended'].get('cpu.maxFrequenciesKHz','').split(',')
            values=[sample.get('cpuMaxFrequenciesKHz') for sample in samples]
            comparable=bool(values) and all(isinstance(v,list) and len(v)==len(expected) and None not in v for v in values)
            checks.append({'key':'cpu.maxFrequenciesKHz','expected':expected,'observed':values,
                           'status':'unverified' if not comparable else 'match' if all(v==expected for v in values) else 'different'})
            for key, field in (('cpu.streamMaxFrequenciesKHz','cpuStreamMaxFrequenciesKHz'),
                               ('cpu.randomAccessMaxFrequenciesKHz','cpuRandomAccessMaxFrequenciesKHz'),
                               ('cpu.osMaxFrequenciesKHz','cpuOsMaxFrequenciesKHz')):
                values=[sample.get(field) for sample in samples]
                comparable=bool(values) and all(isinstance(v,list) and len(v)==len(expected) and None not in v for v in values)
                checks.append({'key':key,'expected':expected,'observed':values,
                    'status':'unverified' if not comparable else 'match' if all(v==expected for v in values) else 'different'})
            if profile['extended'].get('cpu.identities'):
                expected=[[int(a,16),int(b,16),int(c),int(d)] for a,b,c,d in
                          (part.split(':') for part in profile['extended']['cpu.identities'].split(','))]
                values=[cpu_identities(sample.get('cpuinfo')) for sample in samples]
                checks.append({'key':'cpu.identities','expected':expected,'observed':values,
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
        # Do not turn lack of a measurement into a verified result. These
        # configuration fields currently require the independent extended probe.
        measured = {c['key'] for c in checks}
        extra_fields = {'cpu.identities', 'cpu.maxFrequenciesKHz', 'kernel.version',
                        'kernel.builder', 'kernel.uptimeBaseMillis', 'gps.altitude',
                        'gps.speed', 'gps.bearing', 'gps.accuracy', 'gps.verticalAccuracy',
                        'gps.speedAccuracy', 'gps.bearingAccuracy', 'step.base',
                        'step.perSecond', 'step.shared'}
        for key in sorted(extra_fields):
            if key in ext and key not in measured and ext.get(key.split('.')[0]+'.enabled') == 'true':
                checks.append({'key':key,'expected':ext[key],'observed':[], 'status':'unverified',
                               'detail':'Probe sản phẩm chưa đo đường API này; không suy từ readback file.'})
        for group in ('main','vendor'):
            for key,value in profile.get('pchanger',{}).get(group,{}).items():
                # Build exposes the system namespace only. A matching Build
                # value cannot establish the separate vendor namespace.
                field={'.brand=':'brand','.manufacturer=':'manufacturer','.model=':'model',
                    '.device=':'device','.name=':'product','.fingerprint=':'fingerprint',
                    '.id=':'id','.incremental=':'incremental','.release=':'release',
                    '.utc=':'timeMillis','.tags=':'tags','.type=':'type','.user=':'user',
                    '.host=':'host','.bootloader=':'bootloader'}.get(key) if group=='main' else None
                values=[s.get('build',{}).get(field) for s in samples] if field else []
                if field=='timeMillis':
                    # Build.TIME is milliseconds, ro.build.date.utc is seconds.
                    # There is no public Build.DATE string API; do not derive it.
                    values=[str(v//1000) if type(v) is int and v>=0 and v%1000==0 else None for v in values]
                native=None
                if not field:
                    from .native_properties import readings
                    native=[readings(s,group,key) for s in samples]
                    values=[list(items.values()) if items else None for items in native]
                status='unverified' if not values or None in values else 'match' if all(v==value for v in values) else 'different'
                if native is not None and values and None not in values:
                    status='match' if all(all(v==value for v in items.values()) for items in native) else 'different'
                checks.append({'key':'pchanger.'+group+'.'+key,'expected':value,'observed':values,
                               **({'native_properties':native} if native is not None else {}),
                               'status':status,'detail':'Đo trực tiếp Build.'+field+' qua ứng dụng; không chứng nhận mọi property cùng hậu tố.' if field else
                               'Đối chiếu property qua Bionic trong tiến trình Probe; không suy từ ADB/file readback. Thiếu dữ liệu, namespace không lộ hoặc nhóm bị cắt giữ là chưa xác minh.'})
        for key,field in (('platform','platform'),('soc.manufacturer','socManufacturer'),('sensor.samsungMetadata',None)):
            if key in profile.get('identity',{}):
                expected=profile['identity'][key];values=[sample.get(field) for sample in samples] if field else []
                checks.append({'key':'identity.'+key,'expected':expected,
                    'observed':values,'status':'unverified' if not values or None in values else 'match' if all(v==expected for v in values) else 'different',
                    'detail':'API bị từ chối/không có dữ liệu được giữ là chưa đo, không suy từ file readback.'})
        native_fields={'SerialNo':'serial','GLVendor':'gpuVendor','GLRender':'gpuRenderer','GLVersion':'gpuVersion',
            'lat':'latitude','lon':'longitude','model':'build.model','wifiName':'wifiName','BSSID':'bssid','wifiMac':'wifiMac',
            'IMEI':'imei','Meid':'meid','SimOperator':'simOperator','CountryCode':'simCountryIso',
            'SimSerial':'simSerialNumber','SubscriberId':'subscriberId','IccSerialNumber':'simSerialNumber',
            'PhoneNumber':'line1Number','SimOperatorName':'simOperatorName'}
        for group in ('values','kernel'):
            for key,value in profile.get('legacy',{}).get(group,{}).items():
                requested=value
                physical_absent=group=='values' and key in ('SimOperator','SimOperatorName') and sim_mode(profile)=='physical' and all_slots_absent(samples)
                if physical_absent:value=''
                field=native_fields.get(key) if group=='values' else {'version':'procVersion','uname_r':'kernelRelease','uname_v':'kernelVersion'}.get(key)
                observed=[]
                if field:
                    observed=[s.get('build',{}).get('model') if field=='build.model' else s.get(field) for s in samples]
                    if key=='wifiName':observed=[v[1:-1] if isinstance(v,str) and v.startswith('"') and v.endswith('"') else v for v in observed]
                def native_equal(v):
                    if key in ('lat','lon'):
                        try:return abs(float(v)-float(value))<=1e-5
                        except (TypeError,ValueError):return False
                    return str(v)==value
                comparable=bool(observed) and None not in observed
                checks.append({'key':'legacy.'+group+'.'+key,'expected':value,'observed':observed,
                               'status':'unverified' if not comparable else 'match' if all(native_equal(v) for v in observed) else 'different',
                               'detail':'Đo qua API ứng dụng '+field+'; chưa chứng minh mọi đường native.' if field else 'Chưa có phép đo API cho trường này; không suy từ file readback.'})
                if physical_absent:
                    checks[-1].update(requested=requested,policy='physical-sim-absent',
                        reason='Khe SIM vắng; giữ quy tắc SIM của ROM, không áp dụng nhà mạng ảo')
    result = {'schema': 1, 'device': info, 'requested_package':package, 'components': components, 'samples': samples,
              'checks': checks, 'cleanup': cleanup, 'error': error,'reuse_evidence':reuse,
              'scope': 'Android API + android.system.Os JNI bridge + Location getters/provider; not arbitrary native/hardware attestation',
              'status': 'complete' if len(samples) == 2 and error is None and
                  (cleanup == 'removed' or cleanup=='preserved' and valid_reuse_evidence({'samples':samples,'reuse_evidence':reuse})) else 'partial'}
    from .otistx_observations import summarize
    result['observation_review'] = summarize(samples)
    write_json(output/'report.json', result)
    from .report_html import verification_html
    (output/'report.html').write_text(verification_html(result), encoding='utf-8')
    return output
