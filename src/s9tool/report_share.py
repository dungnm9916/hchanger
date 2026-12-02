"""Build an allowlisted derived share bundle; no file export or transmission.

Tokens hide supplied labels, not statistical fingerprints. Original byte hashes
are intentionally retained for local evidence matching and can link bundles.
"""
from dataclasses import dataclass
import hashlib
import hmac
import json
import secrets

from .otistx_protocol import MAX_BYTES, decode
from .otistx_report_policy import evaluate

SHARE_POLICY_VERSION = 1
_IDENTITY = ('field', 'key', 'source', 'layer')
_EXCLUDED = ('observed_values', 'expected_values', 'raw_inputs', 'collector_contexts',
             'native_details', 'freeform_reasons', 'paths', 'original_labels',
             'original_generation', 'original_policy_version', 'raw_attachments')


@dataclass(frozen=True)
class ShareBundle:
    """Immutable serialized payloads; manifest hashes report_bytes exactly."""
    report_bytes: bytes
    manifest_bytes: bytes


def _serialize(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('ascii')


def _input(raw):
    if type(raw) is not bytes or len(raw) > MAX_BYTES:
        raise ValueError('Invalid share inputs')
    return decode(raw.decode('utf-8', 'strict'))


def _token(key, namespace, value):
    message = namespace.encode('ascii') + b'\0' + _serialize(value)
    return 'hmac256:' + hmac.new(key, message, hashlib.sha256).hexdigest()


def build_share(raw_comparison_bytes, raw_policy_bytes):
    """Evaluate original UTF-8 bytes and return a fresh per-bundle tokenization.

    No caller-controlled key, original objects, values, contexts or reasons are
    exported. This is a diagnostic derivative, not a sanitization guarantee or
    proof of device acceptance. Failure returns no bundle and a fixed message.
    """
    try:
        comparison = _input(raw_comparison_bytes)
        policy = _input(raw_policy_bytes)
        assessed = evaluate(comparison, policy)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ValueError('Invalid share inputs') from None
    key = secrets.token_bytes(32)
    report = dict(schema=1, share_policy_version=SHARE_POLICY_VERSION,
                  scope='TOKENIZED_SUPPLIED_COMPARISON_POLICY_ONLY',
                  review_status=assessed['review_status'],
                  device_acceptance_granted=False, overall_device_result='NOT_EVALUATED',
                  provenance_authenticity=assessed['provenance_authenticity'],
                  capability_authority=assessed['capability_authority'],
                  policy_authority=assessed['policy_authority'],
                  policy_id=_token(key, 'policy_id', assessed['policy_id']),
                  generation=_token(key, 'generation', assessed['generation']),
                  classified_count=assessed['classified_count'],
                  unclassified_count=assessed['unclassified_count'],
                  missing_required_count=assessed['missing_required_count'],
                  missing_optional_count=assessed['missing_optional_count'],
                  blocker_count=len(assessed['blockers']),
                  consistency=dict(assessed['consistency']), coverage=dict(assessed['coverage']),
                  rows=[dict({name: _token(key, name, row[name]) for name in _IDENTITY},
                             status=row['status'], severity=row['severity'], required=row['required'])
                        for row in assessed['rows']])
    report_bytes = _serialize(report)
    manifest = dict(schema=1, share_policy_version=SHARE_POLICY_VERSION,
                    scope='DERIVED_REPORT_HASHES_ONLY',
                    original_comparison_sha256=hashlib.sha256(raw_comparison_bytes).hexdigest(),
                    original_policy_sha256=hashlib.sha256(raw_policy_bytes).hexdigest(),
                    derived_report_sha256=hashlib.sha256(report_bytes).hexdigest(),
                    excluded_fields=list(_EXCLUDED), raw_attachments_included=False,
                    tokenization='PER_BUNDLE_HMAC_SHA256_KEY_NOT_EXPORTED')
    return ShareBundle(report_bytes, _serialize(manifest))
