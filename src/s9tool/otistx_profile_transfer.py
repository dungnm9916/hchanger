"""Draft bounded exact-byte framing; no RPC, persistence or activation side effects."""
import base64
import binascii
import hashlib
import json
import re
from types import MappingProxyType

from .otistx_profile_json import MAX_BYTES, load
from .otistx_protocol import decode

CHUNK_BYTES = 16384
MAX_FRAME_WIRE_BYTES = 32768
FIELDS = frozenset({'schema', 'transfer_id', 'index', 'total_chunks', 'total_bytes', 'sha256', 'data_base64'})
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')


def inspect(raw: str):
    """Validate one frame before retaining it; result contains immutable values."""
    if not isinstance(raw, str) or len(raw.encode('utf-8', 'strict')) > MAX_FRAME_WIRE_BYTES:
        raise ValueError('Frame exceeds raw UTF-8 byte budget')
    frame = decode(raw)
    _block(frame)
    return MappingProxyType(frame)


def _block(frame):
    if not isinstance(frame, dict) or frame.keys() != FIELDS:
        raise ValueError('Invalid frame fields')
    if any(type(frame[k]) is not int for k in ('schema', 'index', 'total_chunks', 'total_bytes')):
        raise ValueError('Frame integers must not be coerced')
    size, index, count = frame['total_bytes'], frame['index'], frame['total_chunks']
    if frame['schema'] != 1 or not 1 <= count <= MAX_BYTES // CHUNK_BYTES or not 0 <= index < count:
        raise ValueError('Frame schema/index/count mismatch')
    if not 1 <= size <= MAX_BYTES or (size + CHUNK_BYTES - 1) // CHUNK_BYTES != count:
        raise ValueError('Frame byte budget/count mismatch')
    if not isinstance(frame['transfer_id'], str) or not ID.fullmatch(frame['transfer_id']):
        raise ValueError('Invalid transfer ID')
    if not isinstance(frame['sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', frame['sha256']):
        raise ValueError('Invalid SHA256')
    encoded = frame['data_base64']
    if not isinstance(encoded, str) or len(encoded) > 4 * ((CHUNK_BYTES + 2) // 3):
        raise ValueError('Oversized or non-text chunk')
    try:
        block = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError('Invalid base64 chunk') from error
    expected = CHUNK_BYTES if index < count - 1 else size - index * CHUNK_BYTES
    if len(block) != expected or base64.b64encode(block).decode('ascii') != encoded:
        raise ValueError('Noncanonical or incorrect chunk size')
    return block


def frames(raw: str, transfer_id: str) -> list:
    if not isinstance(raw, str) or not isinstance(transfer_id, str) or not ID.fullmatch(transfer_id):
        raise ValueError('Raw JSON text and valid transfer ID required')
    load(raw)
    data = raw.encode('utf-8', 'strict')
    count = (len(data) + CHUNK_BYTES - 1) // CHUNK_BYTES
    digest = hashlib.sha256(data).hexdigest()
    return [dict(schema=1, transfer_id=transfer_id, index=index, total_chunks=count,
                 total_bytes=len(data), sha256=digest,
                 data_base64=base64.b64encode(data[index * CHUNK_BYTES:(index + 1) * CHUNK_BYTES]).decode('ascii'))
            for index in range(count)]


def assemble(chunks: list) -> str:
    if not isinstance(chunks, list) or not 1 <= len(chunks) <= MAX_BYTES // CHUNK_BYTES:
        raise ValueError('Complete bounded frame list required')
    identity, output = None, bytearray()
    for index, frame in enumerate(chunks):
        # Direct dictionary callers have the same per-frame budget as wire callers.
        if isinstance(frame, MappingProxyType):
            frame = dict(frame)
        if not isinstance(frame, dict):
            raise ValueError('Frame must be an object')
        checked = dict(inspect(json.dumps(frame, ensure_ascii=False, allow_nan=False)))
        frame = checked
        if frame['index'] != index or frame['total_chunks'] != len(chunks):
            raise ValueError('Frame schema/order/count mismatch')
        size, transfer_id, digest = frame['total_bytes'], frame['transfer_id'], frame['sha256']
        current = (transfer_id, size, digest)
        if identity is None:
            identity = current
        elif identity != current:
            raise ValueError('Mixed transfer identity')
        output.extend(_block(frame))
    if hashlib.sha256(output).hexdigest() != identity[2]:
        raise ValueError('Profile SHA256 mismatch')
    raw = output.decode('utf-8', 'strict')
    load(raw)
    return raw
