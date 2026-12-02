"""Pure inspection of exact Java ProjectionArtifact V2 bytes, never admission.

Expected digests are mandatory caller inputs. Matching them establishes byte
association only; it does not authenticate a source, policy or physical writer.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
import struct

_MAX_WIRE = 8 * 1024 * 1024
_MAX_BODY = 1024 * 1024
_DIGEST = re.compile(r"[0-9a-f]{64}")
_LABEL = re.compile(r"u:object_r:[a-z][a-z0-9_]*:s0")
_PART = re.compile(r"[A-Za-z0-9_.-]+")


@dataclass(frozen=True, slots=True)
class ProjectionMetadata:
    uid: int
    gid: int
    mode: int
    label: str


@dataclass(frozen=True, slots=True)
class ProjectionPostimage:
    absent: bool
    body: bytes
    body_sha256: str | None


@dataclass(frozen=True, slots=True)
class ProjectionPreimage:
    absent: bool
    body: bytes
    body_sha256: str | None
    metadata: ProjectionMetadata | None


@dataclass(frozen=True, slots=True)
class ProjectionTarget:
    path: str
    uid: int
    gid: int
    mode: int
    label: str
    postimage: ProjectionPostimage
    preimage: ProjectionPreimage


@dataclass(frozen=True, slots=True)
class ProjectionInspection:
    raw: bytes
    snapshot_sha256: str
    policy_sha256: str
    artifact_sha256: str
    rom_base_sha256: str
    provider_policy_sha256: str
    compiler_sha256: str
    targets: tuple[ProjectionTarget, ...]

    @property
    def status(self) -> str:
        return "NOT_ADMITTED"

    @property
    def authoritative(self) -> bool:
        return False


class _Reader:
    __slots__ = ("raw", "offset")

    def __init__(self, raw: bytes):
        self.raw = raw
        self.offset = 0

    def take(self, size: int) -> bytes:
        if size < 0 or size > len(self.raw) - self.offset:
            raise ValueError("truncated V2 artifact")
        start = self.offset
        self.offset += size
        return self.raw[start:self.offset]

    def integer(self) -> int:
        return struct.unpack(">i", self.take(4))[0]

    def ascii(self, maximum: int) -> str:
        size = struct.unpack(">H", self.take(2))[0]
        if not 1 <= size <= maximum:
            raise ValueError("descriptor string length")
        raw = self.take(size)
        if b"\0" in raw:
            raise ValueError("descriptor ASCII required")
        try:
            return raw.decode("ascii")
        except UnicodeDecodeError as invalid:
            raise ValueError("descriptor ASCII required") from invalid


def _safe_path(path: str) -> bool:
    # Exact Java safePath domain; deliberately independent of Rom.valid_target.
    if not 1 <= len(path) <= 256:
        return False
    for part in path.split("/"):
        if not _PART.fullmatch(part) or part in (".", "..") or part.endswith("."):
            return False
        stem = part.split(".", 1)[0].upper()
        if stem in ("CON", "PRN", "AUX", "NUL") or re.fullmatch(r"COM[1-9]|LPT[1-9]", stem):
            return False
    return True


def _metadata(reader: _Reader, maximum_mode: int) -> ProjectionMetadata:
    uid, gid, mode = reader.integer(), reader.integer(), reader.integer()
    label = reader.ascii(128)
    if uid < 0 or gid < 0 or not 0 <= mode <= maximum_mode or not _LABEL.fullmatch(label):
        raise ValueError("invalid target/preimage metadata")
    return ProjectionMetadata(uid, gid, mode, label)


def _body(reader: _Reader) -> tuple[bytes, bytes]:
    size = reader.integer()
    if not 0 <= size <= _MAX_BODY:
        raise ValueError("body length budget")
    digest = reader.take(32)
    body = reader.take(size)
    return body, digest


def inspect_v2(raw: bytes, *, snapshot_sha256: str, policy_sha256: str,
               artifact_sha256: str, rom_base_sha256: str,
               provider_policy_sha256: str, compiler_sha256: str) -> ProjectionInspection:
    """Strict bounded V2 framing/association inspection, with no IO or authority.

    The six expected identities (snapshot, policy, artifact, and three context
    identities) must all be independently supplied, canonical lowercase SHA256.
    """
    expected = (snapshot_sha256, policy_sha256, artifact_sha256, rom_base_sha256,
                provider_policy_sha256, compiler_sha256)
    if any(type(value) is not str or not _DIGEST.fullmatch(value) for value in expected):
        raise ValueError("canonical expected SHA256 digests required")
    if type(raw) is not bytes or not 172 <= len(raw) <= _MAX_WIRE:
        raise ValueError("V2 bytes/length budget required")
    if hashlib.sha256(raw).hexdigest() != artifact_sha256:
        raise ValueError("expected artifact binding mismatch")
    reader = _Reader(raw)
    if reader.take(8) != b"OTXPRJ02":
        raise ValueError("V2 artifact required")
    if reader.take(32).hex() != snapshot_sha256 or reader.take(32).hex() != policy_sha256:
        raise ValueError("expected snapshot/policy mismatch")
    for context in (rom_base_sha256, provider_policy_sha256, compiler_sha256):
        if reader.take(32).hex() != context:
            raise ValueError("expected context mismatch")
    count = reader.integer()
    if not 1 <= count <= 256:
        raise ValueError("target count budget")
    policy_digest = hashlib.sha256(b"OTXPOL01" + struct.pack(">i", count))
    targets: list[ProjectionTarget] = []
    previous = None
    for _ in range(count):
        start = reader.offset
        path = reader.ascii(256)
        if not _safe_path(path) or previous is not None and path <= previous:
            raise ValueError("unsafe, duplicate or unordered target path")
        previous = path
        descriptor = _metadata(reader, 0o777)
        policy_digest.update(raw[start:reader.offset])
        operation = reader.take(1)[0]
        if operation not in (0, 1):
            raise ValueError("unknown postimage operation")
        body, digest = _body(reader)
        if operation == 0:
            if body or digest != bytes(32):
                raise ValueError("noncanonical absent postimage")
            post = ProjectionPostimage(True, b"", None)
        else:
            if hashlib.sha256(body).digest() != digest:
                raise ValueError("postimage digest mismatch")
            post = ProjectionPostimage(False, body, digest.hex())
        tag = reader.take(1)[0]
        if tag == 0:
            pre = ProjectionPreimage(True, b"", None, None)
        elif tag == 1:
            old_metadata = _metadata(reader, 0o7777)
            old_body, old_digest = _body(reader)
            if hashlib.sha256(old_body).digest() != old_digest:
                raise ValueError("preimage digest mismatch")
            pre = ProjectionPreimage(False, old_body, old_digest.hex(), old_metadata)
        else:
            raise ValueError("unknown preimage tag")
        targets.append(ProjectionTarget(path, descriptor.uid, descriptor.gid, descriptor.mode,
                                        descriptor.label, post, pre))
    if reader.offset != len(raw):
        raise ValueError("trailing V2 artifact bytes")
    if policy_digest.hexdigest() != policy_sha256:
        raise ValueError("independent policy digest mismatch")
    return ProjectionInspection(raw, snapshot_sha256, policy_sha256, artifact_sha256,
                                rom_base_sha256, provider_policy_sha256, compiler_sha256,
                                tuple(targets))
