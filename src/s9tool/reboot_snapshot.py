"""Pure reboot snapshot encoding; no source admission, journal or apply authority."""
from collections.abc import Mapping
import re

_LIMIT = 1048576
_PATHS = ('Utils/PchangerExtra.properties', 'etc/PchangerIdentity.properties',
          'etc/HChangerRuntime/active.properties')


def _scalar(value):
    try:
        return value.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'strict')
    except UnicodeError as error:
        raise ValueError('unpaired properties surrogate') from error


def _unescape(value):
    out = []; index = 0
    while index < len(value):
        char = value[index]; index += 1
        if char != '\\':
            out.append(char); continue
        if index == len(value):
            raise ValueError('unconsumed properties continuation')
        char = value[index]; index += 1
        if char == 'u':
            digits = value[index:index+4]
            if len(digits) != 4 or not re.fullmatch('[0-9a-fA-F]{4}', digits):
                raise ValueError('malformed properties unicode escape')
            out.append(chr(int(digits, 16))); index += 4
        else:
            out.append({'t':'\t', 'r':'\r', 'n':'\n', 'f':'\f'}.get(char, char))
    return _scalar(''.join(out))


def _read(raw):
    if not isinstance(raw, bytes) or len(raw) > _LIMIT:
        raise ValueError('bounded bytes payload required')
    try:
        text = raw.decode('utf-8', 'strict')
    except UnicodeError as error:
        raise ValueError('invalid UTF8 properties') from error
    result = {}; pending = ''; continuing = False
    lines = re.split('\r\n|\r|\n', text)
    for number, natural in enumerate(lines):
        line = natural.lstrip(' \t\f')
        if not continuing and (not line or line.startswith(('#', '!'))):
            continue
        logical = pending + line
        slashes = len(logical) - len(logical.rstrip('\\'))
        if slashes % 2:
            pending = logical[:-1]; continuing = True
            if number != len(lines)-1:
                continue
            logical = pending  # Java LineReader consumes final continuation slash at EOF.
        pending = ''; continuing = False
        index = 0; escaped = False
        while index < len(logical):
            char = logical[index]
            if not escaped and char in '=:\t\f ':
                break
            escaped = not escaped if char == '\\' else False
            index += 1
        end = index
        while index < len(logical) and logical[index] in ' \t\f':
            index += 1
        if index < len(logical) and logical[index] in '=:':
            index += 1
        while index < len(logical) and logical[index] in ' \t\f':
            index += 1
        key, value = _unescape(logical[:end]), _unescape(logical[index:])
        if key in result:
            raise ValueError('duplicate decoded properties key')
        result[key] = value
    if result.get('schema') != '1':
        raise ValueError('schema1 required')
    return result


def _tag(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('compatibility tag required')
    return value


def _encode(values):
    def escape(text, value=False):
        out = []
        # Java serializer iterates UTF16 code units, including supplementary pairs.
        raw = text.encode('utf-16-be')
        for index in range(0, len(raw), 2):
            char = int.from_bytes(raw[index:index+2], 'big')
            if char == 32 and index == 0 and value: out.append('\\ ')
            elif char == 92: out.append('\\\\')
            elif char == 9: out.append('\\t')
            elif char in (61, 58): out.append('\\'+chr(char))
            elif 32 <= char <= 126: out.append(chr(char))
            else: out.append(f'\\u{char:04x}')
        return ''.join(out)
    chunks = []; size = 0
    for key in sorted(values, key=lambda item: item.encode('utf-16-be')):
        line = escape(key)+'='+escape(values[key], True)+'\n'
        size += len(line)
        if size > _LIMIT: raise ValueError('snapshot byte budget')
        chunks.append(line)
    return ''.join(chunks).encode('ascii')


def compile_snapshot(payloads):
    if not isinstance(payloads, Mapping):
        raise ValueError('payload mapping required')
    owned = dict(payloads)
    if set(owned) != set(_PATHS):
        raise ValueError('exact three payload paths required')
    groups = [_read(owned[path]) for path in _PATHS]
    tag = _tag(groups[2].get('generation'))
    out = {'schema':'1', 'mode':'profile', 'generation':tag}
    for prefix, group in zip(('extra.', 'identity.', 'runtime.'), groups):
        out.update((prefix+key, value) for key, value in group.items())
    return _encode(out)


def real_snapshot(tag):
    return _encode({'schema':'1', 'mode':'real', 'generation':_tag(tag)})


def compile_profile_snapshot(profile):
    """Validate/freeze a PC profile and encode its existing three config producers.

    The runtime producer's compatibility hash is retained verbatim; it is not
    the compact plan hash, journal generation or device/provider authority.
    This function never applies a plan or changes the ROM target allowlist.
    """
    from .change_plan import plan_change
    from .profile import properties
    from .runtime_patch import payloads, ACTIVE
    frozen = plan_change(profile)['profile']
    extended = {'schema':'1', 'revision':'s9tool', **frozen.get('extended', {})}
    identity = dict(frozen.get('identity', {}))
    if frozen.get('build', {}).get('model'):
        identity['model'] = frozen['build']['model']
    return compile_snapshot({
        _PATHS[0]: properties(extended),
        _PATHS[1]: properties({'schema':'1', **identity}),
        _PATHS[2]: payloads(frozen)[ACTIVE],
    })
