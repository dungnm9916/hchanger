"""Draft v1 control envelopes; transport/ROM integration is not yet implemented."""
from __future__ import annotations

import json
import math
import uuid
from typing import Callable

VERSION = 1
MAX_BYTES = 262144
MAX_GENERATION = (1 << 63) - 1
STAGES = frozenset({"VALIDATING", "PREPARED", "APPLYING", "REBOOT_REQUIRED", "VERIFYING",
                    "VERIFIED", "COMMITTED", "FAILED", "ROLLING_BACK", "ROLLED_BACK", "SAFE_MODE"})
READ_METHODS = frozenset({"list", "get", "export", "backup", "validate", "status", "capabilities", "profile_transfer_status", "profile_export_frame"})
WRITE_METHODS = frozenset({"create", "update", "clone", "delete", "import", "restore", "activate", "deactivate",
                           "profile_transfer_begin", "profile_transfer_append", "profile_export_begin"})


class ProtocolError(ValueError):
    pass


class ServiceError(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(f"{code}: {message}")


def _object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ProtocolError(f"Non-finite JSON value: {value}")


def _finite_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ProtocolError("Floating-point value exceeds supported range")
    return value


def _check_values(value):
    pending = [(value, 0)]
    while pending:
        current, depth = pending.pop()
        if isinstance(current, str):
            current.encode("utf-8", "strict")
        elif isinstance(current, (dict, list)):
            if depth >= 64:
                raise ProtocolError("JSON nesting exceeds 64 containers")
            if isinstance(current, dict):
                for key in current:
                    key.encode("utf-8", "strict")
                children = current.values()
            else:
                children = current
            pending.extend((child, depth + 1) for child in children)


def decode(raw: str) -> dict:
    if not isinstance(raw, str):
        raise ProtocolError("Invalid or oversized response")
    try:
        if len(raw.encode("utf-8")) > MAX_BYTES:
            raise ProtocolError("Invalid or oversized response")
        value = json.loads(raw, object_pairs_hook=_object_pairs, parse_constant=_invalid_constant,
                           parse_float=_finite_float)
        _check_values(value)
    except (ValueError, RecursionError) as error:
        raise ProtocolError(str(error)) from error
    if not isinstance(value, dict):
        raise ProtocolError("Expected a JSON object")
    return value


def request(method: str, params: dict | None = None, *, activation_id: str | None = None,
            expected_generation: int | None = None) -> dict:
    if not isinstance(method, str) or method not in READ_METHODS | WRITE_METHODS:
        raise ProtocolError("Unknown method")
    if params is not None and not isinstance(params, dict):
        raise ProtocolError("params must be an object")
    value = {"protocol_version": VERSION, "request_id": str(uuid.uuid4()), "method": method,
             "params": params if params is not None else {}}
    if method in WRITE_METHODS:
        if not isinstance(activation_id, str) or not activation_id.strip() or len(activation_id) > 128:
            raise ProtocolError("Writes require a caller-owned idempotency key")
        if type(expected_generation) is not int or not 0 <= expected_generation <= MAX_GENERATION:
            raise ProtocolError("Writes require expected_generation")
        value.update(activation_id=activation_id, expected_generation=expected_generation)
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError, RecursionError) as error:
        raise ProtocolError(str(error)) from error
    # Detach caller-owned mutable params before handing the request to transport.
    return decode(encoded)


def response(raw: str, sent: dict) -> dict:
    value = decode(raw)
    if type(value.get("protocol_version")) is not int or value["protocol_version"] != VERSION:
        raise ProtocolError("Unsupported protocol version")
    if not isinstance(value.get("request_id"), str) or not value["request_id"] or value["request_id"] != sent["request_id"]:
        raise ProtocolError("Response does not match request")
    if type(value.get("ok")) is not bool:
        raise ProtocolError("Response requires a boolean ok")
    generation = value.get("generation")
    if type(generation) is not int or not 0 <= generation <= MAX_GENERATION:
        raise ProtocolError("Response has no valid generation")
    if not value["ok"]:
        error = value.get("error")
        if not isinstance(error, dict) or not isinstance(error.get("code"), str) or not error["code"]:
            raise ProtocolError("Error response requires a code")
        if not isinstance(error.get("message"), str):
            raise ProtocolError("Error response requires a message")
        raise ServiceError(error["code"], error["message"])
    if generation < sent.get("expected_generation", 0):
        raise ProtocolError("Response generation is older than requested")
    if not isinstance(value.get("result"), dict):
        raise ProtocolError("Successful response requires a result object")
    result = value["result"]
    if "stage" in result and (not isinstance(result["stage"], str) or result["stage"] not in STAGES):
        raise ProtocolError("Unknown or invalid service stage")
    if sent.get("method") == "status" and "stage" not in result:
        raise ProtocolError("Status response requires a known stage")
    return value


class Client:
    """Injected transport only; no fallback engine and no automatic write retry."""
    def __init__(self, transport: Callable[[str], str]):
        self.transport = transport

    def call(self, method: str, params: dict | None = None, **guards) -> dict:
        sent = request(method, params, **guards)
        raw = self.transport(json.dumps(sent, ensure_ascii=False, allow_nan=False))
        return response(raw, sent)
