"""Explicit model metadata and read-only post-boot property evidence.

This does not certify hardware authenticity or application/native API behavior.
Boot hardware, kernel, HAL, GPU drivers and RIL are not rewritten here.
"""
from __future__ import annotations
import re

NAMESPACES=('', 'system.', 'system_ext.', 'product.', 'vendor.', 'odm.',
            'bootimage.', 'vendor_dlkm.')
MODEL_KEYS={'platform':'ro.board.platform','soc.manufacturer':'ro.soc.manufacturer'}


def model_properties(text,profile):
    # An identity-only/region-only operation must not erase a model profile.
    if not profile.get('build'):return text
    identity=profile.get('identity',{})
    requested={target:identity[source] for source,target in MODEL_KEYS.items() if identity.get(source)}
    result=[];seen=set()
    for line in text.splitlines():
        key,separator,_=line.partition('=')
        key=key.strip()
        if separator and key in MODEL_KEYS.values():
            # Missing references are removed from managed build files rather
            # than inheriting a fabricated value from the previous model.
            if key in requested and key not in seen:
                result.append(key+'='+requested[key]);seen.add(key)
            continue
        result.append(line)
    result.extend(key+'='+value for key,value in requested.items() if key not in seen)
    return '\n'.join(result)+'\n'


def parse_getprop(text):
    if not isinstance(text,str):raise ValueError('ADB chưa trả về dữ liệu property dạng văn bản')
    values={}
    for line in text.splitlines():
        match=re.fullmatch(r'\[([^\]]+)\]: \[(.*)\]',line)
        if match:values[match[1]]=match[2]
    if not values:raise ValueError('ADB chưa trả về danh sách getprop hợp lệ')
    return values


def audit_properties(profile,observed):
    checks=[]
    def check(key,expected,*,optional=False):
        actual=observed.get(key)
        checks.append({'key':key,'expected':expected,'observed':actual,
                       'status':('not-exposed' if optional else 'unverified') if actual is None else 'match' if actual==expected else 'different'})
    build=profile.get('build',{})
    for field in ('brand','manufacturer','model','product','device'):
        if field not in build:continue
        suffix='name' if field=='product' else field
        for namespace in NAMESPACES:
            # The writer rewrites existing partition aliases; absent aliases
            # are reported as not exposed, never as a successful comparison.
            check('ro.product.'+namespace+suffix,build[field],optional=bool(namespace))
    if build.get('fingerprint'):
        check('ro.build.fingerprint',build['fingerprint'])
        for namespace in NAMESPACES[1:]:check('ro.'+namespace+'build.fingerprint',build['fingerprint'],optional=True)
    for field,key in {'release':'ro.build.version.release','sdk':'ro.build.version.sdk','id':'ro.build.id',
                      'incremental':'ro.build.version.incremental','security_patch':'ro.build.version.security_patch'}.items():
        if field in build:check(key,build[field])
    if build:
        identity=profile.get('identity',{})
        for source,key in MODEL_KEYS.items():
            # No reference does not mean the expected value is an empty string.
            # Keep the observation without certifying or failing that field.
            expected=identity.get(source,'')
            if not expected:
                checks.append({'key':key,'expected':None,'observed':observed.get(key),
                               'status':'reference-unavailable'})
            else:check(key,expected)
    ids=profile.get('ids',{})
    if ids.get('serial'):
        # ids.serial is the Samsung-format serial (11 chars, R/N prefix).
        # Both prop sources must agree; hook module is responsible for enforcement.
        for key in ('ro.serialno','ro.boot.serialno'):
            check(key,ids['serial'],optional=True)
    workflow=profile.get('workflow',{})
    if workflow.get('timezone'):check('persist.sys.timezone',workflow['timezone'])
    different=[c for c in checks if c['status']=='different']
    missing=[c for c in checks if c['status']=='unverified']
    return {'schema':1,'scope':'adb-properties-only',
        'status':'different' if different else 'verified-with-gaps' if missing else 'match',
        'checks':checks,'different':different,'unverified':missing,
        'unreferenced':[c for c in checks if c['status']=='reference-unavailable'],
        'not_exposed':[c for c in checks if c['status']=='not-exposed'],
        'not_measured':['application-api','native-api','physical-hardware','reboot-persistence',
                        'sim-api','gps-api','display-api','memory-api','cpu-api','gpu-api',
                        'battery-api','ids-imei','ids-android-id','ids-gaid','ids-mac','ids-bssid-list'],
        'preserved_platform':{key:observed.get(key) for key in
            ('ro.boot.hardware','ro.hardware','ro.product.board','gsm.version.ril-impl')},
        'reference_gaps':[key for key in MODEL_KEYS if build and not profile.get('identity',{}).get(key)],
        'reference_provenance':{'source':profile.get('source'),
            'oem_firmware_verified':False,'build_metadata_generated':bool(profile.get('pchanger',{}).get('randomize_build'))},
        'legacy_overrides':{'kernel':bool(profile.get('legacy',{}).get('kernel')),
                            'sim':bool(profile.get('legacy',{}).get('values',{}).get('SimOperator'))},
        'disabled_features':[group for group in ('cpu','memory','display','kernel','gps','step','install')
            if profile.get('extended',{}).get(group+'.enabled')=='false']}


def collect(adb,serial,profile):
    if not profile.get('build'):return None
    report=audit_properties(profile,parse_getprop(adb.shell(serial,'getprop')))
    report['serial']=serial
    return report
