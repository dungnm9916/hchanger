"""Evaluate explicit observation policy; never authorize device acceptance."""
import json

from .otistx_protocol import MAX_GENERATION, decode
from .otistx_consistency import _equal

IDENTITY = ('field', 'key', 'source', 'layer')
STATUSES = frozenset({'PASS', 'MISMATCH', 'PARTIAL', 'REAL', 'UNSUPPORTED'})
TOP = {'schema', 'scope', 'generation', 'results', 'device_acceptance_granted',
       'provenance_authenticity', 'capability_authority', 'overall_device_result'}


def _text(value):
    return type(value) is str and 1 <= len(value) <= 128 and bool(value.strip())


def _identity(row):
    if type(row) is not dict or any(not _text(row.get(k)) for k in IDENTITY):
        raise ValueError('invalid field/key/source/layer identity')
    return tuple(row[k] for k in IDENTITY)


def _comparison(value):
    if type(value) is not dict or set(value) != TOP:
        raise ValueError('comparison must have the exact compare output schema')
    if type(value['schema']) is not int or value['schema'] != 1 or value['scope'] != 'SUPPLIED_JSON_COMPARISON_ONLY':
        raise ValueError('invalid comparison schema or scope')
    if type(value['generation']) is not int or not 0 <= value['generation'] <= MAX_GENERATION:
        raise ValueError('invalid comparison generation; no trusted generation is inferred')
    if (value['device_acceptance_granted'] is not False or value['overall_device_result'] != 'NOT_EVALUATED'
            or value['provenance_authenticity'] != 'NOT_INDEPENDENTLY_VERIFIED'
            or value['capability_authority'] != 'CALLER_SUPPLIED_NOT_VERIFIED'):
        raise ValueError('invalid comparison acceptance or authority flags')
    if type(value['results']) is not list or len(value['results']) > 256:
        raise ValueError('comparison results must be a list of at most 256 rows')
    indexed = {}
    for row in value['results']:
        identity = _identity(row)
        if identity in indexed:
            raise ValueError('duplicate comparison identity')
        required = set(IDENTITY) | {'capability', 'samples', 'status', 'reason'}
        if not required <= set(row) or set(row) - required - {'expected'}:
            raise ValueError('invalid comparison row shape')
        cap, status, samples = row['capability'], row['status'], row['samples']
        if type(status) is not str or type(cap) is not str or status not in STATUSES or cap not in {'SUPPORTED', 'PARTIAL', 'OBSERVE_ONLY', 'UNSUPPORTED'}:
            raise ValueError('invalid comparison status or capability')
        if type(samples) is not list:
            raise ValueError('comparison samples must be a list')
        if cap in {'SUPPORTED', 'PARTIAL'} and 'expected' not in row:
            raise ValueError('comparable row requires expected value')
        if row['reason'] is not None and (type(row['reason']) is not str or not row['reason'].strip()):
            raise ValueError('invalid comparison reason')
        if cap in {'OBSERVE_ONLY', 'UNSUPPORTED'} and not row['reason']:
            raise ValueError('capability limitation requires reason')
        sample_statuses = set()
        for sample in samples:
            if type(sample) is not dict or set(sample) != {'sample_index', 'status', 'issues', 'observed'}:
                raise ValueError('invalid comparison sample shape')
            item_status, issues = sample['status'], sample['issues']
            if type(item_status) is not str or item_status not in {'PASS', 'MISMATCH', 'REAL', 'PARTIAL'} or type(issues) is not list or any(type(i) is not str or not i.strip() for i in issues):
                raise ValueError('invalid comparison sample status/issues')
            if item_status != 'PARTIAL' and (issues or type(sample['sample_index']) is not int or sample['sample_index'] < 0 or sample['observed'] is None):
                raise ValueError('complete comparison sample has invalid context flags')
            if item_status in {'PASS', 'MISMATCH'} and cap not in {'SUPPORTED', 'PARTIAL'} or item_status == 'REAL' and cap != 'OBSERVE_ONLY':
                raise ValueError('sample status conflicts with capability')
            if item_status in {'PASS', 'MISMATCH'} and ((item_status == 'PASS') != _equal(sample['observed'], row['expected'])):
                raise ValueError('sample equality status conflicts with supplied values')
            sample_statuses.add(item_status)
        aggregate = ('UNSUPPORTED' if cap == 'UNSUPPORTED' else 'PARTIAL' if not samples else
                     'MISMATCH' if 'MISMATCH' in sample_statuses else
                     'PARTIAL' if 'PARTIAL' in sample_statuses or cap == 'PARTIAL' else
                     'REAL' if cap == 'OBSERVE_ONLY' else 'PASS')
        if status != aggregate or cap == 'UNSUPPORTED' and samples:
            raise ValueError('row status conflicts with comparison samples/capability')
        indexed[identity] = row
    return indexed


def evaluate(comparison, policy):
    """Return a detached policy finding. Input claims remain unverified.

    Only the existing compare output is checked: original collector contexts are
    unavailable here, so valid shape is not proof that compare actually ran.
    """
    try:
        data = decode(json.dumps({'comparison': comparison, 'policy': policy}, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError('invalid or over-budget policy/comparison JSON: ' + str(error)) from error
    comparison, policy = data['comparison'], data['policy']
    indexed = _comparison(comparison)
    if type(policy) is not dict or set(policy) != {'schema', 'policy_id', 'policy_version', 'rules'}:
        raise ValueError('explicit versioned policy required')
    if (type(policy['schema']) is not int or policy['schema'] != 1 or not _text(policy['policy_id'])
            or type(policy['policy_version']) is not int or not 1 <= policy['policy_version'] <= MAX_GENERATION):
        raise ValueError('invalid policy identity/schema/version')
    if type(policy['rules']) is not list or not 1 <= len(policy['rules']) <= 256:
        raise ValueError('policy requires 1..256 explicit rules')
    seen, rows, blockers = set(), [], []
    covered = passed = compared = missing_required = missing_optional = 0
    for rule in policy['rules']:
        identity = _identity(rule)
        if set(rule) != set(IDENTITY) | {'severity', 'required'} or type(rule['severity']) is not str or rule['severity'] not in {'CRITICAL', 'WARNING'} or type(rule['required']) is not bool:
            raise ValueError('invalid policy rule')
        if any('*' in part or '?' in part for part in identity):
            raise ValueError('wildcard policy identities are not supported')
        if identity in seen:
            raise ValueError('duplicate policy identity')
        seen.add(identity)
        matched = indexed.get(identity)
        status = matched['status'] if matched is not None else 'UNDETERMINED'
        finding = dict(rule, status=status)
        rows.append(finding)
        covered += status in {'PASS', 'MISMATCH', 'REAL'}
        passed += status == 'PASS'
        compared += status in {'PASS', 'MISMATCH'}
        if matched is None:
            if rule['required']: missing_required += 1
            else: missing_optional += 1
        reasons = []
        if rule['severity'] == 'CRITICAL' and status != 'PASS':
            reasons.append('Critical observation lacks an equality PASS (' + status + ').')
        if rule['required'] and status not in {'PASS', 'REAL'}:
            reasons.append('Required observation is missing, incomplete, unsupported or mismatched (' + status + ').')
        if reasons:
            blockers.append(dict(finding, reason=' '.join(reasons)))
    extra = [dict((k, row[k]) for k in IDENTITY + ('status',)) for key, row in indexed.items() if key not in seen]
    if extra:
        blockers.append(dict(reason='Comparison contains observations with no explicit policy rule.', unclassified_count=len(extra)))
    return dict(schema=1, scope='SUPPLIED_COMPARISON_POLICY_ONLY', generation=comparison['generation'],
                policy_id=policy['policy_id'], policy_version=policy['policy_version'],
                policy_authority='CALLER_SUPPLIED_NOT_VERIFIED', rows=rows, blockers=blockers,
                classified_count=len(indexed)-len(extra), unclassified_count=len(extra), unclassified_rows=extra,
                missing_required_count=missing_required, missing_optional_count=missing_optional,
                consistency=dict(passed=passed, compared=compared, percent=100.0*passed/compared if compared else None),
                coverage=dict(covered=covered, total=len(rows), percent=100.0*covered/len(rows)),
                review_status='BLOCKED' if blockers else 'POLICY_CHECKS_SATISFIED',
                device_acceptance_granted=False, overall_device_result='NOT_EVALUATED',
                provenance_authenticity=comparison['provenance_authenticity'],
                capability_authority=comparison['capability_authority'])
