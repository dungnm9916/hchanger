"""Draft profile-document structural validation, never platform acceptance."""
from datetime import datetime
import json
import re

from .otistx_protocol import MAX_BYTES, MAX_GENERATION, ProtocolError
from .otistx_profile_json import load

SECTIONS = (
    'identity', 'build', 'os', 'hardware', 'cpu', 'gpu', 'memory', 'storage', 'display',
    'identifiers', 'telephony', 'wifi', 'wifi_runtime', 'bluetooth', 'network', 'locale',
    'timezone', 'system_metadata', 'battery',
)
FIELDS = frozenset({'schema_version', 'profile_id', 'profile_version', 'name', 'created_at',
                    'updated_at', 'template_id', 'sections', 'reference_evidence'})
TIMESTAMP = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:(?:0[0-9]|1[0-7]):[0-5][0-9]|18:00))', re.ASCII)


def assess(value) -> dict:
    errors = []
    try:
        # Exact decimal JSON plus separate raw/normalized compact budgets.
        document = load(value)
    except (ValueError, TypeError, RecursionError) as error:
        return _result([str(error)], [])
    missing, extra = FIELDS - document.keys(), document.keys() - FIELDS
    errors.extend('Missing field: ' + name for name in sorted(missing))
    errors.extend('Unknown or service-owned field: ' + name for name in sorted(extra))
    if type(document.get('schema_version')) is not int or document['schema_version'] != 1:
        errors.append('schema_version must be integer 1')
    identifier = document.get('profile_id')
    if not isinstance(identifier, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', identifier) or identifier == 'NONE':
        errors.append('profile_id invalid or reserved')
    version = document.get('profile_version')
    if type(version) is not int or not 1 <= version <= MAX_GENERATION:
        errors.append('profile_version must be a positive signed-64-bit integer')
    name = document.get('name')
    if not isinstance(name, str) or not name.strip() or len(name) > 128:
        errors.append('name must contain 1..128 characters')
    dates = {}
    for field in ('created_at', 'updated_at'):
        try:
            text = document[field]
            if not isinstance(text, str) or not TIMESTAMP.fullmatch(text):
                raise ValueError('timestamp format')
            date = datetime.fromisoformat(text)
            if date.utcoffset() is None or abs(date.utcoffset().total_seconds()) > 18 * 3600:
                raise ValueError('timezone missing or out of range')
            dates[field] = date
        except (KeyError, ValueError, TypeError):
            errors.append(field + ' must be an ISO date-time with timezone')
    if len(dates) == 2 and dates['updated_at'] < dates['created_at']:
        errors.append('updated_at precedes created_at')
    template = document.get('template_id')
    if template is not None and (not isinstance(template, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', template)):
        errors.append('template_id must be null or an identifier')
    sections = document.get('sections')
    empty = []
    if not isinstance(sections, dict):
        errors.append('sections must be an object')
    else:
        errors.extend('Missing section: ' + key for key in SECTIONS if key not in sections)
        errors.extend('Unknown section: ' + key for key in sorted(sections.keys() - set(SECTIONS)))
        for key in SECTIONS:
            if key in sections:
                if not isinstance(sections[key], dict):
                    errors.append('Section must be an object: ' + key)
                elif not sections[key]:
                    empty.append(key)
    evidence = document.get('reference_evidence')
    if not isinstance(evidence, list) or len(evidence) > 256 or any(not isinstance(item, dict) for item in evidence):
        errors.append('reference_evidence must be an array of at most 256 objects')
    warnings = ['Empty section: ' + key for key in empty]
    if not evidence:
        warnings.append('No reference evidence supplied')
    return _result(errors, warnings)


def _result(errors, warnings):
    return {'contract_version': 'draft-profile-document-1',
            'status': 'STRUCTURALLY_INVALID' if errors else 'STRUCTURALLY_VALID',
            'errors': errors, 'warnings': warnings, 'activation_allowed': False,
            'platform_validation': 'NOT_RUN', 'reference_authenticity': 'NOT_VERIFIED',
            'semantic_consistency': 'NOT_EVALUATED', 'device_acceptance': 'NOT_RUN'}


def main():
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', type=Path)
    args = parser.parse_args()
    try:
        with args.profile.open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ProtocolError('Profile exceeds protocol byte budget')
        result = assess(raw.decode('utf-8', errors='strict'))
    except (OSError, ValueError) as error:
        result = _result([str(error)], [])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'STRUCTURALLY_VALID' else 1


if __name__ == '__main__':
    raise SystemExit(main())
