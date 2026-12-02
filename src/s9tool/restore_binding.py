"""Identify the profile actually stored in a backup, never the next Change label."""
import hashlib
import json
import subprocess
from pathlib import Path


def match_payloads(profile,payloads):
    from .change_plan import plan_change
    from .profile import properties
    from .reboot_snapshot import compile_profile_snapshot
    from .runtime_patch import payloads as runtime_payloads
    from .rom import build_properties
    from .pchanger_build import rewrite
    from .profile_audit import model_properties
    plan=plan_change(profile);profile=plan['profile'];identity=dict(profile.get('identity',{}))
    if profile.get('build',{}).get('model'):identity['model']=profile['build']['model']
    extra=properties({'schema':'1','revision':'s9tool',**profile.get('extended',{})})
    expected={'Utils/PchangerExtra.properties':extra,'etc/PchangerExtra.properties':extra,
        'etc/PchangerIdentity.properties':properties({'schema':'1',**identity}),
        'etc/HChangerRuntime/snapshot.properties':compile_profile_snapshot(profile),**runtime_payloads(profile)}
    if any(payloads.get(key)!=value for key,value in expected.items()):return None
    config=profile.get('pchanger',{})
    for target in ('build.prop','system_ext/etc/build.prop','vendor/build.prop','vendor/odm/etc/build.prop','vendor/vendor_dlkm/etc/build.prop'):
        if target not in payloads:return None
        text=payloads[target].decode('utf-8');changed=build_properties(text,profile['build']) if profile.get('build') else text
        vendor=target=='vendor/build.prop'
        changed=rewrite(changed,config.get('vendor' if vendor else 'main',{}),vendor=vendor,primary=target=='build.prop',
            ensure_ipv6=config.get('ensure_ipv6',False),ensure_rild=config.get('ensure_rild',False))
        changed=model_properties(changed,profile)
        if changed!=text:return None
    from .legacy_codec import verify_legacy_payloads,LEGACY_NAMES,KERNEL_FILES
    legacy=profile.get('legacy',{})
    if legacy and not verify_legacy_payloads(legacy,payloads):return None
    if profile.get('build'):
        if any('Utils/'+name in payloads for name in LEGACY_NAMES if name not in legacy.get('values',{})):return None
    if profile.get('build') or profile.get('extended',{}).get('kernel.legacyEnabled')=='false' or (
            profile.get('extended',{}).get('kernel.enabled')=='false' and not legacy.get('kernel')):
        if any(path in payloads for key,path in KERNEL_FILES.items() if key not in legacy.get('kernel',{})):return None
    return {'profile_sha256':plan['profile_sha256'],'binding_kind':'SHARED_SNAPSHOT_CONFIG_AND_LEGACY_VALUES',
        'legacy_value_count':len(legacy.get('values',{})),'raw_kernel_count':len(legacy.get('kernel',{}))}


def identify(root,serial,payloads):
    root=Path(root).resolve();directory=root/serial/'Transactions'
    if not directory.is_dir() or directory.is_symlink():return None
    candidates=[]
    for path in directory.glob('*.json'):
        try:candidates.append((path.stat().st_mtime_ns,path))
        except OSError:continue
    for _,path in sorted(candidates,reverse=True)[:200]:
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(root) or path.stat().st_size>8*1024**2:continue
            raw=path.read_bytes();transaction=json.loads(raw)
            if not isinstance(transaction,dict) or transaction.get('serial')!=serial:continue
            plan=transaction.get('plan',{})
            if not isinstance(plan,dict) or not isinstance(plan.get('profile'),dict):continue
            binding=match_payloads(plan['profile'],payloads)
            if binding and binding['profile_sha256']==plan.get('profile_sha256'):
                return {**binding,'source_transaction':str(path),'source_transaction_sha256':hashlib.sha256(raw).hexdigest()}
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError,RuntimeError,subprocess.SubprocessError):continue
    return None
