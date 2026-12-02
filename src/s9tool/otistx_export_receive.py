"""Bounded, single-consumer export response collector. No transport, retry or activation."""
from dataclasses import dataclass
import json
import re

from . import otistx_protocol as protocol
from .otistx_profile_transfer import CHUNK_BYTES, ID, MAX_FRAME_WIRE_BYTES, assemble, inspect
from .otistx_profile_json import load

_RESULT_FIELDS = frozenset({'scope', 'purpose', 'status', 'transfer_id', 'sha256', 'total_bytes',
                           'total_frames', 'profile_id', 'profile_version', 'source_catalog_revision',
                           'activation_allowed', 'platform_validation'})
_MAX_RETAINED_WIRE_BYTES = 16 * MAX_FRAME_WIRE_BYTES


class ExportReceiveError(ValueError):
    pass


def _integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ExportReceiveError('Exact bounded integer required')
    return value


def _identifier(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ExportReceiveError('Invalid bounded identifier')
    return value


def _correlation(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ExportReceiveError('Bounded nonblank correlation/key required')
    return value


def _sent(value, method, params_fields, write):
    if not isinstance(value, dict):
        raise ExportReceiveError('Original request object required')
    sent = protocol.decode(json.dumps(value, ensure_ascii=False, allow_nan=False))
    fields = {'protocol_version', 'request_id', 'method', 'params'}
    if write:
        fields |= {'activation_id', 'expected_generation'}
    if sent.keys() != fields or type(sent['protocol_version']) is not int or sent['protocol_version'] != 1 or sent['method'] != method:
        raise ExportReceiveError('Wrong original request context')
    _correlation(sent['request_id'])
    if write:
        _correlation(sent['activation_id'])
        _integer(sent['expected_generation'], 0, protocol.MAX_GENERATION)
    params = sent['params']
    if not isinstance(params, dict) or params.keys() != params_fields:
        raise ExportReceiveError('Wrong original request params')
    epoch = params['catalog_epoch']
    if not isinstance(epoch, str) or not re.fullmatch(r'[0-9a-f]{32}', epoch) or epoch == '0' * 32:
        raise ExportReceiveError('Exact nonzero epoch required')
    _identifier(params['transfer_id'])
    return sent


@dataclass(frozen=True)
class Capture:
    catalog_epoch: str
    generation: int
    transfer_id: str
    sha256: str
    total_bytes: int
    total_frames: int
    profile_id: str
    profile_version: int
    source_catalog_revision: int


@dataclass(frozen=True)
class Completion:
    raw_json: str
    capture: Capture

    @property
    def activation_allowed(self):
        return False

    @property
    def platform_validation(self):
        return 'NOT_RUN'

    @property
    def status(self):
        return 'COMPLETE_BYTES_ONLY'


def _response(raw, sent, generation, frame):
    value = protocol.response(raw, sent)  # Shared correlation/version/generation/error envelope validation.
    if value.keys() != {'protocol_version', 'request_id', 'ok', 'generation', 'result'} or value['generation'] != generation:
        raise ExportReceiveError('Envelope fields or capture generation drift')
    result = value['result']
    if result.keys() != (_RESULT_FIELDS | {'index', 'frame_json'} if frame else _RESULT_FIELDS):
        raise ExportReceiveError('Unknown/missing export result fields')
    if (result['scope'] != 'STAGING_MEMORY_ONLY' or result['purpose'] != 'PROFILE_EXPORT' or
            result['status'] != 'ASSEMBLED_NOT_COMMITTED' or result['activation_allowed'] is not False or
            result['platform_validation'] != 'NOT_RUN'):
        raise ExportReceiveError('Invalid export scope/status/validation flags')
    digest = result['sha256']
    if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ExportReceiveError('Exact lowercase SHA256 required')
    count = _integer(result['total_frames'], 1, 16)
    size = _integer(result['total_bytes'], 1, 262144)
    if count != (size + CHUNK_BYTES - 1) // CHUNK_BYTES:
        raise ExportReceiveError('Byte/frame count mismatch')
    profile_id = _identifier(result['profile_id'])
    if profile_id == 'NONE':
        raise ExportReceiveError('Reserved profile ID')
    capture = Capture(sent['params']['catalog_epoch'], generation, _identifier(result['transfer_id']), digest,
                      size, count, profile_id, _integer(result['profile_version'], 1, protocol.MAX_GENERATION),
                      _integer(result['source_catalog_revision'], 0, protocol.MAX_GENERATION))
    return capture, result


class ExportCollector:
    """One capture, <=16 retained frame wires (<=512KiB) plus <=256KiB completed raw; not thread-safe.

    Malformed/conflicting responses permanently invalidate this instance. No implicit reset/restage.
    """
    def __init__(self, begin_request, raw_begin_response):
        sent = _sent(begin_request, 'profile_export_begin', {'catalog_epoch', 'transfer_id', 'profile_id', 'profile_version'}, True)
        profile_id = _identifier(sent['params']['profile_id'])
        version = _integer(sent['params']['profile_version'], 1, protocol.MAX_GENERATION)
        if profile_id == 'NONE':
            raise ExportReceiveError('Reserved requested profile ID')
        self._capture, _ = _response(raw_begin_response, sent, sent['expected_generation'], False)
        if (self._capture.transfer_id, self._capture.profile_id, self._capture.profile_version) != (sent['params']['transfer_id'], profile_id, version):
            raise ExportReceiveError('Capture differs from requested identity')
        self._frames = {}
        self._wire_bytes = 0
        self._completion = None
        self._failed = False

    @property
    def capture(self):
        return self._capture

    @property
    def complete(self):
        return not self._failed and self._completion is not None

    def _active(self):
        if self._failed:
            raise ExportReceiveError('Collector invalidated; explicit new capture required')

    def add(self, frame_request, raw_frame_response):
        self._active()
        try:
            sent = _sent(frame_request, 'profile_export_frame', {'catalog_epoch', 'transfer_id', 'index'}, False)
            index = _integer(sent['params']['index'], 0, self._capture.total_frames - 1)
            if (sent['params']['catalog_epoch'], sent['params']['transfer_id']) != (self._capture.catalog_epoch, self._capture.transfer_id):
                raise ExportReceiveError('Frame request differs from capture')
            capture, result = _response(raw_frame_response, sent, self._capture.generation, True)
            if capture != self._capture or _integer(result['index'], 0, self._capture.total_frames - 1) != index:
                raise ExportReceiveError('Frame response metadata/index differs from capture/request')
            wire = result['frame_json']
            header = inspect(wire)
            if (header['transfer_id'], header['index'], header['total_chunks'], header['total_bytes'], header['sha256']) != (capture.transfer_id, index, capture.total_frames, capture.total_bytes, capture.sha256):
                raise ExportReceiveError('Frame header differs from capture')
            previous = self._frames.get(index)
            if previous is not None:
                if previous != wire:
                    raise ExportReceiveError('Conflicting duplicate frame wire')
                return self.complete
            retained = self._wire_bytes + len(wire.encode('utf8'))
            if retained > _MAX_RETAINED_WIRE_BYTES:
                raise ExportReceiveError('Retained frame wire budget exceeded')
            self._frames[index] = wire
            self._wire_bytes = retained
            if len(self._frames) == capture.total_frames:
                raw = assemble([dict(inspect(self._frames[i])) for i in range(capture.total_frames)])
                document = load(raw)
                if (document.get('profile_id') != capture.profile_id or type(document.get('profile_version')) is not int or document['profile_version'] != capture.profile_version):
                    raise ExportReceiveError('Assembled raw identity/version differs from capture')
                self._completion = Completion(raw, capture)
            return self.complete
        except Exception:
            self._failed = True
            self._frames.clear()
            self._wire_bytes = 0
            self._completion = None
            raise

    def finish(self):
        self._active()
        if not self.complete:
            raise ExportReceiveError('Incomplete export: all exact frames are required')
        return self._completion
