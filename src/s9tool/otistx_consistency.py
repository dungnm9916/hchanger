"""Compare explicit field/source contracts without granting device acceptance.

No mappings, capabilities or expected values are inferred from observed strings.
Caller-supplied contracts and collector context still require independent review.
"""
from copy import deepcopy
import json

from .otistx_protocol import MAX_GENERATION, decode


def _equal(left, right):
    # bool/int and integer/float coercion can conceal identity or unit errors.
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_equal(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right))
    return left == right


def compare(review: dict, contracts: list, *, generation: int) -> dict:
    """Contracts bind field/key/source/layer/capability to an exact expected value.

    A comparison PASS is scoped to supplied JSON/context, not authenticity,
    cross-device support, activation completion or a device-acceptance decision.
    """
    if type(generation) is not int or not 0 <= generation <= MAX_GENERATION:
        raise ValueError('generation must be a signed-64-bit nonnegative integer')
    # Reuse strict JSON budgets/finite values and detach all caller input.
    data = decode(json.dumps({'review': review, 'contracts': contracts}, ensure_ascii=False, allow_nan=False))
    review, contracts = data['review'], data['contracts']
    if not isinstance(review, dict) or not isinstance(contracts, list) or len(contracts) > 256:
        raise ValueError('review object and at most 256 contracts required')
    rows, contexts = review.get('rows'), review.get('contexts')
    if not isinstance(rows, list) or not isinstance(contexts, list):
        raise ValueError('review must contain rows and contexts')
    output, seen = [], set()
    for contract in contracts:
        fields = {'field', 'key', 'source', 'layer', 'capability'}
        if not isinstance(contract, dict) or not fields.issubset(contract):
            raise ValueError('incomplete field/source contract')
        if any(not isinstance(contract[k], str) or not contract[k].strip() for k in fields):
            raise ValueError('contract identity fields must be nonempty strings')
        identity = tuple(contract[k] for k in ('field', 'key', 'source', 'layer'))
        if identity in seen:
            raise ValueError('duplicate comparison contract')
        seen.add(identity)
        capability = contract['capability']
        if capability not in {'SUPPORTED', 'PARTIAL', 'OBSERVE_ONLY', 'UNSUPPORTED'}:
            raise ValueError('unknown capability')
        if capability in {'OBSERVE_ONLY', 'UNSUPPORTED'} and (not isinstance(contract.get('reason'), str) or not contract['reason'].strip()):
            raise ValueError('capability limitation requires an explicit reason')
        if capability in {'SUPPORTED', 'PARTIAL'} and 'expected' not in contract:
            raise ValueError('comparable contract requires expected value')
        matches = [row for row in rows if isinstance(row, dict) and
                   all(row.get(k) == contract[k] for k in ('key', 'source', 'layer'))]
        result = dict(field=contract['field'], key=contract['key'], source=contract['source'],
                      layer=contract['layer'], capability=capability, samples=[],
                      status='PARTIAL', reason=None)
        if 'expected' in contract:
            result['expected'] = deepcopy(contract['expected'])
        if capability == 'UNSUPPORTED':
            result.update(status='UNSUPPORTED', reason=contract['reason'])
        elif not matches:
            result['reason'] = 'NO_MATCHING_SOURCE_READINGS'
        else:
            for row in matches:
                index = row.get('sample_index')
                context = contexts[index] if type(index) is int and 0 <= index < len(contexts) else None
                problems = []
                if not isinstance(context, dict):
                    problems.append('MISSING_CONTEXT')
                else:
                    if type(context.get('generation')) is not int or context['generation'] != generation or context.get('generation_status') == 'UNKNOWN':
                        problems.append('GENERATION_NOT_CONFIRMED')
                    for key in ('run_id', 'package', 'boot_id'):
                        if not isinstance(context.get(key), str) or not context[key].strip():
                            problems.append('MISSING_' + key.upper())
                    for key in ('uid', 'pid', 'started_elapsed_ms', 'finished_elapsed_ms'):
                        if type(context.get(key)) is not int or context[key] < 0:
                            problems.append('INVALID_' + key.upper())
                    start, end = context.get('started_elapsed_ms'), context.get('finished_elapsed_ms')
                    if type(start) is int and type(end) is int and end < start:
                        problems.append('CLOCK_MOVED_BACKWARDS')
                    run = context.get('run_id')
                    if isinstance(run, str) and sum(isinstance(c, dict) and c.get('run_id') == run for c in contexts) > 1:
                        problems.append('DUPLICATE_RUN_ID')
                native_key = {'NATIVE_APP': 'native_contexts', 'NATIVE_GPU': 'gpu_contexts'}.get(row.get('layer'))
                if native_key:
                    native_contexts = review.get(native_key, [])
                    native = native_contexts[index] if isinstance(native_contexts, list) and type(index) is int and 0 <= index < len(native_contexts) else None
                    if not isinstance(native, dict) or type(native.get('generation')) is not int or native['generation'] != generation or native.get('generation_status') == 'UNKNOWN':
                        problems.append('NATIVE_GENERATION_NOT_CONFIRMED')
                if row.get('status') != 'OBSERVED' or 'value' not in row or row['value'] is None:
                    problems.append('READING_NOT_COMPLETE')
                if row.get('truncated') is True or row.get('errno') not in (None, 0) or row.get('error_code') or row.get('error'):
                    problems.append('READING_REPORTS_ERROR_OR_TRUNCATION')
                if problems:
                    status = 'PARTIAL'
                elif capability == 'OBSERVE_ONLY':
                    status = 'REAL'
                else:
                    status = 'PASS' if _equal(row['value'], contract['expected']) else 'MISMATCH'
                result['samples'].append(dict(sample_index=index, status=status, issues=problems,
                                              observed=deepcopy(row.get('value'))))
            statuses = {item['status'] for item in result['samples']}
            result['status'] = ('MISMATCH' if 'MISMATCH' in statuses else 'PARTIAL' if
                                'PARTIAL' in statuses or capability == 'PARTIAL' else
                                'REAL' if capability == 'OBSERVE_ONLY' else 'PASS')
            if capability in {'PARTIAL', 'OBSERVE_ONLY'}:
                result['reason'] = contract.get('reason', 'CAPABILITY_PARTIAL')
        output.append(result)
    return dict(schema=1, scope='SUPPLIED_JSON_COMPARISON_ONLY', generation=generation,
                results=output, device_acceptance_granted=False,
                provenance_authenticity='NOT_INDEPENDENTLY_VERIFIED',
                capability_authority='CALLER_SUPPLIED_NOT_VERIFIED',
                overall_device_result='NOT_EVALUATED')
