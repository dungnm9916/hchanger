"""Check reported observer identities; no installation or authenticity claim."""
import json

from .otistx_protocol import decode

PACKAGES = frozenset({'vn.local.s9probe', 'vn.local.s9probe.observer2'})


def bind(samples_by_package: dict) -> dict:
    """Require two package groups to report distinct UIDs in the same boot.

    The caller binds each report to its requested package. Embedded package names
    alone cannot establish which package/run-as command produced a file.
    """
    if not isinstance(samples_by_package,dict) or set(samples_by_package) != PACKAGES:
        raise ValueError('both explicit supported observer package groups required')
    # Native reports exceed the control-message budget; identity binding reads only these fields.
    identities={}
    for package,samples in samples_by_package.items():
        if isinstance(samples,list) and len(samples)>16:raise ValueError('at most 16 samples per observer')
        identities[package]=None if not isinstance(samples,list) else [
            {'provenance':{key:sample['provenance'].get(key) for key in ('package','uid','boot_id','run_id')}}
            if isinstance(sample,dict) and isinstance(sample.get('provenance'),dict) else {} for sample in samples]
    samples_by_package = decode(json.dumps(identities, ensure_ascii=False, allow_nan=False))
    issues, groups, boots, runs = [], [], set(), set()
    uid_sets = []
    for package in sorted(PACKAGES):
        samples = samples_by_package[package]
        uids = set()
        if not isinstance(samples, list) or not samples:
            issues.append(package + ': no samples')
            samples = []
        if len(samples) > 16:
            raise ValueError('at most 16 samples per observer')
        for index, sample in enumerate(samples):
            label = package + '[' + str(index) + ']'
            context = sample.get('provenance') if isinstance(sample, dict) else None
            if not isinstance(context, dict):
                issues.append(label + ': provenance missing')
                continue
            if context.get('package') != package:
                issues.append(label + ': package differs from requested package')
            uid = context.get('uid')
            if type(uid) is not int or uid < 10000:
                issues.append(label + ': invalid application UID')
            else:
                uids.add(uid)
            boot, run = context.get('boot_id'), context.get('run_id')
            if not isinstance(boot, str) or not boot.strip():
                issues.append(label + ': boot unknown')
            else:
                boots.add(boot)
            if not isinstance(run, str) or not run.strip() or run in runs:
                issues.append(label + ': missing or duplicate run_id')
            else:
                runs.add(run)
        if len(uids) != 1:
            issues.append(package + ': UID not stable/present across samples')
        uid_sets.append(uids)
        groups.append(dict(requested_package=package, reported_uids=sorted(uids), samples=len(samples)))
    if len(boots) != 1:
        issues.append('same boot not confirmed for both observers')
    if uid_sets[0] & uid_sets[1]:
        issues.append('observers report a shared UID')
    return dict(schema=1, status='UNCONFIRMED' if issues else 'REPORTED_DISTINCT_PACKAGE_UIDS',
                groups=groups, issues=issues, device_acceptance_granted=False,
                provenance_authenticity='NOT_INDEPENDENTLY_VERIFIED',
                command_to_report_binding='CALLER_SUPPLIED',
                generation_consistency='NOT_EVALUATED',
                limitation='Reported identity does not prove source independence or profile consistency.')
