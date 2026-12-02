"""Freeze and describe a Change transaction before touching ADB."""
from __future__ import annotations
import hashlib
import json
from .profile import validate, _require_java_decimal


def freeze_profile(profile):
    # Round-trip also prevents a queued job retaining references to the editor.
    from .pchanger_build import with_region
    result = json.loads(json.dumps(validate(with_region(validate(profile))), ensure_ascii=False))
    if result.get('extended',{}).get('kernel.legacyEnabled')=='false':
        result.get('legacy',{}).pop('kernel',None)
    encoded = json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return result, hashlib.sha256(encoded).hexdigest()


def plan_change(profile):
    from .rom import targets_for
    profile, digest = freeze_profile(profile)
    ext, build = profile.get('extended', {}), profile.get('build', {})
    if ext.get('memory.enabled') == 'true':
        # Existing EXP1 PchangerExtra.applyMemoryInfo requires this explicit
        # gate and accepts only 0x20000000..0x1000000000 bytes. It is not OEM proof.
        if ext.get('hardware.bound') != 'true':
            raise ValueError('RAM API cần hardware.bound=true theo hook EXP1; chưa ghi lên máy')
        total = ext['memory.totalBytes']
        # Same Java-decimal lexical gate as the other legacy integer consumers;
        # preserve the original text rather than making float()/trim repairs.
        _require_java_decimal(total, 'memory.totalBytes', 64)
        if not 512 * 1024**2 <= int(total) <= 64 * 1024**3:
            raise ValueError('RAM API EXP1 chỉ hỗ trợ 512 MiB..64 GiB; chưa ghi lên máy')
    if set(build) & {'board', 'hardware'}:
        raise ValueError('Build board/hardware chưa có mapping API đã xác minh. Chưa ghi lên máy; dùng contract pchanger.main nếu cần sửa property cụ thể.')
    if ext.get('hardware.bound') == 'true':
        for source, target in (('hardware.model', 'model'), ('hardware.product', 'product')):
            if ext.get(source) and ext[source] != build.get(target):
                raise ValueError('Model tham khảo chưa có Build nhất quán. Chưa ghi lên máy.')
    from .pchanger_build import validate_compatibility
    validate_compatibility(profile.get('pchanger', {}))
    aliases = {'brand':'.brand=', 'manufacturer':'.manufacturer=', 'model':'.model=',
               'product':'.name=', 'device':'.device=', 'fingerprint':'.fingerprint='}
    for group in ('main','vendor'):
        for field,matcher in aliases.items():
            value=profile.get('pchanger',{}).get(group,{}).get(matcher)
            if value is not None and field in build and value!=build[field]:
                raise ValueError('Build và pchanger.'+group+' mâu thuẫn: '+field)
    legacy=profile.get('legacy',{}).get('values',{})
    if profile.get('legacy',{}).get('generator') and not legacy:
        raise ValueError('Bấm Random Info để tạo và xem profile native trước Change')
    for source,target in (('model','model'),('GLVendor','gpu.vendor'),('GLRender','gpu.renderer'),
                          ('GLVersion','gpu.version'),('SimOperator','operator.numeric'),('SimOperatorName','operator.name')):
        value=legacy.get(source);current=profile.get('identity',{}).get(target)
        if source=='model':current=build.get('model',current)
        if value is not None and current is not None and value!=current:
            raise ValueError('Legacy và Extended mâu thuẫn: '+source)
    if legacy and ext.get('gps.enabled')=='true':
        for source,target in (('lat','gps.latitude'),('lon','gps.longitude')):
            if source in legacy and float(legacy[source])!=float(ext[target]):
                raise ValueError('GPS đã đổi sau Random native; cần Random Info lại trước Change')
    elif any(key in legacy for key in ('lat','lon','realtime')):
        raise ValueError('GPS native còn trong preview khi GPS đã tắt; cần Random Info lại')
    if profile.get('legacy',{}).get('generator'):
        for key,matcher in (('locale','.locale='),('timezone','pchanger.timezone=')):
            expected=profile.get('workflow',{}).get(key)
            if expected and expected!=profile.get('pchanger',{}).get('main',{}).get(matcher):
                raise ValueError('Quốc gia đã đổi sau Random native; cần Random Info lại')
    from .workflow import validate_workflow
    validate_workflow(profile.get('workflow', {}))
    from .cleanup import plan_cleanup
    from .runtime_patch import needed,sim_mode
    return {'schema': 1, 'profile': profile, 'profile_sha256': digest,
            'backend': 'exp1-extended', 'targets': targets_for(profile),
            'identity_policy': 'replace-managed-file-even-when-empty',
            'build_policy': 'model-change-restores-omitted-managed-overrides-to-first-observed-baseline',
            'model_metadata_policy':'replace-platform-and-soc-reference-remove-missing-in-managed-files',
            'verification_policy':'post-boot-adb-properties; application/native APIs require separate probe',
            'hardware_policy':'metadata does not certify or replace physical kernel/HAL/RIL/GPU',
            'cleanup':plan_cleanup(profile.get('cleanup',{})),
            'cookie_export':profile.get('cookies',[]),
            'requested_fields': ([f'build.{key}' for key in build] +
                [f'identity.{key}' for key in profile.get('identity', {})] +
                [key for key in ext if not key.startswith(('hardware.', 'cpu.source'))] +
                ['pchanger.'+group+'.'+key for group in ('main','vendor')
                 for key in profile.get('pchanger',{}).get(group,{})] +
                ['workflow.'+key for key in profile.get('workflow',{})] +
                ['legacy.'+group+'.'+key for group in ('values','kernel')
                 for key in profile.get('legacy',{}).get(group,{})]),
            'legacy_identity_codec': 'pinned-original-data-codec' if profile.get('legacy') else 'not-requested',
            'runtime_required': needed(profile), 'sim_mode':sim_mode(profile),
            'physical_acceptance': 'pending'}


def verification_summary(report):
    from .rom import HASHES
    checks = report.get('checks', [])
    different = [c for c in checks if c.get('status') == 'different']
    unverified = [c for c in checks if c.get('status') == 'unverified']
    components = report.get('components', {})
    bad_components = sorted({name for name in HASHES if components.get(name,{}).get('status')!='match'} |
                            {name for name,c in components.items() if c.get('status')!='match'})
    invalid_checks = [c for c in checks if c.get('status') not in ('match','different','unverified')]
    if report.get('status') != 'complete' or different or bad_components or invalid_checks:
        status = 'verification-failed'
    else:
        status = 'verified-with-gaps' if unverified else 'verified'
    return {'status': status, 'different': different, 'unverified': unverified,
            'component_failures': bad_components, 'measured_checks': len(checks)}
