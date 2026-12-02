"""Strict staging envelope builders only: no transport, discovery, retry or activation."""
import json
import re

from . import otistx_protocol as protocol
from .otistx_profile_transfer import ID, frames, inspect


def _epoch(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{32}', value) or value == '0' * 32:
        raise ValueError('Exact nonzero lowercase catalog epoch required')
    return value


def _id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError('Invalid transfer ID')
    return value


def _request(method, params, *, current_generation=None, operation_id=None, request_id=None):
    result = protocol.request(method, params, activation_id=operation_id,
                              expected_generation=current_generation)
    if request_id is not None:
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
            raise ValueError('Request ID requires 1..128 nonblank Unicode characters')
        request_id.encode('utf-8', 'strict')
        result['request_id'] = request_id
        # Keep the shared envelope's Unicode/depth/byte validation after the optional correlation override.
        result = protocol.decode(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return result


def begin(epoch, frame_json, current_generation, operation_id, *, request_id=None):
    """Explicit begin, index0 only; actual current authority remains a server responsibility."""
    epoch = _epoch(epoch)
    if inspect(frame_json)['index'] != 0:
        raise ValueError('Begin requires frame index0')
    return _request('profile_transfer_begin', {'catalog_epoch': epoch, 'frame_json': frame_json},
                    current_generation=current_generation, operation_id=operation_id, request_id=request_id)


def append(epoch, transfer_id, frame_json, current_generation, operation_id, *, request_id=None):
    """Preserve exact wire, including whitespace; index0 can represent an existing-session duplicate."""
    epoch, transfer_id = _epoch(epoch), _id(transfer_id)
    if inspect(frame_json)['transfer_id'] != transfer_id:
        raise ValueError('Append transfer ID differs from frame')
    return _request('profile_transfer_append', {'catalog_epoch': epoch, 'transfer_id': transfer_id,
                                              'frame_json': frame_json},
                    current_generation=current_generation, operation_id=operation_id, request_id=request_id)


def status(epoch, transfer_id, *, request_id=None):
    """Metadata read request; never fabricate a session status or authoritative generation."""
    return _request('profile_transfer_status', {'catalog_epoch': _epoch(epoch), 'transfer_id': _id(transfer_id)},
                    request_id=request_id)


def export_begin(epoch, transfer_id, profile_id, profile_version, current_generation, operation_id, *, request_id=None):
    """Explicit library capture request only; no transport or automatic recapture."""
    profile_id = _id(profile_id)
    if profile_id == 'NONE' or type(profile_version) is not int or not 1 <= profile_version <= protocol.MAX_GENERATION:
        raise ValueError('Nonreserved profile ID and positive int64 version required')
    return _request('profile_export_begin', {'catalog_epoch': _epoch(epoch), 'transfer_id': _id(transfer_id),
                                           'profile_id': profile_id, 'profile_version': profile_version},
                    current_generation=current_generation, operation_id=operation_id, request_id=request_id)


def export_frame(epoch, transfer_id, index, *, request_id=None):
    """Request one stored frame; no guessed bytes, implicit begin or full-raw response."""
    if type(index) is not int or not 0 <= index < 16:
        raise ValueError('Exact frame index0..15 required')
    return _request('profile_export_frame', {'catalog_epoch': _epoch(epoch), 'transfer_id': _id(transfer_id),
                                           'index': index}, request_id=request_id)


def profile_frames(raw, transfer_id):
    """Return wire strings using the existing bounded exact-byte profile framer, not backup streaming."""
    wire = [json.dumps(frame, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            for frame in frames(raw, _id(transfer_id))]
    for frame in wire:
        inspect(frame)
    return wire
