"""Exact profile JSON domain and decoded-value budgets shared with Java core.

Control protocol decoding remains separate. These checks grant no activation.
"""
from decimal import Decimal, DecimalException
import json
import math

MAX_BYTES = 262144


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key: ' + key)
        result[key] = value
    return result


def _constant(token):
    raise ValueError('Non-finite JSON value: ' + token)


def _number(value):
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError('Non-finite number')
        value = Decimal(str(value))  # Already-decoded float cannot recover lost input digits.
    elif type(value) is int:
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError('Unsupported or non-finite number')
    sign, digits, exponent = value.as_tuple()
    if len(digits) > 1000 or not -1000 <= exponent <= 1000:
        raise ValueError('Number exceeds precision/scale limit')
    if not any(digits):
        return '0'
    digits = list(digits)
    while digits[-1] == 0:
        digits.pop()
        exponent += 1
    if not -1000 <= exponent <= 1000:
        raise ValueError('Normalized number exceeds precision/scale limit')
    # Do not use Decimal.normalize(): its default context can round to 28 digits.
    return format(Decimal((sign, tuple(digits), exponent)), 'f')


def compact(value):
    """Validate strict compact JSON budgets without altering caller values.

    Returned text follows core normalized number byte budgeting; it is not a
    snapshot/hash wire format and must not overwrite the original profile text.
    """
    nodes, size, path, pieces = 0, 0, set(), []

    def emit(text):
        nonlocal size
        size += len(text.encode('utf-8', 'strict'))
        if size > MAX_BYTES:
            raise ValueError('Profile exceeds compact UTF-8 JSON byte budget')
        pieces.append(text)

    def string(text):
        if len(text.encode('utf-16-le', 'strict')) // 2 > 65536:
            raise ValueError('String/key exceeds UTF-16 limit')
        emit(json.dumps(text, ensure_ascii=False))

    def visit(item, depth):
        nonlocal nodes
        nodes += 1
        if depth > 64 or nodes > 65536:
            raise ValueError('JSON-like value exceeds depth/node limit')
        if item is None:
            emit('null')
        elif type(item) is bool:
            emit('true' if item else 'false')
        elif isinstance(item, str):
            string(item)
        elif type(item) in (int, float) or isinstance(item, Decimal):
            emit(_number(item))
        elif isinstance(item, (dict, list)):
            if depth >= 64:
                raise ValueError('JSON nesting exceeds 64 containers')
            if id(item) in path:
                raise ValueError('Cyclic JSON value')
            path.add(id(item))
            emit('{' if isinstance(item, dict) else '[')
            for index, child in enumerate(item):
                if index:
                    emit(',')
                if isinstance(item, dict):
                    if not isinstance(child, str):
                        raise ValueError('Object key must be text')
                    string(child)
                    emit(':')
                    visit(item[child], depth + 1)
                else:
                    visit(child, depth + 1)
            emit('}' if isinstance(item, dict) else ']')
            path.remove(id(item))
        else:
            raise ValueError('Unsupported JSON value type')

    visit(value, 0)
    return ''.join(pieces)


def load(value):
    if isinstance(value, str):
        if len(value.encode('utf-8', 'strict')) > MAX_BYTES:
            raise ValueError('Profile exceeds raw UTF-8 JSON byte budget')
        try:
            value = json.loads(value, object_pairs_hook=_pairs, parse_float=Decimal,
                               parse_constant=_constant)
        except (DecimalException, RecursionError) as error:
            raise ValueError('JSON numeric/depth representation invalid') from error
    if not isinstance(value, dict):
        raise ValueError('Profile document must be an object')
    # Check normalized compact bytes without normalizing metadata:
    # schema_version 1.0 or 1e0 must remain Decimal and fail integer validation.
    compact(value)
    return value
